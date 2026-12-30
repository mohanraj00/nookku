"""The record format of SPEC.md section 2: read, validate and append rows."""

from __future__ import annotations

import contextlib
import errno
import fcntl
import json
import math
import os
import re
import stat
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

VERSION = "0.2"
# A failed stream row has version 0.3, so that a 0.2 reader refuses it for its version and not for
# its reply (SPEC.md section 2). Each other row keeps VERSION.
FAILED_STREAM_VERSION = "0.3"
# A row with attachments has version 0.5, so that a reader of Nookku 0.6.x refuses it and does not
# skip them (SPEC.md section 2.4).
ATTACHMENTS_VERSION = "0.5"
STRUCTURED_INPUT_VERSION = "0.6"
VERSIONS = ("0.1", "0.2", "0.3", ATTACHMENTS_VERSION, STRUCTURED_INPUT_VERSION)
STREAM_PART_VERSION = "0.4"
STREAM_PARTS = {"stream_part", "websocket_frame"}
# A surrogate code point. In a decoded Python string, each one is a lone surrogate.
_SURROGATE = re.compile("[\ud800-\udfff]")


def finite(value: Any) -> tuple[Any, bool]:
    """The value with None for each number that is not finite, and True if there was one. JSON
    has no NaN or Infinity (SPEC.md section 2), and a file of a test can have one."""
    if isinstance(value, float) and not math.isfinite(value):
        return None, True
    if isinstance(value, dict):
        pairs = [(k, finite(v)) for k, v in value.items()]
        return {k: v for k, (v, _) in pairs}, any(c for _, (_, c) in pairs)
    if isinstance(value, list | tuple):
        items = [finite(v) for v in value]
        return [v for v, _ in items], any(c for _, c in items)
    return value, False


def visible_text(text: str) -> str:
    """`text` with each character that is not printable as an escape, for example a new line as
    `\\u000a`. Thus a record string cannot add a line to the transcript."""
    return "".join(
        c if c.isprintable() else f"\\u{ord(c):04x}" if ord(c) <= 0xFFFF else f"\\U{ord(c):08x}"
        for c in text
    )


def lone_surrogate(text: str) -> str | None:
    """Name the first lone surrogate in the text, or return None if the text has none.

    A record text holds only Unicode scalar values (SPEC.md section 2). UTF-8 cannot encode a
    lone surrogate, so this check must occur before a hash or a write.
    """
    found = _SURROGATE.search(text)
    if found is None:
        return None
    return f"a lone surrogate U+{ord(found.group()):04X} at character {found.start()}"


def id_problem(text: str) -> str | None:
    """The reason to refuse a test id from the page, or None. A NUL cannot be in a path, and UTF-8
    cannot encode a lone surrogate, so the answer cannot name such an id."""
    if "\x00" in text:
        return "a NUL character"
    return lone_surrogate(text)


def escape_surrogates(text: str) -> str:
    """Replace each lone surrogate in the text with its escape text, for example \\ud83d.

    Use it only for a text that is not a relayed message or reply (SPEC.md section 2). The
    relays refuse such a message, and do not change it.
    """
    if _SURROGATE.search(text) is None:
        return text
    return text.encode("utf-8", "backslashreplace").decode("utf-8")


