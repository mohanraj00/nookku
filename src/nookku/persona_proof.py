"""The proofs of a persona file (SPEC.md section 7.10, "Proofs of a simulated user", #847).

A simulated user writes `GOAL MET`, and that is the opinion of a model. A proof is an exact check
on the sealed calls of a backend, with no model. The bridge computes the proofs after the trace
and before the seal, and adds them to simulated_user.json. A proof changes no verdict, and the
simulated user never sees it."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from nookku import backend, outside_failures, script
from nookku.record import Exchange, RecordError, Unparsed, loads, lone_surrogate, read_tap, turns

KEY = "proofs"
PROVED, UNPROVED, INCONCLUSIVE = "proved", "unproved", "inconclusive"
NORMAL, ENTRY_FAILURE, TECHNICAL = "normal", "entry_failure", "technical"
# The reasons of a stop.
RECORD, RUNNER, TRANSPORT = "record_not_complete", "runner_error", "transport_fault"
OUTSIDE, NO_REPLY, UNPARSED = "outside_failure", "no_reply", "unparsed"
# The reasons of an outcome that is not proved, if the cause is not a technical stop.
NO_MATCH, TOO_FEW, TOO_MANY = "no_match", "too_few_matches", "too_many_matches"
BODY = "body_not_readable"
# A turn of the relay record with no row in the tap record.
MISSED = "missing"
# The most proofs of a persona file, and the most calls of a proof. These are chosen values.
MAX_PROOFS = 20
MAX_COUNT = 1000
NEEDED = {"name", "backend", "method", "path", "status"}
OPTIONAL = {"request", "response", "count"}
NAME = re.compile(r"[a-z0-9_]{1,64}")
METHOD = re.compile(r"[A-Z]+")
MISSING = object()


def _integer(value: Any, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def _fields_problem(fields: Any) -> str | None:
    if not isinstance(fields, dict) or not fields:
        return "must be an object with 1 field or more"
    for path, value in fields.items():
        if not all(path.split(".")):
            return "must have dot paths, for example order or refund.order"
        if value is not None and not isinstance(value, (str, bool, int, float)):
            return "must give a string, a number, true, false or null for each path"
        if lone_surrogate(path) or (isinstance(value, str) and lone_surrogate(value)):
            return "has a lone surrogate"
    return None


def _problem(proof: dict[str, Any]) -> str | None:
    """The reason that a proof with the correct keys is not valid, or None."""
    if not isinstance(proof["name"], str) or not NAME.fullmatch(proof["name"]):
        return "name must have 1 to 64 characters of a-z, 0-9 and _"
    if not isinstance(proof["backend"], str) or not proof["backend"]:
        return "backend must be the name of a backend"
    if not isinstance(proof["method"], str) or not METHOD.fullmatch(proof["method"]):
        return "method must have only the letters A to Z"
    path = proof["path"]
    if not isinstance(path, str) or not path.startswith("/") or "?" in path:
        return "path must start with / and have no query"
    if any(lone_surrogate(proof[key]) for key in ("backend", "path")):
        return "a string has a lone surrogate"
    if not _integer(proof["status"], 100, 599):
        return "status must be an integer from 100 to 599"
    if not _integer(proof.get("count", 1), 1, MAX_COUNT):
        return f"count must be an integer from 1 to {MAX_COUNT}"
    for key in ("request", "response"):
        problem = _fields_problem(proof[key]) if key in proof else None
        if problem is not None:
            return f"{key} {problem}"
    return None


def problem(proofs: Any) -> str | None:
    """The reason that the value of the key `proofs` is not valid, or None."""
    if not isinstance(proofs, list) or not 1 <= len(proofs) <= MAX_PROOFS:
        return f"proofs must be a list with 1 to {MAX_PROOFS} objects"
    names = set()
    for n, proof in enumerate(proofs, 1):
        if not isinstance(proof, dict):
            return f"proof {n} is not an object"
        unknown = sorted(set(proof) - NEEDED - OPTIONAL)
        if unknown:
            return f"proof {n} has the unknown key {unknown[0]!a}"
        missing = sorted(NEEDED - set(proof))
        if missing:
            return f"proof {n} has no key {missing[0]}"
        why = _problem(proof)
        if why is not None:
            return f"proof {n}: {why}"
        if proof["name"] in names:
            return f"2 proofs have the name {proof['name']}"
        names.add(proof["name"])
    return None


def missing_backend(proofs: list[dict[str, Any]], manifest: dict[str, Any]) -> str | None:
    """The first backend of a proof that the test does not have, or None."""
    egress = manifest.get("egress")
    answer = egress.get("answer") if isinstance(egress, dict) else None
    parts = answer.get("backends") if isinstance(answer, dict) else None
    known = {p.get("name") for p in parts or [] if isinstance(p, dict)}
    return next((p["backend"] for p in proofs if p["backend"] not in known), None)


def _at(value: Any, path: str) -> Any:
    for key in path.split("."):
        if not isinstance(value, dict) or key not in value:
            return MISSING
        value = value[key]
    return value


def _same(found: Any, want: Any) -> bool:
    """Equal JSON values. In Python, True is equal to 1."""
    return isinstance(found, bool) == isinstance(want, bool) and bool(found == want)


def _fields_match(body: Any, fields: dict[str, Any], whole: bool) -> bool | None:
    """True if the body has each field with its value, False if not, and None if the record does
    not have all of the body as text."""
    if not isinstance(body, dict):
        return False
    text = body.get("text")
    if not whole or body.get("cut") is not False or not isinstance(text, str):
        return None
    try:
        value = loads(text)
    except (ValueError, RecursionError):
        return False
    return all(_same(_at(value, path), want) for path, want in fields.items())


def _match(proof: dict[str, Any], row: dict[str, Any]) -> bool | None:
    """True for a complete match of a call, False for another call, and None if the record
    cannot show it."""
    call = (row.get("backend"), row.get("method"), row.get("path"), row.get("status"))
    if call != tuple(proof[key] for key in ("backend", "method", "path", "status")):
        return False
    # With a status, an error says that the body of the answer did not come to its end.
    parts = [
        _fields_match(row.get(f"{key}_body"), proof[key], key == "request" or not row.get("error"))
        for key in ("request", "response")
        if key in proof
    ]
    if False in parts:
        return False
    return None if None in parts else True


def _outcome(
    proof: dict[str, Any], calls: list[tuple[dict[str, Any], int | None]], technical: str | None
) -> dict[str, Any]:
    want = proof.get("count", 1)
    matched = [(turn, _match(proof, row)) for row, turn in calls]
    hits = [turn for turn, match in matched if match]
    unknown = sum(1 for _, match in matched if match is None)
    result, reason = UNPROVED, NO_MATCH if not hits else TOO_FEW
    if len(hits) > want:
        reason = TOO_MANY
    elif unknown and len(hits) + unknown >= want:
        # An unreadable call can be the missing match, or 1 match too many.
        result, reason = INCONCLUSIVE, BODY
    elif len(hits) == want:
        return {
            "name": proof["name"],
            "result": PROVED,
            "matches": want,
            "turn": hits[-1],
            "reason": None,
        }
    elif technical is not None:
        result, reason = INCONCLUSIVE, technical
    return {
        "name": proof["name"],
        "result": result,
        "matches": len(hits),
        "turn": None,
        "reason": reason,
    }


def evaluate(
    proofs: list[dict[str, Any]],
    ended: str,
    calls: list[tuple[dict[str, Any], int | None]],
    complete: bool,
    tap: str | None,
    outside: list[dict[str, Any]],
) -> dict[str, Any]:
    """The keys of simulated_user.json for a persona file with proofs.

    `calls` holds each call row of backend.jsonl with its turn. `complete` is False if a record
    can miss a call. `tap` is `unparsed` if the tap has such a row, `missing` if a turn has no
    row, else None. `outside` is the key `outside_failures` of findings.json."""
    technical = None
    if not complete:
        technical = RECORD
    elif ended == "error":
        technical = RUNNER
    elif ended == NO_REPLY and tap == MISSED:
        technical = TRANSPORT
    elif any(row["calls"] > row["retried"] for row in outside):
        technical = OUTSIDE
    stop, why = NORMAL, technical
    if technical is not None:
        stop = TECHNICAL
    elif tap == UNPARSED or ended == NO_REPLY:
        stop, why = ENTRY_FAILURE, UNPARSED if tap == UNPARSED else NO_REPLY
    outcomes = [_outcome(proof, calls, technical) for proof in proofs]
    results = {o["result"] for o in outcomes}
    proved = None if results <= {PROVED, INCONCLUSIVE} and INCONCLUSIVE in results else True
    return {
        "goal_claimed": ended == "goal",
        "goal_proved": False if UNPROVED in results else proved,
        "stop": stop,
        "stop_reason": why,
        "outcomes": outcomes,
    }


def _rows(path: Path, optional: bool) -> list[dict[str, Any]] | None:
    """Each row of a record, or None if the file or a line is not complete. Only an `optional`
    record can be missing."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return [] if optional else None
    except (OSError, UnicodeDecodeError):
        return None
    lines = text.split("\n")
    if lines.pop() != "":
        return None
    rows = []
    for line in lines:
        try:
            row = loads(line)
        except (ValueError, RecursionError):
            return None
        if not isinstance(row, dict):
            return None
        rows.append(row)
    return rows


