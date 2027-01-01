"""The entry of the browser example (examples/toy-shop-browser/, docs/how-to/
test-a-browser-or-device-app.md, #833). A small WebSocket client takes the place of the page, so
the tests need no browser. scripts/proof_browser_app.py runs the page in a real browser."""

from __future__ import annotations

import base64
import http.client
import importlib.util
import io
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest

from nookku import bridge, discovery

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "toy-shop-browser"
HOUR = 3_600_000  # milliseconds

pytestmark = [
    pytest.mark.real_discovery,
    pytest.mark.skipif(not EXAMPLE.exists(), reason="the sdist has no examples folder"),
]


class Page:
    """A WebSocket client with the protocol of app.js. Its clock is 1 hour behind."""

    def __init__(self, port: int, token: str, origin: str | None = None) -> None:
        self.port = port
        end = time.monotonic() + 20
        while True:
            try:
                self.sock = socket.create_connection(("127.0.0.1", port), timeout=20)
                break
            except OSError:
                if time.monotonic() > end:
                    raise
                time.sleep(0.05)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(
            f"GET /{token}/socket HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
            f"Origin: {origin or f'http://127.0.0.1:{port}'}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
            f"Sec-WebSocket-Key: {key}\r\n\r\n".encode()
        )
        self.file = self.sock.makefile("rb")
        self.status = int(self.file.readline().split()[1])
        while self.file.readline().strip():
            pass

    def receive(self) -> Any:
        head = self.file.read(2)
        if len(head) < 2:
            return None
        n = head[1] & 0x7F
        if n == 126:
            (n,) = struct.unpack(">H", self.file.read(2))
        return json.loads(self.file.read(n))

    def frame(self, first: int, data: bytes) -> None:
        mask = os.urandom(4)
        n = len(data)
        size = bytes([0x80 | n]) if n < 126 else b"\xfe" + struct.pack(">H", n)
        self.sock.sendall(
            bytes([first]) + size + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        )

    def send(self, value: Any) -> None:
        # A text message in 2 frames (RFC 6455, section 5.4).
        data = json.dumps(value).encode()
        self.frame(0x01, data[:5])
        self.frame(0x80, data[5:])

    def close(self) -> None:
        self.file.close()
        self.sock.close()


class Service(BaseHTTPRequestHandler):
    seen: ClassVar[list[str]] = []

    def do_GET(self) -> None:
        self.seen.append(self.path)
        body = b'{"item": "teapot", "left": 3}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture
def service() -> Iterator[str]:
    Service.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Service)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        found: int = s.getsockname()[1]
    return found


def token_of(link: Path) -> str:
    """The token in the link file of an entry. The entry writes the file after it listens."""
    end = time.monotonic() + 20
    while time.monotonic() < end:
        found = re.search(r'href="http://127\.0\.0\.1:\d+/([\w-]{43})/\?', text_of(link))
        if found:
            return found[1]
        time.sleep(0.05)
    raise AssertionError(f"no link in {link}")


def text_of(path: Path) -> str:
    return path.read_text() if path.exists() else ""