def _escaped(value: Any) -> Any:
    if isinstance(value, str):
        return escape_surrogates(value)
    if isinstance(value, dict):
        return {_escaped(k): _escaped(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_escaped(v) for v in value]
    return value


def json_text(value: Any, indent: int | None = None) -> str:
    """The JSON text of a value, with each lone surrogate in a key or a string escaped.

    The writers of SPEC.md sections 7.5 to 8 use it, so that a write never raises. The text is
    never a relayed message or reply.
    """
    text = json.dumps(value, indent=indent, ensure_ascii=False)
    if _SURROGATE.search(text) is None:
        return text
    return json.dumps(_escaped(value), indent=indent, ensure_ascii=False)


# The deepest JSON that loads reads. Python 3.12 and 3.13 refuse JSON from about this depth.
# Python 3.10 and 3.11 refuse it from about 1,000 levels. Python 3.14 checks the C stack and
# reads JSON of more than 100,000 levels. Thus the limit gives the same result on 3.12 to 3.14.
MAX_DEPTH = 10_000


def _too_deep(value: Any) -> bool:
    """True if the value has a list or an object at a depth above MAX_DEPTH. The check uses no
    recursion, so it works for each depth."""
    stack = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if depth > MAX_DEPTH:
            return True
        children = item.values() if isinstance(item, dict) else item
        stack.extend((child, depth + 1) for child in children if isinstance(child, (dict, list)))
    return False


def loads(text: str | bytes, **kwargs: Any) -> Any:
    """json.loads, but JSON that nests too deep raises json.JSONDecodeError, a ValueError, not
    RecursionError. JSON that nests deeper than MAX_DEPTH also nests too deep. Each reader of a
    test folder or of a harness session file uses it. Thus such a file gives the error of a file
    that is not JSON, not a traceback (#471)."""
    doc = text if isinstance(text, str) else ""
    try:
        value = json.loads(text, **kwargs)
    except RecursionError:
        raise json.JSONDecodeError("the JSON nests too deep", doc, 0) from None
    # A text with MAX_DEPTH brackets or fewer cannot nest too deep, so most texts skip the walk.
    if isinstance(text, str):
        opens = text.count("[") + text.count("{")
    else:
        opens = text.count(b"[") + text.count(b"{")
    if opens > MAX_DEPTH and isinstance(value, (dict, list)) and _too_deep(value):
        raise json.JSONDecodeError("the JSON nests too deep", doc, 0)
    return value


def read_manifest(folder: Path) -> dict[str, Any]:
    """The manifest.json of a test folder. Raise RecordError if it is not a JSON object."""
    path = folder / "manifest.json"
    try:
        data = loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise RecordError("record_missing", path, f"cannot read it: {e.strerror}") from None
    except ValueError as e:
        cause = e.msg if isinstance(e, json.JSONDecodeError) else str(e)
        raise RecordError("record_invalid", path, f"not JSON ({cause})") from None
    if not isinstance(data, dict):
        raise RecordError("record_invalid", path, "not a JSON object")
    return data


def sha256(text: str | None) -> str | None:
    import hashlib  # here, so that a hook event that writes no row stays fast (#214)

    return None if text is None else hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Exchange:
    line: int
    input: str
    status: int | None
    reply: str | None
    attachments: tuple[dict[str, Any], ...] = ()
    structured_input: bool = False


@dataclass(frozen=True)
class Unparsed:
    line: int
    method: str
    path: str
    error: str


@dataclass(frozen=True)
class ModelSession:
    line: int
    harness: str
    session: str
    pid: int | None
    inferred: bool


@dataclass(frozen=True)
class Turn:
    line: int
    said: str
    shown: str | None
    ok: bool | None = None
    session: str | None = None
    harness: str | None = None
    attachments: tuple[dict[str, Any], ...] = ()
    structured_input: bool = False


@dataclass(frozen=True)
class BlockedCall:
    line: int
    tool: str
    detail: str


class RecordError(Exception):
    """A record is missing (kind `record_missing`) or invalid (kind `record_invalid`)."""

    def __init__(self, kind: str, path: Path, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.kind = kind


# type name -> {field: allowed types}; a text field also requires its hash field
_STR, _NUM, _INT_OR_NONE, _STR_OR_NONE = (str,), (int, float), (int, type(None)), (str, type(None))
_BOOL = (bool,)
_TEXT_FIELDS = {"input", "reply", "said", "shown", "comment"}
_SCHEMA: dict[str, dict[str, dict[str, tuple[type, ...]]]] = {
    "tap": {
        "exchange": {"ts": _NUM, "input": _STR, "status": _INT_OR_NONE, "reply": _STR_OR_NONE},
        "unparsed": {"ts": _NUM, "method": _STR, "path": _STR, "error": _STR},
        "stream_part": {
            "ts": _NUM,
            "stream_id": _STR,
            "index": (int,),
            "base64": _STR,
            "sha256": _STR,
        },
        "websocket_frame": {
            "ts": _NUM,
            "stream_id": _STR,
            "index": (int,),
            "base64": _STR,
            "sha256": _STR,
            "direction": _STR,
            "opcode": (int,),
            "final": _BOOL,
        },
        "model_session": {
            "ts": _NUM,
            "harness": _STR,
            "session": _STR,
            "pid": _INT_OR_NONE,
            "inferred": _BOOL,
        },
    },
    "relay": {
        "turn": {"ts": _NUM, "harness": _STR, "said": _STR, "shown": _STR_OR_NONE},
        "blocked_call": {"ts": _NUM, "harness": _STR, "tool": _STR, "detail": _STR},
    },
    # The notes of the tester (SPEC.md section 2.3).
    "notes": {
        "note": {"ts": _NUM, "turn": (int,), "rating": _STR_OR_NONE, "comment": _STR_OR_NONE},
    },
}
# The ratings of a note. null is no rating.
RATINGS = ("up", "down")
# Types and optional fields that a "0.1" row must not have.
_SINCE_02 = {"model_session", "started", "replied", "originator", "stream", "note"}
_HEX64 = re.compile(r"[0-9a-f]{64}")
# A media type of an attachment: lower case, type/subtype, no parameters (SPEC.md section 2.4).
_TOKEN = r"[a-z0-9][a-z0-9!#$&^_.+-]*"
MEDIA_TYPE = re.compile(f"{_TOKEN}/{_TOKEN}")
_ATTACHMENT_KEYS = {"media_type", "bytes", "sha256"}
_ATTACHMENT_ROWS = {"exchange", "turn"}
# Optional fields: (row type, field) -> allowed types
_OPTIONAL: dict[tuple[str, str], tuple[type, ...]] = {
    ("exchange", "started"): _NUM,
    ("exchange", "replied"): _NUM,
    ("exchange", "stream_id"): _STR,
    ("exchange", "first_part_seconds"): (*_NUM, type(None)),
    ("exchange", "stream_protocol"): _STR,
    ("exchange", "stream_adapter"): (dict,),
    ("unparsed", "stream_id"): _STR,
    ("unparsed", "stream_protocol"): _STR,
    ("model_session", "originator"): _STR,
    ("turn", "ok"): _BOOL,
    ("turn", "session"): _STR,
}


def _stream_info(value: Any) -> bool:
    """True if the value is a `stream` object: the SHA-256 and the size of the raw body."""
    return (
        isinstance(value, dict)
        and isinstance(value.get("sha256"), str)
        and _HEX64.fullmatch(value["sha256"]) is not None
        and type(value.get("bytes")) is int
        and value["bytes"] >= 0
    )


def _attachments_problem(value: Any) -> str | None:
    """The reason that an `attachments` value breaks the form of SPEC.md section 2.4, or None."""
    if not isinstance(value, list) or not value:
        return "field 'attachments' must be a list of 1 or more attachments"
    for n, part in enumerate(value, 1):
        if not isinstance(part, dict) or set(part) != _ATTACHMENT_KEYS:
            return f"attachment {n} must have exactly the keys 'bytes', 'media_type' and 'sha256'"
        media, size, digest = part["media_type"], part["bytes"], part["sha256"]
        if not isinstance(media, str) or MEDIA_TYPE.fullmatch(media) is None:
            return f"attachment {n} has a media type that is not lower-case type/subtype"
        if type(size) is not int or size < 0:
            return f"attachment {n} has a size that is not an integer of 0 or more"
        if not isinstance(digest, str) or _HEX64.fullmatch(digest) is None:
            return f"attachment {n} has a sha256 that is not 64 lower-case hex digits"
    return None


def attachment_path(record: Path, digest: str) -> Path:
    """The side file of an attachment of a record: `<stem>.attachments/<sha256>` (SPEC.md 2.4)."""
    return record.parent / f"{record.stem}.attachments" / digest


class AttachmentFileError(ValueError):
    """A side file is not a regular file of the expected size."""

    def __init__(self, message: str, size: int | None = None) -> None:
        super().__init__(message)
        self.size = size


def _attachment_folder(path: Path) -> int:
    """Open the folder of a side file. Raise AttachmentFileError if it is a symlink or not a
    folder, and OSError if it cannot be opened."""
    try:
        return os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.ENOTDIR):
            raise AttachmentFileError("its folder is a symlink or not a folder") from None
        raise


def read_attachment(path: Path, size: int) -> bytes:
    """Read a side file only if it and its folder are not symlinks, and it is a regular file of
    the expected size."""
    folder = _attachment_folder(path)
    try:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise AttachmentFileError("it is a symlink") from None
        if e.errno == errno.ENXIO:
            # The system can refuse to open some file types, for example a socket.
            raise AttachmentFileError("it is not a regular file") from None
        raise
    finally:
        os.close(folder)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise AttachmentFileError("it is not a regular file")
        if info.st_size != size:
            raise AttachmentFileError(f"it has {info.st_size} bytes", info.st_size)
        with os.fdopen(fd, "rb", closefd=False) as fh:
            data = fh.read(size + 1)
        if len(data) != size:
            raise AttachmentFileError("its size changed during the read")
        return data
    finally:
        os.close(fd)


def _replace_at(folder: int, name: str, data: bytes) -> None:
    """Write a new file in the open folder, flushed to disk, and move it to the name."""
    # Do not use mkstemp: it gives mode 0600. os.open with mode 0666 applies the umask, so the
    # side file gets the mode of a normal new file.
    temp = f".{name}.{os.urandom(8).hex()}"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    fd = os.open(temp, flags, 0o666, dir_fd=folder)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temp, name, src_dir_fd=folder, dst_dir_fd=folder)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp, dir_fd=folder)


