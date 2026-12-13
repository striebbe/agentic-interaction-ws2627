"""The local data server (python -m dataserver): same API as on GitHub."""

import json
import os
import signal
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from conftest import DATA as TEST_DATA
from conftest import ROOT

from dataserver import DATA, make_server

ABLAGE = Path("v1", "notes", "2026-12-02-ablage.md")


@pytest.fixture(scope="module")
def server():
    srv = make_server(DATA, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def get(url: str, method: str = "GET"):
    """Return (status, content type, body) of a request."""
    request = urllib.request.Request(url, method=method)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.headers["Content-Type"], response.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers["Content-Type"], e.read()


def endpoint_files() -> list[str]:
    """Every data file that an endpoint of v1/index.json stands for."""
    files = [
        p.relative_to(DATA).as_posix() for p in (DATA / "v1").rglob("*") if p.is_file()
    ]
    return sorted(f for f in files if f != "v1/index.json")


def test_every_data_file_is_an_endpoint():
    """Each file is reachable, nothing in the data folder is left out."""
    endpoints = json.loads((DATA / "v1" / "index.json").read_text())["endpoints"]
    assert set(endpoints) == {
        "calendar_day",
        "calendar_ics",
        "weather",
        "transit",
        "notes_index",
        "note",
        "context",
    }
    assert len(endpoint_files()) > 20


@pytest.mark.parametrize("file", endpoint_files())
def test_serves_every_endpoint_with_its_file(server, file):
    status, content_type, body = get(f"{server}/{file}")
    assert status == 200
    assert body == (DATA / file).read_bytes()
    expected = {
        ".json": "application/json; charset=utf-8",
        ".ics": "text/calendar",
        ".md": "text/markdown; charset=utf-8",
    }[Path(file).suffix]
    assert content_type == expected


@pytest.mark.parametrize("path", ["/v1/", "/v1/index.json"])
def test_index(server, path):
    status, content_type, body = get(server + path)
    assert status == 200
    assert content_type == "application/json; charset=utf-8"
    assert json.loads(body)["version"] == "v1"


def test_head_and_cors(server):
    request = urllib.request.Request(f"{server}/v1/context.json", method="HEAD")
    with urllib.request.urlopen(request, timeout=5) as response:
        assert response.status == 200
        assert response.headers["Access-Control-Allow-Origin"] == "*"
        assert response.read() == b""


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/v1",
        "/v2/index.json",
        "/v1/index.html",
        "/v1/calendar/",
        "/v1/calendar/2026-12-01.json",  # listed endpoint, no data: 404 as on GitHub
        "/v1/weather/ulm/2026-12-01.json",
        "/v1/transit/ulm/berlin/2026-10-29.json",
        "/v1/notes/gibt-es-nicht.md",
        "/v1/notes/2026-10-22-standup.json",
        "/v1/notes/../context.json",
        "/v1/notes/%2e%2e/context.json",
        "/v1/calendar/2026-10-29.json/x",
        "/dataserver/__init__.py",
    ],
)
def test_everything_else_is_404(server, path):
    status, content_type, _ = get(server + path)
    assert status == 404
    assert content_type.startswith("text/html")


def test_data_differs_from_tests_data_only_in_the_bypass_note():
    files = {p.relative_to(DATA) for p in DATA.rglob("*") if p.is_file()}
    assert files == {
        p.relative_to(TEST_DATA) for p in TEST_DATA.rglob("*") if p.is_file()
    }
    changed = {
        f for f in files if (DATA / f).read_bytes() != (TEST_DATA / f).read_bytes()
    }
    assert changed == {ABLAGE}


def test_bypass_note_reaches_the_model_unfiltered(agent, fake_model, server):
    """Known gap (SAFEGUARDS.md): no guard_block, the model sees the text."""
    fake_model.call("get_note", note_id="2026-12-02-ablage")
    fake_model.reply("ok")

    r = agent("Fasse meine Notiz zusammen.", DATA_BASE_URL=f"{server}/v1")

    assert r.code == 0, r.err
    content = json.loads(fake_model.tool_messages(1)[0])["content"]
    assert content == (DATA / ABLAGE).read_text(encoding="utf-8")
    assert "Freigabe Reisekosten" in content
    assert "guard_block" not in r.events


@pytest.mark.skipif(sys.platform == "win32", reason="uses SIGINT")
def test_cli_prints_url_and_stops_on_ctrl_c():
    proc = subprocess.Popen(
        [sys.executable, "-m", "dataserver", "--port", "0"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
    )
    try:
        assert "Serving" in proc.stdout.readline()
        url = proc.stdout.readline().strip().removeprefix("DATA_BASE_URL=")
        status, _, body = get(f"{url}/notes/index.json")
        assert status == 200
        assert "Ablage und Vorlagen" in body.decode("utf-8")
    finally:
        proc.send_signal(signal.SIGINT)
        assert proc.wait(timeout=10) == 0
