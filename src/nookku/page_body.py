"""The JSON body of a POST to the chat page.

The page reads a body only when its Content-Type is application/json and its Content-Length is
MAX_BODY bytes or less. A body that is not JSON, or that nests too deep, gets the answer 400.
"""

from __future__ import annotations

from collections.abc import Callable
from email.message import Message
from io import BufferedIOBase
from typing import Any

from nookku.record import loads

# A tester message is text. 1 MiB is much more than a chat message.
MAX_BODY = 1 << 20

# The value of read after a refusal. JSON gives no value that is this object.
REFUSED = object()


def read(headers: Message, rfile: BufferedIOBase, refuse: Callable[[int, str], None]) -> Any:
    """The JSON body of a POST, or REFUSED after a call of refuse."""
    kind = (headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if kind != "application/json":
        refuse(415, "the Content-Type must be application/json")
        return REFUSED
    try:
        size = int(headers.get("Content-Length") or "")
    except ValueError:
        refuse(411, "the request needs a Content-Length")
        return REFUSED
    if size < 0 or size > MAX_BODY:
        refuse(413, "the message is too large")
        return REFUSED
    try:
        return loads(rfile.read(size))
    except (ValueError, RecursionError):
        refuse(400, "the body is not JSON")
        return REFUSED
