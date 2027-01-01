"""The rules of a gate plan (SPEC.md section 7.21, #856): the plan file, the result of a group of
runs, the upper limit of the failure rate, and the attempts of the log. This module reads no file
and starts no test."""

from __future__ import annotations

import math
import re
from typing import Any

from nookku import seal, state
from nookku.gate_file import GateError, no_duplicates, parse_cases, parse_totals, subject_problem
from nookku.gate_file import parse as parse_gate
from nookku.record import loads

VERSION = 1
MAX_GATES = 200
MAX_RUNS = 200
MAX_ATTEMPTS = 100
MAX_REASON = 1000
SHA256 = re.compile(r"[0-9a-f]{64}")
PASS, FAIL, INCONCLUSIVE = "pass", "fail", "inconclusive"
NO_END = "no_end"
ENDS = (PASS, FAIL, INCONCLUSIVE, "error")
OUTCOMES = (*ENDS, NO_END)
CONFIDENCE = 0.95
START_KEYS = {"v", "seq", "before", "type", "ts", "plan", "path", "subject", "attempt", "retry"}
END_KEYS = {
    "v",
    "seq",
    "before",
    "type",
    "ts",
    "start",
    "gate",
    "result_sha256",
    "outcome",
    "error",
}


class PlanError(GateError):
    """The plan or the log is not valid, or the plan does not permit the run."""


def _count(value: Any, least: int, most: int, where: str) -> int:
    if type(value) is not int or not least <= value <= most:
        raise PlanError(f"{where} must be a whole number from {least} to {most}")
    return value


def _keys(value: Any, need: set[str], where: str, more: frozenset[str] = frozenset()) -> None:
    if not isinstance(value, dict) or not need <= set(value) <= need | more:
        names = ", ".join(sorted(need | more))
        raise PlanError(f"{where} must be an object with the keys {names}")


def parse(data: bytes) -> dict[str, Any]:
    """The plan file, with a list `groups` for each gate file. Raise PlanError."""
    return _plan(data, frozenset(), frozenset())


def parse_fixed(data: bytes) -> dict[str, Any]:
    """The fixed plan, as `nookku gate plan` writes it. Raise PlanError."""
    plan = _plan(data, frozenset({"subject", "previous"}), frozenset({"sha256", "content"}))
    if not isinstance(plan["subject"], str) or subject_problem(plan["subject"]):
        raise PlanError("the fixed plan has no valid subject")
    for row in plan["gates"]:
        content = row["content"]
        digests = [row["sha256"], *(content.values() if isinstance(content, dict) else [None])]
        if not all(is_sha256(d) for d in digests):
            raise PlanError(f"the fixed plan has no valid digests for {row['path']}")
    if plan["previous"] is not None:
        _keys(plan["previous"], {"sha256", "reason"}, "previous")
        previous_problem(plan["previous"]["sha256"], plan["previous"]["reason"])
    return plan


def is_sha256(value: Any) -> bool:
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def one_line(value: Any, where: str) -> str:
    """A reason of 1 to 1000 characters on one line. Raise PlanError."""
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_REASON:
        raise PlanError(f"{where} must have 1 to {MAX_REASON} characters")
    if not value.isprintable():
        raise PlanError(f"{where} must be one line with no control character")
    return value


def previous_problem(sha: Any, reason: Any) -> None:
    """Raise PlanError if the digest of the earlier plan or the reason is not valid."""
    if not is_sha256(sha):
        raise PlanError("the earlier plan must be a SHA-256 of 64 lowercase hex digits")
    one_line(reason, "the reason of the new plan")


