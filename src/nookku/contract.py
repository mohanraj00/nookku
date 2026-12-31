"""The agent contract of SPEC.md section 6: one JSON line in, one JSON line out."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from nookku.adapters import History

if TYPE_CHECKING:
    from nookku.structured_input import Input

VERSION = 1
INPUT_VERSION = 2


class ContractError(ValueError):
    """A line is not a valid contract input or output."""


def _no_constant(name: str) -> Any:
    # json.loads accepts NaN, Infinity and -Infinity. They are not JSON. JSON.parse refuses them.
    raise ContractError(f"{name} is not a JSON value")


def request(rid: str, session: str, message: Input, history: Sequence[tuple[Input, str]]) -> bytes:
    """The input line for one message, without its line end."""
    from nookku.structured_input import StructuredInput, wire

    structured = isinstance(message, StructuredInput) or any(
        isinstance(m, StructuredInput) for m, _ in history
    )
    body = {
        "v": INPUT_VERSION if structured else VERSION,
        "id": rid,
        "session": session,
        **wire(message),
        "history": [{**wire(m), "reply": r} for m, r in history],
    }
    return json.dumps(body, ensure_ascii=False).encode()


def _object(line: bytes, what: str, versions: tuple[int, ...] = (VERSION,)) -> dict[str, Any]:
    if b"\n" in line or b"\r" in line:
        raise ContractError(f"the {what} has a raw line end")
    try:
        data = json.loads(line.decode("utf-8"), parse_constant=_no_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise ContractError(f"the {what} is not UTF-8 JSON") from None
    if not isinstance(data, dict):
        raise ContractError(f"the {what} is not a JSON object")
    if data.get("v") not in versions or isinstance(data.get("v"), bool):
        accepted = " or ".join(str(v) for v in versions)
        raise ContractError(f"the {what} is not contract version {accepted}")
    if not isinstance(data.get("id"), str):
        raise ContractError(f"the {what} has no string 'id'")
    return data


def _text_request(data: dict[str, Any]) -> tuple[str, str, History]:
    """The version 1 text contract, including the errors of its entry helpers."""
    if (
        not isinstance(data.get("session"), str)
        or not isinstance(data.get("message"), str)
        or "input" in data
    ):
        raise ContractError("the request needs a string 'session' and a string 'message'")
    turns = data.get("history")
    if not isinstance(turns, list):
        raise ContractError("the request 'history' is not a list")
    history: History = []
    for turn in turns:
        if not (
            isinstance(turn, dict)
            and isinstance(turn.get("message"), str)
            and isinstance(turn.get("reply"), str)
            and "input" not in turn
        ):
            raise ContractError("each history turn needs a string 'message' and 'reply'")
        history.append((turn["message"], turn["reply"]))
    return data["id"], data["message"], history


def _read_input(row: dict[str, Any]) -> Input:
    from nookku.structured_input import StructuredInput

    if "input" in row and "message" not in row:
        try:
            return StructuredInput.from_value(row["input"])
        except ValueError as e:
            raise ContractError(str(e)) from None
    message = row.get("message")
    if "input" not in row and isinstance(message, str):
        return message
    raise ContractError("the turn needs a string 'message' or a structured 'input'")


def parse_input_request(
    body: bytes, *, structured: bool = False
) -> tuple[str, Input, Sequence[tuple[Input, str]]]:
    """Validate the input line. Accept version 2 only for an entry that declares it."""
    data = _object(body, "request", (VERSION, INPUT_VERSION) if structured else (VERSION,))
    if data["v"] == VERSION:
        return _text_request(data)

    from nookku.structured_input import StructuredInput, unique_keys

    if type(data["v"]) is not int:
        raise ContractError("the request version must be an integer")
    try:
        data = json.loads(body, object_pairs_hook=unique_keys, parse_constant=_no_constant)
    except (ValueError, RecursionError) as e:
        raise ContractError(str(e)) from None
    if not isinstance(data.get("session"), str):
        raise ContractError("the request needs a string 'session'")
    message = _read_input(data)
    turns = data.get("history")
    if not isinstance(turns, list):
        raise ContractError("the request 'history' is not a list")
    history: list[tuple[Input, str]] = []
    for turn in turns:
        if not isinstance(turn, dict) or not isinstance(turn.get("reply"), str):
            raise ContractError("each history turn needs a string 'reply'")
        history.append((_read_input(turn), turn["reply"]))
    if not isinstance(message, StructuredInput) and not any(
        isinstance(value, StructuredInput) for value, _ in history
    ):
        raise ContractError("a version 2 request needs structured input in the turn or history")
    return data["id"], message, history


def parse_request(body: bytes) -> tuple[str, str, History]:
    """Read a version 1 text request. Version 2 needs parse_input_request."""
    return _text_request(_object(body, "request"))


def parse_reply(line: bytes, rid: str) -> tuple[str | None, str | None]:
    """Check an output line for request `rid`. Return (reply, None) or (None, error)."""
    data = _object(line, "reply")
    if data["id"] != rid:
        raise ContractError(f"the reply id {data['id']!r} is not the request id {rid!r}")
    # A line with both keys is not valid, also if one of them is null (SPEC.md section 6).
    if ("reply" in data) == ("error" in data):
        raise ContractError("the reply must have exactly one of 'reply' and 'error'")
    reply, error = data.get("reply"), data.get("error")
    if not isinstance(reply if "reply" in data else error, str):
        raise ContractError("'reply' or 'error' is not a string")
    return reply, error
