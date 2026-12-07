"""The 2 toy services of the hosted build, on one local port: the model API and the article
service. Standard library only.

- POST /v1/chat/completions: the fake model of toy_model.py.
- GET /articles/<topic>: one article of articles.db.

usage: python3 services.py [port]
"""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import articles
import toy_model

PORT = 9320


class Services(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int) -> None:
        super().__init__(("127.0.0.1", port), _Handler)

    def server_bind(self) -> None:
        # Bind without the name lookup of HTTPServer, which can take seconds on macOS.
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_POST(self) -> None:
        if self.path != "/v1/chat/completions":
            return self._send(404, {"error": "no such path"})
        ask = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        message = toy_model.complete(ask["messages"])
        finish = "tool_calls" if "tool_calls" in message else "stop"
        choice = {"index": 0, "message": message, "finish_reason": finish}
        self._send(200, {"id": "toy-1", "model": ask["model"], "choices": [choice]})

    def do_GET(self) -> None:
        try:
            self._send(200, articles.read(self.path.removeprefix("/articles/")))
        except LookupError as e:
            self._send(404, {"error": str(e)})

    def _send(self, status: int, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    Services(int(sys.argv[1]) if len(sys.argv) > 1 else PORT).serve_forever()
