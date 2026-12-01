"""The hand-written cases of the differential records (SPEC.md section 7.19)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from nookku import differential, record, script, seal

ROOT = Path(__file__).resolve().parent.parent
CASES = sorted(p for p in (ROOT / "conformance" / "differential").iterdir() if p.is_dir())


def _script(messages: list[str]) -> bytes:
    return "".join(json.dumps({"said": m}) + "\n" for m in messages).encode()


def _tap(folder: Path, messages: list[str], replies: list[str]) -> None:
    path = folder / "tap.jsonl"
    path.unlink(missing_ok=True)
    exchanges = record.Writer(path)
    for m, reply in zip(messages, replies, strict=True):
        exchanges.append({"type": "exchange", "input": m, "status": 200, "reply": reply})


def _test(folder: Path, given: dict, messages: list[str]) -> None:
    """A sealed test folder with the manifest, the script copy and the records of a subject."""
    messages = given.get("script", messages)
    body = _script(messages)
    folder.mkdir(parents=True)
    manifest = {
        "test": folder.name,
        "entry": given["entry"],
        "script": {"source": None, "file": "script.jsonl", "sha256": script.sha256(body)},
    }
    (folder / "manifest.json").write_text(json.dumps(manifest))
    (folder / "script.jsonl").write_bytes(body)
    relay = record.Writer(folder / "relay.jsonl")
    for m in messages:
        relay.append({"type": "turn", "harness": "script", "said": m, "shown": "", "ok": True})
    _tap(folder, messages, given["tap"])
    seal.write(folder)
    if "tap_after_seal" in given:
        _tap(folder, messages, given["tap_after_seal"])


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_each_case_gives_its_result(case: Path, tmp_path: Path) -> None:
    given = json.loads((case / "case.json").read_text(encoding="utf-8"))
    data = _script(given["messages"])
    tests_dir = tmp_path / "tests"
    rows = []
    for subject in given["subjects"]:
        side, error = subject["side"], subject.get("error")
        folder = None if error is not None else tests_dir / f"t-{side}"
        if folder is not None:
            _test(folder, subject, given["messages"])
        rows.append(
            differential.subject_row(side, subject["entry"], subject["subject"], folder, error)
        )
    ledger = {
        "v": 1,
        "differential": "differential-case",
        "tests_dir": str(tests_dir),
        "case_set": {"file": "script.jsonl", "sha256": script.sha256(data)},
        "rule": given["rule"],
        "subjects": rows,
    }
    expect = json.loads((case / "expect_result.json").read_text(encoding="utf-8"))
    expect["case_set"]["sha256"] = script.sha256(data)
    evidence = differential.read_evidence(ledger)
    assert differential.compute("differential-case", data, ledger, evidence) == expect