def _plan(data: bytes, top_more: frozenset[str], gate_more: frozenset[str]) -> dict[str, Any]:
    try:
        top = loads(data.decode("utf-8"), object_pairs_hook=no_duplicates)
    except (UnicodeDecodeError, ValueError) as e:
        raise PlanError(f"the plan file is not UTF-8 JSON with no repeated key: {e}") from None
    _keys(top, {"v", "gates", "retry"} | top_more, "the plan file")
    if type(top["v"]) is not int or top["v"] != VERSION:
        raise PlanError(f"the plan file version must be {VERSION}")
    gates = top["gates"]
    if not isinstance(gates, list) or not 1 <= len(gates) <= MAX_GATES:
        raise PlanError(f"gates must be a list of 1 to {MAX_GATES} gate files")
    rows = []
    for n, row in enumerate(gates, 1):
        _keys(row, {"path"} | gate_more, f"gate file {n}", frozenset({"groups"}))
        path = row["path"]
        if not isinstance(path, str) or not path or path.startswith("/") or "\0" in path:
            raise PlanError(f"the path of gate file {n} must be relative and not empty")
        rows.append({**row, "groups": _groups(row.get("groups", []), n)})
    if len({row["path"] for row in rows}) != len(rows):
        raise PlanError("2 gate files have the same path")
    retry = top["retry"]
    _keys(retry, {"attempts", "after"}, "retry")
    _count(retry["attempts"], 1, MAX_ATTEMPTS, "attempts")
    after = retry["after"]
    if not isinstance(after, list) or any(o not in OUTCOMES for o in after):
        raise PlanError(f"after must be a list of these outcomes: {', '.join(OUTCOMES)}")
    return {**top, "gates": rows}


def conflict(data: bytes, groups: list[dict[str, Any]]) -> None:
    """Raise PlanError if a group does not fit its gate file: another rule of the gate file reads
    only 1 run of the test."""
    names = {test["name"] for test in parse_gate(data)}
    cases = parse_cases(data)
    must = {
        c["test"]
        for case in (cases or {"list": []})["list"]
        if case["must_pass"]
        for c in case["checks"]
    }
    for name in (group["test"] for group in groups):
        if name not in names:
            raise PlanError(f"the group {name} is not a test of the gate file")
        if any(name in total["tests"] for total in parse_totals(data)):
            raise PlanError(f"the group {name} is in a total limit, which reads 1 run of a test")
        if name in must:
            raise PlanError(
                f"the group {name} is in a required case with must_pass, which reads 1 run"
            )


def _groups(value: Any, n: int) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise PlanError(f"groups of gate file {n} must be a list")
    for group in value:
        _keys(group, {"test", "runs", "most_failures"}, f"a group of gate file {n}")
        if not isinstance(group["test"], str) or not state.is_test_id(group["test"]):
            raise PlanError(f"a group of gate file {n} has no valid test name")
        _count(group["runs"], 2, MAX_RUNS, "runs")
        _count(group["most_failures"], 0, group["runs"] - 1, "most_failures")
    if len({group["test"] for group in value}) != len(value):
        raise PlanError(f"a test of gate file {n} is in 2 groups")
    return value


def changes(planned: dict[str, str], found: dict[str, str]) -> list[str]:
    """The files that are not the files of the plan, in the order of their paths."""
    out = []
    for path in sorted(planned.keys() | found.keys()):
        if path not in found:
            out.append(f"{path} is gone")
        elif path not in planned:
            out.append(f"{path} is new")
        elif planned[path] != found[path]:
            out.append(f"{path} changed")
    return out


def upper_limit(failed: int, runs: int) -> float:
    """The one-sided 95% Clopper-Pearson upper limit of the failure rate, to 4 places."""
    if failed >= runs:
        return 1.0
    # Logarithms, because a binomial coefficient of more than 1000 runs can be too large for a
    # float. The operations of a comparison can have that many attempts (SPEC.md section 7.25).
    ways = [
        math.lgamma(runs + 1) - math.lgamma(k + 1) - math.lgamma(runs - k + 1)
        for k in range(failed + 1)
    ]
    low, high = 0.0, 1.0
    for _ in range(60):
        p = (low + high) / 2
        yes, no = math.log(p), math.log1p(-p)
        chance = math.fsum(math.exp(w + k * yes + (runs - k) * no) for k, w in enumerate(ways))
        if chance > 1 - CONFIDENCE:
            low = p
        else:
            high = p
    return round(high, 4)


