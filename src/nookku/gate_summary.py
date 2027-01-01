"""The text lines of a gate result, for `nookku gate` (SPEC.md section 7.15)."""

from __future__ import annotations

from typing import Any

import nookku.outside_failures as outside_failures
from nookku import gate_access, gate_cases, gate_groups, gate_totals, gate_trust, gate_variants
from nookku.verdict import FAIL


def _short(text: str, most: int = 60) -> str:
    """The text on one line, with at most `most` characters."""
    line = " ".join(text.split())
    return line if len(line) <= most else line[: most - 3] + "..."


def summary(report: dict[str, Any], covered: list[str] | None = None) -> list[str]:
    """The lines of a result: one line for each test, the lines of `gate_coverage` and one line
    with the verdict."""
    lines = []
    for test in report["tests"]:
        failed = [c for c in test["checks"] if c["verdict"] == FAIL]
        text = "; ".join(f"{c['check']}: {c['text']}" for c in failed)
        about = test["test"] or "no test"
        if "persona" in test:
            found = test["persona"]
            about += f", persona: {_short(found['persona']) if found else 'not valid'}"
        if test.get("replay", {}).get("recorded") is True:
            about += f", recorded backends of {test['replay']['base']}"
        lines.append(f"{test['name']} ({about}): {test['verdict']}. {text}")
    lines.extend(gate_trust.supplied_lines(report))
    for proof in report.get("proofs", []):
        text = "; ".join(f"{f['reason']}: {f['text']}" for f in proof["failures"])
        lines.append(f"Proof file {proof['path']}: {proof['verdict']}. {text}")
    for total in report.get("totals", []):
        got = "not provable" if total["count"] is None else f"{total['count']}, {total['verdict']}"
        where = gate_totals.scope(total)
        lines.append(f"Total {total['check']} in {where}: {got}. The limit is {total['most']}.")
    lines += gate_groups.summary(report)
    lines += gate_cases.summary(report)
    lines += gate_variants.summary(report)
    lines += gate_access.summary(report)
    lines += [f"Problem: {p}" for p in report["problems"]]
    lines += outside_failures.summary(report)
    lines += covered or []
    lines.append(f"Gate verdict: {report['verdict']}. Subject: {report['subject']}")
    return [line.rstrip() for line in lines]
