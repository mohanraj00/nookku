"""The base test of a replay check in a gate run (SPEC.md section 7.15): its evidence, and the
reason that a test cannot use it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from nookku import gate_evidence, gate_trust, replay, seal, verdict

RELAY, TAP = "relay.jsonl", "tap.jsonl"
# The files of the base test and of the new test that the replay check reads (SPEC.md 7.15).
REPLAY_FILES = (RELAY, TAP)
# The files of the base test that a test with the recorded backends of the base pins: the
# manifest, which gives the egress answer of the replay, and each record that the bridge copies
# into the new test (SPEC.md sections 7.10 and 7.15, #758).
RECORDED_FILES = (verdict.MANIFEST, *replay.COPIED)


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
