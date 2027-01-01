"""Replay a saved script, and show the replies that changed (#351, SPEC.md section 7.10, "Replay").

`nookku replay` runs a script with the code of `nookku run --script`. Then it compares the new
test with the source test of the script, turn by turn. The diff uses the tap `reply` of each turn,
not the relay `shown`, because the tap records what the agent really sent (SPEC.md section 2.1).

The chat page server serves the same diff at `api/diff/<test id>/<test id>`, for `diff.html`. It
reads only the files of the 2 test folders, and it changes no file.
"""

from __future__ import annotations

import os
import re
import stat
from array import array
from collections.abc import Callable
from math import isqrt
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from nookku import dashboard, replay_records
from nookku.audit import _anchors
from nookku.record import Exchange, RecordError, loads, read_tap, turns

# The path of the page request after the token: api/diff/<test id>/<test id>.
ROUTE = "api/diff"
# A word or a run of white space. The words of a reply joined again give the reply, byte for byte.
WORD = re.compile(r"\s+|\S+")
# In the terminal, a run of equal words longer than this shows only its first and last words.
CONTEXT = 6
# The most steps of the matcher for one diff of 2 tests, for all of its turns together. A step
# is one compare of 2 words, or one diagonal of the matcher. A turn that needs more steps than are
# left gets one delete and one insert for its changed part, and so does each later turn. Thus a
# diff of a long or a hostile reply takes a short time in the replay and in the page server.
# This value is a design value, not a measurement (the test of a worst-case diff measures it).
WORK = 5_000_000
# The most diagonal values that the matcher keeps for one turn, to find the edit script at the
# end. They grow with the square of the count of edits, and each value is 8 bytes. A turn that
# needs more gets one delete and one insert for its changed part, as for WORK. This is also a
# design value, not a measurement.
KEEP = 1_000_000
# The trace keeps d values for each d from 1, so it holds more than KEEP values before d gets
# to DEPTH.
DEPTH = isqrt(2 * KEEP) + 2


# The folder of a replay test with the recorded backends that holds the copies of the base
# records (SPEC.md section 7.10, "Recorded backends"). The seal of the new test covers them.
BASE = "base"
# The files of the base test that such a replay copies, if they exist: the relay and tap records
# for the check replay_changed, and the records of the HTTP proxies for the players.
COPIED = ("relay.jsonl", "tap.jsonl", "backend.jsonl", "model_api.jsonl", "mcp.jsonl")
# The default limit of the replay checks in a replay with the recorded backends (SPEC.md section
# 7.14). A row of the Verdict section of the app spec replaces it.
LIMITS = {"replay_changed": 0, "replay_miss": 0}


class ReplayError(ValueError):
    """The replay cannot find the test to compare with."""


def recorded_problem(old: Path, answer: dict[str, Any]) -> str | None:
    """Why a replay with the recorded backends cannot play the records of the base test `old`
    with the egress answer `answer`, or None. The seal of the base must be intact with a `same`
    copy, so that the players answer only with the records of the base test. A stdio MCP server
    and a Postgres database with a proxy have no player, so their calls would go out."""
    from nookku import seal

    result = seal.verify(old)
    if not result["intact"] or result["copy"] != "same":
        return (
            f"the seal of the base test {old.name} is not intact with a same copy (SPEC.md "
            "section 7.4), so the replay cannot trust its records"
        )
    for p in answer.get("mcp_servers", []):
        if p.get("transport") == "stdio" and p.get("env") is not None:
            return f"the replay has no player for the stdio MCP server {p['name']}"
    for d in answer.get("databases", []):
        if d.get("env") is not None and d.get("record") == "proxy":
            return f"the replay has no player for the database {d['name']} with a proxy"
    return None


def _held(old: Path, name: str, files: dict[str, Any]) -> bytes | None:
    """The bytes of the file `name` of the base test `old` from one read, or None if the file
    and its entry in the seal copy `files` do not exist. The read does not follow a symlink, and
    the bytes must have the SHA-256 of the seal copy. Raise ReplayError if a rule breaks."""
    from nookku import seal

    want = files.get(name)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(old / name, flags)
    except FileNotFoundError:
        if want is None:
            return None
        raise ReplayError(f"the base file {name} is missing after the seal check") from None
    except OSError as e:
        raise ReplayError(f"cannot read the base file {name}: {e.strerror}") from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ReplayError(f"the base file {name} is not a regular file")
        with os.fdopen(fd, "rb", closefd=False) as f:
            data = f.read()
    finally:
        os.close(fd)
    if want is None or seal.sha256_of(data) != want:
        raise ReplayError(f"the base file {name} does not have the SHA-256 of its seal copy")
    return data


