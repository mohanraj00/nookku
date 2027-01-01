"""The release record: one sealed record for the gate results of one subject (SPEC.md 7.20).

A release file declares a release ID, the subject digest and the required gate files, each by
path and by SHA-256. `run` reads only the gate results that the caller names, verifies each one
as `nookku gate verify` does, and writes one sealed record folder. `verify` checks the record
against its seal, verifies each named gate result again and computes the record again. Each
check is deterministic and needs no model.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from nookku import gate, gate_plan, gate_trust, gate_variants, seal, state
from nookku.gate_file import GateError, no_duplicates
from nookku.record import json_text, loads

RELEASES = "releases"
PREFIX = "release-"
RELEASE_FILE = "release.json"
RECORD = "record.json"
PLAN_FILE = "plan.json"
LOG_FILE = "attempts.jsonl"
VERSION = 1
MAX_GATES = 200
RELEASE_MAX = 128
KEYS = {"release", "subject", "gates"}
GATE_KEYS = {"path", "sha256"}
SHA256 = re.compile(r"[0-9a-f]{64}")
PASS, FAIL, INCONCLUSIVE = gate.PASS, gate.FAIL, gate.INCONCLUSIVE
# The reasons of a named gate result that the record refuses, in the order of the checks.
NOT_VERIFIED, OTHER_SUBJECT, OTHER_GATE_FILE, SAME_GATE_FILE = (
    "not_verified",
    "other_subject",
    "other_gate_file",
    "same_gate_file",
)


class ReleaseError(GateError):
    """The release file or the arguments are not valid. No record is written."""


def folder_of(root: Path) -> Path:
    return state.state(root) / RELEASES


def _text(value: Any, where: str, most: int) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= most:
        raise ReleaseError(f"{where} must be a string of 1 to {most} characters")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ReleaseError(f"{where} must have no control character")
    return value


def parse(data: bytes) -> dict[str, Any]:
    """The release file as an object with release, subject and gates. Raise ReleaseError."""
    try:
        top = loads(data.decode("utf-8"), object_pairs_hook=no_duplicates)
    except (UnicodeDecodeError, ValueError) as e:
        raise ReleaseError(
            f"the release file is not UTF-8 JSON with no repeated key: {e}"
        ) from None
    if not isinstance(top, dict) or set(top) != KEYS:
        raise ReleaseError("the release file must be an object with only release, subject, gates")
    release = _text(top["release"], "release", RELEASE_MAX)
    subject = _text(top["subject"], "subject", gate.SUBJECT_MAX)
    gates = top["gates"]
    if not isinstance(gates, list) or not 1 <= len(gates) <= MAX_GATES:
        raise ReleaseError(f"gates must be a list of 1 to {MAX_GATES} gate files")
    rows = []
    for n, row in enumerate(gates, 1):
        if not isinstance(row, dict) or set(row) != GATE_KEYS:
            raise ReleaseError(f"gate file {n} must be an object with only path and sha256")
        path = _text(row["path"], f"the path of gate file {n}", gate.SUBJECT_MAX)
        if Path(path).is_absolute():
            raise ReleaseError(f"the path of gate file {n} must be relative")
        if not isinstance(row["sha256"], str) or not SHA256.fullmatch(row["sha256"]):
            raise ReleaseError(f"the sha256 of gate file {n} must be 64 lowercase hex digits")
        rows.append({"path": path, "sha256": row["sha256"]})
    for key in GATE_KEYS:
        if len({row[key] for row in rows}) != len(rows):
            raise ReleaseError(f"2 gate files have the same {key}")
    return {"release": release, "subject": subject, "gates": rows}


def named_problem(names: list[str]) -> str | None:
    """Why the named gate IDs are not valid, or None."""
    if not names:
        return "name each gate result with --gate ID"
    for name in names:
        if not state.is_test_id(name) or not name.startswith(gate.PREFIX):
            return f"{name} is not a gate ID"
    if len(set(names)) != len(names):
        return "a gate ID is named 2 times"
    return None


def read_gate(root: Path, name: str) -> dict[str, Any]:
    """The facts of a named gate result: the verified result or the reason, and the SHA-256 of
    its result.json from the copy of its seal."""
    folder = gate.folder_of(root) / name
    if not folder.is_dir():
        return {"result": None, "error": f"no gate folder {name}", "result_sha256": None}
    result, error = gate.verify(folder)
    if result is not None and (supplied := gate_trust.supplied_lines(result)):
        result, error = None, " ".join(supplied)
    sha = (seal.copy_files(name) or {}).get(gate.RESULT)
    return {
        "result": result,
        "error": error,
        "result_sha256": sha if isinstance(sha, str) else None,
    }


def _refusal(
    release: dict[str, Any], facts: dict[str, Any], taken: dict[str, str]
) -> tuple[str, str] | None:
    result = facts["result"]
    if result is None:
        return NOT_VERIFIED, str(facts["error"])
    if result.get("subject") != release["subject"]:
        return OTHER_SUBJECT, f"The gate result has the subject {json_text(result.get('subject'))}."
    digest = result.get("gate_sha256")
    paths = {row["sha256"]: row["path"] for row in release["gates"]}
    if digest not in paths:
        return OTHER_GATE_FILE, f"gate.json has the SHA-256 {digest}. No required gate file has it."
    if digest in taken:
        return SAME_GATE_FILE, f"{taken[digest]} is the gate result of {paths[digest]}."
    return None


def _planned(
    release: dict[str, Any], gates: list[dict[str, Any]], planned: tuple[bytes, bytes]
) -> dict[str, Any]:
    """The key `plan` of the record, from the bytes of the fixed plan and of the log. Raise
    ReleaseError if they are not valid, or if the plan is not a plan of the release."""
    try:
        plan, starts = gate_plan.parse_fixed(planned[0]), gate_plan.read_log(planned[1])
    except gate_plan.PlanError as e:
        raise ReleaseError(f"the plan or the log of the attempts is not valid: {e}") from None
    sha = seal.sha256_of(planned[0])
    if plan["subject"] != release["subject"]:
        raise ReleaseError("the subject of the release is not the subject of the plan")
    if sorted(row["sha256"] for row in plan["gates"]) != sorted(row["sha256"] for row in gates):
        raise ReleaseError("the gate files of the release are not the gate files of the plan")
    named = {row["sha256"]: row["gate"] for row in gates}
    keys = ("attempt", "outcome", "gate", "retry")
    rows = []
    for row in plan["gates"]:
        own = [s for s in starts if (s["plan"], s["path"]) == (sha, row["path"])]
        found = gate_plan.selection(own, named[row["sha256"]])
        attempts = [{key: s[key] for key in keys} for s in own]
        rows.append({"path": row["path"], "attempts": attempts} | found)
    return {"sha256": sha, "gates": rows}


def compute(
    record: str,
    data: bytes,
    names: list[str],
    facts: dict[str, dict[str, Any]],
    planned: tuple[bytes, bytes] | None = None,
) -> dict[str, Any]:
    """The record from the bytes of the release file, the named gate IDs in order, and the facts
    of each named gate result. `planned` has the bytes of the fixed plan and of the log of the
    attempts. Raise ReleaseError if the release file or the plan is not valid."""
    release = parse(data)
    taken: dict[str, str] = {}
    accepted: dict[str, dict[str, Any]] = {}
    refused = []
    for name in names:
        found = facts[name]
        why = _refusal(release, found, taken)
        if why is not None:
            sha = found["result_sha256"]
            refused.append({"gate": name, "result_sha256": sha, "reason": why[0], "text": why[1]})
            continue
        digest = found["result"]["gate_sha256"]
        taken[digest] = name
        accepted[digest] = {
            "gate": name,
            "result_sha256": found["result_sha256"],
            "verdict": found["result"]["verdict"],
        }
        if "entry_trust" in found["result"]:
            accepted[digest]["entry_trust"] = found["result"]["entry_trust"]
    empty = {"gate": None, "result_sha256": None, "verdict": None}
    gates = [row | accepted.get(row["sha256"], empty) for row in release["gates"]]
    verdicts = [row["verdict"] for row in gates]
    plan = None if planned is None else _planned(release, gates, planned)
    # The rule of the plan selects the last attempt. Another named result cannot pass (#856).
    other = plan is not None and not all(row["same"] for row in plan["gates"])
    if other or refused or any(v not in (PASS, INCONCLUSIVE) for v in verdicts):
        verdict = FAIL
    elif INCONCLUSIVE in verdicts:
        verdict = INCONCLUSIVE
    else:
        verdict = PASS
    out = {
        "v": VERSION,
        "record": record,
        "release": release["release"],
        "subject": release["subject"],
        "release_sha256": seal.sha256_of(data),
        "verdict": verdict,
        "named": list(names),
        "gates": gates,
        "refused": refused,
    }
    return out if plan is None else out | {"plan": plan}


def run(root: Path, path: Path, names: list[str], plan: str | None = None) -> Path:
    """Check the named gate results, write the record folder, seal it and return it. Raise
    ReleaseError if the release file or the names are not valid. Then no folder is written."""
    try:
        data = path.read_bytes()
    except OSError as e:
        raise ReleaseError(f"cannot read the release file {path}: {e}") from None
    parse(data)
    problem = named_problem(names)
    if problem:
        raise ReleaseError(problem)
    planned = None
    if plan is not None:
        from nookku import gate_attempts

        planned = (gate_attempts.read_plan(root, plan)[0], gate_attempts.read_attempts(root)[0])
    facts = {name: read_gate(root, name) for name in names}
    # A plan that is not valid is refused before the folder exists.
    compute("", data, names, facts, planned)
    results = [found["result"] for found in facts.values()]
    problem = gate_variants.subject_is_variant(parse(data)["subject"], results)
    if problem:
        raise ReleaseError(problem)
    folder = gate.new_folder(folder_of(root), PREFIX)
    (folder / RELEASE_FILE).write_bytes(data)
    if planned is not None:
        (folder / PLAN_FILE).write_bytes(planned[0])
        (folder / LOG_FILE).write_bytes(planned[1])
    record = compute(folder.name, data, names, facts, planned)
    (folder / RECORD).write_text(json_text(record, indent=1) + "\n", encoding="utf-8")
    seal.write(folder)
    return folder


def _changes(stored: Any, report: dict[str, Any]) -> list[str]:
    """The named gate results whose facts are not the facts of the stored record."""
    old = stored if isinstance(stored, dict) else {}
    out = [
        f"The new record refuses {row['gate']}: {row['text']}"
        for row in report["refused"]
        if row not in (old.get("refused") or [])
    ]
    out += [
        f"The gate result of {row['path']} is not the gate result of the record."
        for row in report["gates"]
        if row not in (old.get("gates") or [])
    ]
    return out


def verify(root: Path, folder: Path) -> tuple[dict[str, Any] | None, str | None]:
    """The record of a record folder that a process can use, or None and the reason.

    The seal of the folder must be intact with a same copy, and each sealed file must have the
    SHA-256 of the copy. Each named gate result is verified again, and the record that the
    process computes again must be record.json."""
    data, why = gate.sealed_files(folder, "release record", (RELEASE_FILE, RECORD))
    if data is None:
        return None, why
    try:
        stored = loads(data[RECORD].decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, f"{RECORD} is not JSON."
    names = stored.get("named") if isinstance(stored, dict) else None
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        return None, f"{RECORD} has no list of named gate IDs."
    problem = named_problem(names)
    if problem:
        return None, f"{RECORD} is not valid: {problem}."
    facts = {name: read_gate(root, name) for name in names}
    try:
        plan, log = data.get(PLAN_FILE), data.get(LOG_FILE)
        if (plan is None) != (log is None):
            return None, f"The record has only 1 of {PLAN_FILE} and {LOG_FILE}."
        planned = None if plan is None or log is None else (plan, log)
        report = compute(folder.name, data[RELEASE_FILE], names, facts, planned)
    except ReleaseError as e:
        return None, f"{RELEASE_FILE} is not valid: {e}"
    results = [found["result"] for found in facts.values()]
    problem = gate_variants.subject_is_variant(report["subject"], results)
    if problem:
        return None, f"{RECORD} is not valid: {problem}."
    if stored != report:
        why = f"{RECORD} is not the record of the sealed release file and the gate results."
        return None, " ".join([why, *_changes(stored, report)[:3]])
    return report, None


def find(root: Path, name: str | None) -> Path | None:
    """The record folder of a record ID or a path, else the newest record folder."""
    return gate.find_in(folder_of(root), name)


def summary(report: dict[str, Any]) -> list[str]:
    """The lines of a record: one line for each required gate file, one for each refused gate
    result, and one with the verdict."""
    lines = []
    for row in report["gates"]:
        found = f"{row['verdict']} ({row['gate']})." if row["gate"] else "no gate result."
        lines.append(f"Gate file {row['path']}: {found}")
    lines += [f"Refused {r['gate']}: {r['reason']}. {r['text']}" for r in report["refused"]]
    for row in report.get("plan", {}).get("gates", []):
        tried = [f"{a['attempt']} {a['outcome']}" for a in row["attempts"]]
        lines.append(
            f"Plan, gate file {row['path']}: {len(tried)} attempts recorded locally"
            f"{': ' if tried else ''}{', '.join(tried)}."
        )
        if not row["same"]:
            lines.append(
                f"The plan selects the last attempt ({row['selected'] or 'no gate result'}), but "
                f"the record uses {row['named'] or 'no gate result'}."
            )
    lines.append(
        f"Release verdict: {report['verdict']}. Release: {report['release']}. "
        f"Subject: {report['subject']}"
    )
    return lines
