"""The fault variants of a gate run (SPEC.md section 7.15, "Fault variants", #859).

A fault variant is an entry of the app with a planted fault. The gate passes only if each
variant gives its declared finding. No error, time limit or failed start is such a finding.
Each rule reads only records that a seal covers, and it needs no model.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import nookku.outside_failures as outside_failures
from nookku import entry_exit, gate_evidence, script, verdict
from nookku.bridge_script import Limit
from nookku.gate_file import GateError, subject_problem
from nookku.record import json_text, loads

KEY = "variants"
NORMAL = "normal_verdict"
TRACE = "trace.jsonl"
FOUND, MISSED, WRONG = "found", "missed", "wrong_finding"
NOT_STARTED, ERROR, TIMEOUT = "not_started", "run_error", "timeout"
OUTSIDE = "outside_failure"
# The checks of a test whose failure is a finding of the gate, and not an error of the run.
LIMIT_CHECKS = ("verdict", "limits")
# The finding classes of a failed call (SPEC.md section 7.15, "A failed call").
FAILED_CALLS = (
    "tool_error",
    "command_failed",
    "span_error",
    "database_error",
    "model_error",
    "egress_denied",
    "questions_lost",
)
REFUSED_STATUS = (401, 403)
# The result and the text of each reason.
REASONS = {
    "normal_not_passed": (NOT_STARTED, "The normal subject did not pass, so this did not run."),
    "question_absent": (MISSED, "The script does not ask the question of the variant."),
    "question_not_checked": (MISSED, "The answer key of the test does not check the question."),
    "time_limit": (TIMEOUT, "The time limit of {seconds} seconds ended the variant."),
    "start_failed": (NOT_STARTED, "No test of the variant started."),
    "test_not_run": (ERROR, "A test of the variant did not run."),
    "record_not_valid": (ERROR, "A record of the variant cannot be used."),
    "no_reply": (ERROR, "A message got no reply, so the finding can come from an error."),
    "entry_end_unknown": (ERROR, "The record does not tell how the entry of the variant ended."),
    "entry_failed": (ERROR, "The entry failed at its end, and not in the normal test."),
    OUTSIDE: (ERROR, "A cause outside the app made a call fail. Run the gate again."),
    "failed_call": (ERROR, "A call failed before the wrong answer, and not in the normal test."),
    "zero_limit": (
        FOUND,
        "The normal answer of turn {turn} matched the key, and the answer of the variant did not. "
        "The limit is 0, so no other test can make the gate pass.",
    ),
    "other_finding": (WRONG, "The gate failed, but not with the declared finding."),
    "no_finding": (MISSED, "Each check passed with the variant."),
}  # fmt: skip


def digests(variants: list[dict[str, Any]], given: dict[str, str], subject: str) -> dict[str, str]:
    """The digest of each variant from the caller. Raise GateError."""
    names = [v["name"] for v in variants]
    for name, digest in given.items():
        if name not in names:
            raise GateError(f"the gate file has no variant {json_text(name)}")
        problem = subject_problem(digest)
        if problem is not None:
            raise GateError(f"the variant {name}: {problem.replace('subject', 'digest')}")
        if digest == subject:
            raise GateError(f"the digest of the variant {name} is the subject")
    missing = [name for name in names if name not in given]
    if missing:
        raise GateError(f"give the digest of each variant: --variant {missing[0]}=DIGEST")
    return {name: given[name] for name in names}


def turn_of(body: bytes | None, link: dict[str, Any]) -> int | None:
    """The number of the message of a link in the bytes of its script, or None if the script
    does not have it. Raise GateError if the link can name 2 messages."""
    try:
        messages = script.parse(body or b"")[0]
    except script.ScriptError:
        return None
    # The question of a structured input is its canonical text (SPEC.md section 6). The answer key
    # checks the input type of the turn, so `answer` gives None for a text of the same bytes.
    turns = [n for n, said in enumerate(messages, 1) if said == link["question"]]
    if link["turn"] is not None:
        return link["turn"] if link["turn"] in turns else None
    if len(turns) > 1:
        raise GateError(
            f"the script of the test {link['test']} has the question of a variant {len(turns)} "
            "times. Give the turn"
        )
    return turns[0] if turns else None


def script_of(inputs: dict[str, bytes]) -> bytes | None:
    return next((inputs[name] for name in script.COPIES.values() if name in inputs), None)


def _files(proof: dict[str, Any] | None) -> dict[str, bytes | None]:
    return (proof or {}).get("files") or {}


def _report(proof: dict[str, Any] | None) -> dict[str, Any]:
    found = gate_evidence.read_json(_files(proof).get(verdict.FINDINGS))
    return found if isinstance(found, dict) else {}


def _answers(proof: dict[str, Any] | None) -> list[dict[str, Any]]:
    rows = _report(proof).get("answers")
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def answer(proof: dict[str, Any] | None, link: dict[str, Any], turn: int) -> str | None:
    """`match` or `mismatch` for the turn of a link in findings.json, or None if the answer key
    did not check the turn. The caller first shows that the record can be used."""
    for row in _answers(proof):
        if row.get("turn") == turn and row.get("question") == link["question"]:
            return str(row.get("result"))
    return None


def gap(link: dict[str, Any], turn: int | None, normal: dict[str, Any] | None) -> str | None:
    """Why no run of the variant can give the finding of its link, or None."""
    if turn is None:
        return "question_absent"
    return "question_not_checked" if answer(normal, link, turn) is None else None


def not_run(
    variants: list[dict[str, Any]],
    normal: dict[str, Any],
    inputs: dict[str, dict[str, bytes]],
    rows: list[dict[str, Any]],
    evidence: dict[str, dict[str, Any]],
) -> dict[str, bool]:
    """For each variant, True if it must not run: the normal subject did not pass, or no run can
    give the declared finding."""
    ids = {row["name"]: str(row["test"]) for row in rows}
    out = {}
    for variant in variants:
        link = variant["expect"]
        turn = turn_of(script_of(inputs.get(link["test"], {})), link)
        base = evidence.get(ids[link["test"]])
        passed = normal[NORMAL] == verdict.PASS
        out[variant["name"]] = not passed or gap(link, turn, base) is not None
    return out


def run(
    variants: list[dict[str, Any]],
    given: dict[str, str],
    skipped: dict[str, bool],
    execute: Callable[[dict[str, Any], str, Limit], tuple[dict[str, Any], list[str]]],
    lines: list[str],
) -> list[dict[str, Any]]:
    """Run the tests of each variant and give the rows of the ledger. A variant with True in
    `skipped` does not run. `execute` runs one test of a variant until the limit."""
    rows = []
    for variant in variants:
        name = variant["name"]
        row: dict[str, Any] = {"name": name, "digest": given[name], "timeout": None, "tests": []}
        rows.append(row)
        if skipped[name]:
            continue
        limit = Limit(variant["timeout_seconds"])
        for test in variant["tests"]:
            if not limit.expired():
                done, out = execute(variant, test, limit)
                row["tests"].append(done)
                lines += out
            if limit.fired:
                row["timeout"] = test
                break
    return rows


def ledger_rows(ledger: dict[str, Any]) -> list[dict[str, Any]]:
    """The test rows of all variants of a ledger."""
    found = ledger.get(KEY)
    variants = [v for v in found if isinstance(v, dict)] if isinstance(found, list) else []
    lists = [v["tests"] for v in variants if isinstance(v.get("tests"), list)]
    return [row for rows in lists for row in rows if isinstance(row, dict)]


def _failed_calls(proof: dict[str, Any] | None, turn: int) -> set[tuple[str, int | None]]:
    """The kind and the turn of each failed call of a test, up to a turn."""

    def counts(at: Any) -> bool:
        return at is None or (isinstance(at, int) and at <= turn)

    found = {
        (f["check"], f["turn"])
        for f in _report(proof).get("findings") or []
        if f["check"] in FAILED_CALLS and counts(f["turn"])
    }
    for line in (_files(proof).get(TRACE) or b"").decode("utf-8").split("\n"):
        if not line.strip():
            continue
        item = loads(line)
        model = item["harness"] in outside_failures.MODEL_APIS and item["role"] == "assistant"
        if not (item["kind"] == "http" or model) or outside_failures.reason_of(item) is not None:
            continue
        status = item["exit_code"] or 0
        failed = item["error"] is not None or status in REFUSED_STATUS or status >= 500
        if failed and counts(item["turn"]):
            found.add((f"{item['harness']} {status}", item["turn"]))
    return found


class _Run:
    """One test of a variant with its evidence and its checks."""

    def __init__(
        self,
        row: dict[str, Any],
        normal: dict[str, Any],
        evidence: dict[str, dict[str, Any]],
        judged: tuple[dict[str, Any], bool],
    ) -> None:
        self.row, self.normal = row, normal
        self.proof = evidence.get(str(row.get("test")))
        self.base = evidence.get(str(normal.get("test")))
        self.result, self.counted = judged
        self.failed = [c["check"] for c in self.result["checks"] if c["verdict"] == verdict.FAIL]

    def problem_of_record(self) -> bool:
        stored = gate_evidence.read_json(_files(self.proof).get(verdict.FILE))
        clean = isinstance(stored, dict) and stored.get("problems") == []
        other = [c for c in self.failed if c not in LIMIT_CHECKS]
        return bool(other) or not self.counted or not clean

    def trace_problem(self, normal: bool = False) -> bool:
        """True if the trace of this test, or with `normal` the trace of the normal test, is not
        the pinned file. A test that did not run has no trace."""
        row, proof = (self.normal, self.base) if normal else (self.row, self.proof)
        pinned = row.get("files") if isinstance(row.get("files"), dict) else {}
        copy = (proof or {}).get("copy") or {}
        return gate_evidence.pin_problem(TRACE, pinned or {}, copy, _files(proof)) is not None

    def ends(self) -> tuple[dict[str, Any] | None, dict[str, Any] | None, bool]:
        """How the entry ended here and in the normal test, and if it failed here."""
        mine, base = (
            gate_evidence.read_json(_files(p).get(verdict.MANIFEST)) or {}
            for p in (self.proof, self.base)
        )
        return entry_exit.known(mine), entry_exit.known(base), bool(entry_exit.failure(mine))


def _reason(
    variant: dict[str, Any], turn: int, timeout: Any, runs: list[_Run], stored: list[Any]
) -> str:
    """The first row of the table of SPEC.md section 7.15 from row 4 on that applies."""
    if timeout is not None:
        return "time_limit"
    if not any(run.row.get("test") for run in runs):
        return "start_failed"
    names = [run.row.get("name") for run in runs]
    if names != variant["tests"] or len(stored) != len(runs):
        return "test_not_run"
    if any(run.row.get("test") is None for run in runs):
        return "test_not_run"
    if any("evidence" in run.failed or run.trace_problem() for run in runs):
        return "record_not_valid"
    if any("turns" in run.failed for run in runs):
        return "no_reply"
    if any(run.problem_of_record() for run in runs):
        return "record_not_valid"
    ends = [run.ends() for run in runs]
    if any(mine is None for mine, _, _ in ends):
        return "entry_end_unknown"
    if any(failed and mine != base for mine, base, failed in ends):
        return "entry_failed"
    if any(run.result["verdict"] == outside_failures.INCONCLUSIVE for run in runs):
        return OUTSIDE
    link = variant["expect"]
    linked = next(run for run in runs if run.row["name"] == link["test"])
    if answer(linked.proof, link, turn) == "mismatch":
        if linked.trace_problem(normal=True):
            return "record_not_valid"
        more = _failed_calls(linked.proof, turn) - _failed_calls(linked.base, turn)
        return "failed_call" if more else "zero_limit"
    return "other_finding" if any(run.failed for run in runs) else "no_finding"


def add(
    result: dict[str, Any],
    declared: list[dict[str, Any]],
    variants: list[dict[str, Any]],
    inputs: dict[str, dict[str, bytes]],
    ledger: dict[str, Any],
    evidence: dict[str, dict[str, Any]],
    judge: Callable[[dict[str, Any], dict[str, Any]], tuple[dict[str, Any], bool]],
) -> None:
    """Add the result of each variant to the result of the normal subject, and give the gate its
    verdict (SPEC.md section 7.15). `judge` gives the object of a test and if its counts can be
    used."""
    result[NORMAL] = result["verdict"]
    passed = result["verdict"] == verdict.PASS
    rows = ledger.get(KEY)
    rows = rows if isinstance(rows, list) else []
    normal = {r.get("name"): r for r in ledger.get("tests") or [] if isinstance(r, dict)}
    checked = {
        name: len(_answers(evidence.get(str(row.get("test"))))) for name, row in normal.items()
    }
    tests = {test["name"]: test for test in declared}
    out, waiting = [], False
    for n, variant in enumerate(variants):
        row = rows[n] if len(rows) == len(variants) and isinstance(rows[n], dict) else {}
        digest = row.get("digest")
        valid = (
            row.get("name") == variant["name"]
            and isinstance(digest, str)
            and subject_problem(digest) is None
            and digest != ledger.get("subject")
        )
        if not valid and passed:
            text = f"run.json has no valid object for the variant {variant['name']}."
            result["problems"].append(text)
        link = variant["expect"]
        turn = turn_of(script_of(inputs.get(link["test"], {})), link)
        stored = row.get("tests") if isinstance(row.get("tests"), list) else []
        runs = [
            _Run(
                r,
                normal.get(r["name"], {}),
                evidence,
                judge({**tests[r["name"]], "entry": variant["entry"]}, r),
            )
            for r in stored or []
            if isinstance(r, dict) and r.get("name") in variant["tests"]
        ]
        base = evidence.get(str(normal.get(link["test"], {}).get("test")))
        if not passed:
            reason = "normal_not_passed"
        else:
            lost = gap(link, turn, base)
            reason = lost or _reason(variant, turn or 0, row.get("timeout"), runs, stored or [])
        kind, text = REASONS[reason]
        found = {r.row["name"]: r.row.get("test") for r in runs}
        names = [r.result for r in runs]
        view: dict[str, Any] = {
            "name": variant["name"],
            "entry": variant["entry"],
            "digest": digest if valid else None,
            "expect": {**link, "turn": turn},
            "result": kind,
            "reason": reason,
            "text": text.format(turn=turn, seconds=variant["timeout_seconds"])
            + _scope(variant, len(declared), kind, reason),
            "tests": [{"name": name, "test": found.get(name)} for name in variant["tests"]],
            "tests_total": len(declared),
            "questions": sum(checked.get(t, 0) for t in variant["tests"]) if passed else None,
            "questions_total": sum(checked.values()) if passed else None,
            "failed": [{"test": r.result["name"], "check": c} for r in runs for c in r.failed],
        }
        open_calls = outside_failures.waiting(names)
        if open_calls:
            view[outside_failures.KEY] = open_calls
        out.append(view)
        if passed and reason == OUTSIDE:
            waiting = True
        elif passed and kind != FOUND:
            result["problems"].append(f"The variant {variant['name']} is {kind}: {reason}.")
    if passed and result["problems"]:
        result["verdict"] = verdict.FAIL
    elif waiting:
        result["verdict"] = outside_failures.INCONCLUSIVE
    result[KEY] = out


def _scope(variant: dict[str, Any], total: int, kind: str, reason: str) -> str:
    """What the result says about the tests that the variant did not run."""
    left = total - len(variant["tests"])
    if reason in ("question_absent", "question_not_checked"):
        return " The variant did not run."
    if not left or kind not in (FOUND, MISSED, WRONG):
        return ""
    count = f"The variant ran {len(variant['tests'])} of {total} tests."
    if kind == FOUND:
        return f" {count}"
    return f" {count} The result says nothing about the other tests."


def summary(report: dict[str, Any]) -> list[str]:
    """The lines of the variants of a gate result, for `nookku gate`."""
    if KEY not in report:
        return []
    lines = [f"Normal subject: {report[NORMAL]}."]
    for v in report[KEY]:
        failed = ", ".join(f"{f['test']} {f['check']}" for f in v["failed"])
        more = f" Failed checks: {failed}." if failed else ""
        lines.append(f"Variant {v['name']}: {v['result']}. {v['text']}{more}")
    return lines


def subject_is_variant(subject: str, results: list[dict[str, Any] | None]) -> str | None:
    """Why a release cannot have the subject, or None: it is the digest of a fault variant of
    one of the gate results (SPEC.md section 7.20)."""
    for result in results:
        for v in (result or {}).get(KEY, []):
            if v["digest"] == subject:
                return f"the subject of the release is the fault variant {v['name']}"
    return None