def _seal_files(old: Path) -> dict[str, Any]:
    from nookku import seal

    files = seal.copy_files(old.name)
    if files is None:
        raise ReplayError(f"the base test {old.name} has no seal copy (SPEC.md section 7.4)")
    return files


def held_base(old: Path, records: bool = False) -> dict[str, bytes]:
    """The bytes of each file of COPIED in the base test `old`, from one read of each file. With
    `records`, the app spec has compared records, so the trace of the base is one more file.

    The read does not follow a symlink, and each file must have the SHA-256 of the seal copy
    outside the test folder (SPEC.md section 7.4). Thus a file that changes after the check of
    `recorded_problem` cannot go into the new test. A file that the seal copy names must exist,
    and a file that it does not name must not exist. Raise ReplayError if a file breaks a rule."""
    files = _seal_files(old)
    out: dict[str, bytes] = {}
    for name in (*COPIED, replay_records.TRACE) if records else COPIED:
        data = _held(old, name, files)
        if data is not None:
            out[name] = data
    return out


def _manifest_bytes(old: Path) -> bytes:
    data = _held(old, "manifest.json", _seal_files(old))
    if data is None:
        raise ReplayError(f"the base test {old.name} has no manifest.json")
    return data


def held_manifest(old: Path) -> dict[str, Any]:
    """Read the manifest of a base test from the bytes pinned by its seal."""
    try:
        manifest = loads(_manifest_bytes(old).decode("utf-8"))
        if isinstance(manifest, dict):
            return manifest
    except (UnicodeDecodeError, ValueError):
        pass
    raise ReplayError(f"the base test {old.name} has no valid manifest.json")


def held_egress(old: Path) -> dict[str, Any]:
    """The egress answer of the manifest of the base test `old`, from one read of manifest.json
    with the SHA-256 of the seal copy. A replay with the recorded backends uses only this answer,
    so a manifest that changes during the start cannot remove a proxy. Raise ReplayError if the
    manifest breaks a rule or has no valid answer."""
    from nookku import discovery

    data = _manifest_bytes(old)
    try:
        recorded = loads(data.decode("utf-8"))["egress"]
        return {"registered": recorded["registered"], "answer": discovery.parse(recorded["answer"])}
    except (UnicodeDecodeError, ValueError, TypeError, KeyError, discovery.AnswerError) as e:
        raise ReplayError(
            f"the manifest of the base test {old.name} has no valid egress answer: {e}"
        ) from None


def copy_base(held: dict[str, bytes], folder: Path) -> None:
    """Write the bytes of `held_base` into the folder BASE of the new test."""
    (folder / BASE).mkdir()
    for name, data in held.items():
        (folder / BASE / name).write_bytes(data)


# The record files of the HTTP proxies, with the field that names the proxy of a row.
PLAYED = (("backend.jsonl", "backend"), ("model_api.jsonl", "api"), ("mcp.jsonl", "server"))