def _tap(folder: Path, ended: str) -> str | None:
    """What the tap record says about the turns of the relay record. Each turn with a reply went
    through the tap, so only the last turn of a run with no reply can have no row."""
    sent = len(turns(folder / "relay.jsonl", missing_ok=True))
    rows = read_tap(folder / "tap.jsonl", missing_ok=True)
    if any(isinstance(row, Unparsed) for row in rows):
        return UNPARSED
    missed = sent - sum(isinstance(row, Exchange) for row in rows)
    if missed > (ended == NO_REPLY):
        raise ValueError("tap.jsonl has no row for a turn with a reply")
    return MISSED if missed > 0 else None


def of_folder(folder: Path, proofs: list[dict[str, Any]], ended: str) -> dict[str, Any]:
    """The keys of simulated_user.json from the records of a test that ended."""
    manifest = loads((folder / "manifest.json").read_text(encoding="utf-8"))
    rows = _rows(folder / backend.FILE, optional=True)
    items = _rows(folder / "trace.jsonl", optional=False)
    complete = not manifest.get("killed") and rows is not None and items is not None
    tap, outside = None, []
    try:
        report = loads((folder / "findings.json").read_text(encoding="utf-8"))
        outside = report.get(outside_failures.KEY, [])
        tap = _tap(folder, ended)
    except (OSError, ValueError, RecordError):
        complete = False
    at = {
        item["source"]["line"]: item["turn"]
        for item in items or []
        if item.get("kind") == "http" and item.get("harness") == "backend"
    }
    calls = [(r, at.get(n)) for n, r in enumerate(rows or [], 1) if r.get("type") == "call"]
    return evaluate(proofs, ended, calls, complete, tap, outside)


