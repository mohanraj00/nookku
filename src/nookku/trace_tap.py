"""The exchange rows of the tap record, and the checks of a reply against the model texts (SPEC.md
section 8)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import approvals
from .adapters import AdapterError, pick
from .findings import finding as _finding
from .record import read_rows
from .structured import structured as _structured
from .trace_items import _item

# The harnesses of the items that hold a model output: the session files and the model APIs.
MODEL_HARNESSES = ("claude-code", "codex", "model_api", "gateway")
# The length of the excerpt of a reply in the detail of a finding.
EXCERPT = 60


def exchange_rows(tap: Path, data: bytes | None = None) -> list[tuple[int, dict[str, Any]]]:
    """The exchange rows of tap.jsonl. An invalid line raises a RecordError (SPEC.md section 2)."""
    return [
        (n, r)
        for n, r in read_rows("tap", tap, missing_ok=True, data=data)
        if r["type"] == "exchange"
    ]


def _exchanges(tap: Path) -> list[dict[str, Any]]:
    return [row for _, row in exchange_rows(tap)]


def agent_errors(exchanges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One agent_error finding for each failed exchange (SPEC.md section 8.6)."""
    out = []
    for i, row in enumerate(exchanges, 1):
        status = row.get("status")
        if status != 200:
            what = "a timeout or a crash" if status is None else f"status {status}"
        elif row.get("reply") is None:
            what = "status 200 with no reply"
        else:
            continue
        out.append(_finding("agent_error", i, f"the agent gave {what}"))
    return out


def _excerpt(text: str) -> str:
    """The first EXCERPT code points of a reply as a JSON string, for the detail of a finding."""
    excerpt = json.dumps(text[:EXCERPT], ensure_ascii=False)
    return excerpt + (" (cut)" if len(text) > EXCERPT else "")


def _normal(text: str) -> str:
    """A text for the match `normalized`: each run of white space is one space, with no space at
    the start or the end, and the case is folded."""
    return " ".join(text.split()).casefold()


def _at(data: Any, path: str) -> Any:
    """The value at a dot path, or None."""
    try:
        return pick(data, path)
    except AdapterError:
        return None


def model_texts(items: list[dict[str, Any]], turn: int, field: str) -> list[str]:
    """The model texts of a turn (SPEC.md section 8.6): the text of each assistant message of a
    session file or a model API call. With a field, the value at the field in the JSON of each
    such message and in the input of each tool call of the app. An empty text does not count."""
    out = []
    for it in items:
        if it["turn"] != turn or it["harness"] not in MODEL_HARNESSES:
            continue
        value = None
        if it["kind"] == "message" and it["role"] == "assistant" and isinstance(it["output"], str):
            value = _at(_structured(it["output"]), field) if field else it["output"]
        elif field and it["kind"] == "tool_call" and not it["harness_internal"]:
            value = _at(it["input"], field)
        if isinstance(value, str) and value.strip():
            out.append(value)
    return out


def matches_model_text(reply: str, texts: list[str], match: str) -> bool:
    """A reply contains a model text by the configured match rule."""
    if match == "exact":
        return any(text in reply for text in texts)
    normalized = _normal(reply)
    return any(_normal(text) in normalized for text in texts)


def not_from_model(
    exchanges: list[dict[str, Any]], items: list[dict[str, Any]], field: str, match: str
) -> list[dict[str, Any]]:
    """One reply_not_from_model finding for each turn whose reply contains none of the model
    texts of the turn. A turn with no reply or no model text gives no finding."""
    out: list[dict[str, Any]] = []
    if match not in ("exact", "normalized"):
        return out
    for i, r in enumerate(exchanges, 1):
        reply = r.get("reply")
        if not isinstance(reply, str):
            continue
        texts = model_texts(items, i, field)
        if not texts:
            continue
        found = matches_model_text(reply, texts, match)
        if not found:
            what = f"the value of {field}" if field else "the text"
            detail = f"the reply does not contain {what} of a model output of this turn"
            detail += f" ({len(texts)} checked): {_excerpt(reply)}"
            out.append(_finding("reply_not_from_model", i, detail))
    return out


def tap_items(
    rows: list[dict[str, str]], exchanges: list[tuple[int, dict[str, Any]]]
) -> list[dict[str, Any]]:
    """The interrupt and resume items of tap.jsonl for the rows of the approvals."""

    def value_at(reply: str, field: str) -> Any:
        return _at(_structured(reply), field)

    def new_item(line: int, ts: Any) -> dict[str, Any]:
        return _item(approvals.TAP, "", approvals.TAP_FILE, line, ts)

    return approvals.tap_items(rows, exchanges, value_at, new_item)
