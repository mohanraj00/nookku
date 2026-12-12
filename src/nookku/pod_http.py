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


def call(
    connection: http.client.HTTPConnection,
    method: str,
    path: str,
    headers: dict[str, str],
    body: bytes | None,
    seconds: float,
    most: int,
) -> tuple[int, bytes]:
    """The status and the body of the answer. The request and its answer have one time limit, also
    for a server that sends 1 byte at a time. Raise TooLarge for a body above `most` bytes, and
    OSError for each other failure."""
    late = threading.Event()
    connection.timeout = seconds

    def cut(sock: socket.socket) -> None:
        late.set()
        with suppress(OSError):
            sock.shutdown(socket.SHUT_RDWR)

    timer: threading.Timer | None = None
    try:
        connection.connect()
        # The connection forgets its socket when the server closes after the answer.
        timer = threading.Timer(seconds, cut, (connection.sock,))
        timer.daemon = True
        timer.start()
        connection.request(method, path, body=body, headers=headers)
        answer = connection.getresponse()
        data = answer.read(most + 1)
        if len(data) > most:
            raise TooLarge("the answer is above the limit of bytes")
        if late.is_set() or answer.length:
            raise OSError("the answer is not complete")
        return answer.status, data
    except (http.client.HTTPException, ValueError) as error:
        # A header value that is not valid is a ValueError.
        raise OSError(f"the HTTP call failed: {type(error).__name__}") from None
    finally:
        if timer is not None:
            timer.cancel()
        connection.close()
