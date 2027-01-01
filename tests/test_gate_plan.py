"""The rules of a gate plan (SPEC.md section 7.21, #856), from the cases of
conformance/gate_plan/."""

from __future__ import annotations

import json
import math
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from nookku import gate_plan, seal

CASES = Path(__file__).resolve().parent.parent / "conformance" / "gate_plan"


def load(name: str) -> Any:
    rows = json.loads((CASES / f"{name}.json").read_text("utf-8"))
    return pytest.mark.parametrize("case", rows, ids=[r.get("name", str(r)) for r in rows])


def log_of(rows: list[dict[str, Any]], remove: int | None) -> bytes:
    lines: list[bytes] = []
    for seq, row in enumerate(rows, 1):
        before = seal.sha256_of(lines[-1]) if lines else None
        lines.append(json.dumps({"v": 1, "seq": seq, "before": before, "ts": seq, **row}).encode())
    if remove is not None:
        del lines[remove - 1]
    return b"".join(line + b"\n" for line in lines)


@load("plans")
def test_a_plan_file_is_valid_or_refused_with_its_reason(case: dict[str, Any]) -> None:
    data = json.dumps(case["plan"]).encode()
    if "error" not in case:
        found = gate_plan.parse(data)
        assert found["retry"] == case["plan"]["retry"]
        assert [g["groups"] for g in found["gates"]] == [
            g.get("groups", []) for g in case["plan"]["gates"]
        ]
        return
    with pytest.raises(gate_plan.PlanError) as e:
        gate_plan.parse(data)
    assert case["error"] in str(e.value)


@load("content")
def test_each_changed_file_of_the_content_is_named(case: dict[str, Any]) -> None:
    assert gate_plan.changes(case["plan"], case["run"]) == case["changes"]


@load("groups")
def test_a_group_has_its_counts_its_verdict_and_its_limit(case: dict[str, Any]) -> None:
    found = gate_plan.group(case["group"], case["verdicts"], case["recorded"])
    assert found == case["group"] | case["expect"]


def test_a_group_with_a_missing_run_is_refused() -> None:
    declared = {"test": "stock", "runs": 5, "most_failures": 0}
    with pytest.raises(gate_plan.PlanError):
        gate_plan.group(declared, ["pass"] * 4, False)


@load("limits")
def test_the_upper_limit_is_the_value_from_the_hand_calculation(case: dict[str, Any]) -> None:
    assert gate_plan.upper_limit(case["failed"], case["runs"]) == case["limit"]


@pytest.mark.parametrize(("failed", "runs"), [(1000, 2000), (3, 2000), (1999, 2000), (600, 1200)])
def test_the_upper_limit_has_no_overflow_with_many_attempts(failed: int, runs: int) -> None:
    # math.comb(2000, 1000) is too large for a float. The check uses exact integers.
    limit = gate_plan.upper_limit(failed, runs)

    def chance(rate: float) -> Fraction:
        part = round(rate * 10**5)
        ways = (
            math.comb(runs, k) * part**k * (10**5 - part) ** (runs - k) for k in range(failed + 1)
        )
        return Fraction(sum(ways), 10 ** (5 * runs))

    target = Fraction(1, 20)
    assert chance(limit - 0.00006) > target > chance(limit + 0.00006)


@load("attempts")
def test_the_log_gives_the_attempts_and_the_selected_result(case: dict[str, Any]) -> None:
    data = log_of(case["rows"], case.get("remove"))
    if "error" in case:
        with pytest.raises(gate_plan.PlanError) as e:
            gate_plan.read_log(data)
        assert case["error"] in str(e.value)
        return
    starts = gate_plan.read_log(data)
    found = gate_plan.earlier(starts, "sha256:ab12cd34", "gates/stock.json")
    assert [row["outcome"] for row in found] == case["earlier"]
    own = [row for row in found if row["plan"] == "plan-1"]
    reason = "The stock service was slow." if own else None
    why = gate_plan.refusal(case["retry"], own, reason)
    assert why is None if case["next"] is None else case["next"] in str(why)
    expect = {key: case[key] for key in ("selected", "named", "same")}
    assert gate_plan.selection(own, case["named"]) == expect


def test_a_later_attempt_needs_a_reason() -> None:
    retry = {"attempts": 2, "after": ["fail"]}
    assert "--retry-reason" in str(gate_plan.refusal(retry, [{"outcome": "fail"}], None))


def test_a_log_with_a_cut_last_line_is_refused() -> None:
    with pytest.raises(gate_plan.PlanError):
        gate_plan.read_log(b'{"v": 1')
    assert gate_plan.read_log(b"") == []
