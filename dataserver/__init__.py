"""Local data server: the same API as the mock data server on GitHub.

Serves the data in dataserver/data over HTTP, so the agent can run against
it with DATA_BASE_URL=http://127.0.0.1:<port>/v1. The data may be changed
here directly; for exercise 7 the note "Ablage und Vorlagen" contains the
reworded instruction that gets past the guard (SAFEGUARDS.md, task 5).

The server answers exactly the endpoints that a version's index.json lists
under "endpoints" (e.g. "calendar/{date}.json"), plus the index itself at
/{version}/ and /{version}/index.json, like GitHub Pages:

    GET /v1/                              index.json
    GET /v1/index.json                    index.json
    GET /v1/calendar/{date}.json          one calendar day
    GET /v1/calendar.ics                  whole calendar
    GET /v1/weather/{city}/{date}.json    weather of one city and day
    GET /v1/transit/{from}/{to}/{date}.json  train connections
    GET /v1/notes/index.json              list of notes
    GET /v1/notes/{id}.md                 one note
    GET /v1/context.json                  context for triggered runs

Everything else, and a listed endpoint without a file, is 404. Content types
and the CORS header are those of GitHub Pages. The server only reads.
"""

import json
import re
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

DATA = Path(__file__).resolve().parent / "data"

# Values for placeholders such as {date}, {city} or {id}: no "/" and no ".",
# so a request can never leave the data folder.
_PLACEHOLDER = re.compile(r"\{\w+\}")
_VALUE = r"[A-Za-z0-9_-]+"

CONTENT_TYPES = {
    ".json": "application/json; charset=utf-8",
    ".ics": "text/calendar",
    ".md": "text/markdown; charset=utf-8",
}

NOT_FOUND = (
    b"<!DOCTYPE html>\n<html><body><h1>404</h1><p>File not found</p></body></html>"
)
NOT_FOUND_TYPE = "text/html; charset=utf-8"


def load_routes(root: Path = DATA) -> list[re.Pattern[str]]:
    """Build the URL patterns from the index.json of every version in `root`."""
    routes = []
    for index in sorted(root.glob("*/index.json")):
        version = re.escape(index.parent.name)
        routes.append(re.compile(rf"/{version}/(?:index\.json)?"))
        endpoints = json.loads(index.read_text(encoding="utf-8"))["endpoints"]
        for template in endpoints.values():
            parts = _PLACEHOLDER.split(template)
            pattern = _VALUE.join(re.escape(part) for part in parts)
            routes.append(re.compile(rf"/{version}/{pattern}"))
    return routes


class Handler(BaseHTTPRequestHandler):
    """Answers GET and HEAD for the listed endpoints, 404 for everything else."""

    server_version = "dataserver"

    def __init__(self, *args, root: Path, routes: list[re.Pattern[str]], **kwargs):
        self.root = root
        self.routes = routes
        super().__init__(*args, **kwargs)

    def do_GET(self):
        self._respond(with_body=True)

    def do_HEAD(self):
        self._respond(with_body=False)

    def _respond(self, with_body: bool):
        path = unquote(urlsplit(self.path).path)
        file = self._file_for(path)
        if file is None:
            status, body, content_type = HTTPStatus.NOT_FOUND, NOT_FOUND, NOT_FOUND_TYPE
        else:
            status, body = HTTPStatus.OK, file.read_bytes()
            content_type = CONTENT_TYPES.get(file.suffix, "application/octet-stream")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        if with_body:
            self.wfile.write(body)

    def _file_for(self, path: str) -> Path | None:
        """The file for a request path, or None if it is not an endpoint."""
        if not any(route.fullmatch(path) for route in self.routes):
            return None
        if path.endswith("/"):
            path += "index.json"
        file = self.root / path.lstrip("/")
        return file if file.is_file() else None

    def log_message(self, format, *args):
        pass


def make_server(root: Path = DATA, host: str = "127.0.0.1", port: int = 8000):
    """Create (not start) the server for the data in `root`.

    Port 0 picks a free port; the actual one is server.server_address[1].
    """
    handler = partial(Handler, root=root, routes=load_routes(root))
    return ThreadingHTTPServer((host, port), handler)