def write_attachment(record: Path, media_type: str, data: bytes) -> dict[str, Any]:
    """Write the side file of an attachment of a record, flushed to disk, and return the
    attachment for the `attachments` of its row. Write the side file before the row (SPEC.md
    section 2.4)."""
    import hashlib

    if MEDIA_TYPE.fullmatch(media_type) is None:
        raise ValueError(f"the media type {media_type!r} is not lower-case type/subtype")
    digest = hashlib.sha256(data).hexdigest()
    path = attachment_path(record, digest)
    with contextlib.suppress(FileExistsError):
        path.parent.mkdir()
    # Each write is relative to the open folder, so a symlink at the folder gets no file.
    try:
        folder = _attachment_folder(path)
    except AttachmentFileError as e:
        raise OSError(errno.ELOOP, f"the attachment folder {path.parent}: {e}") from None
    try:
        try:
            same = read_attachment(path, len(data)) == data
        except (FileNotFoundError, AttachmentFileError):
            same = False
        if not same:
            _replace_at(folder, path.name, data)
    finally:
        os.close(folder)
    return {"media_type": media_type, "bytes": len(data), "sha256": digest}


def _failed_stream(row: dict[str, Any]) -> bool:
    """True if the row is an exchange with a 2xx status and no reply: a failed stream."""
    status = row.get("status")
    ok = type(status) is int and 200 <= status < 300
    return row.get("type") == "exchange" and ok and row.get("reply") is None


