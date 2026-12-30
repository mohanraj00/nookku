"""The compatibility matrix and the freeze of verdict.json version 1 (#579).

The matrix is conformance/compat/matrix.json, and docs/reference/compatibility.md shows it. If a
version of the record, the spec or verdict.json changes and the matrix does not, a test here fails.
"""

from __future__ import annotations

import json
import re
import subprocess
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
    assert set(last["writes"]) == written | {
        record.ATTACHMENTS_VERSION,
        record.STRUCTURED_INPUT_VERSION,
    }, FIX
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


def test_an_unreleased_row_follows_a_closed_row() -> None:
    if ROWS[-1]["from"] == compat_matrix.UNRELEASED:
        assert len(ROWS) > 1 and ROWS[-2]["to"] is not None, FIX


@pytest.mark.parametrize(("version", "first"), [("0.7.0", "unreleased"), ("0.8.0", "0.8.0")])
def test_a_new_value_in_the_working_tree_closes_the_last_released_row(
    monkeypatch: pytest.MonkeyPatch, version: str, first: str
) -> None:
    def run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 0, stdout="v0.6.0\nv0.7.0\n")

    def cells(read: Any) -> dict[str, Any]:
        spec = "1.1" if read is compat_matrix.tree else "1.0"
        return {"package": "nookku", "spec": spec, "writes": [], "reads": [], "verdict": None}

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(compat_matrix, "_at", lambda tag: tag)
    monkeypatch.setattr(compat_matrix, "cells", cells)
    monkeypatch.setattr(compat_matrix, "tree", lambda path: f'__version__ = "{version}"\n')
    rows = compat_matrix.matrix()
    assert [(r["from"], r["to"]) for r in rows] == [("0.6.0", "0.7.0"), (first, None)]
    shown = compat_matrix.table(rows)
    assert "| 0.6.0 to 0.7.0 |" in shown
    assert "0.7.0 and later" not in shown


def test_each_reader_reads_each_older_row() -> None:
    for before, after in pairwise(ROWS):
        assert set(before["reads"]) <= set(after["reads"])
        assert set(before["writes"]) <= set(after["reads"])


# The sentence of SPEC.md and of the page that gives the row versions of a spec version (#735).
INCLUDES = re.compile(r"Spec version (\d+\.\d+) includes the row versions `([\d.]+)` to `([\d.]+)`")


def spec_rule_problems(rows: list[dict[str, Any]]) -> list[str]:
    """Each row from spec version 1.0 whose row versions change while its spec version does not."""
    out = []
    for before, after in pairwise(rows):
        if compat_matrix._key(after["spec"]) < (1, 0):
            continue
        same_rows = (before["writes"], before["reads"]) == (after["writes"], after["reads"])
        if not same_rows and before["spec"] == after["spec"]:
            spec = after["spec"]
            out.append(f"{after['from']}: the row versions change, and the spec stays {spec}")
    return out


def test_the_first_line_of_the_spec_gives_the_spec_of_the_last_row() -> None:
    first = (ROOT / "SPEC.md").read_text("utf-8").split("\n", 1)[0]
    assert first == f"# Nookku specification, v{ROWS[-1]['spec']}", FIX


@pytest.mark.parametrize("path", [ROOT / "SPEC.md", PAGE], ids=["SPEC.md", "compatibility.md"])
def test_the_spec_version_names_the_row_versions_that_it_reads(path: Path) -> None:
    found = INCLUDES.search(path.read_text("utf-8"))
    assert found, FIX
    reads = ROWS[-1]["reads"]
    assert found.groups() == (ROWS[-1]["spec"], reads[0], reads[-1]), FIX


def test_a_new_row_version_needs_a_new_spec_version() -> None:
    assert spec_rule_problems(ROWS) == [], FIX


def test_the_rule_finds_a_new_row_version_with_the_same_spec_version() -> None:
    last = ROWS[-1]
    later = {**last, "from": "9.0.0", "writes": [*last["writes"], "9.9"]}
    later["reads"] = [*last["reads"], "9.9"]
    assert spec_rule_problems([last, later]) == [
        f"9.0.0: the row versions change, and the spec stays {last['spec']}"
    ]
    assert spec_rule_problems([last, {**later, "spec": "9.0"}]) == []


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
