"""The proof files of a gate run (SPEC.md section 7.15). The run reads each declared proof file
after the last test and writes its ledger row. `gate.compute` gives each proof file its result
from that row and from the copy in the gate folder.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Any, TypeGuard

from nookku import seal, verdict
from nookku.gate_file import is_number, no_duplicates
from nookku.record import json_text, loads

# The reasons of a proof file that fails (SPEC.md section 7.15).
MISSING, STALE, ABOVE_LIMIT = "missing", "stale", "above_limit"
PASS, FAIL = verdict.PASS, verdict.FAIL


def read_proof(path: Path) -> tuple[bytes | None, int | None, str | None]:
    """The bytes and the modified time (whole Unix seconds) of a proof file, or the error.
    It reads only a regular file, and it does not wait on a pipe."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except OSError as e:
        return None, None, f"cannot read the file: {e.strerror or e}"
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return None, None, "the path is not a regular file"
        with os.fdopen(fd, "rb", closefd=False) as f:
            body = f.read()
    except OSError as e:
        return None, None, f"cannot read the file: {e.strerror or e}"
    finally:
        os.close(fd)
    return body, info.st_mtime_ns // 1_000_000_000, None


def proof_row(
    path: str, body: bytes | None, modified: int | None, checked: int, error: str | None
) -> dict[str, Any]:
    """The ledger row of a proof file: its SHA-256 and its modified time when the run read it,
    the time of the read, and why the read failed, or None."""
    return {
        "path": path,
        "sha256": None if body is None else seal.sha256_of(body),
        "modified": modified,
        "checked": checked,
        "error": error,
    }


def proof_results(
    declared: list[dict[str, Any]],
    ledger: dict[str, Any],
    copies: dict[int, bytes],
    problems: list[str],
) -> list[dict[str, Any]]:
    """The result of each declared proof file, from its ledger row and its copy. A ledger that
    does not pin each copy adds a problem."""
    rows = ledger.get("proofs", [])
    if not isinstance(rows, list) or len(rows) != len(declared):
        problems.append("run.json does not have one row for each declared proof file.")
        rows = []
    out = []
    for n, proof in enumerate(declared, 1):
        row = rows[n - 1] if n <= len(rows) and isinstance(rows[n - 1], dict) else {}
        body = copies.get(n)
        sha = None if body is None else seal.sha256_of(body)
        checked, modified = row.get("checked"), row.get("modified")
        if (
            row.get("path") != proof["path"]
            or row.get("sha256") != sha
            or not is_whole(checked)
            or (body is None) != (modified is None)
            or (modified is not None and not is_whole(modified))
        ):
            problems.append(f"run.json does not pin the copy of the proof file {proof['path']}.")
        result: dict[str, Any] = {
            "path": proof["path"],
            "sha256": sha,
            "age": None,
            "value": None,
            "verdict": FAIL,
            "failures": [],
        }
        if body is None or not is_whole(checked) or not is_whole(modified):
            error = row.get("error") if isinstance(row.get("error"), str) else "no copy"
            result["failures"].append({"reason": MISSING, "text": f"The file is missing: {error}."})
            out.append(result)
            continue
        age = checked - modified
        result["age"] = age
        if not 0 <= age <= proof["max_age"]:
            result["failures"].append(
                {
                    "reason": STALE,
                    "text": f"The file is {age} seconds old, the limit is {proof['max_age']}.",
                }
            )
        if proof["bound"] is not None:
            value, why = field_value(body, proof["bound"]["field"])
            result["value"] = value
            most = proof["bound"]["most"]
            if why is None and value is not None and value > most:
                why = f"The value is {json_text(value)}, the limit is {json_text(most)}."
            if why is not None:
                result["failures"].append({"reason": ABOVE_LIMIT, "text": why})
        result["verdict"] = FAIL if result["failures"] else PASS
        out.append(result)
    return out


def is_whole(value: Any) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def field_value(body: bytes, field: list[str]) -> tuple[Any, str | None]:
    """The number at the field path of a JSON proof file, or None and why the bound cannot be
    shown to hold."""
    try:
        value = loads(body.decode("utf-8"), object_pairs_hook=no_duplicates)
    except (UnicodeDecodeError, ValueError):
        return None, "The file is not UTF-8 JSON with no repeated key."
    for key in field:
        if not isinstance(value, dict) or key not in value:
            return None, f"The file has no field {json_text(field)}."
        value = value[key]
    if not is_number(value):
        return None, f"The field {json_text(field)} is not a number."
    return value, None