class _Constant(ValueError):
    """A record line has NaN, Infinity or -Infinity."""


def _no_constant(name: str) -> Any:
    # json.loads accepts NaN, Infinity and -Infinity. They are not JSON, and JSON.parse refuses
    # them. contract.parse_reply uses the same rule (#45, #96).
    raise _Constant(name)


def _validate(kind: str, path: Path, n: int, raw: str) -> dict[str, Any]:
    def bad(message: str) -> RecordError:
        return RecordError("record_invalid", path, f"line {n}: {message}")

    try:
        row = loads(raw, parse_constant=_no_constant)
    except json.JSONDecodeError as e:
        raise bad(f"not JSON ({e.msg})") from None
    except _Constant as e:
        raise bad(f"{e} is not a JSON value") from None
    if not isinstance(row, dict):
        raise bad("not a JSON object")
    for name, value in row.items():
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        found = lone_surrogate(name) or lone_surrogate(text)
        if found:
            raise bad(f"field {name!r} has {found}, which is not a Unicode scalar value")
    versions = (*VERSIONS, STREAM_PART_VERSION) if kind == "tap" else VERSIONS
    if row.get("v") not in versions:
        raise bad(f"version {row.get('v')!r}, expected one of {', '.join(versions)}")
    row_type = row.get("type")
    fields = _SCHEMA[kind].get(row_type) if isinstance(row_type, str) else None
    if fields is None:
        raise bad(f"unknown type {row_type!r} in a {kind} record")
    if (row.get("v") == STREAM_PART_VERSION) != (row_type in STREAM_PARTS):
        raise bad("version 0.4 is for stream part rows")
    for name, types in fields.items():
        if name not in row:
            raise bad(f"missing field {name!r}")
        value = row[name]
        if not isinstance(value, types) or (isinstance(value, bool) and bool not in types):
            raise bad(f"field {name!r} has the wrong type")
        if name in _TEXT_FIELDS and row.get(f"{name}_sha256", "absent") != sha256(
            value if isinstance(value, str) else None
        ):
            raise bad(f"field {name}_sha256 does not match {name!r}")
    if row["type"] == "exchange":
        ok = row["status"] is not None and 200 <= row["status"] < 300
        if "stream" in row and not _stream_info(row["stream"]):
            raise bad("field 'stream' has the wrong type")
        # A failed stream (SPEC.md section 2.1) has a 2xx status, no reply and an error.
        failed = ok and row["reply"] is None and "stream" in row and "error" in row
        if ok != (row["reply"] is not None) and not failed:
            raise bad(
                "'reply' must be a string for a 2xx status, and null for any other status "
                "or for a failed stream"
            )
        if failed and row["v"] not in (FAILED_STREAM_VERSION, ATTACHMENTS_VERSION):
            raise bad(f"a failed stream must have version {FAILED_STREAM_VERSION}")
    if "attachments" in row and row["type"] not in _ATTACHMENT_ROWS:
        raise bad("only an exchange or a turn can have 'attachments'")
    if (row["v"] == ATTACHMENTS_VERSION) != ("attachments" in row):
        raise bad(f"version {ATTACHMENTS_VERSION} is for an exchange or a turn with 'attachments'")
    if "attachments" in row:
        problem = _attachments_problem(row["attachments"])
        if problem:
            raise bad(problem)
    if (row["v"] == STRUCTURED_INPUT_VERSION) != ("structured_input" in row):
        raise bad(f"version {STRUCTURED_INPUT_VERSION} is for a row with 'structured_input'")
    if "structured_input" in row:
        from nookku.structured_input import StructuredInput

        if (
            row["type"] not in ("turn", "exchange")
            or row["structured_input"] is not True
            or (row["type"] == "turn" and row["harness"] != "script")
            or "attachments" in row
            or {"stream", "stream_id", "stream_protocol", "stream_adapter", "first_part_seconds"}
            & row.keys()
        ):
            raise bad("structured_input needs a turn or exchange without attachments or a stream")
        try:
            StructuredInput.from_text(row["said"] if row["type"] == "turn" else row["input"])
        except ValueError as e:
            raise bad(str(e)) from None
    if row["type"] == "note":
        problem = note_problem(row["turn"], row["rating"], row["comment"])
        if problem:
            raise bad(problem)
    for (kind_, name), types in _OPTIONAL.items():
        value = row.get(name)
        if row["type"] != kind_ or name not in row:
            continue
        if not isinstance(value, types) or (isinstance(value, bool) and bool not in types):
            raise bad(f"field {name!r} has the wrong type")
    if row["v"] == "0.1" and ({row["type"]} | set(row)) & _SINCE_02:
        raise bad("a field or a type of version 0.2 in a version 0.1 row")
    if "error" in row and not isinstance(row["error"], str):
        raise bad("field 'error' has the wrong type")
    return row


