"""The retrieval check of the trace (SPEC.md section 7.17): the `Retrieval` section of the app
spec, which declares the search call, and the check of the first `k` results of each search
call of a turn with a retrieval rule of the answer key. The check uses no model."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from . import answer_key, app_spec, approvals
from .adapters import AdapterError, pick
from .config import ConfigError
from .findings import finding as _found
from .record import loads

SECTION = "retrieval"
# The key of the manifest with the row, and the key of findings.json with the checked turns.
KEY = "retrieval"
COLUMNS = ("search", "source", "results")
KEYS = (*COLUMNS, "id")
# The sources of a search call: the sources of an action (SPEC.md section 7.18) with no
# model_api, because a model call is not a search call.
SOURCES = ("session", "backend", "otel", "mcp")
CHECK = "retrieval_miss"
# The start of the detail of the finding for a row that the check cannot use.
UNUSABLE = "the retrieval cannot be used: "
NO_ROW = "manifest.json has no Retrieval row"
NO_CALL = "no search call in this turn"
# The most characters of the items that a finding shows.
SHOWN = 200
# The note that the trace puts at the end of a cut body of an HTTP call (SPEC.md section 8.2).
CUT = re.compile(r"\n\(cut: the record holds the first [^\n]*\)\Z")
# No value at a path. None is a value: the JSON null.
_NONE: Any = object()


class _RowReader(app_spec.Reader):
    def __init__(self) -> None:
        super().__init__(SECTION, COLUMNS, "retrieval rows")
        self.rows: list[tuple[str, int, dict[str, str]]] = []

    def take(self, path: str, n: int, row: dict[str, str]) -> None:
        self.rows.append((path, n, row))


def read(files: list[tuple[str, str]]) -> dict[str, str] | None:
    """The row of the `Retrieval` sections of the spec files, for the manifest key `retrieval`,
    or None if the files have no row. `files` holds the path and the text of each spec file.
    Raise ConfigError if a part of a section is not valid or if the files have a second row, so
    the test does not start with a row that the check cannot use."""
    reader = _RowReader()
    for path, text in files:
        reader.file(path, text)
    for p in reader.records():
        raise ConfigError(f"{p['file']} line {p['line']}: {p['problem']}")
    if not reader.rows:
        return None
    if len(reader.rows) > 1:
        path, n, _ = reader.rows[1]
        raise ConfigError(f"{path} line {n}: the app spec has more than 1 Retrieval row")
    path, n, cells = reader.rows[0]
    row = {k: cells.get(k, "").replace("`", "").strip() for k in KEYS}
    row["source"] = row["source"].lower()
    problem = row_problem(row)
    if problem is not None:
        raise ConfigError(f"{path} line {n}: {problem}")
    return row


def _dot_path(path: str) -> bool:
    return bool(path) and all(path.split("."))


def row_problem(row: Any) -> str | None:
    """The reason that a value is not the row of the manifest key `retrieval`, or None."""
    if not isinstance(row, dict) or set(row) != set(KEYS):
        return "the row does not have the keys " + ", ".join(KEYS)
    if not all(isinstance(row[k], str) for k in KEYS):
        return "a value of the row is not a text"
    if not row["search"]:
        return "the Retrieval row has no Search"
    if row["source"] not in SOURCES:
        return "the Source must be " + ", ".join(SOURCES)
    if not _dot_path(row["results"]):
        return "the Results must be a dot path such as output.hits"
    if row["id"] and not _dot_path(row["id"]):
        return "the Id must be a dot path such as id"
    return None


def of_manifest(manifest: dict[str, Any]) -> tuple[dict[str, str] | None, str | None]:
    """The row of a manifest, or None and the reason that the check cannot use its key
    `retrieval`. A manifest with no key, from a test before the key, has no row."""
    row = manifest.get(KEY)
    if row is None:
        return None, NO_ROW
    if row_problem(row) is not None:
        return None, "the key retrieval of manifest.json is not valid"
    return dict(row), None


def rules_of(key: Any) -> dict[str, dict[str, Any]]:
    """The retrieval rule of each question of a parsed answer key (answer_key.parse) that has
    one."""
    answers = key["answers"] if isinstance(key, dict) else {}
    return {
        q: {**a["retrieval"], **({"structured_input": True} if a.get("structured_input") else {})}
        for q, a in answers.items()
        if "retrieval" in a
    }


def start_problem(record: Any, data: bytes, row: dict[str, str] | None) -> str | None:
    """The reason that a test cannot start with this answer key and this row, or None: the key
    file has a retrieval rule, and the app spec has no row (SPEC.md section 7.17). `record` is
    the manifest key `answer_key`, or None for no key, and `data` holds the bytes of the key
    file. The caller made the record from these bytes, so the bytes follow the rules of a key
    file."""
    if row is not None or not isinstance(record, dict):
        return None
    key = answer_key.parse(data, record["match"], record["tolerance"])
    if not rules_of(key):
        return None
    file = record["file"]
    return f"the answer key {file!r} has a retrieval rule, and the app spec has no Retrieval row"


def _json(value: Any) -> Any:
    """The value itself, or the JSON value of a string: the full string, with no code fence
    rule. _NONE if the string is not JSON. A number with a point or an exponent is a Decimal,
    so it is never an integer."""
    if not isinstance(value, str):
        return value
    try:
        return loads(value, parse_float=Decimal)
    except (ValueError, RecursionError, ArithmeticError):
        return _NONE


def _at(data: Any, path: str, last_as_json: bool) -> Any:
    """The value at a dot path, or _NONE. The walk reads a string before a part of the path as
    JSON. With `last_as_json`, it also reads a string at the end of the path as JSON."""
    for part in path.split("."):
        data = _json(data)
        try:
            data = pick(data, part)
        except AdapterError:
            return _NONE
    return _json(data) if last_as_json else data


def _id(value: Any) -> str | None:
    """The id of a result: a string, or an integer as its decimal text. None for each other
    value. True and False are not integers, and a number with a point or an exponent is a
    float or a Decimal."""
    if isinstance(value, str):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return None


def _first_ids(
    it: dict[str, Any], row: dict[str, str], k: int, succeeded: Callable[[dict[str, Any]], bool]
) -> tuple[list[str] | None, str | None]:
    """The ids of the first `k` results of a search call, in the order of the record, or None
    and the reason that the check cannot read the call."""
    if not succeeded(it):
        return None, "the call failed"
    output = it.get("output")
    if it["kind"] == "http" and isinstance(output, str) and CUT.search(output):
        return None, "the record holds a cut result"
    results = _at(it, row["results"], True)
    if not isinstance(results, list):
        return None, f"no list at {row['results']}"
    ids: list[str] = []
    for n, element in enumerate(results[:k], 1):
        value = _id(_at(element, row["id"], False) if row["id"] else element)
        if value is None:
            where = f"has no id at {row['id']}" if row["id"] else "is not an id"
            return None, f"result {n} {where}"
        ids.append(value)
    return ids, None


def _where(it: dict[str, Any]) -> dict[str, Any]:
    return {"harness": it["harness"], "session": it["session"], "source": it["source"]}


def _shown(items: list[str]) -> str:
    text = json.dumps(items)
    return text if len(text) <= SHOWN else text[:SHOWN] + "..."


def check(
    row: dict[str, str],
    rules: dict[str, dict[str, Any]],
    exchanges: list[dict[str, Any]],
    items: list[dict[str, Any]],
    succeeded: Callable[[dict[str, Any]], bool],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The retrieval_miss findings and the `retrieval` rows of a test: one row for each turn
    whose input is a question with a retrieval rule, a pass and a fail (SPEC.md section 7.17).
    The found count of a turn is the highest count of its readable calls, with the first such
    call on a tie. A turn with no call, or with a call that the check cannot read and no call
    that passes, fails with the reason."""
    name = f"{row['search']} ({row['source']})"
    wanted = (row["source"], row["search"])
    found: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for turn, r in enumerate(exchanges, 1):
        question = answer_key.question_of(r, rules)
        if question is None:
            continue
        rule = rules[question]
        expected, k, least = rule["items"], rule["k"], rule["least"]
        calls = [it for it in items if it["turn"] == turn and wanted in approvals.item_keys(it)]
        used: tuple[int, dict[str, Any], list[str]] | None = None
        unread: tuple[dict[str, Any], str] | None = None
        for it in calls:
            ids, reason = _first_ids(it, row, k, succeeded)
            if ids is None:
                unread = unread or (it, str(reason))
                continue
            count = sum(1 for item in expected if item in ids)
            if used is None or count > used[0]:
                used = (count, it, ids)
        ok = used is not None and used[0] >= least
        missing = None if used is None else [i for i in expected if i not in used[2]]
        reason = None
        said = json.dumps(question)
        if not ok and not calls:
            reason = NO_CALL
            found.append(_found(CHECK, turn, f"{said}: no {name} call in this turn"))
        elif not ok and unread is not None:
            reason = unread[1]
            found.append(_found(CHECK, turn, f"{said}: {name}: {reason}", **_where(unread[0])))
        elif not ok:
            assert used is not None and missing is not None
            detail = f"{said}: {used[0]} of {len(expected)} expected items in the first {k} "
            detail += f"results of {name}, and the key needs {least}. Not found: {_shown(missing)}"
            found.append(_found(CHECK, turn, detail, **_where(used[1])))
        rows.append(
            {
                "turn": turn,
                "question": question,
                "k": k,
                "expected": len(expected),
                "least": least,
                "calls": len(calls),
                "found": None if used is None else used[0],
                "missing": missing,
                "reason": reason,
                "result": "pass" if ok else "fail",
            }
        )
    return found, rows


def of_trace(
    manifest: dict[str, Any],
    key: Any,
    exchanges: list[dict[str, Any]],
    items: list[dict[str, Any]],
    succeeded: Callable[[dict[str, Any]], bool],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]] | None] | None:
    """The findings and the value of the key `retrieval` of findings.json, or None for a test
    whose answer key has no retrieval rule. `key` is the answer key of the trace: the parsed
    key, the reason that the check cannot use it, or None. A row that the check cannot use
    gives 1 finding with no turn and the value None, so the verdict fails (SPEC.md 7.14)."""
    rules = rules_of(key)
    if not rules:
        return None
    row, reason = of_manifest(manifest)
    if row is None:
        return [_found(CHECK, None, UNUSABLE + str(reason))], None
    return check(row, rules, exchanges, items, succeeded)
