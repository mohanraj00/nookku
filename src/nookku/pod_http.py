"""One HTTP call with a limit of time and of size, for the pod starter and its client (SPEC.md
section 7.15, "A run with the pod runner")."""

from __future__ import annotations

import http.client
import socket
import threading
from contextlib import suppress
from typing import Any

from nookku.record import loads


class TooLarge(OSError):
    """The answer has more bytes than its limit."""


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("a key occurs 2 times in one object")
    return out


def value(data: bytes) -> Any:
    """The JSON value of a body. Raise ValueError if the body is not JSON in UTF-8, or if a key
    occurs 2 times in one object."""
    return loads(data.decode("utf-8"), object_pairs_hook=_unique)


class _Call(threading.Thread):
    """One call in its own thread, because a name lookup has no time limit of its own."""

    def __init__(
        self, connection: http.client.HTTPConnection, request: tuple[Any, ...], most: int
    ) -> None:
        super().__init__(daemon=True)
        self.connection, self.request, self.most = connection, request, most
        self.late = threading.Event()
        self.sock: socket.socket | None = None
        self.answer: tuple[int, bytes] | None = None
        self.error: Exception | None = None

    def run(self) -> None:
        try:
            self.connection.connect()
            # The connection forgets its socket when the server closes after the answer.
            self.sock = self.connection.sock
            if self.late.is_set():
                # The caller has its error. A late request could make a pod that nobody stops.
                return
            method, path, body, headers = self.request
            self.connection.request(method, path, body=body, headers=headers)
            answer = self.connection.getresponse()
            if answer.length is None and not answer.chunked:
                # The answer can end inside its header, and http.client then gives an empty body.
                raise OSError("the answer is not complete: it does not give its length")
            data = answer.read(self.most + 1)
            if len(data) > self.most:
                raise TooLarge("the answer is above the limit of bytes")
            if answer.length:
                raise OSError("the answer is not complete")
            self.answer = answer.status, data
        except Exception as error:
            self.error = error
        finally:
            self.connection.close()

    def cut(self) -> None:
        self.late.set()
        sock = self.sock or self.connection.sock
        if sock is not None:
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)


def call(
    connection: http.client.HTTPConnection,
    method: str,
    path: str,
    headers: dict[str, str],
    body: bytes | None,
    seconds: float,
    most: int,
) -> tuple[int, bytes]:
    """The status and the body of the answer. The name lookup, the connect, the TLS handshake,
    the request and its answer have one time limit, also for a server that sends 1 byte at a
    time. The answer must give its length or be chunked. Raise TooLarge for a body above `most`
    bytes, and OSError for each other failure."""
    connection.timeout = seconds
    work = _Call(connection, (method, path, body, headers), most)
    work.start()
    try:
        work.join(seconds)
        if work.is_alive():
            raise OSError(f"no full answer came in {seconds:g} seconds")
    finally:
        if work.is_alive():
            work.cut()
    if work.answer is not None:
        return work.answer
    if isinstance(work.error, OSError):
        raise work.error
    # A header value that is not valid is a ValueError.
    raise OSError(f"the HTTP call failed: {type(work.error).__name__}")
