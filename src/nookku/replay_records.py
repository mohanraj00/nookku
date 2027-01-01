"""The declared app records of a replay (SPEC.md section 7.23): the `Compared records` section of
the app spec, and the compare of the trace items of a test with the items of its base test. The
compare uses no model."""

from __future__ import annotations

import json
import math
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from . import app_spec, approvals
from .config import ConfigError
from .structured import Exact, loads, structured

SECTION = "compared records"
# The key of the manifest with the rows (SPEC.md section 7.23).
KEY = "compared_records"
COLUMNS = ("source", "name", "fields")
SOURCES = ("backend", "otel", "mcp", "model_api")
# The most rows of the section. This is a chosen value, as for the trace points.
MAX_ROWS = 200
# The fields of a trace item that a path can start with. The path of an otel row with another
# first part starts at the attributes of the span or the log.
ROOTS = ("input", "output", "error", "exit_code")
# The trace record of a test. The compare reads the one of the base test and the one of the test.
TRACE = "trace.jsonl"
CHANGED, NO_DATA = "replay_record_changed", "replay_record_no_data"
CHECKS = (CHANGED, NO_DATA)
# The default limits of a recorded replay with rows (SPEC.md section 7.14).
LIMITS = dict.fromkeys(CHECKS, 0)
# The most characters of a value in the detail of a finding.
SHOWN = 200
# The fields of a trace item that the compare reads.
ITEM_KEYS = {"turn", "harness", "session", "kind", "role", "server", "name", *ROOTS}
# Their types (SPEC.md section 8.2). `input` can have each type.
TEXTS = ("harness", "session", "kind")
TEXTS_OR_NULL = ("role", "server", "name", "output", "error")
NUMBERS_OR_NULL = ("turn", "exit_code")


class _Absent:
    """The value of a path that an item does not have."""


ABSENT = _Absent()
# The values of the fields of one item, in the order of the row.
Values = list[Any]


class _RowReader(app_spec.Reader):
    def __init__(self) -> None:
        super().__init__(SECTION, COLUMNS, "compared records")
        self.rows: list[tuple[str, int, dict[str, str]]] = []

    def take(self, path: str, n: int, row: dict[str, str]) -> None:
        self.rows.append((path, n, row))


