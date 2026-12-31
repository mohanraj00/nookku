"""The required cases of a gate run (SPEC.md section 7.15, "Required cases", #857).

A person writes the list of the cases that a gate must show. The result gives each case a state,
so a deleted test does not disappear with no word. Each rule reads only the sealed records of
the normal subject, and it needs no model.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import nookku.outside_failures as outside_failures
from nookku import gate_evidence, gate_file, gate_variants, gate_write, seal, verdict
from nookku.gate_file import GateError
from nookku.record import json_text

KEY = "cases"
# The copy of the earlier gate file in the gate folder, and its SHA-256 in run.json.
PREVIOUS_FILE = "previous.json"
PREVIOUS = "previous_cases"
PASSED, FAILED, UNOBSERVED, UNCOVERED = "passed", "failed", "unobserved", "uncovered"
STATES = (PASSED, FAILED, UNOBSERVED, UNCOVERED)
NO_REASON = "no reason given"
NO_LIST = "Required cases: unknown. The gate file has no list of required cases."


def previous_problem(cases: dict[str, Any] | None, sha: str | None) -> str | None:
    """Why the earlier list and the SHA-256 of the caller do not go together, or None."""
    named = cases is not None and cases["previous"] is not None
    if named and sha is None:
        return "the gate file names an earlier list. Give its SHA-256 with --previous-cases"
    if sha is not None and not named:
        return "--previous-cases needs the key previous in the cases of the gate file"
    return None


def removed(cases: dict[str, Any], previous: bytes | None, sha: str | None) -> list[dict[str, Any]]:
    """The cases of the earlier gate file that the list does not have, with their reasons. Raise
    GateError if the earlier file is not the file of the caller, or if a reason names no case."""
    if cases["previous"] is None:
        return []
    if previous is None or seal.sha256_of(previous) != sha:
        raise GateError("the earlier gate file of the cases does not have the given SHA-256")
    try:
        old = gate_file.parse_cases(previous)
    except GateError as e:
        raise GateError(f"the earlier gate file of the cases is not valid: {e}") from None
    ids = {case["id"] for case in cases["list"]}
    gone = [case for case in (old["list"] if old else []) if case["id"] not in ids]
    known = {case["id"] for case in gone}
    for name in cases["removed"]:
        if name not in known:
            raise GateError(f"the removed case {json_text(name)} is not a case that was removed")
    return [
        {
            "id": case["id"],
            "text": case["text"],
            "source": case["source"],
            "reason": cases["removed"].get(case["id"], NO_REASON),
        }
        for case in gone
    ]


def read(
    base: Path, cases: dict[str, Any] | None, tests: list[dict[str, Any]], sha: str | None
) -> bytes | None:
    """The bytes of the earlier gate file of the required cases, or None. Read before the run
    makes the gate folder. Raise GateError if the file, a removed case or a link is not valid."""
    problem = previous_problem(cases, sha)
    if problem is not None:
        raise GateError(problem)
    if cases is None:
        return None
    old = None
    if cases["previous"] is not None:
        try:
            old = (base / cases["previous"]).read_bytes()
        except OSError as e:
            raise GateError(f"cannot read the earlier gate file of the cases: {e}") from None
        removed(cases, old, sha)
    scripts: dict[str, bytes | None] = {}
    for test in tests:
        # The test of a script that the run cannot read does not start, and the result says why.
        with contextlib.suppress(OSError):
            scripts[test["name"]] = (base / test["script"]).read_bytes()
    _check_links(cases, scripts)
    return old


def _check_links(cases: dict[str, Any], scripts: dict[str, bytes | None]) -> None:
    """Raise GateError if a link can name 2 messages of its script."""
    for link in (link for case in cases["list"] for link in case["checks"]):
        gate_variants.turn_of(scripts.get(link["test"]), link)


def check_copies(cases: dict[str, Any] | None, inputs: dict[str, dict[str, bytes]]) -> None:
    """Check the links again with the script copies that the tests use, before the first test. A
    file can change after `read`. Raise GateError."""
    if cases is not None:
        _check_links(cases, {name: gate_variants.script_of(held) for name, held in inputs.items()})


def keep(folder: Path, previous: bytes | None) -> None:
    """Write the copy of the earlier gate file, if there is one, into the gate folder."""
    if previous is not None:
        gate_write.replace(folder / PREVIOUS_FILE, previous)


def limits(cases: dict[str, Any] | None, test: str) -> set[str]:
    """The checks of a test that a case with `must_pass` limits."""
    must = [case for case in (cases["list"] if cases else []) if case["must_pass"]]
    return {link["check"] for case in must for link in case["checks"] if link["test"] == test}


def _row(rows: Any, link: dict[str, Any], turn: int) -> Any:
    """The row of a question and its turn in a list of findings.json."""
    for row in rows if isinstance(rows, list) else []:
        same = isinstance(row, dict) and row.get("question") == link["question"]
        if same and row.get("turn") == turn:
            return row
    return None


def _approved(rows: Any, link: dict[str, Any], turn: int) -> tuple[str, str]:
    found = [
        row
        for row in (rows if isinstance(rows, list) else [])
        if isinstance(row, dict)
        and (row.get("action"), row.get("source")) == (link["action"], link["source"])
    ]
    if not found:
        return UNOBSERVED, "The app spec of the test has no approval row of the action."
    turns = found[0].get("turns")
    at = [
        row
        for row in (turns if isinstance(turns, list) else [])
        if isinstance(row, dict) and row.get("turn") == turn
    ]
    if not at:
        return UNOBSERVED, "The app did not do the action in this turn."
    done, without = at[0].get("actions"), at[0].get("without_approval")
    valid = type(done) is int and type(without) is int and 0 <= without <= done
    if len(found) > 1 or len(at) > 1 or not valid:
        return UNOBSERVED, "The approval row of the action is not valid."
    if done == 0:
        return UNOBSERVED, "The app did not do the action in this turn."
    if without:
        return FAILED, "An action of the turn had no approval."
    return PASSED, "Each action of the turn had an approval."


def _seen(link: dict[str, Any], turn: int, report: dict[str, Any]) -> tuple[str, str]:
    """The state of a link and its text, from the findings.json of its test."""
    if link["check"] == verdict.MISMATCH:
        row = _row(report.get("answers"), link, turn)
        if row is None:
            return UNOBSERVED, "The answer key does not check the reply to this question."
        if row.get("result") == "match":
            return PASSED, "The reply matched the answer key."
        return FAILED, "The reply did not match the answer key."
    if link["check"] == gate_file.RETRIEVAL_CHECK:
        row = _row(report.get("retrieval"), link, turn)
        if row is None:
            return UNOBSERVED, "The answer key has no retrieval rule for this question."
        if row.get("result") == "pass":
            return PASSED, "The search gave the expected items."
        return FAILED, "The search did not give the expected items."
    return _approved(report.get("approvals"), link, turn)


def _state(
    link: dict[str, Any],
    turn: int | None,
    test: dict[str, Any] | None,
    proof: dict[str, Any] | None,
    usable: bool,
) -> tuple[str, str, bool]:
    """The state of a link, its text, and if only a cause outside the app left it open. `usable`
    is false if verdict.json is not the computed verdict."""
    if test is None:
        return UNCOVERED, f"The gate file has no test {link['test']}.", False
    if turn is None:
        return UNOBSERVED, "The script of the test does not have the message.", False
    failed = [c["check"] for c in test["checks"] if c["verdict"] == verdict.FAIL]
    blocked = [name for name in failed if name not in gate_variants.LIMIT_CHECKS]
    if blocked:
        text = f"The records of the test cannot be used. Failed check: {blocked[0]}."
        return UNOBSERVED, text, False
    files = (proof or {}).get("files") or {}
    report = gate_evidence.read_json(files.get(verdict.FINDINGS))
    stored = gate_evidence.read_json(files.get(verdict.FILE))
    valid = isinstance(stored, dict) and not stored.get("problems")
    if not usable or not valid or not isinstance(report, dict):
        return UNOBSERVED, "The records of the test cannot be used.", False
    if test["verdict"] == outside_failures.INCONCLUSIVE:
        return UNOBSERVED, "The test is inconclusive. Run the gate again.", True
    return (*_seen(link, turn, report), False)


def _of_links(states: list[str]) -> str:
    """The state of a case: the first of these states that a link has, else `passed`."""
    if not states:
        return UNCOVERED
    return next((s for s in (FAILED, UNCOVERED, UNOBSERVED) if s in states), PASSED)


def add(
    result: dict[str, Any],
    cases: dict[str, Any] | None,
    previous: bytes | None,
    ledger: dict[str, Any],
    inputs: dict[str, dict[str, bytes]],
    evidence: dict[str, dict[str, Any]],
    unusable: set[str],
) -> None:
    """Add the state of each case to the result of the normal subject. A case with `must_pass`
    that is not `passed` changes the verdict. `unusable` names each test whose verdict.json is
    not the computed verdict. Raise GateError if run.json and the list do not agree."""
    sha = ledger.get(PREVIOUS)
    if (sha is not None and not isinstance(sha, str)) or previous_problem(cases, sha):
        raise GateError(f"{PREVIOUS} of run.json does not agree with the cases of the gate file")
    if cases is None:
        # Only a gate file with the key "cases" gets the key in the result (#857).
        return
    gone = removed(cases, previous, sha)
    tests = {test["name"]: test for test in result["tests"]}
    out, waiting = [], False
    for case in cases["list"]:
        links, only_outside = [], True
        for link in case["checks"]:
            test = tests.get(link["test"])
            script = gate_variants.script_of(inputs.get(link["test"], {}))
            turn = gate_variants.turn_of(script, link) if test else link["turn"]
            proof = evidence.get(str(test["test"])) if test else None
            state, text, outside = _state(link, turn, test, proof, link["test"] not in unusable)
            only_outside = only_outside and (outside or state == PASSED)
            links.append({**link, "turn": turn, "state": state, "text": text})
        state = _of_links([link["state"] for link in links])
        out.append(
            {
                "id": case["id"],
                "text": case["text"],
                "source": case["source"],
                "must_pass": case["must_pass"],
                "state": state,
                "checks": links,
            }
        )
        if case["must_pass"] and state != PASSED:
            if links and only_outside:
                waiting = True
            else:
                result["problems"].append(f"The required case {case['id']} is {state}.")
    if result["problems"]:
        result["verdict"] = verdict.FAIL
    elif waiting and result["verdict"] == verdict.PASS:
        result["verdict"] = outside_failures.INCONCLUSIVE
    result[KEY] = {
        "previous_sha256": sha if cases["previous"] is not None else None,
        "list": out,
        "removed": gone,
    }


def summary(report: dict[str, Any]) -> list[str]:
    """The lines of the cases of a gate result, for `nookku gate`. It gives no percentage."""
    if KEY not in report:
        return [NO_LIST]
    cases = report[KEY]["list"]
    counts = [f"{s} {sum(c['state'] == s for c in cases)}" for s in STATES]
    lines = [f"Required cases: {', '.join(counts)}."]
    for case in cases:
        if case["state"] != PASSED:
            open_links = [link for link in case["checks"] if link["state"] != PASSED]
            why = " ".join(f"{link['test']}: {link['text']}" for link in open_links)
            must = " It must pass." if case["must_pass"] else ""
            why = why or "No test shows it."
            lines.append(f"Case {case['id']} ({case['text']}): {case['state']}.{must} {why}")
    for case in report[KEY]["removed"]:
        lines.append(f"Removed case {case['id']} ({case['text']}): {case['reason']}")
    return lines
