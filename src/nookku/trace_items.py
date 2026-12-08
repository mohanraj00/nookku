"""The rows and the items that each reader of the trace uses (SPEC.md section 8)."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .structured import loads as _loads

# The version of a trace row. 0.3 adds the kinds span and log, and the field service.
TRACE_VERSION = "0.3"


def _lines(path: Path | bytes, ignored: Counter[str]) -> Iterator[tuple[int, Any]]:
    """Each JSON line with its line number. Split on \\n only: a text can hold U+2028. Count each
    blank line as `blank` in `ignored`. The empty text after the last \\n is not a line."""
    text = path.decode("utf-8") if isinstance(path, bytes) else path.read_text(encoding="utf-8")
    raws = text.split("\n")
    if raws[-1] == "":
        raws.pop()
    for n, raw in enumerate(raws, 1):
        if not raw.strip():
            ignored["blank"] += 1
            continue
        try:
            yield n, _loads(raw)
        except (ValueError, RecursionError):  # RecursionError: JSON that nests too deep
            yield n, None


def _item(harness: str, session: str, file: str, line: int, ts: float | None) -> dict[str, Any]:
    return {
        "v": TRACE_VERSION,
        "type": "model_item",
        "turn": None,
        "harness": harness,
        "session": session,
        "ts": ts,
        "kind": None,
        "role": None,
        "server": None,
        "name": None,
        "input": None,
        "output": None,
        "error": None,
        "exit_code": None,
        "harness_internal": False,
        "service": None,
        "source": {"file": file, "line": line},
    }


def _text(blocks: Any, kinds: tuple[str, ...]) -> str:
    """The text of the content blocks of the given types. Other blocks show as JSON."""
    if isinstance(blocks, str):
        return blocks
    if not isinstance(blocks, list):
        return ""
    parts = []
    for b in blocks:
        if isinstance(b, dict) and b.get("type") in kinds and isinstance(b.get("text"), str):
            parts.append(b["text"])
        else:
            parts.append(json.dumps(b, ensure_ascii=False))
    return "\n".join(parts)


def _json(text: Any) -> Any:
    """A JSON text of an attribute as its value, or None."""
    if not isinstance(text, str):
        return None
    try:
        return _loads(text)
    except (ValueError, RecursionError):
        return None
