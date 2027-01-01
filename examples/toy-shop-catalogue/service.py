"""The toy catalogue service. Each answer is a stream with 1 event, and it has a planted delay.

The first part of the path is the version of the agent. `slow` has a longer delay for a lookup.
`cut` stops each 50th stream of an operation after half of its bytes, with the status 200.
"""

import json
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar
from urllib.parse import parse_qs, urlsplit

DELAYS = {"lookup": 0.004, "reserve": 0.008}
SLOW = 0.030
CUT_EACH = 50
STOCK = 20


class Catalogue(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    calls: ClassVar[Counter] = Counter()

    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        _, version, operation = url.path.split("/")
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        time.sleep(SLOW if (version, operation) == ("slow", "lookup") else DELAYS[operation])
        if operation == "lookup":
            answer = {"price": 100 + int(query["sku"].removeprefix("sku-"))}
        else:
            answer = {"left": STOCK - int(query["count"])}
        body = f"data: {json.dumps(answer)}\n\n".encode()
        self.calls[version, operation] += 1
        cut = version == "cut" and self.calls[version, operation] % CUT_EACH == 0
        self.send_response_only(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body[: len(body) // 2] if cut else body)
        self.close_connection = cut


def start() -> ThreadingHTTPServer:
    """Start the service on a free port of 127.0.0.1."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), Catalogue)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


if __name__ == "__main__":
    print(f"http://127.0.0.1:{start().server_address[1]}", flush=True)
    threading.Event().wait()
