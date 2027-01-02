import base64
import gzip
import hashlib
import http.client
import io
import json
import os
import socket
import socketserver
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from toy_model_server import ModelServer
from toy_stock_server import StockServer

from nookku import backend, bridge, mcp_proxy, model_api, trace


def proxy_for(stock: StockServer, tmp_path: Path, url: str | None = None) -> backend.Proxies:
    b = backend.Backend("stock", "STOCK_URL", url or stock.url)
    return backend.Proxies([b], tmp_path / backend.FILE)


def request(url: str, method: str, path: str, body: bytes | None, headers: dict) -> tuple:
    host, port = url.removeprefix("http://").split(":")
    conn = http.client.HTTPConnection(host, int(port), timeout=10)
    conn.request(method, path, body=body, headers=headers)
    resp = conn.getresponse()
    out = (resp.status, resp.getheaders(), resp.read())
    conn.close()
    return out


def rows(tmp_path: Path) -> list[dict]:
    return [json.loads(x) for x in (tmp_path / backend.FILE).read_text().splitlines()]


def rows_by_start(tmp_path: Path) -> list[dict]:
    """The rows in the order in which the calls came. The proxy writes a row after the app has the
    full response, so the row of the next call can be on an earlier line (#868)."""
    return sorted(rows(tmp_path), key=lambda row: row["started"])


def test_the_proxy_forwards_each_byte(tmp_path: Path) -> None:
    sent = os.urandom(4096) + "€ teapot\u2028\r\n".encode()
    with StockServer() as stock:
        stock.answer_body = os.urandom(2048) + b"\x00\xff"
        proxies = proxy_for(stock, tmp_path)
        env = proxies.start()
        try:
            headers = {"Content-Type": "application/octet-stream", "X-Shop-Order": "5120  x"}
            status, got_headers, got = request(
                env["STOCK_URL"], "POST", "/stock?sku=a%20b", sent, headers
            )
        finally:
            proxies.stop()
    assert status == 200 and got == stock.answer_body
    assert ("X-Stock-Trace", "a b  c") in got_headers
    seen = stock.seen[0]
    assert (seen["method"], seen["path"], seen["body"]) == ("POST", "/stock?sku=a%20b", sent)
    assert ("X-Shop-Order", "5120  x") in seen["headers"]
    row = rows(tmp_path)[0]
    assert row["request_body"]["size"] == len(sent) and "base64" in row["request_body"]
    assert row["response_body"]["size"] == len(stock.answer_body)
    assert (row["backend"], row["method"], row["path"], row["query"]) == (
        "stock",
        "POST",
        "/stock",
        "sku=a%20b",
    )


class HeldWriter:
    """The writer of the proxy to the app. After the write that ends with `last`, it waits until
    the app has the answer. Thus a time that the proxy takes after that write is too late."""

    def __init__(self, raw: Any, last: bytes, app_done: threading.Event) -> None:
        self.raw, self.last, self.app_done = raw, last, app_done

    def write(self, data: bytes) -> int:
        count: int = self.raw.write(data)
        if data.endswith(self.last):
            self.raw.flush()
            assert self.app_done.wait(10)
        return count

    def __getattr__(self, name: str) -> Any:
        return getattr(self.raw, name)


