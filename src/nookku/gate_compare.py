"""The comparison of a baseline and a candidate gate run with a budget (SPEC.md 7.25, #872).

The gate owner writes the budget file before the runs: the gate file, the scripts, the expected
answers, the environment, and the limits of each operation. `run` verifies both gate results,
reads each attempt from the sealed test records and writes one sealed folder. `verify` computes
the result again. Each check is deterministic and needs no model.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, NamedTuple

from nookku import (
    backend,
    gate,
    gate_environment,
    gate_groups,
    gate_plan,
    gate_release,
    operation_attempts,
    script,
    seal,
    state,
    verdict,
)
from nookku.gate_evidence import TAP, read_json
from nookku.gate_file import ANSWERS_COPY, GateError, no_duplicates
from nookku.operation_attempts import FAILURES, PERCENTILES, STAGES, UNCHECKED
from nookku.record import json_text, loads

COMPARISONS = "comparisons"
PREFIX = "compare-"
BUDGET_FILE = "budget.json"
ATTEMPTS_FILE = "attempts.jsonl"
RESULT = "comparison.json"
VERSION = 1
PASS, FAIL, INCONCLUSIVE = gate.PASS, gate.FAIL, gate.INCONCLUSIVE
BASELINE, CANDIDATE = "baseline", "candidate"
SIDES = (BASELINE, CANDIDATE)
MAX_OPERATIONS = 100
MAX_LIMITS = 20
MAX_COUNT = 1_000_000
MAX_SECONDS = 86_400
MAX_RATIO = 1_000
TOP_KEYS = {"v", "gate_sha256", "seed", "environment", "confidence", "operations"}
OPERATION_KEYS = {
    "operation",
    "test",
    "script_sha256",
    "answers_sha256",
    "least_attempts",
    "most_failures",
    "most_failed_calls",
    "limits",
}
LIMIT_KEYS = {"stage", "percentile"}
MOST = {"most_seconds": MAX_SECONDS, "most_ratio": MAX_RATIO}
ENVIRONMENT_KEYS = ("os", "release", "machine", "cpu", "cpus", "python", "nookku")
# Reasons that make the comparison fail.
CANDIDATE_FAILED, EARLIER_FAILURE, FAILED_ATTEMPTS, FAILED_CALLS, OVER_LIMIT = (
    "candidate_failed",
    "earlier_failure",
    "failures",
    "failed_calls",
    "over_limit",
)
# Reasons that make it inconclusive.
OTHER_GATE_FILE, OTHER_WORKLOAD, OTHER_ENVIRONMENT, NOT_PASSED, EARLIER_ATTEMPT = (
    "other_gate_file",
    "other_workload",
    "other_environment",
    "not_passed",
    "earlier_attempt",
)
FEW_ATTEMPTS, NOT_CHECKED, NOT_MEASURED, NOT_CLEAR = (
    "few_attempts",
    "not_checked",
    "not_measured",
    "not_clear",
)
FAIL_REASONS = (CANDIDATE_FAILED, EARLIER_FAILURE, FAILED_ATTEMPTS, FAILED_CALLS, OVER_LIMIT)
OPEN_REASONS = (
    OTHER_GATE_FILE,
    OTHER_WORKLOAD,
    OTHER_ENVIRONMENT,
    NOT_PASSED,
    EARLIER_ATTEMPT,
    FEW_ATTEMPTS,
    NOT_CHECKED,
    NOT_MEASURED,
    NOT_CLEAR,
)


class CompareError(GateError):
    """The budget file or a gate result cannot be used. No result is written."""


class Side(NamedTuple):
    """The facts of one gate run: the verified result and the bytes of its sealed records."""

    gate: str
    result: dict[str, Any]
    result_sha256: str | None
    environment: Any
    # The script and the answer key of each test, or None.
    inputs: dict[str, tuple[bytes | None, bytes | None]]
    # tap.jsonl, findings.json and backend.jsonl of each run of each test, or None for a file
    # that the run does not have.
    runs: dict[str, list[tuple[bytes | None, bytes | None, bytes | None]]]


def folder_of(root: Path) -> Path:
    return state.state(root) / COMPARISONS


def _keys(value: Any, need: set[str], where: str, more: set[str] | None = None) -> None:
    if not isinstance(value, dict) or not need <= set(value) <= need | (more or set()):
        raise CompareError(f"{where} must be an object with the keys {', '.join(sorted(need))}")


def _count(value: Any, least: int, where: str) -> None:
    if type(value) is not int or not least <= value <= MAX_COUNT:
        raise CompareError(f"{where} must be a whole number from {least} to {MAX_COUNT}")


def _limits(value: Any, where: str) -> None:
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_LIMITS:
        raise CompareError(f"limits of {where} must be a list of 1 to {MAX_LIMITS} limits")
    for n, row in enumerate(value, 1):
        at = f"limit {n} of {where}"
        _keys(row, LIMIT_KEYS, at, set(MOST))
        if row["stage"] not in STAGES:
            raise CompareError(f"stage of {at} must be one of {', '.join(STAGES)}")
        if type(row["percentile"]) is not int or row["percentile"] not in PERCENTILES:
            raise CompareError(f"percentile of {at} must be 50, 95 or 99")
        if not set(row) & set(MOST):
            raise CompareError(f"{at} must have most_seconds, most_ratio or both")
        for key, most in MOST.items():
            if key in row and not (type(row[key]) in (int, float) and 0 < row[key] <= most):
                raise CompareError(f"{key} of {at} must be a number above 0, {most} at most")
    names = [(row["stage"], row["percentile"]) for row in value]
    if len(set(names)) != len(names):
        raise CompareError(f"2 limits of {where} have the same stage and percentile")


def _retries(value: Any, where: str) -> None:
    if not isinstance(value, list) or not all(type(n) is int and n > 1 for n in value):
        raise CompareError(f"retries of {where} must be a list of message numbers from 2")
    if value != sorted(set(value)):
        raise CompareError(f"retries of {where} must be in order, with no number 2 times")


def parse(data: bytes) -> dict[str, Any]:
    """The budget file. Raise CompareError if it is not valid."""
    try:
        top = loads(data.decode("utf-8"), object_pairs_hook=no_duplicates)
    except (UnicodeDecodeError, ValueError) as e:
        raise CompareError(f"the budget is not UTF-8 JSON with no repeated key: {e}") from None
    _keys(top, TOP_KEYS, "the budget")
    if type(top["v"]) is not int or top["v"] != VERSION:
        raise CompareError(f"v of the budget must be {VERSION}")
    if not gate_plan.is_sha256(top["gate_sha256"]):
        raise CompareError("gate_sha256 must be a SHA-256 of 64 lowercase hex digits")
    gate_plan.one_line(top["seed"], "seed")
    _keys(top["environment"], set(ENVIRONMENT_KEYS), "environment")
    for key, value in top["environment"].items():
        if type(value) is not (int if key == "cpus" else str):
            raise CompareError(f"{key} of environment has the wrong type")
    confidence = top["confidence"]
    if type(confidence) is not float or not 0.5 <= confidence <= 0.999:
        raise CompareError("confidence must be a number from 0.5 to 0.999")
    rows = top["operations"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_OPERATIONS:
        raise CompareError(f"operations must be a list of 1 to {MAX_OPERATIONS} operations")
    for n, row in enumerate(rows, 1):
        where = f"operation {n}"
        _keys(row, OPERATION_KEYS, where, {"retries"})
        for key in ("operation", "test"):
            gate_plan.one_line(row[key], f"{key} of {where}")
        for key in ("script_sha256", "answers_sha256"):
            if not gate_plan.is_sha256(row[key]):
                raise CompareError(f"{key} of {where} must be 64 lowercase hex digits")
        _count(row["least_attempts"], 1, f"least_attempts of {where}")
        for key in ("most_failures", "most_failed_calls"):
            _count(row[key], 0, f"{key} of {where}")
        _limits(row["limits"], where)
        _retries(row.get("retries", []), where)
    for key in ("operation", "test"):
        if len({row[key] for row in rows}) != len(rows):
            raise CompareError(f"2 operations have the same {key}")
    return dict(top)


def _reason(reason: str, text: str, **more: str) -> dict[str, str]:
    return {**more, "reason": reason, "text": text}


def _side_reasons(name: str, side: Side, budget: dict[str, Any]) -> list[dict[str, str]]:
    """The reasons of one gate run as a whole."""
    out = []

    def add(reason: str, text: str) -> None:
        out.append(_reason(reason, text, side=name))

    result = side.result
    if result["gate_sha256"] != budget["gate_sha256"]:
        add(OTHER_GATE_FILE, f"gate.json has the SHA-256 {result['gate_sha256']}.")
    for row in budget["operations"]:
        found = side.inputs.get(row["test"], (None, None))
        for key, body in zip(("script_sha256", "answers_sha256"), found, strict=True):
            sha = None if body is None else seal.sha256_of(body)
            if sha != row[key]:
                add(OTHER_WORKLOAD, f"{key} of the test {row['test']} is {sha or 'not known'}.")
    if side.environment != budget["environment"]:
        known = side.environment if isinstance(side.environment, dict) else {}
        other = [
            f"{key}: {json_text(known.get(key))}"
            for key in ENVIRONMENT_KEYS
            if known.get(key) != budget["environment"][key]
        ]
        add(OTHER_ENVIRONMENT, f"The run has {', '.join(other) or 'more facts'}.")
    if result["verdict"] != PASS:
        failed = name == CANDIDATE and result["verdict"] == FAIL
        text = f"The gate verdict is {result['verdict']}."
        add(CANDIDATE_FAILED if failed else NOT_PASSED, text)
    for before in result.get(gate_groups.PLAN, {}).get("before", []):
        if before["outcome"] != PASS:
            failed = name == CANDIDATE and before["outcome"] == FAIL
            text = f"The earlier attempt {before['attempt']} is {before['outcome']}."
            add(EARLIER_FAILURE if failed else EARLIER_ATTEMPT, text)
    return out


class Measured(NamedTuple):
    """The attempts of one operation in one gate run, and its load."""

    attempts: list[dict[str, Any]]
    load: float | None


def _measure(side: Side, operation: dict[str, Any]) -> Measured:
    """Each attempt of an operation, in the order of the runs. Raise CompareError if the records
    of a run do not agree with its script."""
    test = operation["test"]
    messages = side.inputs.get(test, (None, None))[0]
    retries = set(operation.get("retries", []))
    attempts: list[dict[str, Any]] = []
    windows = []
    for n, records in enumerate(side.runs.get(test, []) if messages else [], 1):
        try:
            rows, window = operation_attempts.read(messages or b"", *records)
        except ValueError as e:
            raise CompareError(f"run {n} of {test} in {side.gate} cannot be read: {e}") from None
        attempts += [{"run": n, **row, "retry": row["message"] in retries} for row in rows]
        # A run with no exchange has no load, and its attempts are missing.
        if window is not None or any(row["turn"] for row in rows):
            windows.append(window)
    return Measured(attempts, operation_attempts.load(windows))


def _retry_problem(operation: dict[str, Any], messages: bytes | None) -> str | None:
    """Why `retries` does not fit the script: each retry has the text of the message before it."""
    retries = operation.get("retries", [])
    if not retries or messages is None:
        return None
    found = script.inputs(messages)
    for n in retries:
        if n > len(found) or found[n - 1] != found[n - 2]:
            return f"message {n} of {operation['test']} is not a retry of the message before it"
    return None


def _side_report(measured: Measured, confidence: float) -> dict[str, Any]:
    attempts = measured.attempts
    counts = {r: sum(1 for a in attempts if a["result"] == r) for r in operation_attempts.RESULTS}
    failures = sum(counts[r] for r in FAILURES)
    return {
        "attempts": len(attempts),
        "results": counts,
        "failures": failures,
        "failure_upper_limit": gate_plan.upper_limit(failures, len(attempts)) if attempts else None,
        "calls": sum(a["calls"] for a in attempts),
        "failed_calls": sum(a["failed_calls"] for a in attempts),
        "retries": sum(1 for a in attempts if a["retry"]),
        "load_per_second": measured.load,
        "times": operation_attempts.table(attempts, confidence),
    }


def _shown(values: dict[str, float | None]) -> dict[str, float | None]:
    """The times for the record. A rank at a failed attempt has no time."""
    return {k: v if v is not None and math.isfinite(v) else None for k, v in values.items()}


def _limit(
    limit: dict[str, Any], sides: dict[str, Measured], each: float, usable: bool
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """The row of one limit and its reasons. `each` is the confidence of each bound. If the runs
    cannot be compared, the row has the times and no pass and no fail.

    A failed attempt of the candidate is slower than each limit. A failed attempt of the baseline
    is faster than each time for the lower bound, and slower for the upper bound. Thus a failure
    never makes a limit easier to keep."""
    stage, percentile = limit["stage"], limit["percentile"]
    what = f"p{percentile} of {stage}"
    row: dict[str, Any] = {k: limit.get(k) for k in ("stage", "percentile", *MOST)}
    row["bound_confidence"] = each
    row["verdict"] = INCONCLUSIVE
    missing = [
        name
        for name in SIDES
        if any(a["result"] not in FAILURES and a[stage] is None for a in sides[name].attempts)
    ]
    for name in SIDES:
        row[name] = None
    if missing:
        text = f"The {' and the '.join(missing)} has an attempt with no time for {what}."
        return row, [_reason(NOT_MEASURED, text)]

    def side(name: str, failed: float) -> tuple[dict[str, int | None], dict[str, float | None]]:
        return operation_attempts.bounds(sides[name].attempts, stage, percentile, each, failed)

    least = side(BASELINE, 0.0)[1]["lower"]
    at, values = side(BASELINE, math.inf)
    old = values["upper"]
    row[BASELINE] = {"ranks": at, "seconds": _shown(values | {"lower": least})}
    at, values = side(CANDIDATE, math.inf)
    low, high = values["lower"], values["upper"]
    row[CANDIDATE] = {"ranks": at, "seconds": _shown(values)}
    passed, over = [], []
    if "most_seconds" in limit:
        most = limit["most_seconds"]
        passed.append(high is not None and high <= most)
        over.append(low is not None and low > most)
    if "most_ratio" in limit:
        ratio = limit["most_ratio"]
        passed.append(high is not None and least is not None and high <= ratio * least)
        over.append(low is not None and old is not None and low > ratio * old)
    if not usable:
        return row, []
    if any(over):
        row["verdict"] = FAIL
        return row, [_reason(OVER_LIMIT, f"The {what} of the candidate is over its limit.")]
    if all(passed):
        row["verdict"] = PASS
        return row, []
    text = f"The bounds of {what} do not show that the candidate keeps its limit or breaks it."
    return row, [_reason(NOT_CLEAR, text)]


def _operation(
    operation: dict[str, Any], sides: dict[str, Measured], confidence: float, usable: bool
) -> dict[str, Any]:
    each = round(1 - (1 - confidence) / 2, 9)
    reports = {name: _side_report(sides[name], each) for name in SIDES}
    reasons = []
    for name, found in reports.items():
        if found["attempts"] < operation["least_attempts"]:
            text = f"{found['attempts']} attempts, the least is {operation['least_attempts']}."
            reasons.append(_reason(FEW_ATTEMPTS, text, side=name))
        if found["results"][UNCHECKED]:
            text = f"{found['results'][UNCHECKED]} replies have no answer in the answer key."
            reasons.append(_reason(NOT_CHECKED, text, side=name))
    failures, most = reports[CANDIDATE]["failures"], operation["most_failures"]
    if failures > most:
        text = f"{failures} failed attempts, the limit is {most}."
        reasons.append(_reason(FAILED_ATTEMPTS, text, side=CANDIDATE))
    calls, limit_calls = reports[CANDIDATE]["failed_calls"], operation["most_failed_calls"]
    if calls > limit_calls:
        text = f"{calls} failed backend calls, the limit is {limit_calls}."
        reasons.append(_reason(FAILED_CALLS, text, side=CANDIDATE))
    enough = not any(r["reason"] in (FEW_ATTEMPTS, NOT_CHECKED) for r in reasons)
    limits = []
    for limit in operation["limits"]:
        judged, why = _limit(limit, sides, each, usable and enough)
        limits.append(judged)
        reasons += why
    return {
        "operation": operation["operation"],
        "test": operation["test"],
        "verdict": _verdict(reasons, usable),
        "reasons": reasons,
        "least_attempts": operation["least_attempts"],
        "most_failures": most,
        "most_failed_calls": limit_calls,
        **reports,
        "limits": limits,
    }


def _verdict(reasons: list[dict[str, str]], usable: bool = True) -> str:
    if any(r["reason"] in FAIL_REASONS for r in reasons):
        return FAIL
    return PASS if usable and not reasons else INCONCLUSIVE


def compute(
    name: str, data: bytes, baseline: Side, candidate: Side
) -> tuple[dict[str, Any], bytes]:
    """The result and the bytes of attempts.jsonl, from the bytes of the budget file and the
    facts of both gate runs. Raise CompareError if the budget or a record is not valid."""
    budget = parse(data)
    sides = {BASELINE: baseline, CANDIDATE: candidate}
    reasons = [r for key, side in sides.items() for r in _side_reasons(key, side, budget)]
    usable = not any(r["reason"] in OPEN_REASONS[:3] for r in reasons)
    operations = []
    lines = []
    for row in budget["operations"]:
        if usable and (problem := _retry_problem(row, candidate.inputs[row["test"]][0])):
            raise CompareError(f"retries of the budget: {problem}")
        measured = {key: _measure(side, row) for key, side in sides.items()}
        operations.append(_operation(row, measured, budget["confidence"], usable))
        for key, found in measured.items():
            head = {"side": key, "operation": row["operation"]}
            lines += [json_text(head | attempt) + "\n" for attempt in found.attempts]
    verdicts = [_verdict(reasons), *(row["verdict"] for row in operations)]
    attempts = "".join(lines).encode("utf-8")
    result = {
        "v": VERSION,
        "comparison": name,
        "verdict": next((v for v in (FAIL, INCONCLUSIVE) if v in verdicts), PASS),
        "budget_sha256": seal.sha256_of(data),
        "attempts_sha256": seal.sha256_of(attempts),
        "seed": budget["seed"],
        "confidence": budget["confidence"],
        "reasons": reasons,
        **{
            key: {
                "gate": side.gate,
                "subject": side.result["subject"],
                "result_sha256": side.result_sha256,
                "verdict": side.result["verdict"],
                "environment": side.environment,
                "earlier": [
                    {k: b[k] for k in ("attempt", "outcome", "gate")}
                    for b in side.result.get(gate_groups.PLAN, {}).get("before", [])
                ],
            }
            for key, side in sides.items()
        },
        "operations": operations,
    }
    return result, attempts


def _pinned(folder: Path, files: dict[str, Any], name: str) -> bytes:
    try:
        return seal.sealed_bytes(folder, files, name)
    except ValueError as e:
        raise CompareError(f"the test {folder.name}: {e}") from None


def read_side(root: Path, name: str, tests: list[str]) -> Side:
    """The facts of a gate run from its sealed records, for the named tests. Raise CompareError
    if `nookku gate verify` cannot use the result, or if the run does not pin a tap record."""
    problem = gate_release.named_problem([name])
    if problem:
        raise CompareError(problem)
    found = gate_release.read_gate(root, name)
    if found["result"] is None:
        raise CompareError(f"the gate result {name} cannot be used: {found['error']}")
    data, why = gate.sealed_files(gate.folder_of(root) / name, "gate", (gate.RUN,))
    if data is None:
        raise CompareError(f"the gate result {name} cannot be used: {why}")
    ledger = read_json(data[gate.RUN])
    inputs = {}
    for test in tests:
        head = f"{gate.INPUTS}/{test}/"
        bodies = [data.get(head + form) for form in script.COPIES.values()]
        body = next((b for b in bodies if b is not None), None)
        inputs[test] = (body, data.get(head + ANSWERS_COPY))
    runs: dict[str, list[tuple[bytes | None, bytes | None, bytes | None]]]
    runs = {test: [] for test in tests}
    folder = Path(str(ledger.get("tests_dir")))
    # A result that `gate verify` accepts has a list of tests, but a row can still be not valid.
    listed = ledger.get("tests")
    first = listed if isinstance(listed, list) else []
    for row in [*first, *gate_groups.ledger_rows(ledger)]:
        given = row if isinstance(row, dict) else {}
        named, test_id, pins = given.get("name"), given.get("test"), given.get("files")
        if not isinstance(named, str) or not isinstance(pins, dict):
            raise CompareError(f"{gate.RUN} of {name} has a row that is not valid")
        if named not in runs:
            continue
        if test_id is None:
            runs[named].append((None, None, None))
            continue
        if not isinstance(test_id, str) or not state.is_test_id(test_id):
            raise CompareError(f"{gate.RUN} of {name} has a test that is not a test id")
        if TAP not in pins:
            text = f"{gate.RUN} of {name} pins no {TAP}. Run the gate again with this Nookku"
            raise CompareError(text)
        at = folder / test_id
        calls = _pinned(at, pins, backend.FILE) if backend.FILE in pins else None
        runs[named].append((_pinned(at, pins, TAP), _pinned(at, pins, verdict.FINDINGS), calls))
    environment = ledger.get(gate_environment.KEY)
    return Side(name, found["result"], found["result_sha256"], environment, inputs, runs)


def _sides(root: Path, data: bytes, baseline: str, candidate: str) -> tuple[Side, Side]:
    if baseline == candidate:
        raise CompareError("the baseline and the candidate are the same gate run")
    tests = [row["test"] for row in parse(data)["operations"]]
    return read_side(root, baseline, tests), read_side(root, candidate, tests)


def run(root: Path, path: Path, baseline: str, candidate: str) -> Path:
    """Compare 2 gate runs, write the folder, seal it and return it. Raise CompareError if the
    budget or a gate result cannot be used. Then no folder is written."""
    try:
        data = path.read_bytes()
    except OSError as e:
        raise CompareError(f"cannot read the budget {path}: {e}") from None
    sides = _sides(root, data, baseline, candidate)
    compute("", data, *sides)
    folder = gate.new_folder(folder_of(root), PREFIX)
    result, attempts = compute(folder.name, data, *sides)
    (folder / BUDGET_FILE).write_bytes(data)
    (folder / ATTEMPTS_FILE).write_bytes(attempts)
    (folder / RESULT).write_text(json_text(result, indent=1) + "\n", encoding="utf-8")
    seal.write(folder)
    return folder


def verify(root: Path, folder: Path) -> tuple[dict[str, Any] | None, str | None]:
    """The result of a comparison folder that a process can use, or None and the reason.

    The seal must be intact with a same copy. The process verifies both gate results again, and
    the result and the attempts that it computes again must be the sealed files."""
    names = (BUDGET_FILE, ATTEMPTS_FILE, RESULT)
    data, why = gate.sealed_files(folder, "comparison", names)
    if data is None:
        return None, why
    stored = read_json(data[RESULT])
    rows = [stored.get(key) if isinstance(stored, dict) else None for key in SIDES]
    gates = [row.get("gate") if isinstance(row, dict) else None for row in rows]
    if not all(isinstance(g, str) for g in gates):
        return None, f"{RESULT} does not name 2 gate runs."
    try:
        sides = _sides(root, data[BUDGET_FILE], str(gates[0]), str(gates[1]))
        result, attempts = compute(folder.name, data[BUDGET_FILE], *sides)
    except GateError as e:
        return None, f"The comparison is not valid: {e}."
    if stored != result or data[ATTEMPTS_FILE] != attempts:
        return None, f"{RESULT} is not the result of the sealed budget and the gate runs."
    return result, None


def find(root: Path, name: str | None) -> Path | None:
    """The folder of a comparison ID or a path, else the newest comparison folder."""
    return gate.find_in(folder_of(root), name)


def _time(value: float | None) -> str:
    return "unknown" if value is None else f"{value:.3f} s"


def summary(result: dict[str, Any]) -> list[str]:
    """The lines of a comparison: each operation, each limit, each reason and the verdict."""
    lines = [
        f"{key.capitalize()}: {result[key]['gate']}, {result[key]['verdict']}. "
        f"Subject: {result[key]['subject']}"
        for key in SIDES
    ]
    lines += [f"{r['side']}: {r['reason']}. {r['text']}" for r in result["reasons"]]
    for row in result["operations"]:
        lines.append(f"Operation {row['operation']}: {row['verdict']}.")
        for key in SIDES:
            side = row[key]
            bad = [f"{side['results'][r]} {r}" for r in FAILURES if side["results"][r]]
            load = side["load_per_second"]
            lines.append(
                f"  {key}: {side['attempts']} attempts, {side['failures']} failed"
                f"{' (' + ', '.join(bad) + ')' if bad else ''}, {side['retries']} retries, "
                f"{side['failed_calls']} of {side['calls']} backend calls failed, "
                f"load {'unknown' if load is None else f'{load} for each second'}."
            )
        for limit in row["limits"]:
            times = [
                f"{key} {_time(found['seconds']['value'])} (from {_time(found['seconds']['lower'])}"
                f" to {_time(found['seconds']['upper'])})"
                for key in SIDES
                if (found := limit[key]) is not None
            ]
            most = [f"{k} {limit[k]}" for k in MOST if limit[k] is not None]
            lines.append(
                f"  {limit['stage']} p{limit['percentile']}: {limit['verdict']}. "
                f"{', '.join(times) or 'no times'}. Limit: {', '.join(most)}."
            )
        for r in row["reasons"]:
            lines.append(f"  {r['side'] + ': ' if 'side' in r else ''}{r['reason']}. {r['text']}")
    lines.append(f"Comparison verdict: {result['verdict']}. Budget: {result['budget_sha256']}")
    return lines
