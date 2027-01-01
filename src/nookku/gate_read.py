"""Read the evidence of each test of a gate run (SPEC.md section 7.15)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from nookku import (
    gate_access,
    gate_base,
    gate_evidence,
    gate_targets,
    gate_trust,
    gate_variants,
    script,
    seal,
    state,
    verdict,
)
from nookku.gate_base import RELAY, TAP

AUDIT = "audit.json"
# The files of a test folder that the checks read, with the script copy of the test.
EVIDENCE = (verdict.MANIFEST, verdict.FINDINGS, verdict.FILE, AUDIT, RELAY)


def read_evidence(ledger: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """For each test of the ledger: the problem of its seal or None, the files of the copy of
    its seal, and the bytes of each pinned file, read one time."""
    out: dict[str, dict[str, Any]] = {}
    tests_dir = Path(str(ledger.get("tests_dir")))
    untrusted = gate_trust.runner_of(ledger.get(gate_trust.FIELD)) is not None
    for row in [*(ledger.get("tests") or []), *gate_variants.ledger_rows(ledger)]:
        if not isinstance(row, dict):
            continue
        test = row.get("test")
        name = row.get("name")
        pin = row.get("replay")
        base = pin.get("base") if isinstance(pin, dict) else None
        if isinstance(test, str) and state.is_test_id(test):
            folder = tests_dir / test
            result = seal.verify(folder)
            problem = None
            if not result["intact"] or result["copy"] != "same":
                problem = f"The seal of the test is not intact with a copy. {seal.summary(result)}"
            data: dict[str, bytes | None] = {}
            value = row.get("files")
            files = value if isinstance(value, dict) else {}
            # The ledger can pin only evidence files.
            allowed = (*EVIDENCE, TAP, gate_variants.TRACE, *script.COPIES.values())
            if gate_access.KEY in ledger:
                allowed += gate_access.FILES
            if untrusted:
                allowed += gate_evidence.FILES
            for file in (n for n in files if n in allowed):
                data[file] = gate_evidence.read_bytes(folder / file)
            info = out[test] = {"seal": problem, "copy": seal.copy_files(test), "files": data}
        elif untrusted and isinstance(name, str) and isinstance(pin, dict):
            info = out.setdefault(f"skipped:{name}", {})
        else:
            continue
        if isinstance(pin, dict) and isinstance(base, str) and state.is_test_id(base):
            names = (
                gate_base.RECORDED_FILES if pin.get("recorded") is True else gate_base.REPLAY_FILES
            )
            if untrusted:
                extra = gate_targets.FILE if pin.get("recorded") is True else verdict.MANIFEST
                names = (*names, extra)
            info["base"] = gate_base.evidence(tests_dir / base, pin.get("files"), names)
    return out
