"""The plan and the groups of runs in a gate result (SPEC.md section 7.21, #856).

`run.json` of a run with a plan names the plan, the attempt and the earlier attempts, and has the
rows of run 2 and later of each group. The gate folder has a copy of the fixed plan. This module
computes the same keys of the result from these bytes. It reads no file.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nookku import gate_plan, outside_failures, seal
from nookku.gate_plan import PlanError

PLAN = "plan"
KEY = "groups"
# The copy of the fixed plan in the gate folder.
FILE = "plan.json"
PLAN_KEYS = {"sha256", "path", "attempt", "attempts", "before"}
BEFORE_KEYS = {"plan", "attempt", "outcome", "gate", "retry"}
LOCAL = "attempts recorded locally"
# Judge one run: its declared test and its row of the ledger give its object of the result.
Judge = Callable[[dict[str, Any], dict[str, Any]], tuple[dict[str, Any], bool]]


def ledger_rows(ledger: dict[str, Any]) -> list[dict[str, Any]]:
    """The test rows of run 2 and later of all groups of a ledger."""
    found = ledger.get(KEY)
    groups = [g for g in found if isinstance(g, dict)] if isinstance(found, list) else []
    lists = [g["tests"] for g in groups if isinstance(g.get("tests"), list)]
    return [row for rows in lists for row in rows if isinstance(row, dict)]


def _valid_before(row: Any) -> bool:
    return (
        isinstance(row, dict)
        and set(row) == BEFORE_KEYS
        and isinstance(row["plan"], str)
        and type(row["attempt"]) is int
        and row["outcome"] in gate_plan.OUTCOMES
        and all(row[key] is None or isinstance(row[key], str) for key in ("gate", "retry"))
    )


def declared(ledger: dict[str, Any], copy: bytes | None, data: bytes) -> list[dict[str, Any]]:
    """The groups of the gate file `data` in the plan `copy`. Raise PlanError if run.json, the
    copy of the plan and the gate file do not agree."""
    named = ledger.get(PLAN)
    if named is None and copy is None and KEY not in ledger:
        return []
    if not isinstance(named, dict) or set(named) != PLAN_KEYS or copy is None:
        raise PlanError("run.json and the copy of the plan do not agree")
    if named["sha256"] != seal.sha256_of(copy):
        raise PlanError("the copy of the plan is not the plan of run.json")
    plan = gate_plan.parse_fixed(copy)
    row = next((g for g in plan["gates"] if g["path"] == named["path"]), None)
    if row is None or row["sha256"] != seal.sha256_of(data):
        raise PlanError("the gate file is not a gate file of the plan")
    if plan["subject"] != ledger.get("subject"):
        raise PlanError("the subject is not the subject of the plan")
    most, before = plan["retry"]["attempts"], named["before"]
    if named["attempts"] != most or type(named["attempt"]) is not int:
        raise PlanError("run.json has no valid number of the attempt")
    if not 1 <= named["attempt"] <= most:
        raise PlanError("the plan does not permit the attempt of run.json")
    if not isinstance(before, list) or not all(_valid_before(b) for b in before):
        raise PlanError("run.json has no valid list of the earlier attempts")
    groups: list[dict[str, Any]] = row["groups"]
    gate_plan.conflict(data, groups)
    return groups


def add(
    result: dict[str, Any],
    ledger: dict[str, Any],
    groups: list[dict[str, Any]],
    tests: list[dict[str, Any]],
    judge: Judge,
) -> list[dict[str, Any]]:
    """Add `plan` and `groups` to the result, and the text of each failed group to `problems`.
    Return the object of each test and each run that can make the gate inconclusive, in order.
    `tests` has the declared tests. Raise PlanError if a group does not have its runs."""
    if PLAN not in ledger:
        return list(result["tests"])
    found = ledger.get(KEY)
    rows = found if isinstance(found, list) else []
    if [g.get("test") if isinstance(g, dict) else None for g in rows] != [
        g["test"] for g in groups
    ]:
        raise PlanError("the groups of run.json are not the groups of the plan")
    runs: dict[str, list[dict[str, Any]]] = {}
    out = []
    for group, row in zip(groups, rows, strict=True):
        name = group["test"]
        test = next(t for t in tests if t["name"] == name)
        later = row.get("tests")
        if not isinstance(later, list) or not all(isinstance(r, dict) for r in later):
            raise PlanError(f"the group {name} of run.json has no list of runs")
        first = next(t for t in result["tests"] if t["name"] == name)
        runs[name] = [first, *(judge(test, r)[0] for r in later)]
        recorded = test["replay"] is not None and test["replay"]["recorded"]
        judged = gate_plan.group(group, [r["verdict"] for r in runs[name]], recorded)
        keys = ("test", "verdict", "checks", outside_failures.KEY)
        judged["tests"] = [{k: r[k] for k in keys if k in r} for r in runs[name]]
        out.append(judged)
        if judged["verdict"] == gate_plan.FAIL:
            result["problems"].append(
                f"The group {name} has {judged['failed']} failed runs of {judged['runs']}, "
                f"the limit is {judged['most_failures']}."
            )
    result[PLAN] = ledger[PLAN]
    result[KEY] = out
    return [r for t in result["tests"] for r in runs.get(t["name"], [t])]


def _attempts(before: list[dict[str, Any]], sha: str) -> str:
    """The earlier attempts of a subject and a gate file, as one text."""
    out = ""
    for b in before:
        of = "" if b["plan"] == sha else f" of plan {b['plan'][:12]}"
        out += f" Attempt {b['attempt']}{of}: {b['outcome']}."
    return out


def summary(report: dict[str, Any]) -> list[str]:
    """The lines of the attempt and of each group of a gate result, for `nookku gate`."""
    if PLAN not in report:
        return []
    plan = report[PLAN]
    lines = [
        f"Attempt {plan['attempt']} of {plan['attempts']} permitted, {LOCAL}."
        + _attempts(plan["before"], plan["sha256"])
    ]
    for group in report[KEY]:
        lines.append(
            f"Group {group['test']}: {group['verdict']}. {group['passed']} passed, "
            f"{group['failed']} failed, {group['inconclusive']} inconclusive of {group['runs']} "
            f"runs. At most {group['most_failures']} can fail."
        )
        for n, run in enumerate(group["tests"][1:], 2):
            failed = [c for c in run["checks"] if c["verdict"] == gate_plan.FAIL]
            if run["verdict"] != gate_plan.PASS:
                text = "; ".join(f"{c['check']}: {c['text']}" for c in failed)
                about = run["test"] or "no test"
                lines.append(f"Run {n} of {group['test']} ({about}): {run['verdict']}. {text}")
        if group["upper_limit"] is not None:
            lines.append(
                f"Upper limit of the failure rate: {group['upper_limit']:.2%} (95%, one-sided, "
                "Clopper-Pearson), only if the runs are independent and have the same start."
            )
    if report[KEY]:
        lines.append("The lines of a test and the coverage below show only run 1 of each group.")
    return lines
