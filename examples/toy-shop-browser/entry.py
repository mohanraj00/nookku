"""The entry of a toy shop app that runs in a browser page. It uses the standard library only.

    python3 entry.py [--port 9020] [--browser COMMAND] [--link FILE] [--direct] [--skew SECONDS]

The entry stays on the computer of the tester. It speaks the agent contract on stdin and stdout
(SPEC.md section 6), serves the page on 127.0.0.1, and talks to the page over a WebSocket. Before
it reads the first message, it gives the page the URLs of the test. The page calls its services
only at these URLs.

Each path of the entry starts with a random token of this run. Another user of the computer can
connect to 127.0.0.1 and can send each header, but does not know the token. The token is only in
a file that no other user can read: a log or the list of the processes can show it to them.

The page cannot call a proxy of the test at another origin, unless the service permits it. So by
default the entry gives the page URLs of its own origin, and sends each call to the proxy. With
`--direct`, it gives the page the URLs of the proxies.

The page gives its spans to the entry with the reply. The entry moves their times to its own
clock, sends them to the receiver of the test, and then writes the reply.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import html
import json
import os
import queue
import secrets
import shlex
import shutil
import signal
import socketserver
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
FILES = {"/": ("page.html", "text/html"), "/app.js": ("app.js", "text/javascript")}
# The variable of each service. The bridge of the test sets it to the URL of the proxy.
SERVICES = {"stock": "STOCK_URL", "model": "OPENAI_BASE_URL"}
WAIT = 30.0  # seconds for the page to connect, and for each answer of the page
MAX = 1 << 20  # the most bytes of a body or of a WebSocket message
GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"  # RFC 6455, section 1.3
# A call to 127.0.0.1 never goes through an HTTP proxy of the computer.
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Socket:
    """The server side of 1 WebSocket connection (RFC 6455), for text messages only."""

    def __init__(self, rfile: Any, wfile: Any) -> None:
        self.rfile, self.wfile = rfile, wfile
        self.lock = threading.Lock()

    def _frame(self, opcode: int, data: bytes) -> None:
        n = len(data)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([n])
        elif n < 1 << 16:
            head += b"\x7e" + struct.pack(">H", n)
        else:
            head += b"\x7f" + struct.pack(">Q", n)
        try:
            with self.lock:
                self.wfile.write(head + data)
        except ValueError:  # the server closed the file, because the page went away
            raise ConnectionError("the page closed the connection") from None

    def send(self, value: dict[str, Any]) -> None:
        self._frame(1, json.dumps(value).encode())

    def _read(self, n: int) -> bytes:
        data: bytes = self.rfile.read(n)
        if len(data) < n:
            raise ConnectionError("the page closed the connection")
        return data

    def receive(self) -> Any:
        """The JSON value of the next text message of the page."""
        whole = b""
        while True:
            first, second = self._read(2)
            n = second & 0x7F
            if n == 126:
                (n,) = struct.unpack(">H", self._read(2))
            elif n == 127:
                (n,) = struct.unpack(">Q", self._read(8))
            if not second & 0x80 or len(whole) + n > MAX:
                raise ConnectionError("the page sent a frame that is not valid")
            mask = self._read(4)
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(self._read(n)))
            opcode = first & 0x0F
            if opcode == 8:
                raise ConnectionError("the page closed the connection")
            if opcode == 9:
                self._frame(10, data)
            elif opcode in (0, 1):
                whole += data
                if first & 0x80:
                    return json.loads(whole)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int) -> None:
        super().__init__(("127.0.0.1", port), Handler)
        self.host = f"127.0.0.1:{self.server_address[1]}"
        self.origin = f"http://{self.host}"
        self.token = secrets.token_urlsafe(32)
        self.base = f"{self.origin}/{self.token}"
        self.taken = threading.Lock()
        self.answers: queue.Queue[dict[str, Any]] = queue.Queue()
        self.page: queue.Queue[Socket] = queue.Queue()
        self.services = {name: os.environ.get(env) for name, env in SERVICES.items()}

    def server_bind(self) -> None:
        # HTTPServer.server_bind looks up the name of the host. On some computers this takes many
        # seconds, and the page cannot connect in that time.
        socketserver.TCPServer.server_bind(self)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: Server

    def _answer(self, status: int, body: bytes, kind: str = "text/plain") -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _ours(self) -> bool:
        """True for a request of our own page. Each site in the browser can send a request to
        127.0.0.1, so the entry checks the host and the origin. Another program can send these
        headers too, so the entry also checks the token. `route` gets the path after the token."""
        origin = self.headers.get("Origin")
        token, _, rest = self.path.lstrip("/").partition("/")
        self.route = f"/{rest}"
        if (
            hmac.compare_digest(token.encode("latin-1"), self.server.token.encode())
            and self.headers.get("Host") == self.server.host
            and origin in (None, self.server.origin)
        ):
            return True
        self.close_connection = True
        self._answer(403, b"The entry accepts only its own page.")
        return False

    def do_GET(self) -> None:
        if not self._ours():
            return
        path = urllib.parse.urlsplit(self.route).path
        if path == "/socket":
            self._socket()
        elif path in FILES:
            name, kind = FILES[path]
            # The mark tells the page that it is in a test.
            data = (HERE / name).read_bytes().replace(b"<html ", b"<html data-test ")
            self._answer(200, data, kind)
        else:
            self._forward()

    def do_POST(self) -> None:
        if self._ours():
            self._forward()

    def _forward(self) -> None:
        """Send a call of the page to the proxy of the test, and give the page the answer."""
        size = int(self.headers.get("Content-Length") or 0)
        if size > MAX:
            self.close_connection = True
            return self._answer(413, b"The body is too large.")
        body = self.rfile.read(size) if size else None
        name, _, rest = self.route.lstrip("/").partition("/")
        url = self.server.services.get(name)
        if url is None:
            return self._answer(404, b"The test has no URL for this path.")
        kind = self.headers.get("Content-Type")
        request = urllib.request.Request(
            f"{url.rstrip('/')}/{rest}",
            data=body,
            method=self.command,
            headers={"Content-Type": kind} if kind else {},
        )
        try:
            with OPENER.open(request, timeout=WAIT) as got:
                status, data, kind = got.status, got.read(), got.headers.get("Content-Type")
        except urllib.error.HTTPError as e:
            status, data, kind = e.code, e.read(), e.headers.get("Content-Type")
        except OSError as e:
            status, data, kind = 502, str(e).encode(), None
        self._answer(status, data, kind or "text/plain")

    def _socket(self) -> None:
        key = self.headers.get("Sec-WebSocket-Key")
        # A page of our origin always sends its origin with a WebSocket request.
        if key is None or self.headers.get("Origin") is None:
            return self._answer(400, b"This path is for the WebSocket of the page.")
        if not self.server.taken.acquire(blocking=False):
            return self._answer(409, b"The test has a page already. Close this page.")
        accept = base64.b64encode(hashlib.sha1(key.encode() + GUID).digest()).decode()
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        self.close_connection = True
        socket = Socket(self.rfile, self.wfile)
        self.server.page.put(socket)
        try:
            while True:
                self.server.answers.put(socket.receive())
        except (OSError, ValueError) as e:
            self.server.answers.put({"type": "closed", "error": str(e)})

    def log_message(self, format: str, *args: Any) -> None:
        pass


def urls(server: Server, direct: bool) -> dict[str, str | None]:
    """The URL of each service for the page, or null if the test gives no URL."""
    if direct:
        return dict(server.services)
    return {n: f"{server.base}/{n}" if url else None for n, url in server.services.items()}


def move(spans: list[dict[str, Any]], sent: float, got: float) -> list[dict[str, Any]]:
    """The spans of the page as OTLP spans on the clock of the entry. `sent` is the time when the
    entry sent the message, on its clock. `got` is the time when the page got it, on the clock of
    the page. Each time is in milliseconds."""
    out = []
    for s in spans:
        start, end = (round((s[k] + sent - got) * 1_000_000) for k in ("start", "end"))
        out.append(
            {
                "traceId": os.urandom(16).hex(),
                "spanId": os.urandom(8).hex(),
                "name": s["name"],
                "kind": 1,
                "startTimeUnixNano": str(start),
                "endTimeUnixNano": str(end),
                "attributes": [
                    {"key": k, "value": {"stringValue": str(v)}} for k, v in s["attributes"].items()
                ],
            }
        )
    return out


def export(spans: list[dict[str, Any]]) -> None:
    """Send the spans to the receiver of the test. With no receiver, the entry sends nothing."""
    url = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not url or not spans:
        return
    headers = {"Content-Type": "application/json"}
    for pair in os.environ.get("OTEL_EXPORTER_OTLP_HEADERS", "").split(","):
        name, mark, value = pair.partition("=")
        if mark:
            headers[name.strip()] = urllib.parse.unquote(value.strip())
    service = {"key": "service.name", "value": {"stringValue": "toy-shop-page"}}
    scope = {"scope": {"name": "toy-shop-page"}, "spans": spans}
    body = {"resourceSpans": [{"resource": {"attributes": [service]}, "scopeSpans": [scope]}]}
    data = json.dumps(body).encode()
    OPENER.open(
        urllib.request.Request(f"{url.rstrip('/')}/v1/traces", data=data, headers=headers),
        timeout=WAIT,
    ).close()


def wait_for(server: Server, kind: str, id: str | None = None) -> dict[str, Any]:
    """The next answer of the page with this type and id."""
    end = time.monotonic() + WAIT
    while True:
        try:
            answer = server.answers.get(timeout=max(0.0, end - time.monotonic()))
        except queue.Empty:
            raise RuntimeError(f"the page gave no answer in {WAIT:.0f} seconds") from None
        if answer.get("type") in ("closed", "stopped"):
            raise RuntimeError(f"the page stopped: {answer.get('error')}")
        if answer.get("type") == kind and answer.get("id") == id:
            return answer


def turn(server: Server, page: Socket, request: dict[str, Any]) -> dict[str, Any]:
    sent = time.time() * 1000
    page.send({"type": "message", "id": request["id"], "message": request["message"]})
    answer = wait_for(server, "reply", request["id"])
    export(move(answer["spans"], sent, answer["got"]))
    field = "error" if "error" in answer else "reply"
    return {field: answer[field]}


def write_link(path: Path, url: str) -> None:
    """Write a small page that opens the URL. Only the user of the entry can read the file."""
    path.unlink(missing_ok=True)
    text = html.escape(url)
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(
            f'<!doctype html>\n<meta http-equiv="refresh" content="0; url={text}">\n'
            f'<a href="{text}">Open the page of the test</a>\n'
        )


def serve(args: argparse.Namespace, server: Server) -> int:
    try:
        page = server.page.get(timeout=args.wait)
    except queue.Empty:
        print(f"No page connected in {args.wait:.0f} seconds.", file=sys.stderr)
        return 1
    try:
        page.send({"type": "start", "urls": urls(server, args.direct)})
        wait_for(server, "ready")
    except (OSError, RuntimeError) as e:
        print(f"The test cannot start: {e}", file=sys.stderr)
        return 1
    for raw in sys.stdin.buffer:
        request = json.loads(raw)
        try:
            result = turn(server, page, request)
        except (OSError, RuntimeError, KeyError) as e:
            result = {"error": str(e)}
        sys.stdout.write(json.dumps({"v": 1, "id": request["id"], **result}) + "\n")
        sys.stdout.flush()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=9020)
    parser.add_argument("--browser", help="the command of a Chromium browser that the entry starts")
    parser.add_argument(
        "--link",
        type=Path,
        default=HERE / "open-page.html",
        help="with no --browser: the file to open in a browser. The entry removes it at its end",
    )
    parser.add_argument("--direct", action="store_true", help="give the page the proxy URLs")
    parser.add_argument("--skew", type=float, default=0, help="seconds to add to the page clock")
    parser.add_argument("--wait", type=float, default=WAIT, help="seconds to wait for the page")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    server = Server(args.port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"{server.base}/?skew={args.skew}"
    profile, browser = None, None
    try:
        if args.browser:
            profile = tempfile.mkdtemp(prefix="toy-shop-page-")  # only this user can read it
            link = Path(profile, "open-page.html")
            write_link(link, url)
            command = [*shlex.split(args.browser), f"--user-data-dir={profile}", "--no-first-run"]
            # The many log lines of a browser would hide the lines of the entry.
            quiet = subprocess.DEVNULL
            browser = subprocess.Popen(
                [*command, link.as_uri()], stdin=quiet, stdout=quiet, stderr=quiet
            )
        else:
            write_link(args.link, url)
            print(f"Open {args.link} in a browser.", file=sys.stderr, flush=True)
        return serve(args, server)
    finally:
        if not args.browser:
            args.link.unlink(missing_ok=True)
        if browser is not None:
            browser.terminate()
            try:
                browser.wait(5)
            except subprocess.TimeoutExpired:
                browser.kill()
        # A helper process of the browser can write to the profile for a short time.
        for _ in range(20):
            if profile is None or not os.path.exists(profile):
                break
            shutil.rmtree(profile, ignore_errors=True)
            time.sleep(0.1)


if __name__ == "__main__":
    sys.exit(main())