def findings(
    folder: Path, manifest: dict[str, Any], turn_of: Callable[[float | None], int | None]
) -> list[dict[str, Any]]:
    """The findings replay_changed and replay_miss of a replay with the recorded backends
    (SPEC.md section 8.6). A test with no manifest key `replay` has none. `turn_of` gives the
    turn of a time."""
    play = manifest.get("replay")
    if not isinstance(play, dict):
        return []
    base = play.get("base")
    out: list[dict[str, Any]] = []
    try:
        old = replies(folder / BASE)
        new = replies(folder)
    except RecordError as e:
        detail = f"the replies cannot be compared with the base test {base}: {e}"
        out.append({"check": "replay_changed", "turn": None, "detail": detail})
    else:
        for n in changed_turns(old, new):
            if n > len(new):
                turn, detail = None, f"the base test {base} has turn {n}, and this test does not"
            elif n > len(old):
                turn, detail = n, f"the base test {base} has no turn {n}"
            else:
                turn, detail = n, f"the reply is not the same as the reply of the base test {base}"
            out.append({"check": "replay_changed", "turn": turn, "detail": detail})
    for file, field in PLAYED:
        try:
            lines = (folder / file).read_bytes().split(b"\n")
        except FileNotFoundError:
            continue
        for line in lines:
            try:
                row = loads(line) if line.strip() else None
            except ValueError:
                continue
            got = row.get("replay") if isinstance(row, dict) else None
            miss = got.get("miss") if isinstance(got, dict) else None
            if not isinstance(row, dict) or not isinstance(miss, str):
                continue
            started = row.get("started")
            when = None
            if isinstance(started, (int, float)) and not isinstance(started, bool):
                when = float(started)
            detail = f"{file}: {row.get(field)}: {row.get('method')} {row.get('path')}: {miss}"
            out.append({"check": "replay_miss", "turn": turn_of(when), "detail": detail})
    return out


def manifest_key(folder: Path, base: str, rules: dict[str, Any]) -> dict[str, Any]:
    """The manifest key `replay` of a new test: the base test, the SHA-256 of each copied base
    record and the match rules (SPEC.md section 7.10)."""
    return {"base": base, "files": base_files(folder), "ignore": rules}


def base_files(folder: Path) -> dict[str, str]:
    """The SHA-256 of each copied base record of a new test, for the manifest key `replay`."""
    from nookku import seal

    return {
        name: seal.sha256_of((folder / BASE / name).read_bytes())
        for name in (*COPIED, replay_records.TRACE)
        if (folder / BASE / name).is_file()
    }


def replies(
    folder: Path, relay: bytes | None = None, tap_data: bytes | None = None
) -> list[tuple[str, str | None]]:
    """The said text and the tap reply of each turn of a test. A turn with no tap exchange, or an
    exchange with a null reply (an agent error), has the reply None. The turns pair with the
    exchanges as in step 1 of the audit (SPEC.md section 3.2). With `relay` and `tap_data`, the
    reader uses these bytes of relay.jsonl and tap.jsonl. Raise RecordError if a record is not
    valid."""
    found = turns(folder / "relay.jsonl", missing_ok=True, data=relay)
    rows = read_tap(folder / "tap.jsonl", missing_ok=True, data=tap_data)
    tap = [r for r in rows if isinstance(r, Exchange)]
    pairs = dict(_anchors(found, tap))
    return [(t.said, tap[pairs[i]].reply if i in pairs else None) for i, t in enumerate(found)]


def changed(a: tuple[str | None, str | None], b: tuple[str | None, str | None]) -> bool:
    """True if turn n of the old test (`a`) and of the new test (`b`) is a changed turn: a turn
    that only one test has, or a reply that is not the same, byte for byte (SPEC.md 7.10)."""
    return a[0] is None or b[0] is None or a[1] != b[1]


def changed_turns(
    old: list[tuple[str, str | None]], new: list[tuple[str, str | None]]
) -> list[int]:
    """The number (from 1) of each changed turn of 2 tests, with the rule of `changed`."""
    none: tuple[str | None, str | None] = (None, None)
    return [
        n + 1
        for n in range(max(len(old), len(new)))
        if changed(old[n] if n < len(old) else none, new[n] if n < len(new) else none)
    ]


class Budget:
    """The steps of the matcher that are left for one diff (WORK)."""

    def __init__(self, steps: int = WORK) -> None:
        self.left = steps


