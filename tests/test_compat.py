"""The compatibility matrix and the freeze of verdict.json version 1 (#579).

The matrix is conformance/compat/matrix.json, and docs/reference/compatibility.md shows it. If a
version of the record, the spec or verdict.json changes and the matrix does not, a test here fails.
"""

from __future__ import annotations

import json
import sys
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from nookku import record, verdict

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import compat_matrix

ROOT = Path(__file__).resolve().parent.parent
COMPAT = ROOT / "conformance" / "compat"
PAGE = ROOT / "docs" / "reference" / "compatibility.md"
ROWS: list[dict[str, Any]] = json.loads((COMPAT / "matrix.json").read_text("utf-8"))["rows"]
PIN: dict[str, Any] = json.loads((COMPAT / "verdict_v1.json").read_text("utf-8"))
VERDICTS = sorted(ROOT.glob("conformance/verdict/*/expect_verdict.json"))
FIX = "Run scripts/compat_matrix.py in a clone with the tags, and update the page (#579)."


def test_the_last_row_has_the_versions_of_the_working_tree() -> None:
    last = ROWS[-1]
    assert last["to"] is None
    now = compat_matrix.cells(compat_matrix.tree)
    assert {k: last[k] for k in now} == now, FIX


def test_the_last_row_has_the_versions_of_the_code() -> None:
    last = ROWS[-1]
    written = {record.VERSION, record.FAILED_STREAM_VERSION, record.STREAM_PART_VERSION}
    assert set(last["writes"]) == written | {record.ATTACHMENTS_VERSION}, FIX
    assert set(last["reads"]) == {*record.VERSIONS, record.STREAM_PART_VERSION}, FIX
    assert last["verdict"]["v"] == verdict.VERSION, FIX


def test_the_rows_follow_the_releases() -> None:
    released = [r for r in ROWS if r["from"] != compat_matrix.UNRELEASED]
    for row in released[:-1]:
        assert compat_matrix._key(row["from"]) <= compat_matrix._key(row["to"])
    for before, after in pairwise(released):
        assert compat_matrix._key(before["to"]) < compat_matrix._key(after["from"])
    for before, after in pairwise(ROWS):
        assert {k: v for k, v in before.items() if k not in ("from", "to")} != {
            k: v for k, v in after.items() if k not in ("from", "to")
        }


def test_each_reader_reads_each_older_row() -> None:
    for before, after in pairwise(ROWS):
        assert set(before["reads"]) <= set(after["reads"])
        assert set(before["writes"]) <= set(after["reads"])


def test_the_page_shows_the_matrix() -> None:
    assert compat_matrix.table(ROWS) in PAGE.read_text("utf-8"), FIX


def test_the_spec_gives_the_pinned_fields_of_verdict_json() -> None:
    fields = PIN["fields"]
    found = compat_matrix._verdict((ROOT / "SPEC.md").read_text("utf-8"))
    assert found == {
        "v": PIN["v"],
        "fields": [f for f, spec in fields.items() if spec["required"]],
        "optional": [f for f, spec in fields.items() if not spec["required"]],
    }
    assert ROWS[-1]["verdict"] == found


def _type(value: Any, name: str) -> bool:
    if name.endswith(" or null") and value is None:
        return True
    kind = name.removesuffix(" or null")
    checks = {
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "string": lambda v: isinstance(v, str),
        "object": lambda v: isinstance(v, dict),
        "list": lambda v: isinstance(v, list),
    }
    return checks[kind](value)


def _problems(report: dict[str, Any]) -> list[str]:
    """Each difference of a verdict.json from the pin of version 1."""
    fields: dict[str, Any] = PIN["fields"]
    out = [f"unknown field {k}" for k in report if k not in fields]
    for name, spec in fields.items():
        if name not in report:
            if spec["required"]:
                out.append(f"no field {name}")
            continue
        value = report[name]
        if not _type(value, spec["type"]):
            out.append(f"{name} is not {spec['type']}")
            continue
        if "values" in spec and value not in spec["values"]:
            out.append(f"{name} is {value!r}")
        items = value.values() if isinstance(value, dict) else value
        if "items" in spec and not all(_type(i, spec["items"]) for i in items):
            out.append(f"an item of {name} is not {spec['items']}")
        shape = PIN["objects"].get(name)
        if not shape:
            continue
        for item in [value] if isinstance(value, dict) else value:
            if list(item) != list(shape):
                out.append(f"the fields of {name} are {list(item)}")
            out += [f"{name}.{k} is not {t}" for k, t in shape.items() if not _type(item.get(k), t)]
    return out


@pytest.mark.parametrize("path", VERDICTS, ids=[p.parent.name for p in VERDICTS])
def test_each_expected_verdict_keeps_version_1(path: Path) -> None:
    assert _problems(json.loads(path.read_text("utf-8"))) == []


def test_the_cases_use_each_pinned_field() -> None:
    seen: set[str] = set()
    for path in VERDICTS:
        seen |= set(json.loads(path.read_text("utf-8")))
    assert seen == set(PIN["fields"])


@pytest.mark.parametrize(
    "change",
    [
        {"extra": 1},
        {"v": 2},
        {"verdict": "unknown"},
        {"classes": [{"check": "agent_error", "count": 0, "verdict": "pass"}]},
        {"adjudications": {"mismatches": 1}},
    ],
)
def test_a_change_of_a_field_breaks_the_pin(change: dict[str, Any]) -> None:
    report = json.loads(VERDICTS[0].read_text("utf-8")) | change
    assert _problems(report)


def test_a_missing_field_breaks_the_pin() -> None:
    report = json.loads(VERDICTS[0].read_text("utf-8"))
    del report["problems"]
    assert _problems(report) == ["no field problems"]
