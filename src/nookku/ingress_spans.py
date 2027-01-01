"""Ingress spans as a trace source (SPEC.md section 8.12).

An ingress proxy in front of an app can write 1 span for each request to the app: 1 JSON line
with a time, an HTTP status and an outcome. The tester gives the file to `nookku trace --ingress`.
The trace then reads `ingress.jsonl` in the test folder.

A span has no body and no path. Thus a span cannot replace a row of tap.jsonl. The trace gives
the counts, and 2 findings that use only the time and the outcome of a span: `ingress_refused` and
`ingress_without_exchange`. One source of such spans is the App ingress
span of Koodam (contract v1, `docs/app-ingress-spans.md` in Koodam).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .egress_spans import _number, _time
from .record import RecordError, loads

FILE = "ingress.jsonl"
# The versions of the span format that this reader knows. A span with no `v` is version 1.
VERSIONS = (1,)
VERSION = VERSIONS[-1]
# The outcome of a request that the ingress sent to the app.
OK = "ok"


def read(
    path: Path, start: Any, end: Any, turn: Callable[[float], int | None], turns: int
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The kept spans and the counts of ingress.jsonl in a test folder (parse)."""
    try:
        data = path.read_bytes()
    except OSError as e:
        raise RecordError("record_missing", path, f"cannot read it: {e.strerror}") from None
    return parse(data, path, start, end, turn, turns)


def parse(
    data: bytes,
    path: Path,
    start: Any,
    end: Any,
    turn: Callable[[float], int | None],
    turns: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The kept spans of the bytes of an ingress file, each with its line, time, turn, status and
    outcome, and the counts for findings.json.

    A span is kept if it is version 1 and has a valid `time` in the window from `start` to `end`
    (both ends included; a bound that is not a number is open), an integer `status` and a string
    `outcome`. Each other line is counted by its reason. A span with a higher version stops the
    read with a RecordError, because its fields can have a new meaning. `turn` gives the turn of a
    time, and `turns` is the count of the turns of the test."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise RecordError("record_invalid", path, "not UTF-8") from None
    raws = text.split("\n")
    if raws[-1] == "":
        raws.pop()
    ignored: Counter[str] = Counter()
    outcomes: Counter[str] = Counter()
    in_turn = [0] * turns
    kept: list[dict[str, Any]] = []
    rows = no_turn = 0
    for n, raw in enumerate(raws, 1):
        if not raw.strip():
            ignored["blank"] += 1
            continue
        rows += 1
        try:
            span = loads(raw)
        except (ValueError, RecursionError):  # RecursionError: JSON that nests too deep
            span = None
        if not isinstance(span, dict):
            ignored["invalid_json"] += 1
            continue
        v = span.get("v", VERSIONS[0])
        if _number(v) and v > VERSION:
            raise RecordError(
                "record_invalid",
                path,
                f"line {n}: the span has the format version {v}. This nookku reads version "
                f"{VERSION} only (SPEC.md section 8.12). Use a nookku that reads version {v}.",
            )
        ts = _time(span.get("time"))
        status = span.get("status")
        if (
            not (_number(v) and v in VERSIONS)
            or ts is None
            or not isinstance(status, int)
            or isinstance(status, bool)
            or not isinstance(span.get("outcome"), str)
        ):
            ignored["invalid"] += 1
            continue
        if (_number(start) and ts < start) or (_number(end) and ts > end):
            ignored["outside_window"] += 1
            continue
        outcomes[span["outcome"]] += 1
        k = turn(ts)
        if k is not None and 1 <= k <= turns:
            in_turn[k - 1] += 1
        else:
            k = None
            no_turn += 1
        kept.append({"line": n, "ts": ts, "turn": k, "status": status, "outcome": span["outcome"]})
    return kept, {
        "file": FILE,
        "rows": rows,
        "spans": len(kept),
        "outcomes": dict(sorted(outcomes.items())),
        "turns": in_turn,
        "no_turn": no_turn,
        "ignored": dict(ignored),
    }


def findings(
    kept: list[dict[str, Any]], windows: list[tuple[float, float]]
) -> list[dict[str, Any]]:
    """The findings of the kept spans (SPEC.md section 8.12).

    `ingress_refused`: 1 for each span with an `outcome` that is not `ok`.
    `ingress_without_exchange`: 1 for each `ok` span that gets no exchange. `windows` has the
    window of each exchange. In the order of their time, each span takes the free exchange whose
    window holds its time and ends first. This gives the largest count of pairs."""
    free = dict(enumerate(windows))
    alone = set()
    for s in sorted((s for s in kept if s["outcome"] == OK), key=lambda s: s["ts"]):
        holds = [(b, i) for i, (a, b) in free.items() if a <= s["ts"] <= b]
        if holds:
            del free[min(holds)[1]]
        else:
            alone.add(s["line"])
    out = []
    for s in kept:
        if s["outcome"] != OK:
            check = "ingress_refused"
            detail = f"the ingress refused a request: status {s['status']} ({s['outcome']})"
        elif s["line"] in alone:
            check = "ingress_without_exchange"
            why = "no exchange of the test is at its time"
            if s["turn"] is not None:
                why = "each exchange at its time has another request"
            detail = f"a request with the status {s['status']}: {why}"
        else:
            continue
        source = {"file": FILE, "line": s["line"]}
        where = {"harness": "ingress", "session": "", "source": source}
        out.append({"check": check, "turn": s["turn"], "detail": detail, **where})
    return out
