"""The live services of the toy shop page on 1 local port: a stock service and a toy model API.

    python3 services.py [port] [--cors ORIGIN]

`GET /stock/<item>` gives the stock of an item. `POST /v1/chat/completions` has the form of the
OpenAI Chat Completions API, and its answer is fixed. With `--cors`, the services answer a
preflight request and permit a page of that origin. Each request gives 1 line on stdout.
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

STOCK = {"teapot": 3, "mug": 12, "lamp": 0}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    origin: str | None = None

    def _answer(self, status: int, value: Any) -> None:
        print(self.command, self.path, flush=True)
        body = b"" if status == 204 else json.dumps(value).encode()
        self.send_response(status)
        if self.origin:
            self.send_header("Access-Control-Allow-Origin", self.origin)
            self.send_header("Access-Control-Allow-Headers", "content-type")
        if status != 204:
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        self._answer(204 if self.origin else 405, {"error": "no preflight"})

    def do_GET(self) -> None:
        item = self.path.removeprefix("/stock/")
        if item in STOCK:
            self._answer(200, {"item": item, "left": STOCK[item]})
        else:
            self._answer(404, {"error": "no such item"})

    def do_POST(self) -> None:
        ask = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        if self.path != "/v1/chat/completions":
            return self._answer(404, {"error": "no such path"})
        text = f"Our stock today: {ask['messages'][-1]['content']}."
        message = {"role": "assistant", "content": text}
        choice = {"index": 0, "finish_reason": "stop", "message": message}
        self._answer(
            200,
            {
                "id": "toy-1",
                "object": "chat.completion",
                "model": "toy-shop",
                "choices": [choice],
                "usage": {"prompt_tokens": 8, "completion_tokens": 9, "total_tokens": 17},
            },
        )

    def log_message(self, format: str, *args: Any) -> None:
        pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("port", type=int, nargs="?", default=9021)
    parser.add_argument("--cors")
    args = parser.parse_args()
    Handler.origin = args.cors
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"http://127.0.0.1:{server.server_address[1]}", flush=True)
    server.serve_forever()
