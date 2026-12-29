"""How the entry of a test ended (SPEC.md section 7.2, "The end of the entry")."""

from __future__ import annotations

import signal
from typing import Any

KEY = "entry_exit"
CHECK = "entry_failed"


def of(returncode: int, stopped_by: int | None) -> dict[str, int | str | None]:
    """The value of the manifest key from the return code of the process, which is negative for a
    signal, and the last signal that Nookku sent to it."""
    return {
        "code": returncode if returncode >= 0 else None,
        "signal": _name(-returncode) if returncode < 0 else None,
        "stopped_by": None if stopped_by is None else _name(stopped_by),
    }


def _name(number: int) -> str:
    try:
        return signal.Signals(number).name
    except ValueError:
        return str(number)


def known(manifest: dict[str, Any]) -> dict[str, Any] | None:
    """The valid value of the manifest key, or None if the record does not tell the end."""
    value = manifest.get(KEY)
    if not isinstance(value, dict) or set(value) != {"code", "signal", "stopped_by"}:
        return None
    code, name, by = value["code"], value["signal"], value["stopped_by"]
    if by is not None and not (isinstance(by, str) and by):
        return None
    if name is None:
        return value if type(code) is int and code >= 0 else None
    return value if code is None and isinstance(name, str) and name else None


def failure(manifest: dict[str, Any]) -> str | None:
    """The detail of the finding of an entry that failed by itself, or None."""
    end = known(manifest)
    if end is None or end["stopped_by"] is not None or end["code"] == 0:
        return None
    how = f"signal {end['signal']}" if end["code"] is None else f"exit code {end['code']}"
    return f"the entry ended with {how}"


def line(manifest: dict[str, Any]) -> str | None:
    """The line of the output of a run, or None for an entry that did not fail."""
    if known(manifest) is None:
        return "Entry: the exit code is not available."
    detail = failure(manifest)
    return None if detail is None else f"Entry: {detail}."
