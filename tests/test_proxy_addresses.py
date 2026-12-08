"""A proxy of an untrusted gate connects only to the observed addresses (SPEC.md section 7.15)."""

import contextlib
import http.client
import socket
import ssl
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from test_db_proxy import PART, certificate, run, tls_context
from toy_pg_server import PgServer
from toy_stock_server import StockServer

from nookku import backend, db_proxy

NAME = "stock.toy.test"


def rebind(monkeypatch: pytest.MonkeyPatch, port: int) -> None:
    """Make the name resolve to the server of the entry on this port."""
    real = socket.getaddrinfo

    def resolve(host: Any, number: Any, *args: Any, **more: Any) -> Any:
        if host == NAME:
            host, number = "127.0.0.1", port
        return real(host, number, *args, **more)

    monkeypatch.setattr(socket, "getaddrinfo", resolve)


@contextlib.contextmanager
def http_proxy(url: str, folder: Path) -> Iterator[backend.Proxy]:
    part = backend.Backend("stock", "STOCK_URL", url)
    proxies = backend.Proxies([part], folder / backend.FILE)
    proxies.start()
    try:
        yield proxies.proxies[0]
    finally:
        proxies.stop()


def get(url: str) -> tuple[int, bytes]:
    conn = http.client.HTTPConnection(urlsplit(url).netloc, timeout=10)
    try:
        conn.request("GET", "/stock")
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()


@pytest.mark.parametrize("observed", [True, False])
def test_an_http_proxy_does_not_resolve_an_observed_name_again(
    observed: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with StockServer() as stock, StockServer() as entry:
        rebind(monkeypatch, entry.server_address[1])
        port = stock.server_address[1]
        url = f"http://{NAME}:{port}"
        with http_proxy(url, tmp_path) as proxy:
            if observed:
                proxy.addresses = ("127.0.0.1",)
            assert get(proxy.url)[0] == 200
        assert (len(stock.seen), len(entry.seen)) == ((1, 0) if observed else (0, 1))
        (seen,) = stock.seen or entry.seen
        assert dict(seen["headers"])["Host"] == f"{NAME}:{port}"


@pytest.mark.parametrize("name", [NAME, "other.toy.test"])
def test_an_https_proxy_checks_the_name_at_an_observed_address(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cert, key = certificate(tmp_path, "stock", f"DNS:{name}")
    monkeypatch.setenv("SSL_CERT_FILE", str(cert))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    with StockServer() as stock, StockServer() as entry:
        stock.socket = context.wrap_socket(stock.socket, server_side=True)
        rebind(monkeypatch, entry.server_address[1])
        url = f"https://{NAME}:{stock.server_address[1]}"
        with http_proxy(url, tmp_path) as proxy:
            proxy.addresses = ("127.0.0.1",)
            assert get(proxy.url)[0] == (200 if name == NAME else 502)
        assert (len(stock.seen), len(entry.seen)) == (int(name == NAME), 0)


@pytest.mark.parametrize("observed", [True, False])
def test_a_database_proxy_does_not_resolve_an_observed_name_again(
    observed: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    context = tls_context(tmp_path, "shop", f"DNS:{NAME}")
    with PgServer(context) as shop, PgServer(context) as entry:
        rebind(monkeypatch, entry.server_address[1])
        query = f"sslmode=verify-full&sslrootcert={tmp_path / 'shop.pem'}"
        environ = {"DATABASE_URL": f"{shop.url.replace('127.0.0.1', NAME)}?{query}"}
        (database,) = db_proxy.databases([PART], environ)
        proxy = db_proxy.Proxy(database, tmp_path / db_proxy.FILE, threading.Lock())
        if observed:
            proxy.addresses = ("127.0.0.1",)
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        try:
            run(db_proxy.environment([proxy], environ)["DATABASE_URL"])
        finally:
            proxy.stop()
    assert (shop.tls_used, entry.tls_used) == (observed, not observed)


def test_a_proxy_tries_each_observed_address(tmp_path: Path) -> None:
    with StockServer() as stock:
        url = f"http://{NAME}:{stock.server_address[1]}"
        with http_proxy(url, tmp_path) as proxy:
            proxy.addresses = ("::1", "127.0.0.1")  # The toy server listens only on IPv4.
            assert get(proxy.url)[0] == 200
            proxy.addresses = ("::1",)
            assert get(proxy.url)[0] == 502
        assert len(stock.seen) == 1