def note_problem(turn: Any, rating: Any, comment: Any) -> str | None:
    """The rule of a note (SPEC.md section 2.3): the reason that the note is not valid, or None.
    The reader and the page server use this one rule."""
    if type(turn) is not int or turn < 1:
        return "field 'turn' must be an integer of 1 or more"
    if rating is not None and rating not in RATINGS:
        return "field 'rating' must be 'up', 'down' or null"
    if comment is not None and not isinstance(comment, str):
        return "field 'comment' must be a string or null"
    if rating is None and not comment:
        return "a note needs a rating or a comment that is not empty"
    return None


def read_rows(
    kind: str, path: Path, missing_ok: bool = False, data: bytes | None = None
) -> list[tuple[int, dict[str, Any]]]:
    """Each row of a tap record (kind `tap`), a relay record (kind `relay`) or a notes record
    (kind `notes`), with its line.

    This is the one reader of the records. An invalid line or a wrong hash stops the read with
    a RecordError that names the file and the line. With missing_ok, a file that does not exist
    gives no rows. With data, the reader uses these bytes of the file and does not read it, for
    example the bytes that a seal covers.
    """
    if data is None:
        try:
            data = path.read_bytes()
        except OSError as e:
            if missing_ok and isinstance(e, FileNotFoundError):
                return []
            raise RecordError("record_missing", path, e.strerror or "cannot read") from None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise RecordError("record_invalid", path, "not UTF-8") from None
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    rows = [(n, _validate(kind, path, n, raw)) for n, raw in enumerate(lines, 1)]
    if kind == "tap" and any(
        row["type"] in STREAM_PARTS
        or {"stream_id", "stream_protocol", "stream_adapter", "first_part_seconds"} & row.keys()
        for _, row in rows
    ):
        from nookku.stream_parts import validate

        validate(rows, path)
    return rows