def ask(port: int, path: str, **headers: str) -> tuple[int, bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    conn.request("GET", path, headers=headers)
    answer = conn.getresponse()
    found = answer.status, answer.read()
    conn.close()
    return found


def project(tmp_path: Path, port: int, backends: list[dict[str, Any]], *args: str) -> Path:
    shutil.copytree(EXAMPLE, tmp_path / "shop")
    root = tmp_path / "shop"
    (root / ".nookku").mkdir()
    entry = [sys.executable, "entry.py", "--port", str(port), *args]
    (root / ".nookku" / "config.json").write_text(json.dumps({"entry": entry, "models": []}))
    discovery.register(root, discovery.make(backends=backends))
    return root


def test_a_call_and_a_span_of_the_page_are_in_the_record(
    tmp_path: Path, port: int, service: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The entry gets the variables of the shell. This test has no model API.
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    part = {"name": "stock", "env": "STOCK_URL", "url": service}
    root = project(tmp_path, port, [part])
    cur = bridge.start(root)
    given: list[Any] = []

    def play() -> None:
        token = token_of(root / "open-page.html")
        given.append(token)
        page = Page(port, token)
        given.append(page.receive())
        page.send({"type": "ready"})
        message = page.receive()
        got = time.time() * 1000 - HOUR
        given.append(ask(port, f"/{token}/stock/stock/teapot"))
        span = {"name": "check_stock", "start": got, "end": got + 1, "attributes": {"item": "x"}}
        page.send(
            {"type": "reply", "id": message["id"], "got": got, "spans": [span], "reply": "3 left"}
        )
        page.receive()
        page.close()

    thread = threading.Thread(target=play)
    thread.start()
    try:
        assert bridge.send(cur, "teapot?") == ("3 left", True)
    finally:
        bridge.end(root)
        thread.join(20)
    token, start, answer = given
    # The page gets a URL of its own origin, and null for a service that the test does not have.
    assert start == {
        "type": "start",
        "urls": {"stock": f"http://127.0.0.1:{port}/{token}/stock", "model": None},
    }
    assert answer == (200, b'{"item": "teapot", "left": 3}')
    assert Service.seen == ["/stock/teapot"]
    # The entry removes the link, and no file of the test holds the token.
    assert not (root / "open-page.html").exists()
    files = [p for p in Path(cur["dir"]).rglob("*") if p.is_file()]
    assert files and not [p for p in files if token.encode() in p.read_bytes()]
    items = [json.loads(x) for x in (Path(cur["dir"]) / "trace.jsonl").read_text().splitlines()]
    assert {(it["harness"], it["name"], it["turn"]) for it in items} == {
        ("backend", "GET /stock/teapot", 1),
        ("otel", "check_stock", 1),
    }


@pytest.fixture
def link(tmp_path: Path) -> Path:
    return tmp_path / "open-page.html"


@pytest.fixture
def entry(port: int, service: str, link: Path) -> Iterator[subprocess.Popen[str]]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("OTEL_")}
    env.pop("OPENAI_BASE_URL", None)
    proc = subprocess.Popen(
        [sys.executable, str(EXAMPLE / "entry.py"), "--port", str(port), "--link", str(link)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**env, "STOCK_URL": service},
    )
    yield proc
    proc.kill()
    proc.communicate()


def test_the_entry_exits_if_the_page_stops(
    entry: subprocess.Popen[str], port: int, link: Path
) -> None:
    page = Page(port, token_of(link))
    assert page.receive()["urls"]["model"] is None
    page.send({"type": "stopped", "error": "the test gives no URL for the service model"})
    out, err = entry.communicate(timeout=20)
    page.close()
    assert entry.returncode == 1
    assert out == ""
    assert "the page stopped: the test gives no URL for the service model" in err
    assert Service.seen == []


def test_the_entry_gives_an_error_if_the_page_closes_in_a_turn(
    entry: subprocess.Popen[str], port: int, link: Path
) -> None:
    page = Page(port, token_of(link))
    page.receive()
    page.send({"type": "ready"})
    assert entry.stdin is not None and entry.stdout is not None
    entry.stdin.write(json.dumps({"v": 1, "id": "m1", "message": "teapot?"}) + "\n")
    entry.stdin.flush()
    page.receive()
    page.frame(0x88, b"")
    line = entry.stdout.readline()
    assert line, entry.communicate(timeout=20)
    answer = json.loads(line)
    page.close()
    assert answer == {
        "v": 1,
        "id": "m1",
        "error": "the page stopped: the page closed the connection",
    }


def test_the_entry_accepts_only_its_own_page(
    entry: subprocess.Popen[str], port: int, link: Path
) -> None:
    token = token_of(link)
    assert link.stat().st_mode & 0o777 == 0o600
    other = Page(port, token, "http://shop.toy.test")
    assert other.status == 403
    other.close()
    # A program of another user can send the headers of the page, but it has no token.
    wrong = "A" * len(token)
    for path in ("/socket", f"/{wrong}/socket", "/%c3%a9/socket"):
        other = Page(port, path.removesuffix("/socket").lstrip("/"))
        assert other.status == 403
        other.close()
    for path in ("/", "/app.js", "/stock/stock/teapot", f"/{wrong}/"):
        assert ask(port, path)[0] == 403
    page = Page(port, token)
    assert page.status == 101
    second = Page(port, token)
    assert second.status == 409
    second.close()
    assert ask(port, f"/{token}/stock/stock/teapot", Origin="http://shop.toy.test")[0] == 403
    assert ask(port, f"/{token}/stock/stock/teapot", Host="shop.toy.test")[0] == 403
    assert Service.seen == []
    # A path with no URL of the test goes nowhere.
    assert ask(port, f"/{token}/model/chat/completions")[0] == 404
    status, html = ask(port, f"/{token}/")
    assert status == 200 and b"<html data-test " in html
    page.close()


def test_a_send_after_the_server_closed_the_page_gives_a_clear_error() -> None:
    spec = importlib.util.spec_from_file_location("toy_shop_browser_entry", EXAMPLE / "entry.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    closed = io.BytesIO()
    closed.close()
    with pytest.raises(ConnectionError, match="the page closed the connection"):
        module.Socket(closed, closed).send({"type": "message"})


def test_the_entry_does_not_look_up_the_name_of_the_host(monkeypatch: pytest.MonkeyPatch) -> None:
    # On some computers the lookup takes many seconds, and the page cannot connect in that time.
    spec = importlib.util.spec_from_file_location("toy_shop_browser_server", EXAMPLE / "entry.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    looked: list[str] = []
    monkeypatch.setattr(socket, "getfqdn", lambda name="": looked.append(name) or name)
    server = module.Server(0)
    server.server_close()
    assert looked == []
