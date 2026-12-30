"""The audit of SPEC.md section 3: compare the relay record with the tap record."""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any

from nookku.record import (
    AttachmentFileError,
    BlockedCall,
    Exchange,
    ModelSession,
    RecordError,
    Turn,
    Unparsed,
    attachment_path,
    read_attachment,
    read_relay,
    read_tap,
)
from nookku.structured_input import Input, StructuredInput, text_of


CHECKS = [
    "altered_input",
    "injected_input",
    "duplicate_send",
    "out_of_order",
    "not_delivered",
    "altered_reply",
    "unshown_reply",
    "altered_attachment",
    "missing_attachment",
    "extra_attachment",
    "missing_attachment_file",
    "altered_attachment_file",
    "script_mismatch",
]
EXCERPT = 24


@dataclass
class Finding:
    kind: str
    relay_line: int | None
    tap_line: int | None
    evidence: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "class": self.kind,
            "relay_line": self.relay_line,
            "tap_line": self.tap_line,
            "evidence": self.evidence,
        }


@dataclass
class Report:
    exit: int
    turns: int = 0
    exchanges: int = 0
    blocked_calls: int = 0
    model_sessions: int = 0
    breaks: list[Finding] = field(default_factory=list)
    notes: list[Finding] = field(default_factory=list)
    errors: list[dict[str, str]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "v": "0.2",
            "exit": self.exit,
            "turns": self.turns,
            "exchanges": self.exchanges,
            "blocked_calls": self.blocked_calls,
            "model_sessions": self.model_sessions,
            "breaks": [b.as_dict() for b in self.breaks],
            "notes": [n.as_dict() for n in self.notes],
            "errors": self.errors,
            "skipped": self.skipped,
        }