def group(declared: dict[str, Any], verdicts: list[str], recorded: bool) -> dict[str, Any]:
    """The counts and the verdict of a group from the verdict of each of its runs."""
    runs = declared["runs"]
    if len(verdicts) != runs or any(v not in (PASS, FAIL, INCONCLUSIVE) for v in verdicts):
        raise PlanError(f"the group {declared['test']} does not have {runs} runs with a verdict")
    passed, failed, waiting = (verdicts.count(v) for v in (PASS, FAIL, INCONCLUSIVE))
    over = failed > declared["most_failures"]
    return {
        **declared,
        "passed": passed,
        "failed": failed,
        "inconclusive": waiting,
        "verdict": FAIL if over else INCONCLUSIVE if waiting else PASS,
        "upper_limit": None if recorded or waiting else upper_limit(failed, runs),
    }


def read_log(data: bytes) -> list[dict[str, Any]]:
    """Each start of the log in order, with its `outcome` and `gate`. Raise PlanError if the log
    is not valid."""
    starts: dict[int, dict[str, Any]] = {}
    numbers: dict[tuple[str, str], int] = {}
    before = None
    lines = data.split(b"\n")
    if lines.pop() != b"":
        raise PlanError("the log of the attempts does not end with a line feed")
    for seq, line in enumerate(lines, 1):
        where = f"row {seq} of the log of the attempts"
        try:
            row = loads(line.decode("utf-8"), object_pairs_hook=no_duplicates)
        except (UnicodeDecodeError, ValueError):
            raise PlanError(f"{where} is not a JSON object") from None
        kind = row.get("type") if isinstance(row, dict) else None
        if kind not in ("start", "end") or set(row) != (
            START_KEYS if kind == "start" else END_KEYS
        ):
            raise PlanError(f"{where} does not have the keys of a start or an end")
        if type(row["v"]) is not int or row["v"] != VERSION:
            raise PlanError(f"{where} has another version")
        if type(row["seq"]) is not int or row["seq"] != seq or row["before"] != before:
            raise PlanError(f"{where} does not follow the row before it")
        if kind == "start":
            if not all(isinstance(row[k], str) for k in ("plan", "path", "subject")):
                raise PlanError(f"{where} does not name its plan, gate file and subject")
            key = (row["plan"], row["path"])
            number = numbers[key] = numbers.get(key, 0) + 1
            if type(row["attempt"]) is not int or row["attempt"] != number:
                raise PlanError(f"{where} is not attempt {number}")
            starts[seq] = {**row, "outcome": NO_END, "gate": None}
        else:
            start = starts.get(row["start"]) if type(row["start"]) is int else None
            if start is None or "ended" in start or row["outcome"] not in ENDS:
                raise PlanError(f"{where} does not end an open attempt")
            start |= {"ended": seq, "outcome": row["outcome"], "gate": row["gate"]}
        before = seal.sha256_of(line)
    return list(starts.values())


def earlier(starts: list[dict[str, Any]], subject: str, path: str) -> list[dict[str, Any]]:
    """The attempts of a subject and a gate file, also those of another plan."""
    keys = ("plan", "attempt", "outcome", "gate", "retry")
    return [{k: s[k] for k in keys} for s in starts if (s["subject"], s["path"]) == (subject, path)]


def refusal(
    retry: dict[str, Any], attempts: list[dict[str, Any]], reason: str | None
) -> str | None:
    """Why the plan does not permit the next attempt, or None. `attempts` has the attempts of
    this plan and this gate file."""
    if not attempts:
        return None if reason is None else "attempt 1 takes no --retry-reason"
    if len(attempts) >= retry["attempts"]:
        return f"the plan permits {retry['attempts']} attempts, and the log has {len(attempts)}"
    last = attempts[-1]["outcome"]
    if last not in retry["after"]:
        return f"the plan permits no attempt after the outcome {last}"
    return None if reason else "a later attempt needs --retry-reason"


def selection(attempts: list[dict[str, Any]], named: str | None) -> dict[str, Any]:
    """The gate id of the last attempt, the named gate id, and if they are one result."""
    selected = attempts[-1]["gate"] if attempts else None
    return {
        "selected": selected,
        "named": named,
        "same": selected is not None and selected == named,
    }