@pytest.mark.parametrize("form", ["length", "chunked", "no body"])
def test_the_end_time_of_a_call_is_before_the_app_has_the_answer(
    form: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parts = {"length": [b"3 left"], "chunked": [b"3 ", b"left"], "no body": [b""]}[form]
    text = b"".join(parts)
    last = {"length": b"left", "chunked": b"left\r\n", "no body": b"\r\n\r\n"}[form]
    app_done = threading.Event()
    setup = backend.Handler.setup

    def held_setup(self: backend.Handler) -> None:
        setup(self)
        self.wfile = HeldWriter(self.wfile, last, app_done)  # type: ignore[assignment]

    monkeypatch.setattr(backend.Handler, "setup", held_setup)
    with ModelServer() as server:
        server.parts = parts
        b = backend.Backend("stock", "STOCK_URL", server.url)
        proxies = backend.Proxies([b], tmp_path / backend.FILE)
        host, port = proxies.start()["STOCK_URL"].removeprefix("http://").split(":")
        conn = http.client.HTTPConnection(host, int(port), timeout=10)
        try:
            conn.request("POST", "/stock", body=b"teapot")
            resp = conn.getresponse()
            # The app has all of the text here, but not the end of a chunked body.
            assert resp.read(len(text)) == text
            done = time.time()
            time.sleep(0.05)
            app_done.set()
            resp.read()
        finally:
            app_done.set()
            conn.close()
            proxies.stop()
    row = rows(tmp_path)[0]
    assert row["error"] is None and row["response_body"]["size"] == len(text)
    assert row["started"] <= row["ts"] <= done


def test_secret_headers_reach_the_backend_but_not_the_record(tmp_path: Path) -> None:
    with StockServer() as stock:
        stock.answer_headers.append(("Set-Cookie", "session=s3cr3t"))
        proxies = proxy_for(stock, tmp_path)
        env = proxies.start()
        try:
            headers = {
                "Authorization": "Bearer t0k3n",
                "Proxy-Authorization": "Basic cHIweHk=",
                "X-Api-Key": "k3y",
                "X-Order": "5120",
            }
            request(env["STOCK_URL"], "GET", "/stock", None, headers)
        finally:
            proxies.stop()
    assert ("Authorization", "Bearer t0k3n") in stock.seen[0]["headers"]
    assert ("Proxy-Authorization", "Basic cHIweHk=") in stock.seen[0]["headers"]
    text = (tmp_path / backend.FILE).read_text()
    assert all(s not in text for s in ("t0k3n", "cHIweHk", "k3y", "s3cr3t"))
    row = rows(tmp_path)[0]
    assert ["X-Order", "5120"] in row["request_headers"]
    assert ["Authorization", backend.REMOVED] in row["request_headers"]


def test_secret_query_values_reach_the_backend_but_not_the_record(tmp_path: Path) -> None:
    with StockServer() as stock:
        proxies = proxy_for(stock, tmp_path)
        env = proxies.start()
        try:
            request(env["STOCK_URL"], "GET", "/stock?sku=mug&api_key=toy-123", None, {})
        finally:
            proxies.stop()
    assert stock.seen[0]["path"] == "/stock?sku=mug&api_key=toy-123"
    assert "toy-123" not in (tmp_path / backend.FILE).read_text()
    assert rows(tmp_path)[0]["query"] == "sku=mug&api_key="


def test_repeated_and_encoded_secret_query_names(tmp_path: Path) -> None:
    query = "token=a1&sku=mug&token=b2&api%5Fkey=c3&Sig=d4&q=&flag&auth=e5&keep=f6"
    with StockServer() as stock:
        proxies = proxy_for(stock, tmp_path)
        env = proxies.start()
        try:
            request(env["STOCK_URL"], "GET", "/stock?" + query, None, {})
        finally:
            proxies.stop()
    assert stock.seen[0]["path"] == "/stock?" + query
    want = "token=&sku=mug&token=&api%5Fkey=&Sig=&q=&flag&auth=&keep=f6"
    assert rows(tmp_path)[0]["query"] == want


def test_a_large_body_is_cut_in_the_record_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(backend, "RECORD_LIMIT", 10)
    with StockServer() as stock:
        stock.answer_body = b"0123456789abcdef"
        proxies = proxy_for(stock, tmp_path)
        env = proxies.start()
        try:
            _, _, got = request(env["STOCK_URL"], "GET", "/stock", None, {})
        finally:
            proxies.stop()
    assert got == b"0123456789abcdef"
    body = rows(tmp_path)[0]["response_body"]
    assert body == {**body, "size": 16, "cut": True, "text": "0123456789"}


def test_a_gzip_response_is_decoded_in_the_record_only(tmp_path: Path) -> None:
    with StockServer() as stock:
        stock.answer_body = gzip.compress(b'{"left": 3}')
        stock.answer_headers = [("Content-Encoding", "gzip")]
        proxies = proxy_for(stock, tmp_path)
        env = proxies.start()
        try:
            _, _, got = request(
                env["STOCK_URL"], "GET", "/stock", None, {"Accept-Encoding": "gzip"}
            )
        finally:
            proxies.stop()
    assert got == stock.answer_body
    assert rows(tmp_path)[0]["response_body"]["text"] == '{"left": 3}'


def test_a_backend_that_does_not_answer_gives_502_and_a_row(tmp_path: Path) -> None:
    b = backend.Backend("payments", "PAY_URL", "http://127.0.0.1:9")
    proxies = backend.Proxies([b], tmp_path / backend.FILE)
    env = proxies.start()
    try:
        status, _, _ = request(env["PAY_URL"], "POST", "/payments", b"{}", {})
    finally:
        proxies.stop()
    assert status == 502
    row = rows(tmp_path)[0]
    assert row["status"] is None and row["error"].startswith("the backend did not answer")


def test_a_chunked_request_and_a_base_path(tmp_path: Path) -> None:
    with StockServer() as stock:
        proxies = proxy_for(stock, tmp_path, stock.url + "/api/")
        env = proxies.start()
        try:
            host, port = env["STOCK_URL"].removeprefix("http://").split(":")
            conn = http.client.HTTPConnection(host, int(port), timeout=10)
            conn.request("POST", "/stock", body=iter([b"tea", b"pot"]), encode_chunked=True)
            assert conn.getresponse().read() == stock.answer_body
            conn.close()
        finally:
            proxies.stop()
    assert (stock.seen[0]["path"], stock.seen[0]["body"]) == ("/api/stock", b"teapot")


def test_https_uses_tls_and_the_config_is_checked() -> None:
    lock = threading.Lock()
    p = backend.Proxy(
        backend.Backend("pay", "PAY_URL", "https://pay.example.com:8443"), Path("x"), lock
    )
    try:
        assert isinstance(p.connect({}), http.client.HTTPSConnection)
        assert p.host_header == "pay.example.com:8443"
    finally:
        p.server_close()
    found = backend.from_answer([{"name": "a", "env": "A", "url": "http://x/"}])
    assert found == [backend.Backend("a", "A", "http://x")]


def test_repeated_headers_go_through_and_no_header_is_added(tmp_path: Path) -> None:
    with StockServer() as stock:
        proxies = proxy_for(stock, tmp_path)
        env = proxies.start()
        try:
            host, port = env["STOCK_URL"].removeprefix("http://").split(":")
            conn = http.client.HTTPConnection(host, int(port), timeout=10)
            conn.putrequest("GET", "/stock", skip_accept_encoding=True)
            conn.putheader("X-Shop-Tag", "teapot")
            conn.putheader("X-Shop-Tag", "mug")
            conn.endheaders()
            conn.getresponse().read()
            conn.close()
        finally:
            proxies.stop()
    seen = stock.seen[0]["headers"]
    assert [v for k, v in seen if k == "X-Shop-Tag"] == ["teapot", "mug"]
    assert not any(k.lower() == "accept-encoding" for k, _ in seen)


def call_in_thread(url: str) -> threading.Thread:
    t = threading.Thread(target=request, args=(url, "GET", "/stock", None, {}))
    t.start()
    return t


def wait_for_call(stock: StockServer) -> None:
    for _ in range(200):
        if stock.seen:
            return
        time.sleep(0.01)
    raise AssertionError("the backend got no call")


def test_stop_waits_for_an_open_call(tmp_path: Path) -> None:
    with StockServer() as stock:
        stock.delay = 0.5
        proxies = proxy_for(stock, tmp_path)
        env = proxies.start()
        t = call_in_thread(env["STOCK_URL"])
        wait_for_call(stock)
        proxies.stop()
        assert [r["status"] for r in rows(tmp_path)] == [200]
        t.join()


def test_a_call_that_does_not_end_gets_a_row_and_no_second_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(backend, "DRAIN", 0.2)
    with StockServer() as stock:
        stock.delay = 1.0
        proxies = proxy_for(stock, tmp_path)
        env = proxies.start()
        t = call_in_thread(env["STOCK_URL"])
        wait_for_call(stock)
        proxies.stop()
        assert [(r["status"], r["error"]) for r in rows(tmp_path)] == [(None, backend.ENDED)]
        t.join()
    assert len(rows(tmp_path)) == 1


class NotedProxy(backend.Proxy):
    """A proxy that adds a text with a lone surrogate to each row."""

    def describe(self, row: dict, headers: list[tuple[str, str]], body: bytes) -> None:
        row["note"] = "a mug \ud83d"


def test_a_lone_surrogate_in_a_row_is_written_as_its_escape(tmp_path: Path) -> None:
    # The proxy reads headers as Latin-1 and bodies as strict UTF-8, so no wire text gives a lone
    # surrogate. A subclass row gives one to the writer.
    with StockServer() as stock:
        b = backend.Backend("stock", "STOCK_URL", stock.url)
        proxies = backend.Proxies([b], tmp_path / backend.FILE, NotedProxy)
        env = proxies.start()
        try:
            status, _, _ = request(env["STOCK_URL"], "GET", "/stock?sku=mug", None, {})
        finally:
            proxies.stop()
    assert status == 200
    assert rows(tmp_path)[0]["note"] == "a mug \\ud83d"


def test_a_response_larger_than_the_limit_goes_to_the_app_and_the_row_is_cut(
    tmp_path: Path,
) -> None:
    answer = os.urandom(300_000)
    with StockServer() as stock:
        stock.answer_body = answer
        b = backend.Backend("stock", "STOCK_URL", stock.url)
        proxies = backend.Proxies([b], tmp_path / backend.FILE, keep=100)
        env = proxies.start()
        try:
            _, _, got = request(env["STOCK_URL"], "GET", "/stock", None, {})
        finally:
            proxies.stop()
    assert got == answer
    body = rows(tmp_path)[0]["response_body"]
    assert (body["size"], body["sha256"], body["cut"]) == (
        len(answer),
        hashlib.sha256(answer).hexdigest(),
        True,
    )
    assert base64.b64decode(body["base64"]) == answer[:100]


def test_a_stream_body_keeps_only_its_first_bytes() -> None:
    stream = backend.StreamBody(10, None)
    for _ in range(1000):
        stream.add(b"0123456789abcdef")
    assert (stream.size, stream.kept, stream.data, stream.cut) == (16000, 10, b"0123456789", True)


def test_the_start_of_a_cut_gzip_body_is_decoded() -> None:
    text = os.urandom(2000).hex().encode()
    data = gzip.compress(text)[:1000]
    assert backend.decode(data, "gzip", 100_000) is None
    assert backend.decode(data, "gzip", 100) == text[:101]
    assert backend.decode(data, "gzip", 19, partial=True) == text[:20]
    assert backend.decode(b"not gzip", "gzip", 20, partial=True) is None
    two = gzip.compress(b"tea") + gzip.compress(b"pot")
    assert backend.decode(two, "gzip", 100) == b"teapot"


def test_a_gzip_bomb_decodes_only_up_to_the_limit(tmp_path: Path) -> None:
    bomb = gzip.compress(bytes(50 * 1024 * 1024))
    assert len(bomb) < 100_000
    assert backend.decode(bomb, "gzip", 1000) == bytes(1001)
    body = backend.body_row(bomb, "gzip", 1000)
    assert (body["size"], body["cut"], body["decoded"], body["text"]) == (
        len(bomb),
        True,
        "gzip",
        "\0" * 1000,
    )
    with StockServer() as stock:
        stock.answer_body = bomb
        stock.answer_headers = [("Content-Encoding", "gzip")]
        b = backend.Backend("stock", "STOCK_URL", stock.url)
        proxies = backend.Proxies([b], tmp_path / backend.FILE, keep=100_000)
        env = proxies.start()
        try:
            _, _, got = request(env["STOCK_URL"], "GET", "/stock", None, {})
        finally:
            proxies.stop()
    assert got == bomb
    # The bomb is shorter than the limit, so the proxy keeps all of it and decodes it with the
    # same bound.
    assert rows(tmp_path)[0]["response_body"] == backend.body_row(bomb, "gzip", 100_000)


class RawBackend(socketserver.TCPServer):
    """A backend that sends one response as raw bytes, also a response that breaks the framing
    rules of HTTP."""

    allow_reuse_address = True

    def __init__(self, answer: bytes) -> None:
        self.answer = answer
        super().__init__(("127.0.0.1", 0), RawHandler)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class RawHandler(socketserver.BaseRequestHandler):
    server: RawBackend

    def handle(self) -> None:
        self.request.recv(65536)
        self.request.sendall(self.server.answer)


FORGED = b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\nforged"


@pytest.mark.parametrize(
    "head",
    [
        b"Transfer-Encoding: chunked\r\nContent-Length: 5\r\n",
        b"Transfer-Encoding: chunked\r\nContent-Length: -1\r\n",
        b"Transfer-Encoding: chunked\r\nContent-Length: five\r\n",
    ],
)
def test_the_app_gets_the_framing_of_the_bytes_and_not_a_wrong_length(
    tmp_path: Path, head: bytes
) -> None:
    data = b"HELLO" + FORGED
    answer = b"HTTP/1.1 200 OK\r\n" + head + b"\r\n%x\r\n%s\r\n0\r\n\r\n" % (len(data), data)
    server = RawBackend(answer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        proxies = proxy_for(None, tmp_path, server.url)  # type: ignore[arg-type]
        env = proxies.start()
        try:
            host, port = env["STOCK_URL"].removeprefix("http://").split(":")
            with socket.create_connection((host, int(port)), timeout=10) as conn:
                conn.sendall(b"GET /stock HTTP/1.1\r\nHost: x\r\n\r\n")
                got = b""
                while not got.endswith(b"0\r\n\r\n"):
                    part = conn.recv(65536)
                    if not part:
                        break
                    got += part
        finally:
            proxies.stop()
    finally:
        server.shutdown()
        server.server_close()
    head_part, _, rest = got.partition(b"\r\n\r\n")
    assert b"content-length" not in head_part.lower()
    assert b"transfer-encoding: chunked" in head_part.lower()
    # The forged response is inside the one chunked body, so the app reads it as body bytes.
    assert rest == b"%x\r\n%s\r\n0\r\n\r\n" % (len(data), data)


def test_a_body_that_streams_at_the_end_of_the_test_keeps_its_status_and_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(backend, "DRAIN", 0.2)
    with ModelServer() as server:
        server.parts = [b"first part, ", b"last part"]
        server.release.clear()
        b = backend.Backend("stock", "STOCK_URL", server.url)
        proxies = backend.Proxies([b], tmp_path / backend.FILE)
        env = proxies.start()
        host, port = env["STOCK_URL"].removeprefix("http://").split(":")
        conn = http.client.HTTPConnection(host, int(port), timeout=10)
        conn.request("POST", "/stock", body=b"{}")
        resp = conn.getresponse()
        # The app has the status and the first part before the body ends.
        assert resp.status == 200 and resp.read1(65536) == b"first part, "
        proxies.stop()
        server.release.set()
        conn.close()
    row = rows(tmp_path)[0]
    assert (row["status"], row["error"]) == (200, backend.STREAM_ENDED)
    assert row["response_body"]["text"] == "first part, "


def test_an_http_1_0_client_gets_the_body_with_no_chunks(tmp_path: Path) -> None:
    server = RawBackend(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nhello toy shop")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        proxies = proxy_for(None, tmp_path, server.url)  # type: ignore[arg-type]
        env = proxies.start()
        try:
            host, port = env["STOCK_URL"].removeprefix("http://").split(":")
            with socket.create_connection((host, int(port)), timeout=10) as conn:
                conn.sendall(b"GET /stock HTTP/1.0\r\nConnection: keep-alive\r\n\r\n")
                got = b""
                while part := conn.recv(65536):
                    got += part
        finally:
            proxies.stop()
    finally:
        server.shutdown()
        server.server_close()
    head, _, rest = got.partition(b"\r\n\r\n")
    assert b"transfer-encoding" not in head.lower() and rest == b"hello toy shop"


def test_a_cut_in_a_character_keeps_the_text_before_it() -> None:
    stream = backend.StreamBody(5, None)
    stream.add("abcdé more".encode())
    body = stream.row()
    assert (body["cut"], body["text"], body["size"]) == (True, "abcd", 11)
    assert "base64" not in body
    assert backend.body_row(b"\xff\xfe\xfd\xfc\xfb\xfa", None, 3)["base64"] == "//79"


def raw_request(url: str, data: bytes) -> bytes:
    """Send `data` as it is, end the write side, and give all of the answer."""
    host, port = url.removeprefix("http://").split(":")
    with socket.create_connection((host, int(port)), timeout=10) as s:
        s.sendall(data)
        s.shutdown(socket.SHUT_WR)
        out = b""
        while part := s.recv(65536):
            out += part
    return out


def limited(stock: StockServer, tmp_path: Path, limit: int) -> backend.Proxies:
    proxies = proxy_for(stock, tmp_path)
    proxies.proxies[0].body_limit = limit
    return proxies


def test_a_body_longer_than_the_limit_is_refused_and_not_forwarded(tmp_path: Path) -> None:
    with StockServer() as stock:
        proxies = limited(stock, tmp_path, 1000)
        env = proxies.start()
        try:
            # A body of exactly the limit goes through.
            status, _, _ = request(env["STOCK_URL"], "POST", "/stock", b"t" * 1000, {})
            assert status == 200
            refused, _, got = request(env["STOCK_URL"], "POST", "/stock", b"t" * 1001, {})
            host, port = env["STOCK_URL"].removeprefix("http://").split(":")
            conn = http.client.HTTPConnection(host, int(port), timeout=10)
            conn.request("POST", "/stock", body=iter([b"t" * 600] * 2), encode_chunked=True)
            chunked = conn.getresponse()
            assert chunked.status == 413
            conn.close()
        finally:
            proxies.stop()
    assert refused == 413
    assert json.loads(got) == {"error": "nookku backend proxy: the body is longer than 1000 bytes"}
    # Only the body of the limit reached the backend.
    assert [len(s["body"]) for s in stock.seen] == [1000]
    first, *others = rows_by_start(tmp_path)
    assert first["status"] == 200 and first["request_body"]["size"] == 1000
    assert len(others) == 2
    for row in others:
        assert row["error"] == "the proxy refused the request: the body is longer than 1000 bytes"
        assert row["request_body"] is None and row["status"] is None
        assert row["response_body"] is None and row["ts"] is not None


CHUNKED = b"Transfer-Encoding: chunked\r\n\r\n"


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (b"Content-Length: -1\r\n\r\nteapot", "the Content-Length is not one count of 0 or more"),
        (b"Content-Length: +6\r\n\r\nteapot", "the Content-Length is not one count of 0 or more"),
        (
            b"Content-Length: 6\r\nContent-Length: 7\r\n\r\nteapot",
            "the Content-Length is not one count of 0 or more",
        ),
        (b"Content-Length: 10\r\n\r\nteapot", "the body stopped before its end"),
        (CHUNKED + b"-6\r\nteapot\r\n0\r\n\r\n", "a chunk size is not valid"),
        (CHUNKED + b"0x6\r\nteapot\r\n0\r\n\r\n", "a chunk size is not valid"),
        (CHUNKED + b"6\r\ntea", "the body stopped before its end"),
        (CHUNKED + b"6\r\nteapot\r\n", "the body stopped before its end"),
        (
            CHUNKED + b"3\r\nteapot\r\n0\r\n\r\n",
            "a chunk does not end with a line end",
        ),
    ],
)
def test_a_body_with_framing_that_is_not_valid_is_refused(
    tmp_path: Path, data: bytes, reason: str
) -> None:
    with StockServer() as stock:
        proxies = proxy_for(stock, tmp_path)
        env = proxies.start()
        try:
            got = raw_request(env["STOCK_URL"], b"POST /stock HTTP/1.1\r\nHost: shop\r\n" + data)
        finally:
            proxies.stop()
    # A part of the body never goes to the backend, also if the app stops.
    assert stock.seen == []
    assert got.startswith(b"HTTP/1.1 400 ")
    assert got.endswith(json.dumps({"error": f"nookku backend proxy: {reason}"}).encode())
    [row] = rows(tmp_path)
    assert row["error"] == f"the proxy refused the request: {reason}"
    assert row["request_body"] is None


def test_the_proxy_reads_no_byte_of_a_body_that_is_too_long() -> None:
    class Source:
        def read(self, size: int) -> bytes:
            raise AssertionError("the proxy read the body")

    headers = http.client.HTTPMessage()
    headers["Content-Length"] = str(backend.BODY_LIMIT + 1)
    with pytest.raises(backend.Refused) as e:
        backend.read_body(headers, Source(), backend.BODY_LIMIT)
    assert e.value.status == 413
    assert backend.Proxy.body_limit == backend.BODY_LIMIT == 64 * 1024 * 1024


def test_the_config_key_body_limit_sets_the_limit_of_the_proxy(tmp_path: Path) -> None:
    (tmp_path / ".nookku").mkdir()
    conf = {"entry": ["python3", "agent.py"], "body_limit": 100}
    (tmp_path / ".nookku" / "config.json").write_text(json.dumps(conf))
    limit = bridge.load_config(tmp_path).body_limit
    assert limit == 100
    del conf["body_limit"]
    (tmp_path / ".nookku" / "config.json").write_text(json.dumps(conf))
    assert bridge.load_config(tmp_path).body_limit == backend.BODY_LIMIT == 64 * 1024 * 1024
    with StockServer() as stock:
        b = backend.Backend("stock", "STOCK_URL", stock.url)
        proxies = backend.Proxies([b], tmp_path / backend.FILE, body_limit=limit)
        env = proxies.start()
        try:
            ok, _, _ = request(env["STOCK_URL"], "POST", "/stock", b"t" * 100, {})
            refused, _, _ = request(env["STOCK_URL"], "POST", "/stock", b"t" * 101, {})
        finally:
            proxies.stop()
    assert (ok, refused) == (200, 413)
    assert [len(s["body"]) for s in stock.seen] == [100]
    assert rows_by_start(tmp_path)[1]["error"].endswith("the body is longer than 100 bytes")


def test_a_large_upload_reads_the_refusal_with_no_reset(tmp_path: Path) -> None:
    sent = b"t" * (10 * 1024 * 1024)
    with StockServer() as stock:
        proxies = limited(stock, tmp_path, 1024)
        env = proxies.start()
        try:
            # http.client sends all of the body before it reads the answer.
            status, headers, got = request(env["STOCK_URL"], "POST", "/stock", sent, {})
        finally:
            proxies.stop()
    assert status == 413 and ("Connection", "close") in headers
    assert json.loads(got)["error"].endswith("the body is longer than 1024 bytes")
    assert stock.seen == []
    assert rows(tmp_path)[0]["request_body"] is None


def test_expect_100_continue_gets_the_refusal_at_once(tmp_path: Path) -> None:
    head = b"POST /stock HTTP/1.1\r\nHost: shop\r\nExpect: 100-continue\r\n"
    with StockServer() as stock:
        proxies = limited(stock, tmp_path, 1000)
        env = proxies.start()
        try:
            # The app sends no body. It waits for 100 Continue, and gets the refusal.
            refused = raw_request(env["STOCK_URL"], head + b"Content-Length: 1001\r\n\r\n")
            host, port = env["STOCK_URL"].removeprefix("http://").split(":")
            with socket.create_connection((host, int(port)), timeout=10) as s:
                s.sendall(head + b"Content-Length: 6\r\nConnection: close\r\n\r\n")
                assert s.recv(25).startswith(b"HTTP/1.1 100 Continue\r\n")
                s.sendall(b"teapot")
                answer = b""
                while part := s.recv(65536):
                    answer += part
        finally:
            proxies.stop()
    assert refused.startswith(b"HTTP/1.1 413 ") and b"100 Continue" not in refused
    # A body within the limit still gets 100 Continue and goes to the backend.
    assert b"HTTP/1.1 200 " in answer
    assert [s["body"] for s in stock.seen] == [b"teapot"]
    first, second = rows(tmp_path)
    assert first["error"] == "the proxy refused the request: the body is longer than 1000 bytes"
    assert first["request_body"] is None and second["error"] is None


def trailer_request(count: int) -> bytes:
    lines = b"".join(b"X-Toy-%d: teapot\r\n" % i for i in range(count))
    return CHUNKED + b"6\r\nteapot\r\n0\r\n" + lines + b"\r\n"


def test_the_trailer_lines_of_a_chunked_body_have_a_cap(tmp_path: Path) -> None:
    head = b"POST /stock HTTP/1.1\r\nHost: shop\r\nConnection: close\r\n"
    with StockServer() as stock:
        proxies = proxy_for(stock, tmp_path)
        env = proxies.start()
        try:
            at_cap = raw_request(env["STOCK_URL"], head + trailer_request(backend.TRAILERS))
            over = raw_request(env["STOCK_URL"], head + trailer_request(backend.TRAILERS + 1))
        finally:
            proxies.stop()
    assert backend.TRAILERS == 100
    assert at_cap.startswith(b"HTTP/1.1 200 ")
    reason = "the body has more than 100 trailer lines"
    assert over.startswith(b"HTTP/1.1 400 ")
    assert over.endswith(json.dumps({"error": f"nookku backend proxy: {reason}"}).encode())
    # Only the body with 100 trailer lines went to the backend, with no trailer.
    assert [s["body"] for s in stock.seen] == [b"teapot"]
    first, second = rows(tmp_path)
    assert first["error"] is None
    assert second["error"] == f"the proxy refused the request: {reason}"
    assert second["request_body"] is None


def test_a_trailer_line_that_is_too_long_is_refused() -> None:
    long_line = b"X-Toy: " + b"t" * backend.LINE + b"\r\n\r\n"
    with pytest.raises(backend.Refused) as e:
        backend.read_chunked(io.BytesIO(b"6\r\nteapot\r\n0\r\n" + long_line), 1000)
    assert (e.value.status, str(e.value)) == (400, "a trailer line is too long")
    end = b"6\r\nteapot\r\n0\r\nX-Toy: " + b"t" * (backend.LINE - 9) + b"\r\n\r\n"
    assert backend.read_chunked(io.BytesIO(end), 1000) == b"teapot"


@pytest.mark.parametrize("framing", ["length", "chunked"])
def test_a_body_that_does_not_fit_in_the_budget_is_refused_and_not_read(framing: str) -> None:
    budget = backend.Budget(1000)
    assert budget.take(400)
    headers = http.client.HTTPMessage()

    def source(body: bytes) -> io.BytesIO:
        if framing == "chunked":
            return io.BytesIO(b"%x\r\n%s\r\n0\r\n\r\n" % (len(body), body))
        return io.BytesIO(body)

    if framing == "chunked":
        headers["Transfer-Encoding"] = "chunked"
    # A body that fills the budget to its size goes through, and takes its bytes.
    headers["Content-Length"] = "600"
    fits = source(b"t" * 600)
    assert backend.read_body(headers, fits, 1000, budget) == b"t" * 600
    assert budget.used == 1000
    budget.give(600)
    # One byte more does not fit. The proxy reads no byte of it, and takes no byte.
    del headers["Content-Length"]
    headers["Content-Length"] = "601"
    over = source(b"t" * 601)
    with pytest.raises(backend.Refused) as e:
        backend.read_body(headers, over, 1000, budget)
    assert e.value.status == 503
    assert str(e.value) == "the proxies hold too many bytes of request bodies (at most 1000)"
    assert budget.used == 400
    assert over.tell() == (len(b"259\r\n") if framing == "chunked" else 0)


def test_a_body_that_stops_gives_its_bytes_back() -> None:
    budget = backend.Budget(1000)
    with pytest.raises(backend.Refused):
        backend.read_chunked(io.BytesIO(b"6\r\nteapot\r\n6\r\ntea"), 1000, budget)
    headers = http.client.HTTPMessage()
    headers["Content-Length"] = "10"
    with pytest.raises(backend.Refused):
        backend.read_body(headers, io.BytesIO(b"teapot"), 1000, budget)
    assert budget.used == 0


def test_parallel_bodies_share_one_budget(tmp_path: Path) -> None:
    with StockServer() as stock:
        b = backend.Backend("stock", "STOCK_URL", stock.url)
        budget = backend.Budget(1000)
        proxies = backend.Proxies([b], tmp_path / backend.FILE, budget=budget)
        assert proxies.proxies[0].budget is budget
        env = proxies.start()
        host, port = env["STOCK_URL"].removeprefix("http://").split(":")
        try:
            with socket.create_connection((host, int(port)), timeout=10) as held:
                # The first request sends one chunk of 600 bytes, and then waits. The proxy holds
                # the chunk.
                held.sendall(
                    b"POST /stock HTTP/1.1\r\nHost: shop\r\nConnection: close\r\n"
                    + CHUNKED
                    + b"258\r\n"
                    + b"a" * 600
                    + b"\r\n"
                )
                deadline = time.monotonic() + 10
                while budget.used != 600 and time.monotonic() < deadline:
                    time.sleep(0.01)
                assert budget.used == 600
                at_cap, _, _ = request(env["STOCK_URL"], "POST", "/stock", b"b" * 400, {})
                over, headers, got = request(env["STOCK_URL"], "POST", "/stock", b"c" * 401, {})
                held.sendall(b"0\r\n\r\n")
                answer = b""
                while part := held.recv(65536):
                    answer += part
        finally:
            proxies.stop()
    assert (at_cap, over) == (200, 503)
    assert ("Connection", "close") in headers
    reason = "the proxies hold too many bytes of request bodies (at most 1000)"
    assert json.loads(got) == {"error": f"nookku backend proxy: {reason}"}
    assert answer.startswith(b"HTTP/1.1 200 ")
    # Each byte of the 2 bodies that fit went to the backend. No byte of the refused body did.
    assert [s["body"] for s in stock.seen] == [b"b" * 400, b"a" * 600]
    assert budget.used == 0
    # The first request came first and ended last.
    first, second, third = rows_by_start(tmp_path)
    assert [first["error"], first["request_body"]["size"]] == [None, 600]
    assert [second["error"], second["request_body"]["size"]] == [None, 400]
    assert third["error"] == f"the proxy refused the request: {reason}"
    assert first["ts"] > third["ts"]


def test_the_budget_of_the_proxies_is_4_times_the_body_limit(tmp_path: Path) -> None:
    b = backend.Backend("stock", "STOCK_URL", "http://127.0.0.1:9")
    proxies = backend.Proxies([b], tmp_path / backend.FILE, body_limit=100)
    try:
        assert backend.BODIES_TIMES == 4
        assert proxies.budget.size == 400 and proxies.proxies[0].budget is proxies.budget
    finally:
        for p in proxies.proxies:
            p.server_close()


def bytes_in_frames(error: BaseException) -> int:
    """The most bytes of one bytes or bytearray local in the frames of backend.py that the
    traceback keeps."""
    most, tb = 0, error.__traceback__
    while tb is not None:
        if tb.tb_frame.f_code.co_filename != backend.__file__:
            tb = tb.tb_next
            continue
        for value in tb.tb_frame.f_locals.values():
            if isinstance(value, (bytes, bytearray)):
                most = max(most, len(value))
        tb = tb.tb_next
    return most


def test_a_refused_body_frees_its_bytes_before_it_gives_back_its_budget() -> None:
    budget = backend.Budget(10_000)
    # A chunked body of 2 chunks of 600 bytes, then a chunk size that is not valid.
    data = b"258\r\n" + b"t" * 600 + b"\r\n" + b"258\r\n" + b"t" * 600 + b"\r\nzz\r\n"
    with pytest.raises(backend.Refused) as chunked_error:
        backend.read_chunked(io.BytesIO(data), 10_000, budget)
    headers = http.client.HTTPMessage()
    headers["Content-Length"] = "1000"
    with pytest.raises(backend.Refused) as length_error:
        backend.read_body(headers, io.BytesIO(b"t" * 900), 10_000, budget)
    assert budget.used == 0
    # The traceback keeps the frames of the read, but no frame holds the bytes of the body.
    assert bytes_in_frames(chunked_error.value) < 600
    assert bytes_in_frames(length_error.value) < 900


REFUSALS = json.loads(
    (Path(__file__).resolve().parents[1] / "conformance/proxy/refusals.json").read_text()
)
EXPECT = b"POST /stock HTTP/1.1\r\nHost: shop\r\nExpect: 100-continue\r\nConnection: close\r\n"


@pytest.fixture(params=[backend.Proxy, model_api.ModelProxy, mcp_proxy.HttpProxy])
def refusal_proxy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> Iterator[backend.Proxy]:
    # These tests call the refusal directly, with no listener or upstream.
    monkeypatch.setattr(backend.Proxy, "server_bind", lambda self: None)
    monkeypatch.setattr(backend.Proxy, "server_activate", lambda self: None)
    with request.param(
        backend.Backend("stock", "STOCK_URL", "http://127.0.0.1:9"),
        tmp_path / backend.FILE,
        threading.Condition(),
    ) as proxy:
        yield proxy


def test_a_failed_connection_refusal_record_does_not_raise(
    refusal_proxy: backend.Proxy, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = REFUSALS["http_connections"]
    app, connection = socket.socketpair()
    with app, connection:

        def failed_write(row: dict) -> None:
            raise OSError("the record is not writable")

        monkeypatch.setattr(refusal_proxy, "_write", failed_write)
        refusal_proxy.refuse_connection(connection, case["error"])
        app.settimeout(3)
        refused = app.recv(65536)
    assert refused.startswith(f"HTTP/1.1 {case['status']} ".encode())
    assert json.loads(refused.partition(b"\r\n\r\n")[2]) == {"error": case["error"]}


def test_a_connection_refusal_sends_first_and_writes_without_the_shared_lock(
    tmp_path: Path, refusal_proxy: backend.Proxy, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = REFUSALS["http_connections"]
    writing, release = threading.Event(), threading.Event()
    app, connection = socket.socketpair()
    proxy = refusal_proxy
    with app, connection, ThreadPoolExecutor(max_workers=1) as pool:
        write = proxy._write

        def paused_write(row: dict) -> None:
            writing.set()
            assert release.wait(3)
            write(row)

        monkeypatch.setattr(proxy, "_write", paused_write)
        app.settimeout(3)
        try:
            with proxy.lock:
                pending = pool.submit(proxy.refuse_connection, connection, case["error"])
                # The app gets its refusal even while another proxy holds the shared lock.
                refused = app.recv(65536)
                assert refused.startswith(f"HTTP/1.1 {case['status']} ".encode())
            assert writing.wait(3)
            # Other proxies can use the shared lock while this file write waits.
            acquired = proxy.lock.acquire(blocking=False)
            if acquired:
                proxy.lock.release()
            assert acquired
        finally:
            release.set()
        pending.result(timeout=3)
    first = rows(tmp_path)[0]
    field = proxy.target_field
    assert first == {"v": 1, "ts": first["ts"], field: "stock", **case}
    reader = {
        "backend": trace.read_backend,
        "api": trace.read_model_api,
        "server": trace.read_mcp,
    }[field]
    items, info = reader(tmp_path / backend.FILE)
    assert items == []
    assert info["ignored"] == {case["type"]: 1}


@pytest.mark.parametrize(
    ("kind", "field"),
    [(backend.Proxy, "backend"), (model_api.ModelProxy, "api"), (mcp_proxy.HttpProxy, "server")],
)
def test_the_connection_cap_refuses_and_records_before_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: type[backend.Proxy], field: str
) -> None:
    case = REFUSALS["http_connections"]
    monkeypatch.setattr(kind, "connection_limit", 1, raising=False)
    with StockServer() as stock:
        proxies = backend.Proxies(
            [backend.Backend("stock", "STOCK_URL", stock.url)], tmp_path / backend.FILE, kind
        )
        proxy = proxies.proxies[0]
        workers = []
        handle = proxy.process_request_thread

        def worker(*args) -> None:
            workers.append(threading.current_thread())
            handle(*args)

        monkeypatch.setattr(proxy, "process_request_thread", worker)
        url = proxies.start()["STOCK_URL"]
        try:
            with socket.create_connection(proxy.server_address, timeout=3) as held:
                held.sendall(EXPECT + b"Content-Length: 6\r\n\r\n")
                with held.makefile("rb") as reply:
                    assert reply.readline() == b"HTTP/1.1 100 Continue\r\n"
                with (
                    socket.create_connection(proxy.server_address, timeout=3) as overflow,
                    overflow.makefile("rb") as answer,
                ):
                    refused = answer.read()
                assert refused.startswith(f"HTTP/1.1 {case['status']} ".encode())
                assert json.loads(refused.partition(b"\r\n\r\n")[2]) == {"error": case["error"]}
            workers[0].join(timeout=3)
            assert not workers[0].is_alive()
            status, _, _ = request(url, "GET", "/stock", None, {})
        finally:
            proxies.stop()
    assert status == 200
    first = rows(tmp_path)[0]
    assert (first["type"], first[field], first["status"], first["error"]) == (
        case["type"],
        "stock",
        case["status"],
        case["error"],
    )
    assert len(stock.seen) == 1


def test_expect_reserves_the_shared_budget_before_continue(tmp_path: Path) -> None:
    case = REFUSALS["expect_budget"]
    budget = backend.Budget(case["budget"])
    with StockServer() as stock:
        proxies = backend.Proxies(
            [backend.Backend("stock", "STOCK_URL", stock.url)],
            tmp_path / backend.FILE,
            budget=budget,
        )
        url = proxies.start()["STOCK_URL"]
        try:
            with socket.create_connection(proxies.proxies[0].server_address, timeout=3) as held:
                held.sendall(EXPECT + f"Content-Length: {case['first_length']}\r\n\r\n".encode())
                with held.makefile("rb") as reply:
                    assert reply.readline() == b"HTTP/1.1 100 Continue\r\n"
                    assert reply.readline() == b"\r\n"
                    refused = raw_request(
                        url, EXPECT + f"Content-Length: {case['second_length']}\r\n\r\n".encode()
                    )
                    assert refused.startswith(f"HTTP/1.1 {case['status']} ".encode())
                    assert b"100 Continue" not in refused
                    held.sendall(b"teapot")
                    assert reply.read().startswith(b"HTTP/1.1 200 ")
        finally:
            proxies.stop()
    assert budget.used == 0
    assert [s["body"] for s in stock.seen] == [b"teapot"]
    assert rows(tmp_path)[0]["error"] == f"the proxy refused the request: {case['error']}"


def test_chunk_extensions_have_a_total_limit(tmp_path: Path) -> None:
    case = REFUSALS["chunk_extensions"]
    head = b"POST /stock HTTP/1.1\r\nHost: shop\r\nConnection: close\r\n" + CHUNKED
    first = b"3;" + b"x" * (case["first_length"] - 1) + b"\r\ntea\r\n"

    def body(second_length: int) -> bytes:
        return first + b"3;" + b"y" * (second_length - 1) + b"\r\npot\r\n0\r\n\r\n"

    with StockServer() as stock:
        proxies = proxy_for(stock, tmp_path)
        url = proxies.start()["STOCK_URL"]
        try:
            accepted = raw_request(url, head + body(case["second_length"] - 1))
            refused = raw_request(url, head + body(case["second_length"]))
        finally:
            proxies.stop()
    assert accepted.startswith(b"HTTP/1.1 200 ")
    assert refused.startswith(f"HTTP/1.1 {case['status']} ".encode())
    assert [s["body"] for s in stock.seen] == [b"teapot"]
    assert rows(tmp_path)[1]["error"] == f"the proxy refused the request: {case['error']}"