def difference(expected: str, actual: str) -> dict[str, Any]:
    """Locate the first character where two texts differ, with an excerpt of each side."""
    i = next(
        (k for k, (a, b) in enumerate(zip(expected, actual, strict=False)) if a != b),
        min(len(expected), len(actual)),
    )
    start = max(0, i - EXCERPT // 2)
    return {
        "first_difference": i,
        "expected": expected[start : start + EXCERPT],
        "actual": actual[start : start + EXCERPT],
        "expected_length": len(expected),
        "actual_length": len(actual),
    }


def _said_key(turn: Turn) -> tuple[str, bool]:
    return turn.said, turn.structured_input


def _input_key(exchange: Exchange) -> tuple[str, bool]:
    return exchange.input, exchange.structured_input


def _input_difference(expected: tuple[str, bool], actual: tuple[str, bool]) -> dict[str, Any]:
    if expected[1] == actual[1]:
        return difference(expected[0], actual[0])
    evidence: dict[str, Any] = {
        "expected_type": "structured" if expected[1] else "text",
        "actual_type": "structured" if actual[1] else "text",
    }
    if expected[0] != actual[0]:
        evidence.update(difference(expected[0], actual[0]))
    return evidence


def _anchors(turns: list[Turn], exchanges: list[Exchange]) -> list[tuple[int, int]]:
    """Return index pairs of a longest common subsequence, built in file order (SPEC 3.2 step 1)."""
    n, m = len(turns), len(exchanges)
    longest = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            if _said_key(turns[i]) == _input_key(exchanges[j]):
                longest[i][j] = 1 + longest[i + 1][j + 1]
            else:
                longest[i][j] = max(longest[i + 1][j], longest[i][j + 1])
    pairs, i, j = [], 0, 0
    while i < n and j < m:
        if (
            _said_key(turns[i]) == _input_key(exchanges[j])
            and longest[i][j] == 1 + longest[i + 1][j + 1]
        ):
            pairs.append((i, j))
            i, j = i + 1, j + 1
        elif longest[i + 1][j] == longest[i][j]:
            i += 1
        else:
            j += 1
    return pairs


def pairs(
    turns: list[Turn], exchanges: list[Exchange]
) -> tuple[list[tuple[int, int]], list[Finding]]:
    """Return the (turn, exchange) index pairs of SPEC 3.2 steps 1, 2 and 4, and the breaks of
    steps 2 to 5. The chat page uses the pairs to put the trace of an exchange under its turn."""
    breaks: list[Finding] = []
    anchors = _anchors(turns, exchanges)
    found = list(anchors)
    free_t = [i for i in range(len(turns)) if i not in {a for a, _ in anchors}]
    free_e = [j for j in range(len(exchanges)) if j not in {b for _, b in anchors}]

    # Step 2: a message that arrived at another position.
    for i in list(free_t):
        j = next((j for j in free_e if _input_key(exchanges[j]) == _said_key(turns[i])), None)
        if j is not None:
            free_t.remove(i)
            free_e.remove(j)
            found.append((i, j))
            breaks.append(Finding("out_of_order", turns[i].line, exchanges[j].line))

    # Step 3: an extra copy of a message that the tester typed.
    said = {_said_key(t) for t in turns}
    for j in [j for j in free_e if _input_key(exchanges[j]) in said]:
        free_e.remove(j)
        breaks.append(Finding("duplicate_send", None, exchanges[j].line))

    # Step 4: pair what is left in each gap between adjacent anchors as changed input.
    bounds = [(-1, -1), *anchors, (len(turns), len(exchanges))]
    for (ti, ej), (tk, ek) in pairwise(bounds):
        gap_t = [i for i in free_t if ti < i < tk]
        gap_e = [j for j in free_e if ej < j < ek]
        for i, j in zip(gap_t, gap_e, strict=False):
            free_t.remove(i)
            free_e.remove(j)
            found.append((i, j))
            breaks.append(
                Finding(
                    "altered_input",
                    turns[i].line,
                    exchanges[j].line,
                    _input_difference(_said_key(turns[i]), _input_key(exchanges[j])),
                )
            )

    # Step 5: what is still left.
    breaks += [Finding("injected_input", None, exchanges[j].line) for j in free_e]
    breaks += [Finding("not_delivered", turns[i].line, None) for i in free_t]
    return found, breaks


def _said(attachment: dict[str, Any]) -> str:
    """A short text of an attachment: its media type, its size and the start of its hash."""
    a = attachment
    return f"{a['media_type']}, {a['bytes']} bytes, sha256 {a['sha256'][:12]}"


def compare_attachments(turn: Turn, exchange: Exchange) -> list[Finding]:
    """The breaks of the attachments of one pair (SPEC.md section 3.2, step 8): attachment n of
    the turn and attachment n of the exchange must be equal."""
    found = []
    for n in range(max(len(turn.attachments), len(exchange.attachments))):
        sent = turn.attachments[n] if n < len(turn.attachments) else None
        got = exchange.attachments[n] if n < len(exchange.attachments) else None
        evidence: dict[str, Any] = {"attachment": n + 1, "expected": sent, "actual": got}
        if got is None:
            assert sent is not None
            kind = "missing_attachment"
            evidence["detail"] = f"attachment {n + 1} ({_said(sent)}) did not reach the agent"
        elif sent is None:
            kind = "extra_attachment"
            evidence["detail"] = (
                f"the agent received attachment {n + 1} ({_said(got)}), and the tester sent "
                "no such attachment"
            )
        elif sent != got:
            kind = "altered_attachment"
            evidence["detail"] = (
                f"attachment {n + 1}: the tester sent {_said(sent)}, the agent received "
                f"{_said(got)}"
            )
        else:
            continue
        found.append(Finding(kind, turn.line, exchange.line, evidence))
    return found


def check_attachment_files(
    name: str, record: Path, rows: list[Turn] | list[Exchange]
) -> list[Finding]:
    """The breaks of the side files of one record (SPEC.md section 3.2, step 8): each side file
    must exist and have the SHA-256 and the size of its attachment."""
    import hashlib

    found = []
    for row in rows:
        for n, attachment in enumerate(row.attachments, 1):
            path = attachment_path(record, attachment["sha256"])
            file = path.relative_to(record.parent).as_posix()
            digest, size = None, None
            kind = "altered_attachment_file"
            try:
                data = read_attachment(path, attachment["bytes"])
            except AttachmentFileError as e:
                size = e.size
                detail = f"is altered, {e}"
            except OSError as e:
                kind = "missing_attachment_file"
                detail = "does not exist" if isinstance(e, FileNotFoundError) else "cannot be read"
            else:
                digest = hashlib.sha256(data).hexdigest()
                if digest == attachment["sha256"]:
                    continue
                size = len(data)
                detail = f"is altered, it has {size} bytes, sha256 {digest[:12]}"
            evidence = {
                "record": name,
                "attachment": n,
                "file": file,
                "actual_sha256": digest,
                "actual_bytes": size,
                "detail": f"attachment {n} ({_said(attachment)}): the side file {file} {detail}",
            }
            relay_line, tap_line = (row.line, None) if name == "relay" else (None, row.line)
            found.append(Finding(kind, relay_line, tap_line, evidence))
    return found


def _order(f: Finding) -> tuple[int, int, int]:
    big = 1 << 30
    return (
        f.relay_line or big,
        f.tap_line or big,
        CHECKS.index(f.kind) if f.kind in CHECKS else 0,
    )


def compare(turns: list[Turn], exchanges: list[Exchange]) -> tuple[list[Finding], list[Finding]]:
    """Return (breaks, notes) for two valid records."""
    matched, breaks = pairs(turns, exchanges)

    # Step 6: the reply of each pair.
    notes: list[Finding] = []
    for i, j in matched:
        t, e = turns[i], exchanges[j]
        # A null reply: a status that is not 2xx, no response, or a failed stream.
        if e.reply is None:
            notes.append(Finding("agent_error", t.line, e.line, {"status": e.status}))
        elif t.shown is None:
            breaks.append(Finding("unshown_reply", t.line, e.line))
        elif t.shown != e.reply:
            breaks.append(Finding("altered_reply", t.line, e.line, difference(e.reply, t.shown)))
        breaks += compare_attachments(t, e)

    return sorted(breaks, key=_order), sorted(notes, key=_order)


def compare_script(turns: list[Turn], messages: list[Input]) -> list[Finding]:
    """The script_mismatch breaks of a scripted test (SPEC.md section 3.2, step 7). Turn n must
    be a script turn whose said is script message n, and the counts must be equal."""
    found = []
    for n in range(max(len(turns), len(messages))):
        turn = turns[n] if n < len(turns) else None
        message = messages[n] if n < len(messages) else None
        evidence: dict[str, Any] = {"script_message": n + 1 if message is not None else None}
        if turn is None:
            found.append(Finding("script_mismatch", None, None, evidence))
        elif message is None or turn.harness != "script":
            evidence["harness"] = turn.harness
            found.append(Finding("script_mismatch", turn.line, None, evidence))
        else:
            expected = text_of(message), isinstance(message, StructuredInput)
            if _said_key(turn) != expected:
                evidence.update(_input_difference(expected, _said_key(turn)))
                found.append(Finding("script_mismatch", turn.line, None, evidence))
    return found


def audit(tap_path: Path, relay_path: Path, script_path: Path | None = None) -> Report:
    """Compare the records. With a script, also compare the relay record with the script."""
    from nookku import script

    errors, tap_rows, relay_rows = [], None, None
    for name, path, reader in (("tap", tap_path, read_tap), ("relay", relay_path, read_relay)):
        try:
            rows = reader(path)
        except RecordError as e:
            errors.append({"class": e.kind, "record": name, "detail": str(e)})
            continue
        if name == "tap":
            tap_rows = rows
        else:
            relay_rows = rows
    for row in tap_rows or []:
        if isinstance(row, Unparsed):
            errors.append(
                {
                    "class": "tap_unparsed",
                    "record": "tap",
                    "detail": f"line {row.line}: {row.method} {row.path}: {row.error}",
                }
            )
    messages: list[Input] = []
    if script_path is not None:
        try:
            messages = script.inputs(script.read(script_path)[2])
        except script.ScriptError as e:
            kind = "record_missing" if e.unreadable else "record_invalid"
            errors.append({"class": kind, "record": "script", "detail": str(e)})
    if errors:
        skipped = CHECKS if script_path is not None else CHECKS[:-1]
        return Report(exit=2, errors=errors, skipped=list(skipped))
    assert tap_rows is not None and relay_rows is not None
    turns = [r for r in relay_rows if isinstance(r, Turn)]
    exchanges = [r for r in tap_rows if isinstance(r, Exchange)]
    breaks, notes = compare(turns, exchanges)
    breaks += check_attachment_files("relay", relay_path, turns)
    breaks = sorted(breaks + check_attachment_files("tap", tap_path, exchanges), key=_order)
    if script_path is not None:
        breaks += compare_script(turns, messages)
    return Report(
        exit=1 if breaks else 0,
        turns=len(turns),
        exchanges=len(exchanges),
        blocked_calls=sum(isinstance(r, BlockedCall) for r in relay_rows),
        model_sessions=sum(isinstance(r, ModelSession) for r in tap_rows),
        breaks=breaks,
        notes=notes,
    )


def render(report: Report) -> str:
    """A short text report for a terminal."""
    out = []
    if report.errors:
        out += [f"ERROR {e['class']}: {e['detail']}" for e in report.errors]
        out.append("Skipped checks: " + ", ".join(report.skipped))
        out.append("Result: the audit cannot run (exit 2)")
        return "\n".join(out)
    for b in report.breaks:
        where = f"relay line {b.relay_line or '-'}, tap line {b.tap_line or '-'}"
        line = f"BREAK {b.kind:<15} {where}"
        if "first_difference" in b.evidence:
            ev = b.evidence
            line += (
                f": first difference at character {ev['first_difference']}:"
                f" expected {ev['expected']!r}, got {ev['actual']!r}"
            )
        elif "detail" in b.evidence:
            line += f": {b.evidence['detail']}"
        out.append(line)
    for n in report.notes:
        out.append(f"NOTE  {n.kind:<15} relay line {n.relay_line}, tap line {n.tap_line}")
    out.append(
        f"{report.turns} turns, {report.exchanges} exchanges, "
        f"{report.blocked_calls} blocked model calls, {report.model_sessions} model sessions, "
        f"{len(report.breaks)} breaks"
    )
    out.append("Result: " + ("clean (exit 0)" if report.exit == 0 else "breaks found (exit 1)"))
    return "\n".join(out)