def read(files: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """The rows of the `Compared records` sections of the spec files, for the manifest key
    `compared_records`. `files` holds the path and the text of each spec file. Raise ConfigError
    if a part of a section is not valid, so the test does not start with a row that the compare
    cannot use."""
    reader = _RowReader()
    for path, text in files:
        reader.file(path, text)
    for p in reader.records():
        raise ConfigError(f"{p['file']} line {p['line']}: {p['problem']}")
    out: list[dict[str, Any]] = []
    for path, n, cells in reader.rows:
        plain = {k: cells.get(k, "").replace("`", "").strip() for k in COLUMNS}
        row = {
            "source": plain["source"].lower(),
            "name": plain["name"],
            "fields": [f.strip() for f in plain["fields"].split(",")],
        }
        problem = _row_problem(row)
        if len(out) >= MAX_ROWS:
            problem = f"the app spec has more than {MAX_ROWS} Compared records rows"
        elif problem is None and any(_key(r) == _key(row) for r in out):
            problem = "the record has an earlier Compared records row"
        if problem is not None:
            raise ConfigError(f"{path} line {n}: {problem}")
        out.append(row)
    return out


def _key(row: dict[str, Any]) -> tuple[str, str]:
    return row["source"], row["name"]


def _row_problem(row: Any) -> str | None:
    """The reason that a value is not a row of the manifest key `compared_records`, or None."""
    if not isinstance(row, dict) or set(row) != set(COLUMNS):
        return "the row does not have the keys " + ", ".join(COLUMNS)
    if row["source"] not in SOURCES:
        return "the Source must be " + ", ".join(SOURCES)
    if not isinstance(row["name"], str) or not row["name"]:
        return "the Compared records row has no Name"
    fields = row["fields"]
    if not isinstance(fields, list) or not fields:
        return "the Compared records row has no Fields"
    for path in fields:
        if not isinstance(path, str) or not all(path.split(".")):
            return "the Fields must be dot paths with a comma between them, such as step, total"
        if row["source"] != "otel" and path.split(".")[0] not in ROOTS:
            return f"the field {path} must start with " + ", ".join(ROOTS)
    if len(set(fields)) != len(fields):
        return "the Fields name one path 2 times"
    return None


def of_manifest(manifest: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The rows of a manifest, or None if its key `compared_records` is not valid. A manifest
    with no key, from a test before the key, has no rows."""
    rows = manifest.get(KEY, [])
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        return None
    return None if any(_row_problem(r) is not None for r in rows) else rows


def _is_item(value: Any) -> bool:
    """True if a value has each field that the compare reads, each with a valid type."""
    return (
        isinstance(value, dict)
        and set(value) >= ITEM_KEYS
        and all(isinstance(value[k], str) for k in TEXTS)
        and all(value[k] is None or isinstance(value[k], str) for k in TEXTS_OR_NULL)
        and all(value[k] is None or type(value[k]) is int for k in NUMBERS_OR_NULL)
    )


def items_of(data: bytes | None) -> list[dict[str, Any]]:
    """The items of the bytes of a trace.jsonl. Raise ValueError if the file is not there or is
    not a trace record."""
    if data is None:
        raise ValueError(f"the test has no {TRACE} that can be read")
    out = []
    try:
        # Split only at "\n", as the record reader does. U+2028 can be in a JSON string.
        for n, line in enumerate(data.decode("utf-8").split("\n"), 1):
            if not line.strip():
                continue
            it = loads(line)
            if not _is_item(it):
                raise ValueError(f"{TRACE} line {n} is not a trace item")
            out.append(it)
    except RecursionError:
        raise ValueError(f"{TRACE} has a value with too many levels") from None
    return out


def _value(it: dict[str, Any], source: str, path: str) -> Any:
    """The value at a dot path in an item, or ABSENT. At an object, the walk takes the longest
    key that the next parts give, because the name of an attribute can have dots. At a string
    with parts left, the walk reads the string as JSON, with each number exact."""
    parts = path.split(".")
    data: Any = it["input"] if source == "otel" and parts[0] not in ROOTS else it
    while parts:
        if isinstance(data, str):
            data = structured(data, exact=True)
        used = 1
        if isinstance(data, dict):
            used = next((n for n in range(len(parts), 0, -1) if ".".join(parts[:n]) in data), 0)
            if not used:
                return ABSENT
            data = data[".".join(parts[:used])]
        elif isinstance(data, list) and parts[0].isascii() and parts[0].isdigit():
            if len(parts[0]) > 9 or int(parts[0]) >= len(data):
                return ABSENT
            data = data[int(parts[0])]
        else:
            return ABSENT
        parts = parts[used:]
    return data


def _number(value: Any) -> Decimal | None:
    """The exact value of a JSON number, or None for a value that is not a finite number."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    try:
        if isinstance(value, Exact):
            number = Decimal(value.text)
        else:
            number = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _same(a: Any, b: Any) -> bool:
    """True if 2 values are equal: numbers as decimal values, strings byte for byte, and lists
    and objects part by part. A value of another type is not equal."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(v, b[k]) for k, v in a.items())
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b, strict=True))
    if a is None or b is None or a is ABSENT or b is ABSENT:
        return a is b
    if isinstance(a, (bool, str)) or isinstance(b, (bool, str)):
        return type(a) is type(b) and bool(a == b)
    x, y = _number(a), _number(b)
    return x is not None and y is not None and x == y


def _equal(a: Values, b: Values) -> bool:
    return all(_same(x, y) for x, y in zip(a, b, strict=True))


def _shown(value: Any) -> str:
    if value is ABSENT:
        return "no value"
    if isinstance(value, Exact):
        text = value.text
    elif isinstance(value, float) and not math.isfinite(value):
        text = str(value)
    else:
        text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= SHOWN else text[:SHOWN] + "..."


def _by_turn(
    rows: list[dict[str, Any]], items: list[dict[str, Any]]
) -> dict[int | None, list[tuple[int, Values]]]:
    """The items of each turn that match a row, in the order of the trace: the index of the row
    and the value of each of its fields. The items in no turn have the key None."""
    index = {_key(r): n for n, r in enumerate(rows)}
    out: dict[int | None, list[tuple[int, Values]]] = {}
    for it in items:
        for key in approvals.item_keys(it):
            n = index.get(key)
            if n is not None:
                values = [_value(it, rows[n]["source"], path) for path in rows[n]["fields"]]
                out.setdefault(it["turn"], []).append((n, values))
    return out


def _compare_row(row: dict[str, Any], base: str, old: list[Values], new: list[Values]) -> list[str]:
    """The details of the changes of the items of one row in one turn. The equal items at the
    start and at the end pair first, so one lost item in the middle gives one detail."""
    name = f"{row['name']} ({row['source']})"
    start = 0
    while start < min(len(old), len(new)) and _equal(old[start], new[start]):
        start += 1
    end = 0
    while end < min(len(old), len(new)) - start and _equal(old[-1 - end], new[-1 - end]):
        end += 1
    out = []
    for n in range(start, max(len(old), len(new)) - end):
        if n >= len(new) - end:
            out.append(f"{name}: item {n + 1} of the base test {base} is missing in this test")
        elif n >= len(old) - end:
            out.append(f"{name}: item {n + 1} of this test is not in the base test {base}")
        else:
            for path, a, b in zip(row["fields"], old[n], new[n], strict=True):
                if not _same(a, b):
                    text = f"{_shown(a)} in the base test {base}, {_shown(b)} in this test"
                    out.append(f"{name}: item {n + 1}: {path}: {text}")
    return out


def compare(
    rows: list[dict[str, Any]], base: str, old: list[dict[str, Any]], new: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The findings of the compare of the items of the base test (`old`) with the items of the
    new test. A field with no value in each item of the 2 tests is a finding of its own, so a
    declared compare never passes with no data."""
    sides = _by_turn(rows, old), _by_turn(rows, new)
    found: list[dict[str, Any]] = []
    turns = sorted({t for side in sides for t in side if t is not None})
    every: list[int | None] = [*turns, None]
    for turn in every:
        a, b = sides[0].get(turn, []), sides[1].get(turn, [])
        details = []
        for n, row in enumerate(rows):
            details += _compare_row(
                row, base, [v for i, v in a if i == n], [v for i, v in b if i == n]
            )
        orders = [i for i, _ in a], [i for i, _ in b]
        if orders[0] != orders[1] and sorted(orders[0]) == sorted(orders[1]):
            details.append(f"the order of the records is not the order of the base test {base}")
        where = "" if turn is not None else " (in no turn)"
        found += [{"check": CHANGED, "turn": turn, "detail": d + where} for d in details]
    seen = [v for side in sides for entries in side.values() for v in entries]
    for n, row in enumerate(rows):
        name = f"{row['name']} ({row['source']})"
        values = [v for i, v in seen if i == n]
        details = []
        if not values:
            details.append(f"{name}: no item in this test and in the base test {base}")
        else:
            for k, path in enumerate(row["fields"]):
                if all(v[k] is ABSENT for v in values):
                    details.append(
                        f"{name}: no item has a value at {path} in this test and in the base "
                        f"test {base}"
                    )
        found += [{"check": NO_DATA, "turn": None, "detail": d} for d in details]
    return found


def of_bytes(
    rows: list[dict[str, Any]] | None, base: str, old: bytes | None, new: bytes | None
) -> list[dict[str, Any]]:
    """The findings of the compare of 2 trace records. Rows that are not valid, or a record that
    cannot be read, give one finding with no turn, so the compare fails closed."""
    if rows is None:
        detail = f"the key {KEY} of manifest.json is not valid"
        return [{"check": CHANGED, "turn": None, "detail": detail}]
    if not rows:
        return []
    sides = []
    for side, data in ((f"the base test {base}", old), ("this test", new)):
        try:
            sides.append(items_of(data))
        except ValueError as e:
            detail = f"the records of {side} cannot be compared: {e}"
            return [{"check": CHANGED, "turn": None, "detail": detail}]
    return compare(rows, base, sides[0], sides[1])


def read_trace(folder: Path) -> bytes | None:
    try:
        return (folder / TRACE).read_bytes()
    except OSError:
        return None