def _edits(a: list[str], b: list[str], budget: Budget) -> list[tuple[str, int]] | None:
    """The shortest edit script from a to b, with the greedy algorithm of Myers (1986): a list
    of (op, index), with op "equal" or "delete" (an index in a) or "insert" (an index in b).
    None if the script needs more steps than the budget has. Then the budget has no steps left.
    None also if the script needs to keep more than KEEP values. Then the budget keeps the steps
    that are left.

    The steps grow with (len(a) + len(b)) times the count of edits, and the budget stops them.
    Thus the time has a limit, also for a reply with many equal words."""
    n, m = len(a), len(b)
    # KEEP stops the loop before d gets to DEPTH, so the frontier needs at most 2 * DEPTH + 3
    # values, also for a very long reply.
    depth = min(n + m, DEPTH)
    # v[k + off] is the furthest x on diagonal k. A list slice copies the values in C.
    off = depth + 1
    v = [0] * (2 * off + 1)
    # For each d, the values of v that _back reads: the diagonals from lo to d - 1, in steps of 2.
    trace: list[tuple[int, array[int]]] = []
    kept = 0
    for d in range(depth + 1):
        lo = 1 if d == 0 else 1 - d
        row = array("q", v[lo + off : max(lo, d - 1) + off + 1 : 2])
        kept += len(row)
        if kept > KEEP:
            return None
        trace.append((lo, row))
        budget.left -= 2 * d + 1
        for i in range(off - d, off + d + 1, 2):
            # i is diagonal k = i - off. Down (an insert) from diagonal k + 1, or right (a
            # delete) from diagonal k - 1.
            down = i == off - d or (i != off + d and v[i - 1] < v[i + 1])
            x = v[i + 1] if down else v[i - 1] + 1
            y = x - i + off
            start = x
            while x < n and y < m and a[x] == b[y]:
                x += 1
                y += 1
            v[i] = x
            budget.left -= 1 + x - start
            if x >= n and y >= m:
                return _back(trace, n, m)
        if budget.left < 0:
            budget.left = 0
            return None
    if depth == n + m:
        raise AssertionError("unreachable: d = n + m always ends the script")
    return None


