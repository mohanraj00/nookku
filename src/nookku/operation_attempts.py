"""The attempts of an operation and their statistics (SPEC.md section 7.25, #872).

An attempt is one message of the script in one run of the test. Each message gives one attempt,
also if the entry did not get it. This module reads no file.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from typing import Any

from nookku import script
from nookku.record import loads
from nookku.structured_input import text_of

CORRECT, WRONG, UNCHECKED = "correct", "wrong", "unchecked"
TIMEOUT, REFUSED, FAILED_STREAM = "timeout", "refused", "failed_stream"
ABORTED, ERROR, MISSING = "aborted", "error", "missing"
# Each result of an attempt. Only `correct` and `unchecked` are not failures.
RESULTS = (
    CORRECT,
    WRONG,
    UNCHECKED,
    TIMEOUT,
    REFUSED,
    FAILED_STREAM,
    ABORTED,
    ERROR,
    MISSING,
)
FAILURES = tuple(r for r in RESULTS if r not in (CORRECT, UNCHECKED))
# The stages of an attempt: the first part of a streamed reply, the backend calls of the turn (the
# sum of their times), and the full reply.
FIRST_PART, BACKEND, REPLY = "first_part", "backend", "reply"
STAGES = (FIRST_PART, BACKEND, REPLY)
PERCENTILES = (50, 95, 99)
# The error text of the tap for an agent that gives no full answer before the agent timeout.
LATE = re.compile(r"the agent (?:sent no|printed) .* in [0-9.e+]+ s")


def _seconds(value: Any) -> float | None:
    """A time of a record. A negative time, for example after a change of the clock, is unknown:
    it must not count as fast."""
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        return None
    return round(float(value), 6)


def _rows(data: bytes, file: str, kind: str) -> list[dict[str, Any]]:
    """The rows of one type of a record. Raise ValueError if a line is not a JSON object."""
    rows = []
    for line in data.decode("utf-8").split("\n"):
        if line.strip():
            row = loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"a line of {file} is not a JSON object")
            if row.get("type") == kind:
                rows.append(row)
    return rows


def _times(row: dict[str, Any]) -> tuple[float | None, float | None]:
    """The start and the end of an exchange. The reply of a second message can come before its
    row, at `replied` (SPEC.md section 2.1)."""
    return _seconds(row.get("started")), _seconds(row.get("replied", row.get("ts")))


def _result(row: dict[str, Any], answer: str | None) -> str:
    """The result of an attempt with an exchange. `answer` is the result of the answer key."""
    status = row.get("status")
    if isinstance(row.get("reply"), str):
        return {"match": CORRECT, "mismatch": WRONG}.get(answer or "", UNCHECKED)
    if LATE.match(str(row.get("error"))):
        return TIMEOUT
    if not isinstance(status, int):
        return ABORTED
    if 200 <= status < 300:
        return FAILED_STREAM
    return REFUSED if 400 <= status < 500 else ERROR


def _calls(rows: list[dict[str, Any]], start: float, end: float) -> dict[str, Any]:
    """The backend calls that started in the window of a turn: their time, count and failures. A
    call failed with no status, an error, or a status of 500 or more. Thus a stream that stopped
    after the status 200 is a failed call."""
    seconds, count, failed = 0.0, 0, 0
    for row in rows:
        began, ended = _seconds(row.get("started")), _seconds(row.get("ts"))
        if began is None or ended is None or ended < began:
            raise ValueError("a call of backend.jsonl has no valid time")
        if start <= began <= end:
            count += 1
            seconds += ended - began
            status = row.get("status")
            good = isinstance(status, int) and status < 500 and row.get("error") is None
            failed += not good
    return {BACKEND: _seconds(seconds), "calls": count, "failed_calls": failed}


def read(
    messages: bytes, tap: bytes | None, findings: bytes | None, backend: bytes | None
) -> tuple[list[dict[str, Any]], tuple[int, float] | None]:
    """The attempt of each message of a script, and the count and the seconds of its load: the
    exchanges, and the time from the first start to the last end. Raise ValueError if the
    records do not agree with the script.

    The exchanges keep the order of the messages. A message with no exchange of the same text at
    its place is missing."""
    texts = [text_of(m) for m in script.inputs(messages)]
    rows = [] if tap is None else _rows(tap, "tap.jsonl", "exchange")
    calls = None if backend is None else _rows(backend, "backend.jsonl", "call")
    report = None if findings is None else loads(findings.decode("utf-8"))
    given = report.get("answers") if isinstance(report, dict) else None
    answers = {
        a["turn"]: a.get("result")
        for a in (given if isinstance(given, list) else [])
        if isinstance(a, dict) and type(a.get("turn")) is int
    }
    out = []
    turn = 0
    for n, text in enumerate(texts, 1):
        attempt: dict[str, Any] = {"message": n, "turn": None, "result": MISSING}
        attempt |= {stage: None for stage in STAGES} | {"calls": 0, "failed_calls": 0}
        if turn < len(rows) and rows[turn].get("input") == text:
            row = rows[turn]
            turn += 1
            start, end = _times(row)
            attempt |= {
                "turn": turn,
                "result": _result(row, answers.get(turn)),
                FIRST_PART: _seconds(row.get("first_part_seconds")),
                REPLY: None if start is None or end is None else _seconds(end - start),
            }
            if calls is not None and start is not None and end is not None:
                attempt |= _calls(calls, start, end)
        out.append(attempt)
    if turn != len(rows):
        raise ValueError(f"exchange {turn + 1} of tap.jsonl is not a message of the script")
    times = [_times(r) for r in rows]
    starts = [s for s, _ in times if s is not None]
    ends = [e for _, e in times if e is not None]
    if not rows or len(starts) != len(rows) or len(ends) != len(rows):
        return out, None
    return out, (len(rows), max(ends) - min(starts))


def ranks(n: int, percentile: int, confidence: float) -> tuple[int | None, int | None]:
    """The ranks of the lower and the upper confidence bound of a percentile in n sorted values,
    from 1. Each bound is one-sided, and None if n is too small for it.

    B(k) is the chance that k or fewer of n independent attempts are below the percentile: the
    binomial distribution with n and percentile / 100. The upper rank is the smallest r with
    B(r - 1) >= confidence, and the lower rank is the largest r with B(r - 1) <= 1 - confidence."""
    p = percentile / 100
    low: int | None = None
    chance = 0.0
    for rank in range(1, n + 1):
        k = rank - 1
        chance += math.exp(
            math.lgamma(n + 1)
            - math.lgamma(k + 1)
            - math.lgamma(n - k + 1)
            + k * math.log(p)
            + (n - k) * math.log(1 - p)
        )
        # The rounding removes the last digits, in which 2 platforms can differ.
        if round(chance, 9) <= round(1 - confidence, 9):
            low = rank
        if round(chance, 9) >= round(confidence, 9):
            return low, rank
    return low, None


def nearest(n: int, percentile: int) -> int:
    """The nearest rank of a percentile in n sorted values, from 1."""
    return max(1, -(-n * percentile // 100))


def table(attempts: list[dict[str, Any]], confidence: float) -> list[dict[str, Any]]:
    """One row for each stage and each result with a measured time: `n` and each percentile. A
    percentile is None if n is too small for its upper bound."""
    out = []
    for stage in STAGES:
        for result in RESULTS:
            values = sorted(
                a[stage] for a in attempts if a["result"] == result and a[stage] is not None
            )
            if not values:
                continue
            n = len(values)
            row: dict[str, Any] = {"stage": stage, "result": result, "n": n}
            for q in PERCENTILES:
                supported = ranks(n, q, confidence)[1] is not None
                row[f"p{q}"] = values[nearest(n, q) - 1] if supported else None
            out.append(row)
    return out


def bounds(
    attempts: list[dict[str, Any]], stage: str, percentile: int, confidence: float, failed: float
) -> tuple[dict[str, int | None], dict[str, float | None]]:
    """The rank and the time of the lower bound, the value and the upper bound of a percentile
    over all attempts. A failed attempt has the time `failed`. None is a bound that the count of
    attempts does not support. Each attempt that did not fail must have a time of the stage."""
    values = sorted(failed if a["result"] in FAILURES else a[stage] for a in attempts)
    n = len(values)
    low, high = ranks(n, percentile, confidence)
    at = {"lower": low, "value": nearest(n, percentile) if n else None, "upper": high}
    return at, {key: None if r is None else values[r - 1] for key, r in at.items()}


def load(windows: Iterable[tuple[int, float] | None]) -> float | None:
    """The exchanges for each second, over the runs of an operation. None if a time is unknown."""
    rows = list(windows)
    known = [w for w in rows if w is not None]
    seconds = math.fsum(w[1] for w in known)
    if not known or len(known) != len(rows) or seconds <= 0:
        return None
    return round(sum(w[0] for w in known) / seconds, 3)