def read_tap(
    path: Path, missing_ok: bool = False, data: bytes | None = None
) -> list[Exchange | Unparsed | ModelSession]:
    rows: list[Exchange | Unparsed | ModelSession] = []
    for n, r in read_rows("tap", path, missing_ok, data):
        if r["type"] == "exchange":
            attached = tuple(r.get("attachments", ()))
            rows.append(
                Exchange(
                    n,
                    r["input"],
                    r["status"],
                    r["reply"],
                    attached,
                    r.get("structured_input", False),
                )
            )
        elif r["type"] == "model_session":
            rows.append(ModelSession(n, r["harness"], r["session"], r["pid"], r["inferred"]))
        elif r["type"] == "unparsed":
            rows.append(Unparsed(n, r["method"], r["path"], r["error"]))
    return rows


def read_relay(
    path: Path, missing_ok: bool = False, data: bytes | None = None
) -> list[Turn | BlockedCall]:
    rows: list[Turn | BlockedCall] = []
    for n, r in read_rows("relay", path, missing_ok, data):
        if r["type"] == "turn":
            rows.append(
                Turn(
                    n,
                    r["said"],
                    r["shown"],
                    r.get("ok"),
                    r.get("session"),
                    r["harness"],
                    tuple(r.get("attachments", ())),
                    r.get("structured_input", False),
                )
            )
        else:
            rows.append(BlockedCall(n, r["tool"], r["detail"]))
    return rows


def turns(path: Path, missing_ok: bool = False, data: bytes | None = None) -> list[Turn]:
    """The turns of a relay record, with the error rule of read_rows."""
    return [r for r in read_relay(path, missing_ok, data) if isinstance(r, Turn)]


def _hashed(row: dict[str, Any]) -> dict[str, Any]:
    version = (
        STRUCTURED_INPUT_VERSION
        if "structured_input" in row
        else ATTACHMENTS_VERSION
        if "attachments" in row
        else STREAM_PART_VERSION
        if row.get("type") in STREAM_PARTS
        else FAILED_STREAM_VERSION
        if _failed_stream(row)
        else VERSION
    )
    out: dict[str, Any] = {"v": version, "ts": time.time()}
    for key, value in row.items():
        out[key] = value
        if key in _TEXT_FIELDS:
            out[f"{key}_sha256"] = sha256(value)
    return out


def _lock_file(fd: int, path: Path, wait: float) -> None:
    """Take an exclusive lock of the open file. Wait at most `wait` seconds, then raise
    TimeoutError, so that a held lock cannot stop a caller past its own deadline."""
    deadline = time.monotonic() + wait
    pause = 0.005
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError(
                    errno.ETIMEDOUT,
                    f"another process holds the lock of the record; the wait ended after {wait} s",
                    str(path),
                ) from None
            time.sleep(min(pause, left))
            pause = min(pause * 2, 0.1)


class Writer:
    """Append rows to a record. Each row is one write, flushed to disk before the call returns."""

    # The longest wait for the lock of the record, in seconds. A hook has its own deadline (300 s
    # for a prompt, 30 s for a tool call). The wait must end well before it, so that the hook can
    # still block the prompt.
    lock_wait = 5.0

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()

    def append(self, row: dict[str, Any]) -> None:
        """Append one row. The open follows no symlink at the record. The writer holds an
        exclusive lock of the file during the write, and waits at most `lock_wait` seconds for it.
        If the write fails, the writer cuts the file back to its size before the write, so no part
        of the row stays. Raise OSError, or TimeoutError if the lock wait ends."""
        data = (json.dumps(_hashed(row), ensure_ascii=False) + "\n").encode("utf-8")
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW
        with self._lock:
            fd = os.open(self.path, flags, 0o666)
            try:
                _lock_file(fd, self.path, self.lock_wait)
                size = os.fstat(fd).st_size
                try:
                    view = memoryview(data)
                    while view:
                        view = view[os.write(fd, view) :]
                    os.fsync(fd)
                except BaseException:
                    os.ftruncate(fd, size)
                    raise
            finally:
                os.close(fd)
