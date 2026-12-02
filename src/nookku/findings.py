"""The form of a finding of the trace (SPEC.md section 8.6)."""

from __future__ import annotations

from typing import Any


def finding(check: str, turn: int | None, detail: str, **where: Any) -> dict[str, Any]:
    """A finding: its check, its turn (or None) and its detail, and the keys of `where`."""
    return {"check": check, "turn": turn, "detail": detail, **where}
