"""The summary of what a gate result covers, from the command (SPEC.md section 7.15, "What a
result covers", #855). The cases `coverage_*` of conformance/gate/ give the lines."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_gate import CASES, _case_run
from test_gate_release import _record, _release, _seal_gate
from test_gate_variants import DIGESTS, run, shop

from nookku import gate, gate_coverage, seal
from nookku.cli import main

NO_LIMIT = next(c for c in CASES if c.name == "coverage_no_limit")
SUBJECT = "sha256:ab12cd34"


def _gate(root: Path, tmp: Path) -> Path:
    """A sealed gate folder of the case `coverage_no_limit`."""
    data, inputs, ledger, copies = _case_run(NO_LIMIT, tmp / "case")
    _seal_gate(root, "gate-stock", data, inputs, ledger, copies)
    return gate.folder_of(root) / "gate-stock"


def _show(capsys: pytest.CaptureFixture[str], folder: Path, *more: str) -> tuple[int, str]:
    code = main(["gate", "verify", str(folder), "--root", str(folder.parent), *more])
    return code, capsys.readouterr().out


def test_verify_prints_the_summary_before_the_verdict_and_not_in_the_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _gate(tmp_path / "shop", tmp_path)
    code, text = _show(capsys, folder)
    expect = json.loads((NO_LIMIT / "expect_coverage.json").read_text("utf-8"))
    lines = text.splitlines()
    start = lines.index(gate_coverage.HEAD)
    assert code == 0
    assert lines[start:] == [*expect, f"Gate verdict: pass. Subject: {SUBJECT}"]
    code, text = _show(capsys, folder, "--json")
    stored = json.loads((folder / gate.RESULT).read_text())
    assert code == 0 and json.loads(text) == {"gate": str(folder), "result": stored}


def test_a_result_that_cannot_be_used_has_no_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _gate(tmp_path / "shop", tmp_path)
    result = json.loads((folder / gate.RESULT).read_text())
    (folder / gate.RESULT).write_text(json.dumps({**result, "subject": "sha256:other"}))
    seal.write(folder)
    code, text = _show(capsys, folder)
    assert code == 2 and "cannot be used" in text and gate_coverage.HEAD not in text


def test_a_release_record_of_red_green_red_passes_and_does_not_list_the_red_results(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # SPEC.md section 7.20: the record does not show a gate result that nobody named.
    root = shop(tmp_path, lambda top: top.pop("variants"))
    config = root / ".nookku" / "config.json"
    good = json.loads(config.read_text())
    bad = {**good, "entry": good["entries"][next(iter(DIGESTS))]}
    verdicts, ids = [], []
    for conf in (bad, good, bad):
        config.write_text(json.dumps(conf))
        _, out = run(root, capsys, {})
        verdicts.append(out["result"]["verdict"])
        ids.append(Path(out["gate"]).name)
    assert verdicts == ["fail", "pass", "fail"]
    path = _release(root, [("gate.json", (root / "gate.json").read_bytes())])
    code, out = _record(capsys, root, path, ids[1])
    record = out["result"]
    assert code == 0 and record["verdict"] == "pass"
    assert record["named"] == [ids[1]] and record["refused"] == []
    assert ids[0] not in json.dumps(record) and ids[2] not in json.dumps(record)


def test_a_line_names_8_items_at_most_and_counts_the_others() -> None:
    names = [f"check-{n}" for n in range(1, 11)]
    assert gate_coverage.named(8, names[:8]).endswith("check-7, check-8).")
    assert gate_coverage.named(10, names).endswith("check-8 and 2 more).")
