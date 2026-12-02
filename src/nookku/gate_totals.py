"""The total limits of a gate run: the most findings of one check in all tests or in a group of
tests (SPEC.md section 7.15, "Total limits", #757). `gate.compute` gives each total its result.
"""

from __future__ import annotations

from typing import Any

import nookku.outside_failures as outside_failures
from nookku import verdict

PASS, FAIL, INCONCLUSIVE = verdict.PASS, verdict.FAIL, outside_failures.INCONCLUSIVE


def counted(report: dict[str, Any]) -> dict[str, int | None]:
    """The count of each class that a verdict uses for its limits (SPEC.md section 7.14). With
    adjudications, the class answer_key_mismatch uses the count after them (section 7.17)."""
    counts: dict[str, int | None] = {c["check"]: c["count"] for c in report["classes"]}
    tally = report.get("adjudications")
    if isinstance(tally, dict):
        counts[verdict.MISMATCH] = tally.get("counted")
    return counts


def scope(total: dict[str, Any]) -> str:
    return "all tests" if total["group"] is None else f"the group {total['group']}"


def total_results(
    declared: list[dict[str, Any]],
    tests: list[dict[str, Any]],
    counted: dict[str, dict[str, int | None]],
    problems: list[str],
) -> list[dict[str, Any]]:
    """The result of each declared total limit (SPEC.md section 7.15, #757). The count of a
    total is the sum of the counts that the verdicts of its tests use. A test with the verdict
    `inconclusive`, or with no count, makes the total not provable: its count is None. A total
    above its limit adds a problem. So does a total that is not provable for a test with the
    verdict `pass`, so that the gate never passes with a total that it did not show."""
    verdicts = {t["name"]: t["verdict"] for t in tests}
    out = []
    for total in declared:
        check = total["check"]
        counts = {
            name: None if verdicts[name] == INCONCLUSIVE else counted.get(name, {}).get(check)
            for name in total["tests"]
        }
        unproved = [name for name, count in counts.items() if count is None]
        result: dict[str, Any] = {
            "check": check,
            "group": total["group"],
            "most": total["most"],
            "tests": len(total["tests"]),
            "count": None,
            "verdict": None,
            "unproved": unproved,
            "text": None,
        }
        where = f"The total of {check} in {scope(total)}"
        if unproved:
            names = ", ".join(unproved)
            result["text"] = f"{where} is not provable. These tests give no count: {names}."
            if any(verdicts[name] == PASS for name in unproved):
                problems.append(result["text"])
        else:
            count = sum(c for c in counts.values() if c is not None)
            result["count"] = count
            result["verdict"] = PASS if count <= total["most"] else FAIL
            if count > total["most"]:
                result["text"] = f"{where} is {count}, the limit is {total['most']}."
                problems.append(result["text"])
        out.append(result)
    return out