def _back(trace: list[tuple[int, array[int]]], x: int, y: int) -> list[tuple[str, int]]:
    """The edit script from the trace of _edits, from the start of a and b."""
    out: list[tuple[str, int]] = []
    for d in range(len(trace) - 1, -1, -1):
        lo, row = trace[d]
        k = x - y
        down = k == -d or (k != d and row[(k - 1 - lo) // 2] < row[(k + 1 - lo) // 2])
        prev_k = k + 1 if down else k - 1
        prev_x = row[(prev_k - lo) // 2]
        prev_y = prev_x - prev_k
        while x > prev_x and y > prev_y:
            x, y = x - 1, y - 1
            out.append(("equal", x))
        if d > 0:
            if x == prev_x:
                out.append(("insert", prev_y))
            else:
                out.append(("delete", prev_x))
        x, y = prev_x, prev_y
    out.reverse()
    return out


def words(old: str, new: str, budget: Budget | None = None) -> list[list[str]]:
    """The word diff of 2 texts: a list of [op, text], with op "equal", "delete" or "insert". The
    equal and delete parts give the old text, and the equal and insert parts give the new text.
    In a run of changes, the deleted words come before the inserted words. If the budget has too
    few steps, the changed part is one delete and one insert."""
    a, b = WORD.findall(old), WORD.findall(new)
    parts: list[list[str]] = []

    def add(op: str, tokens: list[str]) -> None:
        if not tokens:
            return
        if parts and parts[-1][0] == op:
            parts[-1][1] += "".join(tokens)
        else:
            parts.append([op, "".join(tokens)])

    # The equal start and the equal end need no matcher.
    start = 0
    while start < min(len(a), len(b)) and a[start] == b[start]:
        start += 1
    end = 0
    while end < min(len(a), len(b)) - start and a[-1 - end] == b[-1 - end]:
        end += 1
    mid_a, mid_b = a[start : len(a) - end], b[start : len(b) - end]
    add("equal", a[:start])
    script = _edits(mid_a, mid_b, budget or Budget()) if mid_a and mid_b else None
    if script is None:
        add("delete", mid_a)
        add("insert", mid_b)
    else:
        deleted: list[str] = []
        inserted: list[str] = []
        for op, i in [*script, ("equal", -1)]:
            if op == "delete":
                deleted.append(mid_a[i])
            elif op == "insert":
                inserted.append(mid_b[i])
            else:
                add("delete", deleted)
                add("insert", inserted)
                deleted, inserted = [], []
                if i >= 0:
                    add("equal", [mid_a[i]])
    add("equal", a[len(a) - end :])
    return _grouped(parts)


def _grouped(parts: list[list[str]]) -> list[list[str]]:
    """The parts with each equal run of only white space between 2 changes put into the change,
    in both the delete and the insert. Thus "[-a-]{+b+} [-c-]{+d+}" becomes "[-a c-]{+b d+}"."""
    out: list[list[str]] = []
    deleted = inserted = ""
    for n, (op, text) in enumerate(parts):
        if op == "delete":
            deleted += text
        elif op == "insert":
            inserted += text
        elif (deleted or inserted) and n + 1 < len(parts) and not text.strip():
            deleted += text
            inserted += text
        else:
            out += [[o, t] for o, t in (("delete", deleted), ("insert", inserted)) if t]
            deleted = inserted = ""
            out.append([op, text])
    out += [[o, t] for o, t in (("delete", deleted), ("insert", inserted)) if t]
    return out


def diff(root: Path, old: Path, new: Path) -> dict[str, Any]:
    """The diff of 2 tests, turn by turn: turn n of the old test with turn n of the new test."""
    running = dashboard.running_id(root)
    result: dict[str, Any] = {
        "old": dashboard.row(old, running),
        "new": dashboard.row(new, running),
        "turns": [],
        "changed": None,
        "error": None,
    }
    try:
        sides = replies(old), replies(new)
    except RecordError as e:
        result["error"] = f"nookku: {e}"
        return result
    rows = []
    # One budget for all turns, so that a diff of many long turns also ends fast.
    budget = Budget()
    for n in range(max(len(sides[0]), len(sides[1]))):
        said_a, reply_a = sides[0][n] if n < len(sides[0]) else (None, None)
        said_b, reply_b = sides[1][n] if n < len(sides[1]) else (None, None)
        rows.append(
            {
                "n": n + 1,
                "said_old": said_a,
                "said_new": said_b,
                "reply_old": reply_a,
                "reply_new": reply_b,
                # A turn that only one test has is a changed turn.
                "changed": changed((said_a, reply_a), (said_b, reply_b)),
                "said_changed": said_a != said_b,
                "words": words(reply_a or "", reply_b or "", budget),
            }
        )
    result["turns"] = rows
    result["changed"] = sum(r["changed"] for r in rows)
    return result


def answer(root: Path, rest: str) -> tuple[int, dict[str, Any]]:
    """The answer to `api/diff/<test id>/<test id>`: the status and the data. Each id must be the
    name of a test folder (`dashboard.find`), so a path from the request never leaves the test
    folders."""
    parts = rest[len(ROUTE) + 1 :].split("/") if rest.startswith(ROUTE + "/") else []
    if len(parts) != 2:
        return 404, {"error": "nookku chat: not found"}
    folders = [dashboard.find(root, unquote(p)) for p in parts]
    if folders[0] is None or folders[1] is None:
        return 404, {"error": "nookku: no test has this id."}
    return 200, diff(root, folders[0], folders[1])


def base(root: Path, script_path: Path, test: str | None) -> Path | None:
    """The test to compare with: the test `test`, else the test whose id is the name of the
    script file, as `nookku script save` names it (SPEC.md section 7.10), else None. Raise
    ReplayError if `test` names no test."""
    if test is not None:
        folder = dashboard.find(root, test)
        if folder is None:
            raise ReplayError(f"no test has the id {test!r}. Give the name of a test folder.")
        return folder
    return dashboard.find(root, script_path.stem)


def egress(old: Path | None) -> dict[str, Any] | None:
    """The egress answer that the old test recorded, for the replay (SPEC.md section 7.11), or
    None if the old test has no valid answer. Then the replay needs a new answer."""
    from nookku import discovery

    if old is None:
        return None
    try:
        recorded = loads((old / "manifest.json").read_text(encoding="utf-8"))["egress"]
        return {
            "registered": recorded["registered"],
            "answer": discovery.parse(recorded["answer"]),
        }
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _marked(parts: list[list[str]], color: bool = False) -> str:
    """The word diff as one line of text: [-old words-] and {+new words+}, in red and green if
    color is true. A long run of equal words shows only its ends."""
    out = []
    for op, text in parts:
        if op == "equal":
            tokens = WORD.findall(text)
            if len(tokens) > 4 * CONTEXT:
                text = "".join(tokens[: 2 * CONTEXT]) + " ... " + "".join(tokens[-2 * CONTEXT :])
        # repr shows a line feed and each other control character as an escape, on one line.
        text = repr(text)[1:-1]
        if op == "delete":
            text = f"\033[31m[-{text}-]\033[0m" if color else f"[-{text}-]"
        elif op == "insert":
            text = f"\033[32m{{+{text}+}}\033[0m" if color else f"{{+{text}+}}"
        out.append(text)
    return "".join(out)


def ignored(folder: Path) -> list[dict[str, Any]]:
    """Each row of a player in a test folder whose match used a match rule (SPEC.md section
    7.10): the file, the proxy name, the method, the path, the line and the rules."""
    out: list[dict[str, Any]] = []
    for file, field in PLAYED:
        try:
            lines = (folder / file).read_bytes().split(b"\n")
        except FileNotFoundError:
            continue
        for n, line in enumerate(lines, 1):
            try:
                row = loads(line) if line.strip() else None
            except ValueError:
                continue
            got = row.get("replay") if isinstance(row, dict) else None
            rules = got.get("ignored") if isinstance(got, dict) else None
            if not isinstance(row, dict) or not isinstance(rules, list) or not rules:
                continue
            out.append(
                {
                    "file": file,
                    "name": row.get(field),
                    "method": row.get("method"),
                    "path": row.get("path"),
                    "line": n,
                    "ignored": rules,
                }
            )
    return out


def report(
    root: Path, old: Path | None, new: Path, color: bool = False
) -> tuple[list[str], dict[str, Any]]:
    """The lines and the JSON part of the replay, after the run of the script. If color is true,
    the lines mark the deleted words in red and the inserted words in green. Each call whose
    match used a match rule gives one more line."""
    lines, data = _report(root, old, new, color)
    used = ignored(new)
    for r in used:
        rules = ", ".join(str(x) for x in r["ignored"])
        lines.append(
            f"Match rule: {r['file']}: {r['name']}: {r['method']} {r['path']}: "
            f"the match ignored {rules}."
        )
    data = {**data, "ignored": used}
    if old is not None and old != new:
        found = _records(old, new)
        if found is not None:
            # Only a test with compared records has the key (SPEC.md section 7.23).
            lines.append(f"Compared records: {len(found)} findings.")
            for f in found:
                turn = "No turn" if f["turn"] is None else f"Turn {f['turn']}"
                lines.append(f"{turn}: {f['check']}: {repr(f['detail'])[1:-1]}")
            data["records"] = found
    return lines, data


def _records(old: Path, new: Path) -> list[dict[str, Any]] | None:
    """The findings of the compared records of the new test, or None if its app spec has none."""
    try:
        manifest = loads((new / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    rows = replay_records.of_manifest(manifest)
    if rows == []:
        return None
    sides = replay_records.read_trace(old), replay_records.read_trace(new)
    return replay_records.of_bytes(rows, old.name, *sides)


def _report(
    root: Path, old: Path | None, new: Path, color: bool = False
) -> tuple[list[str], dict[str, Any]]:
    if old is None:
        text = (
            "Replay: no test to compare with. The script name is not a test id. "
            "Give one with --base TEST."
        )
        return [text], {"diff": None}
    if old == new:
        return ["Replay: the new test is the test to compare with."], {"diff": None}
    result = diff(root, old, new)
    if result["error"]:
        return [f"Replay: no diff. {result['error']}"], {"diff": result}
    lines = [
        f"Replay of test {old.name}: {result['changed']} of {len(result['turns'])} turns changed."
    ]
    for row in result["turns"]:
        if not row["changed"]:
            continue
        if row["said_old"] is None:
            lines.append(f"Turn {row['n']}: only in the new test.")
        elif row["said_new"] is None:
            lines.append(f"Turn {row['n']}: only in test {old.name}.")
        else:
            if row["said_changed"]:
                lines.append(f"Turn {row['n']}: the message is not the same.")
            # The word diff shows no reply as empty text, so name the test with no reply here.
            for test, reply in ((old.name, row["reply_old"]), (new.name, row["reply_new"])):
                if reply is None:
                    lines.append(f"Turn {row['n']}: test {test} has no reply in the tap record.")
        lines.append(f"Turn {row['n']} reply: {_marked(row['words'], color)}")
    lines.append(
        f"Diff page: run nookku chat in a terminal outside the harness. On the page, click "
        f'"All tests", select tests {old.name} and {new.name}, and click "Compare".'
    )
    return lines, {"diff": result}
