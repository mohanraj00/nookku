"""The release record of `nookku gate release` (SPEC.md section 7.20, #765).

The gate folders are real sealed gate results, made from the gate cases with the helper of
tests/test_gate.py. The pin of the contract is conformance/compat/gate_release_v1.json.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from test_finding_record import _valid
from test_gate import _case_run
from test_gate_plan import log_of

from nookku import commands, gate, gate_release, seal
from nookku.cli import main

ROOT = Path(__file__).resolve().parent.parent
GATE_CASES = ROOT / "conformance" / "gate"
CASES = sorted(p for p in (ROOT / "conformance" / "release").iterdir() if p.is_dir())
PIN: dict[str, Any] = json.loads(
    (ROOT / "conformance" / "compat" / "gate_release_v1.json").read_text("utf-8")
)
SCHEMA: dict[str, Any] = json.loads(
    (ROOT / "src" / "nookku" / "gate_release.schema.json").read_text("utf-8")
)
GATE_PAGE = (ROOT / "docs" / "reference" / "commands" / "gate.md").read_text("utf-8")
PAGE = GATE_PAGE[GATE_PAGE.index("## `nookku gate release`") :]
SPEC = (ROOT / "SPEC.md").read_text("utf-8")
SUBJECT = "sha256:ab12cd34"
STOCK, REFUSALS = "gates/stock.json", "gates/refusals.json"


def _gate(root: Path, tmp: Path, case: str, gate_id: str, subject: str) -> bytes:
    """A sealed gate folder with the result of a gate case, and the bytes of its gate file. Each
    test of the gate gets the name <gate id>-<name>. The seal copies of all test folders are in
    one folder, so 2 gates must not have a test folder with the same name."""
    copy = tmp / f"case-{gate_id}"
    copy.mkdir(parents=True)
    given = json.loads((GATE_CASES / case / "case.json").read_text("utf-8"))
    top = json.loads((GATE_CASES / case / "gate.json").read_text("utf-8"))
    for test in top["tests"]:
        test["name"] = f"{gate_id}-{test['name']}"
    for key in ("tests", "errors"):
        given[key] = {f"{gate_id}-{k}": v for k, v in given.get(key, {}).items()}
    (copy / "case.json").write_text(json.dumps(given))
    (copy / "gate.json").write_text(json.dumps(top))
    data, inputs, ledger, copies = _case_run(copy, tmp / gate_id)
    ledger |= {"subject": subject}
    _seal_gate(root, gate_id, data, inputs, ledger, copies)
    return data


def _seal_gate(
    root: Path, gate_id: str, data: bytes, inputs: dict, ledger: dict, copies: dict
) -> None:
    ledger["gate"] = gate_id
    folder = gate.folder_of(root) / gate_id
    for test, files in inputs.items():
        (folder / gate.INPUTS / test).mkdir(parents=True)
        for file, body in files.items():
            (folder / gate.INPUTS / test / file).write_bytes(body)
    (folder / gate.GATE_FILE).write_bytes(data)
    (folder / gate.RUN).write_text(json.dumps(ledger))
    result = gate.compute(gate_id, data, inputs, ledger, gate.read_evidence(ledger), copies)
    (folder / gate.RESULT).write_text(json.dumps(result))
    seal.write(folder)
    assert gate.verify(folder)[0] is not None


def _shop(
    tmp_path: Path, stock: str = "pass", refusals: str = "pass", subject: str = SUBJECT
) -> tuple[Path, Path]:
    """A project with 2 gate results, gate-stock and gate-refusals, and a release file that
    requires their 2 gate files."""
    root = tmp_path / "shop"
    a = _gate(root, tmp_path, stock, "gate-stock", SUBJECT)
    b = _gate(root, tmp_path, refusals, "gate-refusals", subject)
    return root, _release(root, [(STOCK, a), (REFUSALS, b)])


def _release(root: Path, files: list[tuple[str, bytes]]) -> Path:
    path = root / "gates" / "release.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"path": p, "sha256": seal.sha256_of(d)} for p, d in files]
    path.write_text(json.dumps({"release": "shop-2.4.0", "subject": SUBJECT, "gates": rows}))
    return path


def _cli(capsys: pytest.CaptureFixture[str], root: Path, *argv: str) -> tuple[int, dict]:
    code = main(["gate", "release", *argv, "--root", str(root), "--json"])
    return code, json.loads(capsys.readouterr().out)


def _record(
    capsys: pytest.CaptureFixture[str], root: Path, path: Path, *names: str
) -> tuple[int, dict]:
    return _cli(capsys, root, str(path), *(w for n in names for w in ("--gate", n)))


BOTH = ("gate-stock", "gate-refusals")


def test_all_gate_results_pass_and_the_record_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path)
    code, out = _record(capsys, root, path, *BOTH)
    assert code == 0, out
    record = out["result"]
    assert record["verdict"] == "pass" and record["refused"] == []
    assert record["release"] == "shop-2.4.0" and record["subject"] == SUBJECT
    assert [(g["path"], g["gate"], g["verdict"]) for g in record["gates"]] == [
        (STOCK, "gate-stock", "pass"),
        (REFUSALS, "gate-refusals", "pass"),
    ]
    folder = Path(out["gate"])
    assert folder.parent == gate_release.folder_of(root.resolve())
    copy = seal.copy_files("gate-stock") or {}
    assert record["gates"][0]["result_sha256"] == copy[gate.RESULT]
    assert record["release_sha256"] == seal.sha256_of(path.read_bytes())
    assert json.loads((folder / gate_release.RECORD).read_text()) == record
    assert _valid(record, SCHEMA)
    assert _cli(capsys, root, "verify") == (0, out)


@pytest.mark.parametrize(
    ("refusals", "code", "verdict"),
    [("fail", 1, "fail"), ("inconclusive_provider_limit", 3, "inconclusive")],
)
def test_one_gate_result_that_fails_or_is_inconclusive_sets_the_verdict(
    refusals: str, code: int, verdict: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, refusals=refusals)
    found, out = _record(capsys, root, path, *BOTH)
    assert (found, out["result"]["verdict"]) == (code, verdict)
    assert out["result"]["gates"][1]["verdict"] == verdict
    assert _cli(capsys, root, "verify")[0] == code


def test_a_required_gate_file_with_no_gate_result_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path)
    code, out = _record(capsys, root, path, "gate-stock")
    assert code == 1
    assert out["result"]["gates"][1] | {"sha256": None} == {
        "path": REFUSALS,
        "sha256": None,
        "gate": None,
        "result_sha256": None,
        "verdict": None,
    }


def test_a_gate_result_of_another_subject_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, subject="sha256:ffff0000")
    code, out = _record(capsys, root, path, *BOTH)
    assert code == 1
    refused = out["result"]["refused"]
    assert [(r["gate"], r["reason"]) for r in refused] == [("gate-refusals", "other_subject")]
    assert "sha256:ffff0000" in refused[0]["text"]
    assert out["result"]["gates"][1]["gate"] is None


def test_a_gate_file_with_another_digest_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, _ = _shop(tmp_path)
    stock = (gate.folder_of(root) / "gate-stock" / gate.GATE_FILE).read_bytes()
    path = _release(root, [(STOCK, stock), (REFUSALS, b"another gate file")])
    code, out = _record(capsys, root, path, *BOTH)
    assert code == 1
    refused = out["result"]["refused"]
    assert [(r["gate"], r["reason"]) for r in refused] == [("gate-refusals", "other_gate_file")]


def test_2_gate_results_of_one_gate_file_refuse_the_second(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path)
    # A second gate result of the gate file of gate-stock, with the same test folders.
    stock = gate.folder_of(root) / "gate-stock"
    data = (stock / gate.GATE_FILE).read_bytes()
    ledger = json.loads((stock / gate.RUN).read_text())
    inputs = {
        d.name: {f.name: f.read_bytes() for f in d.iterdir()}
        for d in (stock / gate.INPUTS).iterdir()
    }
    _seal_gate(root, "gate-again", data, inputs, ledger, {})
    code, out = _record(capsys, root, path, "gate-stock", "gate-again", "gate-refusals")
    assert code == 1
    refused = out["result"]["refused"]
    assert [(r["gate"], r["reason"]) for r in refused] == [("gate-again", "same_gate_file")]


def test_a_gate_result_that_cannot_be_verified_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path)
    (gate.folder_of(root) / "gate-refusals" / gate.RESULT).write_text("{}")
    code, out = _record(capsys, root, path, "gate-stock", "gate-refusals", "gate-none")
    assert code == 1
    refused = out["result"]["refused"]
    assert [(r["gate"], r["reason"]) for r in refused] == [
        ("gate-refusals", "not_verified"),
        ("gate-none", "not_verified"),
    ]
    assert refused[1]["text"] == "no gate folder gate-none"
    # The record keeps its refusals, so it verifies with the same verdict.
    assert _cli(capsys, root, "verify")[0] == 1


def test_a_result_json_that_changes_after_the_record_fails_the_verify(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path)
    assert _record(capsys, root, path, *BOTH)[0] == 0
    result = gate.folder_of(root) / "gate-refusals" / gate.RESULT
    result.write_text(json.dumps(json.loads(result.read_text()), indent=2))
    code, out = _cli(capsys, root, "verify")
    assert code == 2 and "result" not in out
    assert "The new record refuses gate-refusals" in out["error"]
    # A new seal of the gate folder makes the gate result valid again, but it is another file.
    seal.write(result.parent)
    assert gate.verify(result.parent)[0] is not None
    code, out = _cli(capsys, root, "verify")
    assert code == 2
    assert f"The gate result of {REFUSALS} is not the gate result of the record." in out["error"]


def test_a_record_that_changes_after_its_seal_fails_the_verify(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, refusals="fail")
    _, out = _record(capsys, root, path, *BOTH)
    folder = Path(out["gate"])
    changed = out["result"] | {"verdict": "pass"}
    (folder / gate_release.RECORD).write_text(json.dumps(changed))
    code, found = _cli(capsys, root, "verify", folder.name)
    assert code == 2
    assert found["error"].startswith("The release record cannot be used. The seal of the release")
    # A new seal over the changed record does not help: the process computes the record again.
    seal.write(folder)
    code, found = _cli(capsys, root, "verify", folder.name)
    assert code == 2 and "is not the record of the sealed release file" in found["error"]


@pytest.mark.parametrize(
    ("body", "error"),
    [
        (b"not json", "the release file is not UTF-8 JSON"),
        (b'{"release": "r", "subject": "s"}', "an object with only release, subject, gates"),
        (b'{"release": "r", "release": "r", "subject": "s", "gates": []}', "no repeated key"),
        (b'{"release": "", "subject": "s", "gates": []}', "release must be a string of 1 to"),
        (b'{"release": "r", "subject": "a\\nb", "gates": []}', "subject must have no control"),
        (b'{"release": "r", "subject": "s", "gates": []}', "gates must be a list of 1 to 200"),
        (b'{"release": "r", "subject": "s", "gates": [{"path": "g"}]}', "only path and sha256"),
        (
            b'{"release": "r", "subject": "s", "gates": [{"path": "/g", "sha256": "%s"}]}'
            % (b"a" * 64),
            "must be relative",
        ),
        (
            b'{"release": "r", "subject": "s", "gates": [{"path": "g", "sha256": "%s"}]}'
            % (b"A" * 64),
            "64 lowercase hex digits",
        ),
        (
            b'{"release": "r", "subject": "s", "gates": [{"path": "g", "sha256": "%s"}, '
            b'{"path": "h", "sha256": "%s"}]}' % (b"a" * 64, b"a" * 64),
            "2 gate files have the same sha256",
        ),
    ],
)
def test_a_release_file_that_breaks_a_rule_is_refused(body: bytes, error: str) -> None:
    with pytest.raises(gate_release.ReleaseError) as e:
        gate_release.parse(body)
    assert error in str(e.value)


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        (["{release}"], "name each gate result with --gate ID"),
        (["{release}", "--gate", "t-1"], "t-1 is not a gate ID"),
        (["{release}", "--gate", "gate-1", "--gate", "gate-1"], "a gate ID is named 2 times"),
        (["{release}", "extra", "--gate", "gate-1"], "one release file only, not extra"),
        (["missing.json", "--gate", "gate-1"], "cannot read the release file"),
        (["verify", "--gate", "gate-1"], "verify takes no --gate"),
        (["verify", "release-none"], "no release record release-none"),
    ],
)
def test_an_input_that_is_not_valid_exits_with_2_and_writes_no_record(
    argv: list[str], error: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path)
    code, out = _cli(capsys, root, *(str(path) if w == "{release}" else w for w in argv))
    assert code == 2 and set(out) == {"error"} and error in out["error"]
    assert not gate_release.folder_of(root).exists()


@pytest.mark.parametrize(
    ("command", "denied"),
    [
        ("nookku gate release gates/release.json --gate gate-1", True),
        ("nookku gate release --gate gate-1 gates/release.json", True),
        # A flag value can be the word verify, so a flag between the words is denied.
        ("nookku gate release --gate verify gates/release.json", True),
        ("nookku gate release --root verify gates/release.json --gate gate-1", True),
        ("nookku gate release --json verify", True),
        ("nookku gate --root . release verify", True),
        ("bash -c 'nookku gate release r.json --gate gate-1'", True),
        # A group makes the check read the text. A release file can start with verify.
        ("(nookku gate release verify.json --gate gate-1)", True),
        ("nookku gate release verify-1.json --gate gate-1", True),
        # Bash keeps other white space in the word.
        ("(nookku gate release verify\r.json --gate gate-1)", True),
        ("(nookku gate release verify\x0b.json --gate gate-1)", True),
        ("(nookku gate release verify\x0c.json --gate gate-1)", True),
        ("(nookku gate release verify\u00a0.json --gate gate-1)", True),
        ("(nookku gate release verify\tr.json)", False),
        ("(nookku gate release verify)", False),
        ("(nookku gate release verify release-1; true)", False),
        ("nookku gate release verify", False),
        ("nookku gate release verify release-20261130-101010-0a1b2c3d --json", False),
        ("uv run nookku gate release verify --root .", False),
        ('nookku gate release verify "$R"', False),
    ],
)
def test_the_relay_denies_a_release_record_of_the_model(command: str, denied: bool) -> None:
    assert (commands.drive(command) is not None) == denied


def test_the_text_rule_denies_a_release_record_and_lets_verify_pass() -> None:
    assert commands.DRIVE_TEXT.search("nookku gate release r.json --gate gate-1") is not None
    assert commands.DRIVE_TEXT.search("nookku gate release verify") is None
    assert commands.DRIVE_TEXT.search("nookku gate release verify.json --gate g") is not None
    assert commands.DRIVE_TEXT.search("nookku gate verify.json") is not None
    assert commands.DRIVE_TEXT.search("nookku gate release verify) ") is None


def _log(plan: str, attempts: list) -> bytes:
    rows: list[dict] = []
    for path, number, gate_id, outcome, retry in attempts:
        start = {"type": "start", "plan": plan, "path": path, "subject": SUBJECT}
        rows.append(start | {"attempt": number, "retry": retry})
        end = {"type": "end", "start": len(rows), "gate": gate_id, "result_sha256": None}
        rows.append(end | {"outcome": outcome, "error": None})
    return log_of(rows, None)


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_each_case_gives_its_record(case: Path) -> None:
    given = json.loads((case / "case.json").read_text("utf-8"))
    data = (case / "release.json").read_bytes()
    expect = json.loads((case / "expect_record.json").read_text("utf-8"))
    expect["release_sha256"] = seal.sha256_of(data)
    planned = None
    if "plan" in given:
        plan = json.dumps(given["plan"]).encode()
        sha = expect["plan"]["sha256"] = seal.sha256_of(plan)
        planned = (plan, _log(sha, given["log"]))
    found = gate_release.compute("release-case", data, given["named"], given["gates"], planned)
    assert found == expect
    assert _valid(found, SCHEMA)


def test_the_cases_cover_each_verdict_and_each_reason() -> None:
    records = [json.loads((c / "expect_record.json").read_text("utf-8")) for c in CASES]
    assert {r["verdict"] for r in records} == set(PIN["fields"]["verdict"]["values"])
    assert {f["reason"] for r in records for f in r["refused"]} == set(PIN["reasons"])
    assert any(g["gate"] is None for r in records for g in r["gates"])
    for key, form in PIN["optional_gate_keys"].items():
        rows = [g for r in records for g in r["gates"]]
        assert [g[key] for g in rows if key in g] == form["values"]


def test_the_code_the_schema_and_the_spec_keep_the_pinned_fields() -> None:
    record = json.loads((CASES[0] / "expect_record.json").read_text("utf-8"))
    record["release_sha256"] = "ab" * 32
    more = set(PIN["optional_fields"])
    assert set(record) == set(PIN["fields"])
    assert set(SCHEMA["properties"]) == {*PIN["fields"], *more}
    assert SCHEMA["required"] == list(PIN["fields"])
    assert list(SCHEMA["properties"]["gates"]["items"]["required"]) == PIN["gate_keys"]
    optional = set(PIN["optional_gate_keys"])
    assert set(SCHEMA["properties"]["gates"]["items"]["properties"]) == {
        *PIN["gate_keys"],
        *optional,
    }
    assert list(SCHEMA["properties"]["refused"]["items"]["required"]) == PIN["refused_keys"]
    assert (
        SCHEMA["properties"]["refused"]["items"]["properties"]["reason"]["enum"] == (PIN["reasons"])
    )
    assert SCHEMA["properties"]["verdict"]["enum"] == PIN["fields"]["verdict"]["values"]
    section = SPEC[SPEC.index("### 7.20 Release record") :]
    for name in [
        *PIN["fields"],
        *more,
        *PIN["gate_keys"],
        *optional,
        *PIN["refused_keys"],
        *PIN["reasons"],
    ]:
        assert f"`{name}`" in section, name
    for wrong in ({"v": 2}, {"verdict": "unknown"}, {"gates": []}):
        assert not _valid(record | wrong, SCHEMA)
    trust = PIN["optional_gate_keys"]["entry_trust"]["values"][0]
    assert _valid(record | {"gates": [g | {"entry_trust": trust} for g in record["gates"]]}, SCHEMA)
    for value in PIN["optional_gate_keys"]["entry_trust"]["values"]:
        rows = [g | {"entry_trust": value} for g in record["gates"]]
        assert _valid(record | {"gates": rows}, SCHEMA), value
    for value in (None, {}, trust | {"mode": "trusted"}, trust | {"runner": "unknown"}):
        rows = [g | {"entry_trust": value} for g in record["gates"]]
        assert not _valid(record | {"gates": rows}, SCHEMA), value


@pytest.mark.parametrize(
    ("command", "outcome"),
    [(command, outcome) for command, codes in PIN["exit_codes"].items() for outcome in codes],
)
def test_each_outcome_has_its_pinned_exit_code_and_json_form(
    command: str,
    outcome: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = gate_release.folder_of(tmp_path) / "release-case"
    folder.mkdir(parents=True)
    record = json.loads((CASES[0] / "expect_record.json").read_text("utf-8"))
    verdicts = PIN["fields"]["verdict"]["values"]
    found = (record | {"verdict": outcome}, None) if outcome in verdicts else (None, "It changed.")

    def run(root: Path, path: Path, names: list[str], plan: str | None) -> Path:
        if outcome == "not valid":
            raise gate_release.ReleaseError("gates must be a list of 1 to 200 gate files")
        return folder

    monkeypatch.setattr(gate_release, "run", run)
    monkeypatch.setattr(gate_release, "verify", lambda *_: found)
    if outcome == "no record":
        monkeypatch.setattr(gate_release, "find", lambda *_: None)
    argv = ["release.json", "--gate", "gate-1"] if command == "release" else ["verify"]
    code, out = _cli(capsys, tmp_path, *argv)
    assert code == PIN["exit_codes"][command][outcome]
    name = "result" if "result" in out else "error"
    form = PIN["verify_json"][name]
    assert set(form["keys"]) <= set(out) <= set(form["keys"]) | set(form.get("optional", {}))
    if command == "verify":
        assert code in form["exit_codes"]


def test_the_page_shows_the_pinned_exit_codes() -> None:
    shown: dict[str, list[int]] = {}
    command = ""
    lines = PAGE[PAGE.index("| Command | Exit code | Meaning |") :].split("\n")[2:]
    for line in lines:
        if not line.startswith("|"):
            break
        cells = [c.strip() for c in line.strip("|").split("|")]
        command = cells[0].strip("`") or command
        shown.setdefault(command, []).append(int(cells[1]))
    pinned = {c: sorted(set(codes.values())) for c, codes in PIN["exit_codes"].items()}
    assert {c: sorted(codes) for c, codes in shown.items()} == pinned
