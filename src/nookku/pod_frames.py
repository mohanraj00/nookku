"""The frames of the connection between the bridge and the runner of an entry pod (SPEC.md
section 7.15, "A run with the pod runner").

A frame is 1 byte for the kind, 4 bytes for the length of the payload in network byte order, and
the payload. The functions here read no file and make no connection. Each byte from the runner
is data from the entry, so the bridge checks each frame before it uses it.
"""

from __future__ import annotations

import hmac
import json
import struct
from typing import Any

VERSION = 1
HEADER = 5
# The most bytes of the payload of a frame. Each limit is a chosen value, not a measurement.
DATA = 1024**2
SMALL = 1024
RUNNER = "runner"
BRIDGE = "bridge"
ROLES = ("project", "entry", "probe")
# The kinds of each sender, with the most bytes of the payload.
KINDS: dict[str, dict[bytes, int]] = {
    RUNNER: {
        b"H": SMALL,
        b"P": 0,
        b"O": DATA,
        b"E": DATA,
        b"o": 0,
        b"e": 0,
        b"X": SMALL,
        b"F": DATA,
        b"f": 0,
    },
    BRIDGE: {b"T": DATA, b"t": 0, b"S": DATA, b"I": DATA, b"i": 0, b"G": 0, b"Q": 0},
}

SHORT = "the frame header does not have 5 bytes"
UNKNOWN = "the frame has an unknown kind"
LARGE = "the frame is above its size limit"
NOT_HELLO = "the hello is not a JSON object with the keys v, role and token"
OTHER_VERSION = "the hello does not have the version 1"
OTHER_ROLE = "the hello has another role"
WRONG_TOKEN = "the hello has a wrong token"
NOT_EXIT = "the exit object is not valid"
NOT_START = "the start object is not valid"
NOT_ENTRY = "the frame is not a frame of the role entry"
AFTER_END = "the frame comes after the end of its output stream"
NOT_ASKED = "the file frame comes before the bridge asked for the files"
FILES_ENDED = "the file frame comes after the end of the file stream"
SECOND_EXIT = "the frame is a second exit of the entry"


class FrameError(ValueError):
    """A frame breaks a rule of the connection."""


def frame(kind: bytes, payload: bytes = b"") -> bytes:
    """The bytes of a frame."""
    return kind + struct.pack("!I", len(payload)) + payload


def header(data: bytes, sender: str) -> tuple[bytes, int]:
    """The kind and the payload length of a frame header of a sender. Raise FrameError with the
    reason if the receiver must refuse the frame."""
    if len(data) != HEADER:
        raise FrameError(SHORT)
    kind = data[:1]
    limit = KINDS[sender].get(kind)
    if limit is None:
        raise FrameError(UNKNOWN)
    (size,) = struct.unpack("!I", data[1:])
    if size > limit:
        raise FrameError(LARGE)
    return kind, size


def _json(payload: bytes) -> Any:
    try:
        return json.loads(payload.decode("utf-8"))
    except (ValueError, RecursionError):
        return None


def hello(role: str, token: str) -> bytes:
    """The payload of the hello of a runner."""
    return json.dumps({"v": VERSION, "role": role, "token": token}).encode("ascii")


def hello_problem(payload: bytes, role: str, token: str) -> str | None:
    """The reason that the bridge refuses the hello of a connection, or None. `role` is the role
    that the bridge waits for, and `token` is the token of the test. The compare of the token
    takes the same time for each wrong token of one length."""
    data = _json(payload)
    if not isinstance(data, dict) or set(data) != {"v", "role", "token"}:
        return NOT_HELLO
    if type(data["v"]) is not int or data["v"] != VERSION:
        return OTHER_VERSION
    if data["role"] != role:
        return OTHER_ROLE
    given = data["token"]
    if not isinstance(given, str) or not hmac.compare_digest(
        given.encode("utf-8", "surrogatepass"), token.encode("utf-8")
    ):
        return WRONG_TOKEN
    return None


def exit_code(payload: bytes) -> int:
    """The exit code of the entry in the payload of an X frame. Raise FrameError."""
    data = _json(payload)
    if not isinstance(data, dict) or set(data) != {"code"}:
        raise FrameError(NOT_EXIT)
    code = data["code"]
    if type(code) is not int or not -255 <= code <= 255:
        raise FrameError(NOT_EXIT)
    return code


class Order:
    """The order rules for the frames of a runner with the role `entry`, after the hello."""

    def __init__(self) -> None:
        self._open = {b"O": True, b"E": True}
        # "no": the bridge did not ask for the files. "yes": it asked. "end": the stream ended.
        self._files = "no"
        self._exited = False

    def asked(self) -> None:
        """The bridge sent `G`."""
        if self._files == "no":
            self._files = "yes"

    def problem(self, kind: bytes) -> str | None:
        """The reason that the bridge refuses the next frame of the runner, or None."""
        if kind in (b"H", b"P"):
            return NOT_ENTRY
        stream = kind.upper()
        if stream in self._open:
            if not self._open[stream]:
                return AFTER_END
            self._open[stream] = kind == stream
        elif stream == b"F":
            if self._files != "yes":
                return NOT_ASKED if self._files == "no" else FILES_ENDED
            self._files = "yes" if kind == b"F" else "end"
        elif kind == b"X":
            if self._exited:
                return SECOND_EXIT
            self._exited = True
        return None


def _folder(cwd: Any) -> bool:
    if not isinstance(cwd, str) or "\0" in cwd:
        return False
    return cwd == "." or all(part not in ("", ".", "..") for part in cwd.split("/"))


def start(argv: Any, cwd: Any, env: Any) -> bytes:
    """The payload of the start object of an entry. `cwd` is a path from the project folder.
    Raise FrameError if a value breaks a rule of the start object."""
    valid = (
        isinstance(argv, list)
        and bool(argv)
        and all(isinstance(item, str) and "\0" not in item for item in argv)
        and _folder(cwd)
        and isinstance(env, dict)
        and all(
            isinstance(key, str)
            and isinstance(value, str)
            and key
            and "=" not in key
            and "\0" not in key
            and "\0" not in value
            for key, value in env.items()
        )
    )
    if not valid:
        raise FrameError(NOT_START)
    try:
        payload = json.dumps({"argv": argv, "cwd": cwd, "env": env}).encode("ascii")
    except (TypeError, ValueError):
        raise FrameError(NOT_START) from None
    if len(payload) > DATA:
        raise FrameError(NOT_START)
    return payload