def build(folder: Path, write: Callable[[Path, dict[str, Any]], None]) -> None:
    """Add the outcomes to simulated_user.json, if the persona file of the test has proofs."""
    from nookku import simulated_user

    copy, result = folder / simulated_user.COPY, folder / simulated_user.RESULT
    if not copy.is_file() or not result.is_file():
        return
    data = copy.read_bytes()
    proofs = simulated_user.parse(data).get(KEY)
    if proofs is None:
        return
    manifest = loads((folder / "manifest.json").read_text(encoding="utf-8"))
    if (manifest.get("persona") or {}).get("sha256") != script.sha256(data):
        raise ValueError(f"{copy.name} changed during the test")
    report = loads(result.read_text(encoding="utf-8"))
    write(result, {**report, **of_folder(folder, proofs, report["ended"])})


def lines(report: dict[str, Any]) -> list[str]:
    """The text lines of the outcomes of a run."""
    if "outcomes" not in report:
        return []
    words = {True: "proved", False: "not proved", None: "inconclusive"}
    claimed = "claimed" if report["goal_claimed"] else "not claimed"
    goal = f"Goal: {claimed}, {words[report['goal_proved']]}."
    if report["goal_claimed"] and report["goal_proved"] is False:
        goal += " The record does not show what the simulated user wrote."
    out = [goal]
    for o in report["outcomes"]:
        where = f" in turn {o['turn']}" if o["turn"] is not None else ""
        why = f": {o['reason']}" if o["reason"] else ""
        out.append(f"Proof {o['name']}: {o['result']}{where}{why}.")
    return out
