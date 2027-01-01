"""The base test of a replay check in a gate run (SPEC.md section 7.15): its evidence, and the
reason that a test cannot use it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from nookku import (
    gate_evidence,
    gate_targets,
    gate_trust,
    replay,
    replay_records,
    seal,
    verdict,
)
from nookku.record import RecordError

RELAY, TAP = "relay.jsonl", "tap.jsonl"
# The most findings of a class that the text of the check changed_records gives.
SHOWN = 20
# The files of the base test and of the new test that the replay check reads (SPEC.md 7.15).
REPLAY_FILES = (RELAY, TAP)
# The files of the base test that a test with the recorded backends of the base pins: the
# manifest, which gives the egress answer of the replay, and each record that the bridge copies
# into the new test (SPEC.md sections 7.10 and 7.15, #758).
RECORDED_FILES = (verdict.MANIFEST, *replay.COPIED)


def pinned_files(recorded: bool, untrusted: bool, records: bool) -> tuple[str, ...]:
    """The files of the base test that a ledger row can pin. With `records`, the app spec has
    compared records, so the row also pins the trace of the base (SPEC.md section 7.23)."""
    names: tuple[str, ...] = RECORDED_FILES if recorded else REPLAY_FILES
    if untrusted:
        names += (gate_targets.FILE,) if recorded else (verdict.MANIFEST,)
    return (*names, replay_records.TRACE) if records else names


def base_pin(
    tests_dir: Path,
    base: str,
    recorded: bool = False,
    untrusted: bool = False,
    records: bool = False,
) -> dict[str, Any]:
    """The ledger record of the base test of a replay check: its id and the SHA-256 of its
    relay and tap records in the copy of its seal. A base with no seal copy pins no file.
    With `recorded`, the test runs with the recorded backends of the base: the record has
    `recorded` true, and it also pins the manifest and each proxy record of the base. With
    `records`, the app spec has compared records: the record has `records` true, and it also pins
    the trace of the base."""
    copy = (seal.copy_files(base) or {}) if (tests_dir / base).is_dir() else {}
    names = pinned_files(recorded, untrusted, records)
    pin: dict[str, Any] = {
        "base": base,
        "files": {n: copy[n] for n in names if isinstance(copy.get(n), str)},
    }
    if recorded:
        # Only a recorded test has the key, so the ledger of another test does not change.
        pin["recorded"] = True
    if records:
        # Only a test with compared records has the key, for the same reason.
        pin["records"] = True
    return pin


def evidence(folder: Path, files: Any, allowed: tuple[str, ...]) -> dict[str, Any]:
    """The evidence of the base test of a replay check: if its folder exists, the problem of
    its seal or None, the files of the copy of its seal, and the bytes of each pinned file with
    a name in `allowed`."""
    if not folder.is_dir():
        return {"exists": False}
    result = seal.verify(folder)
    reason = None
    if not result["intact"] or result["copy"] != "same":
        reason = f"The seal of the base test is not intact with a copy. {seal.summary(result)}"
    names = [n for n in (files if isinstance(files, dict) else {}) if n in allowed]
    data = {n: gate_evidence.read_bytes(folder / n) for n in names}
    return {"exists": True, "seal": reason, "copy": seal.copy_files(folder.name), "files": data}


def problem(
    want: dict[str, Any], pin: dict[str, Any], info: dict[str, Any], trust: dict[str, Any] | None
) -> str | None:
    """Why a test cannot use the base test of its replay check, or None. With `trust`, the trust
    object of an untrusted ledger, the base must also record the same runner and a proven stop."""
    untrusted = trust is not None
    base = want["base"]
    value = pin.get("files")
    files: dict[str, Any] = value if isinstance(value, dict) else {}
    reason = None
    if pin.get("base") != base:
        reason = "The ledger does not pin the declared base test."
    elif (pin.get("recorded") is True) != want["recorded"]:
        reason = "The ledger does not record the declared use of the recorded backends."
    elif not info.get("exists"):
        reason = f"The base test {base} does not exist."
    elif info.get("seal"):
        reason = info["seal"]
    else:
        # A recorded test also needs the manifest of the base, and each proxy record that the
        # ledger pins. A base with no such record pins none.
        needed = list(REPLAY_FILES)
        if untrusted:
            needed.append(verdict.MANIFEST)
        if want["recorded"]:
            others = [n for n in replay.COPIED if n not in REPLAY_FILES and n in files]
            needed = [verdict.MANIFEST, *REPLAY_FILES, *others]
        if pin.get("records") is True:
            needed.append(replay_records.TRACE)
        for file in needed:
            reason = reason or gate_evidence.pin_problem(
                file, files, info.get("copy") or {}, info["files"]
            )
    if (
        reason is None
        and untrusted
        and not gate_trust.proven(gate_evidence.read_json(info["files"][verdict.MANIFEST]), trust)
    ):
        reason = f"The base test {base} does not record the untrusted entry mode and a proven stop."
    return reason


def check(name: str, ok: bool, text: str | None = None) -> dict[str, Any]:
    return {
        "check": name,
        "verdict": verdict.PASS if ok else verdict.FAIL,
        "text": None if ok else text,
    }


def _records(
    want: dict[str, Any],
    row: dict[str, Any],
    proof: dict[str, Any],
    data: dict[str, bytes | None],
    manifest: dict[str, Any],
    limits: dict[str, int],
) -> list[dict[str, Any]]:
    """The check changed_records of a test with compared records, or no check. It compares the
    sealed trace of the base test with the sealed trace of the new test (SPEC.md section 7.23).
    `limits` holds the gate limits of the test. The lowest declared limit of a class applies, and
    a class with no limit has the limit 0."""
    name, trace = "changed_records", replay_records.TRACE
    rows = replay_records.of_manifest(manifest)
    pinned = row["replay"].get("records") is True
    if rows == [] and not pinned:
        return []
    if not rows or not pinned:
        text = "The ledger and the manifest do not declare the same compared records."
        return [check(name, False, text)]
    problem = gate_evidence.pin_problem(trace, row["files"], proof.get("copy") or {}, data)
    if problem is not None:
        return [check(name, False, problem)]
    found = replay_records.of_bytes(rows, want["base"], proof["base"]["files"][trace], data[trace])
    spec, _ = verdict.limits_of(manifest)
    texts, ok = [], True
    for kind in replay_records.CHECKS:
        most = min((d[kind] for d in (spec, limits) if kind in d), default=0)
        details = [
            ("" if f["turn"] is None else f"turn {f['turn']}: ") + f["detail"]
            for f in found
            if f["check"] == kind
        ]
        if len(details) > most:
            ok = False
            more = f"; and {len(details) - SHOWN} more" if len(details) > SHOWN else ""
            shown = "; ".join(details[:SHOWN]) + more
            texts.append(f"{kind}: {len(details)}, the limit is {most}: {shown}.")
    return [check(name, ok, " ".join(texts))]


def checks(
    want: dict[str, Any],
    row: dict[str, Any],
    proof: dict[str, Any],
    data: dict[str, bytes | None],
    record: dict[str, Any],
    manifest: dict[str, Any],
    trust: dict[str, Any] | None = None,
    limits: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """The checks missing_base, recorded and changed_turns of a replay check, and the check
    changed_records of a test with compared records. They compare the
    sealed relay and tap records of the base test and of the new test with the rule of `nookku
    replay` (SPEC.md section 7.10). `record` gets the count and the number of each changed
    turn. The check recorded is only for a test with the recorded backends of its base: the
    manifest of the new test must name the pinned records of the base as their source."""
    base = want["base"]
    value = row.get("replay")
    pin: dict[str, Any] = value if isinstance(value, dict) else {}
    found = proof.get("base")
    info: dict[str, Any] = found if isinstance(found, dict) else {}
    value = pin.get("files")
    files: dict[str, Any] = value if isinstance(value, dict) else {}
    reason = problem(want, pin, info, trust)
    if reason is not None:
        return [check("missing_base", False, reason)]
    out = [check("missing_base", True)]
    if want["recorded"]:
        # The bridge writes the SHA-256 of each copy of a base record into the manifest of the
        # new test. The ledger pinned the same files before the first test.
        used = manifest.get("replay")
        copies = {n: sha for n, sha in files.items() if n in (*replay.COPIED, replay_records.TRACE)}
        ok = isinstance(used, dict) and used.get("base") == base and used.get("files") == copies
        text = (
            f"The manifest of the test does not name the pinned records of the base test {base} "
            "as the source of its recorded backends."
        )
        out.append(check("recorded", ok, text))
    records = _records(want, row, proof, data, manifest, limits or {})
    try:
        old = replay.replies(Path(base), info["files"][RELAY], info["files"][TAP])
        new = replay.replies(Path(str(row["test"])), data[RELAY], data[TAP])
    except RecordError as e:
        text = f"A record is not valid: {e}"
        return [*out, check("changed_turns", False, text), *records]
    turns = replay.changed_turns(old, new)
    record.update(changed=len(turns), turns=turns)
    numbers = ", ".join(str(n) for n in turns)
    text = f"{len(turns)} changed turns, the limit is {want['changed']}. The turns: {numbers}."
    return [*out, check("changed_turns", len(turns) <= want["changed"], text), *records]
