"""The summary of what a gate result covers (SPEC.md section 7.15, "What a result covers", #855).
It changes no verdict, and it is only in the text output. `gate.compute` gives it the bytes that
it used for the result, so this module reads no file."""

from __future__ import annotations

from collections import Counter
from typing import Any

from nookku import (
    gate_cases,
    gate_evidence,
    gate_file,
    gate_variants,
    issues,
    no_source,
    script,
    verdict,
)
from nookku.trace import CHECKS

HEAD = "What this result covers:"
MOST_NAMES = 8


def named(count: int, names: list[str]) -> str:
    """The count, and at most MOST_NAMES of the names."""
    if not names:
        return f"{count}."
    more = len(names) - MOST_NAMES
    shown = ", ".join(names[:MOST_NAMES]) + (f" and {more} more" if more > 0 else "")
    return f"{count} ({shown})."


def _links(result: dict[str, Any]) -> list[dict[str, Any]]:
    """The links of the required cases that must pass, each one time."""
    cases = (result.get(gate_cases.KEY) or {}).get("list", [])
    out: list[dict[str, Any]] = []
    for link in (link for case in cases if case["must_pass"] for link in case["checks"]):
        if link not in out:
            out.append(link)
    return out


def _of_link(link: dict[str, Any], report: dict[str, Any]) -> int:
    """The count of the findings that a failed link limits."""
    if link["state"] != gate_cases.FAILED:
        return 0
    if link["check"] in (verdict.MISMATCH, gate_file.RETRIEVAL_CHECK):
        return 1
    # The link failed, so its action has 1 valid row with this turn (gate_cases).
    rows = [
        turn
        for row in report["approvals"]
        if (row["action"], row["source"]) == (link["action"], link["source"])
        for turn in row["turns"]
        if turn["turn"] == link["turn"]
    ]
    return int(rows[0]["without_approval"])


def _graded(report: dict[str, Any]) -> set[int]:
    """The turns that an answer key checked."""
    lists = [report.get(key) for key in ("answers", "retrieval")]
    rows = [row for found in lists if isinstance(found, list) for row in found]
    turns = [row.get("turn") for row in rows if isinstance(row, dict)]
    return {turn for turn in turns if type(turn) is int}


def lines(
    declared: list[dict[str, Any]],
    totals: list[dict[str, Any]],
    result: dict[str, Any],
    inputs: dict[str, dict[str, bytes]],
    evidence: dict[str, dict[str, Any]],
    unusable: set[str],
) -> list[str]:
    """The lines of the summary. `unusable` names each test that gives no count."""
    ran = {test["name"]: test["test"] for test in result["tests"] if test["test"] is not None}
    limited: Counter[str] = Counter()
    unlimited: Counter[str] = Counter()
    unknown: list[str] = []
    empty: list[str] = []
    links = _links(result)
    graded = turns = 0
    recorded = sum(
        test["name"] in ran and test["replay"] is not None and test["replay"]["recorded"]
        for test in declared
    )
    usable = [test for test in declared if test["name"] not in unusable]
    for test in usable:
        name = test["name"]
        files = evidence[ran[name]]["files"]
        read = gate_evidence.read_json(files[verdict.FINDINGS])
        report = read if isinstance(read, dict) else {}
        stored = gate_evidence.read_json(files[verdict.FILE])
        limits = {*stored["limits"], *test["limits"]}
        limits |= {total["check"] for total in totals if name in total["tests"]}
        limited.update(limits)
        own = [link for link in links if link["test"] == name]
        for row in stored["classes"]:
            check = row["check"]
            if check in limits:
                continue
            if row["count"] is None:
                unknown.append(f"{check} in {name}")
                continue
            known = sum(_of_link(link, report) for link in own if link["check"] == check)
            unlimited[check] += row["count"] - known
        listed = report.get(no_source.KEY)
        found = listed if isinstance(listed, list) else []
        empty += [
            f"{check} in {name}" for check in found if isinstance(check, str) and check in limits
        ]
        # A test that gives a count ran with this script, so the script is valid.
        messages = len(script.inputs(gate_variants.script_of(inputs[name]) or b""))
        turns += messages
        graded += len(_graded(report) & set(range(1, messages + 1)))
    names = [
        check if count == len(usable) else f"{check} in {count} of {len(usable)} tests"
        for check in (*CHECKS, *issues.CLASSES)
        if (count := limited[check])
    ]
    must = {link["check"] for link in links} - limited.keys()
    names += [f"{check} in required cases only" for check in CHECKS if check in must]
    counts = {check: unlimited[check] for check in CHECKS if unlimited[check]}
    found = [c if len(counts) == 1 else f"{c}: {n}" for c, n in counts.items()]
    out = [
        HEAD,
        f"Tests that ran: {len(ran) - recorded} live, {recorded} recorded.",
        f"Checks with a limit: {named(len(names), names)}",
        f"Findings with no limit: {named(sum(counts.values()), found)}",
        f"Graded turns: {graded} of {turns}.",
        f"Limits on a check with no source: {named(len(empty), empty)}",
    ]
    if unknown:
        out[3] += f" No valid count: {named(len(unknown), unknown)}"
    if unusable:
        missing = [test["name"] for test in declared if test["name"] in unusable]
        out.append(f"Tests not in these counts: {named(len(missing), missing)}")
    return out
