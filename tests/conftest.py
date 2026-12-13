"""Shared fixtures: fake model server, local mock data, running the agent.

Offline tests run `python -m agent` as a subprocess against
- a fake OpenAI-compatible endpoint that returns scripted replies, and
- a local copy of the mock data (tests/data/v1), served over HTTP,
with logs and created appointments in a temporary directory.
"""

import json
import os
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from functools import partial
from http.server import (
    BaseHTTPRequestHandler,
    SimpleHTTPRequestHandler,
    ThreadingHTTPServer,
)
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(__file__).resolve().parent / "data"

# Environment as it was before the tests touched it; the live tests use it
# (plus .env, which the agent reads itself).
ORIGINAL_ENV = dict(os.environ)

# Importing agent.* reads the configuration at import time. Give the unit
# tests harmless values, so they never see the real endpoint or key.
os.environ.update(
    {
        "OPENAI_BASE_URL": "http://127.0.0.1:9/v1",
        "MODEL": "fake-model",
        "OPENAI_API_KEY": "test",
        "DATA_BASE_URL": "http://127.0.0.1:9/v1",
        "CONDITION": "direct",
    }
)


# --------------------------------------------------------------------------
# Fake model
# --------------------------------------------------------------------------


def _completion(message: dict) -> dict:
    """A chat completion response with one choice carrying `message`."""
    return {
        "id": "chatcmpl-fake",
        "object": "chat.completion",
        "created": 0,
        "model": "fake-model",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls" if message.get("tool_calls") else "stop",
                "message": message,
            }
        ],
    }


class FakeModel:
    """Scripted OpenAI-compatible chat completions endpoint.

    Each request takes the next scripted reply; requests are recorded.
    """

    def __init__(self):
        self.replies: list[tuple[int, dict, dict]] = []
        self.requests: list[dict] = []
        self.base_url = ""

    def reply(self, text: str):
        """Next model step: a final answer."""
        self._ok({"role": "assistant", "content": text})

    def call(self, name: str, **arguments):
        """Next model step: one tool call."""
        n = len(self.replies)
        self._ok(
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": f"call_{n}",
                        "type": "function",
                        "function": {
                            "name": name,
                            "arguments": json.dumps(arguments),
                        },
                    }
                ],
            }
        )

    def rate_limited(self, times: int, retry_after_ms: int = 10):
        """Next `times` requests: HTTP 429 with a short retry-after."""
        body = {"error": {"message": "Rate limit reached", "type": "tokens"}}
        headers = {"retry-after-ms": str(retry_after_ms)}
        self.replies += [(429, headers, body)] * times

    def _ok(self, message: dict):
        self.replies.append((200, {}, _completion(message)))

    def next_reply(self):
        if self.replies:
            return self.replies.pop(0)
        # Unscripted request: answer anyway, so the run still ends.
        return (200, {}, _completion({"role": "assistant", "content": "(unscripted)"}))

    # Helpers for assertions
    def tool_messages(self, request: int) -> list[str]:
        """Contents of the tool results the model saw in request `request`."""
        return [
            m["content"]
            for m in self.requests[request]["messages"]
            if m["role"] == "tool"
        ]


def _serve(handler) -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


@pytest.fixture
def fake_model():
    model = FakeModel()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            model.requests.append(json.loads(self.rfile.read(length)))
            status, headers, body = model.next_reply()
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):  # type: ignore
            pass

    server, url = _serve(Handler)
    model.base_url = f"{url}/v1"
    yield model
    server.shutdown()


# --------------------------------------------------------------------------
# Local mock data
# --------------------------------------------------------------------------


@dataclass
class MockData:
    root: Path
    base_url: str = ""

    @property
    def context_file(self) -> Path:
        return self.root / "v1" / "context.json"

    def set_context(self, **changes):
        """Change fields of context.json, e.g. set_context(signals=[])."""
        context = json.loads(self.context_file.read_text(encoding="utf-8"))
        context.update(changes)
        self.context_file.write_text(json.dumps(context), encoding="utf-8")


@pytest.fixture
def mock_data(tmp_path):
    root = tmp_path / "data"
    shutil.copytree(DATA, root)

    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *args):  # type: ignore
            pass

    server, url = _serve(partial(Handler, directory=str(root)))
    yield MockData(root, f"{url}/v1")
    server.shutdown()


# --------------------------------------------------------------------------
# Running the agent
# --------------------------------------------------------------------------


@dataclass
class Result:
    code: int
    out: str
    err: str
    log_files: list[Path]
    logs: list[dict] = field(default_factory=list)
    calendar: list[dict] = field(default_factory=list)

    @property
    def events(self) -> list[str]:
        return [record["event"] for record in self.logs]


def run_agent(
    tmp_path: Path, args, env: dict, stdin: str = "", timeout: float = 60
) -> Result:
    """Run `python -m agent *args` and collect output, logs and calendar."""
    log_dir = tmp_path / "logs"
    calendar_file = tmp_path / "var" / "calendar.jsonl"
    env = {**env, "LOG_DIR": str(log_dir), "CALENDAR_FILE": str(calendar_file)}

    proc = subprocess.run(
        [sys.executable, "-m", "agent", *args],
        check=False,
        cwd=ROOT,
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=timeout,
    )

    log_files = sorted(log_dir.glob("*.jsonl")) if log_dir.exists() else []
    logs = [
        json.loads(line)
        for f in log_files
        for line in f.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    calendar = (
        [json.loads(line) for line in calendar_file.read_text().splitlines()]
        if calendar_file.exists()
        else []
    )
    return Result(proc.returncode, proc.stdout, proc.stderr, log_files, logs, calendar)


@pytest.fixture
def agent(tmp_path, fake_model, mock_data):
    """Run the agent offline: fake model, local data, defaults for every variable.

    Every variable the agent reads is set explicitly, so values in .env
    (which the agent loads itself) cannot leak into the offline tests.
    """

    def run(*args, stdin: str = "", **overrides) -> Result:
        env = {
            "PATH": os.environ.get("PATH", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),  # Windows
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
            "OPENAI_BASE_URL": fake_model.base_url,
            "MODEL": "fake-model",
            "OPENAI_API_KEY": "test",
            "DATA_BASE_URL": mock_data.base_url,
            "CONDITION": "direct",
            "AUTO_APPROVE": "",
            "NOW": "",
            "RATE_LIMIT_WAIT": "0",
            "GUARD": "",
            **overrides,
        }
        return run_agent(tmp_path, args, env, stdin=stdin)

    return run
