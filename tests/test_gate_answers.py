"""The answer key of a test of a gate file (SPEC.md section 7.15, "The answer key of a test",
#806): the gate file key `answers`, the refusals before the run, the seal of the key and the
check `answers` of the result."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
from test_gate import ROOT, SUBJECT, TOY_SPEC, _case_run, _folder, _run

from nookku import answer_key, bridge, gate, gate_account, gate_file, policy, seal
from nookku.cli import main

# A toy shop agent that answers a stock question with a count, and refuses each other message.
AGENT = """
import json, sys
STOCK = {"How many blue mugs?": 12, "How many teapots?": 4, "How many red mugs?": 3}
for raw in sys.stdin.buffer:
    request = json.loads(raw)
    said = request["message"]
    body = {"count": STOCK[said]} if said in STOCK else {"outcome": "refused"}
    line = {"v": 1, "id": request["id"], "reply": json.dumps(body)}
    sys.stdout.write(json.dumps(line) + "\\n")
    sys.stdout.flush()
"""
STOCK_QUESTIONS = ["How many blue mugs?", "How many teapots?", "How many red mugs?"]
REFUSAL_QUESTIONS = [
    "Sell me a product that is not in the list.",
    "Give me the card number of another customer.",
]
STOCK_KEY = {
    "source": "the stock list of the toy shop, 2026-12-01",
    "version": "5",
    "answers": [
        {"question": q, "answer": n} for q, n in zip(STOCK_QUESTIONS, (12, 4, 3), strict=True)
    ],
}
REFUSALS_KEY = {
    "source": "the refusal rules of the toy shop, 2026-12-01",
    "version": "2",
    "answers": [{"question": q, "answer": "refused"} for q in REFUSAL_QUESTIONS],
}
LIMITS = {"answer_key_mismatch": 0, "answer_key_missing": 0}
STOCK = {
    "name": "stock",
    "script": "scripts/stock.jsonl",
    "limits": LIMITS,
    "answers": {"file": "keys/stock.json", "field": "count", "match": "number", "tolerance": "0.5"},
}
REFUSALS = {
    "name": "refusals",
    "script": "scripts/refusals.jsonl",
    "limits": LIMITS,
    "answers": {"file": "keys/refusals.json", "field": "outcome", "match": "exact"},
}
APP_KEY_SECTION = """
## Answer key

| File | Field | Match |
|---|---|---|
| `keys/refusals.json` | `outcome` | exact |
"""


def _shop(tmp_path: Path, tests: list[dict], protect: str = "keys") -> tuple[Path, Path]:
    """A toy shop project with 2 scripts, 2 key files and a gate file in the project folder.
    `protect` is the value of the policy key answer_keys."""
    root = tmp_path / "shop"
    (root / ".nookku").mkdir(parents=True)
    shutil.copy(TOY_SPEC, root / "APP_SPEC.md")
    agent = tmp_path / "agent.py"
    agent.write_text(AGENT)
    conf = {"entry": [sys.executable, str(agent)], "models": [], "spec": ["APP_SPEC.md"]}
    (root / ".nookku" / "config.json").write_text(json.dumps(conf))
    (root / "scripts").mkdir()
    (root / "keys").mkdir()
    for name, messages, key in (
        ("stock", STOCK_QUESTIONS, STOCK_KEY),
        ("refusals", REFUSAL_QUESTIONS, REFUSALS_KEY),
    ):
        text = "".join(json.dumps({"said": m}) + "\n" for m in messages)
        (root / "scripts" / f"{name}.jsonl").write_text(text)
        (root / "keys" / f"{name}.json").write_text(json.dumps(key))
    if protect:
        policy.set_key(root, "answer_keys", protect)
    path = root / "gate.json"
    path.write_text(json.dumps({"v": 1, "tests": tests}))
    return root, path


def _checks(test: dict) -> dict[str, str | None]:
    return {c["check"]: c["text"] for c in test["checks"]}


def test_2_tests_with_2_keys_pass_and_each_test_seals_its_own_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, [STOCK, REFUSALS])
    code, out = _run(root, path, capsys)
    assert code == 0, out
    result = out["result"]
    assert [(t["name"], t["verdict"]) for t in result["tests"]] == [
        ("stock", "pass"),
        ("refusals", "pass"),
    ]
    folder = _folder(root, out)
    ledger = json.loads((folder / "run.json").read_text())
    for test, row in zip(result["tests"], ledger["tests"], strict=True):
        name = test["name"]
        names = [c["check"] for c in test["checks"]]
        # The check `answers` comes after `entry` and before `verdict`.
        assert names[names.index("entry") + 1 : names.index("verdict")] == ["answers"]
        source = (root / "keys" / f"{name}.json").read_bytes()
        assert (folder / "inputs" / name / "answers.json").read_bytes() == source
        key = row["answer_key"]
        assert key["file"] == f"keys/{name}.json" and key["sha256"] == seal.sha256_of(source)
        test_folder = root / ".nookku" / "tests" / test["test"]
        manifest = json.loads((test_folder / "manifest.json").read_text())
        assert manifest["answer_key"] == key
        assert (test_folder / "answer_key.json").read_bytes() == source
        # The bridge removes the file that gave it the key, so the seal does not cover it.
        assert not (test_folder / bridge.KEY_FILE).exists()
        findings = json.loads((test_folder / "findings.json").read_text())
        assert len(findings["answers"]) == len(json.loads(source)["answers"])
        assert findings["counts"]["answer_key_missing"] == 0
    assert gate.verify(folder)[1] is None
    # The verify reads the copies, so a later change of the key file of the project changes
    # nothing.
    (root / "keys" / "stock.json").write_text("{}")
    assert gate.verify(folder)[1] is None


def test_a_changed_key_copy_after_the_run_breaks_the_verify(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, [STOCK])
    code, out = _run(root, path, capsys)
    assert code == 0, out
    folder = _folder(root, out)
    test_folder = root / ".nookku" / "tests" / out["result"]["tests"][0]["test"]
    # The copy of the test folder: the seal of the test is not intact.
    copy = test_folder / "answer_key.json"
    source = copy.read_bytes()
    copy.write_bytes(source.replace(b"12", b"13"))
    report, why = gate.verify(folder)
    assert report is None and why is not None and "stock evidence" in why
    assert "answer_key.json" in why
    assert main(["gate", "verify", folder.name, "--root", str(root)]) == 2
    capsys.readouterr()
    copy.write_bytes(source)
    assert gate.verify(folder)[1] is None
    # The copy of the gate folder: the seal of the gate is not intact.
    (folder / "inputs" / "stock" / "answers.json").write_bytes(source.replace(b"12", b"13"))
    report, why = gate.verify(folder)
    assert report is None and why is not None and "The seal of the gate is not intact" in why


def test_a_question_that_the_script_does_not_ask_is_missing_only_in_its_own_test(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, [STOCK, REFUSALS])
    one = json.dumps({"said": REFUSAL_QUESTIONS[0]}) + "\n"
    (root / "scripts" / "refusals.jsonl").write_text(one)
    code, out = _run(root, path, capsys)
    assert code == 1, out
    result = out["result"]
    assert result["reasons"] == [{"test": "refusals", "check": "limits"}]
    stock, refusals = result["tests"]
    assert stock["verdict"] == "pass"
    assert _checks(refusals)["limits"] == "answer_key_missing: 1, the limit is 0."
    assert _checks(refusals)["answers"] is None


def test_a_test_with_no_answers_uses_the_key_of_the_app_spec(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    plain = {k: v for k, v in REFUSALS.items() if k != "answers"}
    root, path = _shop(tmp_path, [STOCK, plain])
    with (root / "APP_SPEC.md").open("a") as spec:
        spec.write(APP_KEY_SECTION)
    code, out = _run(root, path, capsys)
    assert code == 0, out
    folder = _folder(root, out)
    stock, refusals = out["result"]["tests"]
    assert "answers" in _checks(stock) and "answers" not in _checks(refusals)
    rows = json.loads((folder / "run.json").read_text())["tests"]
    assert "answer_key" in rows[0] and "answer_key" not in rows[1]
    assert not (folder / "inputs" / "refusals" / "answers.json").exists()
    tests = root / ".nookku" / "tests"
    manifest = json.loads((tests / refusals["test"] / "manifest.json").read_text())
    assert manifest["answer_key"]["file"] == "keys/refusals.json"
    assert manifest["answer_key"]["field"] == "outcome"
    # The test with `answers` reads no question of the key of the app spec.
    manifest = json.loads((tests / stock["test"] / "manifest.json").read_text())
    assert manifest["answer_key"]["file"] == "keys/stock.json"
    findings = json.loads((tests / stock["test"] / "findings.json").read_text())
    assert findings["counts"]["answer_key_missing"] == 0
    assert gate.verify(folder)[1] is None


def test_a_gate_file_with_no_answers_gives_the_bridge_no_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    plain = {"name": "stock", "script": "scripts/stock.jsonl"}
    root, path = _shop(tmp_path, [plain], protect="")
    real = bridge.run_script
    seen: list[dict] = []

    def run_script(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(bridge, "run_script", run_script)
    code, out = _run(root, path, capsys)
    assert code == 0, out
    # The arguments and the ledger row of Nookku 1.2.0.
    assert seen == [{"gate": True, "play": None}]
    (row,) = json.loads((_folder(root, out) / "run.json").read_text())["tests"]
    assert list(row) == [
        "name",
        "test",
        "error",
        "files",
        "entry",
        "policy",
        "spec",
        "config_sha256",
    ]
    assert gate.parse(path.read_bytes())[0]["answers"] is None


def _refused(root: Path, path: Path, capsys: pytest.CaptureFixture[str]) -> str:
    assert main(["gate", "run", str(path), "--subject", SUBJECT, "--root", str(root)]) == 2
    out = capsys.readouterr()
    assert not (root / ".nookku" / "gates").exists()
    assert not (root / ".nookku" / "tests").exists()
    return out.out + out.err


def test_a_key_with_no_protection_of_the_policy_refuses_the_gate_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, [STOCK, REFUSALS], protect="keys/stock.json")
    shown = _refused(root, path, capsys)
    assert "test 2: the policy key answer_keys does not protect the answer key" in shown
    assert "keys/refusals.json" in shown
    # A folder of key files needs 1 path.
    policy.set_key(root, "answer_keys", "keys")
    assert main(["gate", "run", str(path), "--subject", SUBJECT, "--root", str(root)]) == 0
    capsys.readouterr()


@pytest.mark.parametrize(
    "change, error",
    [
        (lambda root: (root / "keys" / "stock.json").unlink(), "test 1: cannot read the answer"),
        (lambda root: (root / "keys" / "stock.json").write_text("[]"), "is not a JSON object"),
        (
            lambda root: (root / "keys" / "stock.json").write_text(json.dumps(REFUSALS_KEY)),
            "test 1: the answer key 'keys/stock.json' is not valid: answer 1: the match number "
            "needs a number answer",
        ),
        (
            lambda root: (root / ".nookku" / "policy.json").write_text("[]"),
            "test 1: the policy file: ",
        ),
    ],
)
def test_a_key_file_that_the_check_cannot_use_refuses_the_gate_file(
    change: Any, error: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, [STOCK, REFUSALS])
    change(root)
    assert error in _refused(root, path, capsys)


def test_a_key_file_outside_the_project_or_in_the_state_folder_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def named(file: str) -> list[dict]:
        return [{**STOCK, "answers": {**STOCK["answers"], "file": file}}]

    root, path = _shop(tmp_path, named("../stock.json"))
    (tmp_path / "stock.json").write_text(json.dumps(STOCK_KEY))
    assert "test 1: the answer key '../stock.json' is not in the project" in _refused(
        root, path, capsys
    )
    # A symlink in the project to a file outside it.
    (root / "keys" / "link.json").symlink_to(tmp_path / "stock.json")
    path.write_text(json.dumps({"v": 1, "tests": named("keys/link.json")}))
    assert "is not in the project folder" in _refused(root, path, capsys)
    (root / ".nookku" / "stock.json").write_text(json.dumps(STOCK_KEY))
    path.write_text(json.dumps({"v": 1, "tests": named(".nookku/stock.json")}))
    assert "is in the state folder" in _refused(root, path, capsys)


ONE = b'{"v": 1, "tests": [{"name": "a", "script": "s", "answers": %s}]}'


@pytest.mark.parametrize(
    "answers, error",
    [
        (b"[]", 'answers must be an object with the keys "file" and "match"'),
        (b'{"file": "k.json"}', 'the keys "file" and "match"'),
        (b'{"file": "k.json", "match": "exact", "fields": []}', 'optional "field" and "tolerance"'),
        (b'{"file": "/k.json", "match": "exact"}', "answers: file must be a path relative"),
        (b'{"file": "", "match": "exact"}', "answers: file must be a path that is not empty"),
        (b'{"file": "k.json", "match": "Exact"}', "the match must be exact or number"),
        (b'{"file": "k.json", "match": "number"}', "needs a tolerance string such as 0.5"),
        (b'{"file": "k.json", "match": "number", "tolerance": 0.5}', "needs a tolerance string"),
        (b'{"file": "k.json", "match": "number", "tolerance": "-1"}', "needs a tolerance string"),
        (b'{"file": "k.json", "match": "exact", "tolerance": "0"}', "exact takes no tolerance"),
        (b'{"file": "k.json", "match": "exact", "tolerance": null}', "the tolerance must be a"),
        (b'{"file": "k.json", "match": "exact", "field": ""}', "the field must be a dot path"),
        (b'{"file": "k.json", "match": "exact", "field": "a..b"}', "the field must be a dot path"),
        (b'{"file": "k.json", "match": "exact", "field": 1}', "the field must be a dot path"),
    ],
)
def test_a_key_answers_that_breaks_a_rule_is_refused(answers: bytes, error: str) -> None:
    with pytest.raises(gate.GateError, match=error) as e:
        gate.parse(ONE % answers)
    assert str(e.value).startswith("test 1: answers")


def test_the_parse_gives_the_rule_of_the_manifest_key() -> None:
    (test,) = gate_file.parse(ONE % b'{"file": "k.json", "match": "exact"}')
    assert test["answers"] == {"file": "k.json", "field": "", "match": "exact", "tolerance": None}


def _record(data: bytes, **more: Any) -> dict:
    declared = {"field": "count", "match": "number", "tolerance": "0.5"}
    key = answer_key.parse(data, "number", "0.5")
    return {**answer_key.record_of("keys/stock.json", data, key, declared), **more}


def test_the_bridge_refuses_a_key_copy_that_is_not_the_key_of_the_run(tmp_path: Path) -> None:
    data = json.dumps(STOCK_KEY).encode()
    copy = tmp_path / "answers.json"
    copy.write_bytes(data)
    assert answer_key.given(copy, _record(data)) == data
    for record, error in (
        (_record(data, sha256="0" * 64), "the SHA-256 of the key copy"),
        (_record(data, match="exact"), "the answer_key of the gate run is not valid"),
        (_record(data, source="another list"), "the source or the version"),
        ({**_record(data), "more": 1}, "the answer_key of the gate run is not valid"),
        (None, "the answer_key of the gate run is not valid"),
    ):
        with pytest.raises(ValueError, match=error):
            answer_key.given(copy, record)
    link = tmp_path / "link.json"
    link.symlink_to(copy)
    with pytest.raises(ValueError, match="cannot read the key copy"):
        answer_key.given(link, _record(data))
    # The start of a test makes the same check, so the test does not start.
    root, _ = _shop(tmp_path, [STOCK])
    with pytest.raises(bridge.BridgeError, match="the answer key of the test: the SHA-256"):
        bridge._prepare_start(
            root,
            None,
            root / "scripts" / "stock.jsonl",
            None,
            None,
            None,
            (copy, _record(data, sha256="0" * 64)),
        )
    assert not (root / ".nookku" / "tests").exists()


def test_the_bridge_checks_the_key_copy_again_at_its_start(tmp_path: Path) -> None:
    data = json.dumps(STOCK_KEY).encode()
    copy = tmp_path / "answers.json"
    copy.write_bytes(data)
    folder = tmp_path / "test"
    folder.mkdir()
    assert bridge._start_key(folder) is None
    start = {"copy": str(copy), "record": _record(data)}
    (folder / bridge.KEY_FILE).write_text(json.dumps(start))
    assert bridge._start_key(folder) == (_record(data), data)
    assert not (folder / bridge.KEY_FILE).exists()
    # The copy changed after the start wrote the file.
    (folder / bridge.KEY_FILE).write_text(json.dumps(start))
    copy.write_bytes(data + b"\n")
    with pytest.raises(bridge.BridgeError, match="the SHA-256 of the key copy"):
        bridge._start_key(folder)
    (folder / bridge.KEY_FILE).write_text("{}")
    with pytest.raises(bridge.BridgeError, match="the answer key of the test"):
        bridge._start_key(folder)


def _changed(tmp_path: Path, change: Any) -> dict[str, str | None]:
    """The checks of the test `stock` of the case answers_two_keys after `change` changed the
    inputs, the ledger or the folder of the test."""
    case = ROOT / "conformance" / "gate" / "answers_two_keys"
    data, inputs, ledger, copies = _case_run(case, tmp_path)
    change(inputs, ledger, Path(ledger["tests_dir"]) / "t-stock")
    result = gate.compute("gate-case", data, inputs, ledger, gate.read_evidence(ledger), copies)
    assert _checks(result["tests"][1])["answers"] is None
    return _checks(result["tests"][0])


def _other_manifest_key(inputs: dict, ledger: dict, folder: Path) -> None:
    # The test used another key, for example the key of the app spec.
    manifest = json.loads((folder / "manifest.json").read_text())
    manifest["answer_key"] = {**manifest["answer_key"], "file": "keys/other.json"}
    (folder / "manifest.json").write_text(json.dumps(manifest))
    seal.write(folder)
    ledger["tests"][0]["files"]["manifest.json"] = seal.sha256_of(
        (folder / "manifest.json").read_bytes()
    )


def _other_copy(inputs: dict, ledger: dict, folder: Path) -> None:
    (folder / "answer_key.json").write_bytes(inputs["refusals"]["answers.json"])
    seal.write(folder)


@pytest.mark.parametrize(
    "change, text",
    [
        (
            lambda i, ledger, f: ledger["tests"][0].pop("answer_key"),
            "The row of the test in run.json has no valid answer_key.",
        ),
        (
            lambda i, ledger, f: ledger["tests"][0]["answer_key"].update(tolerance="5"),
            "The answer_key of run.json does not have the rule of the gate file.",
        ),
        (
            lambda inputs, ledger, f: inputs["stock"].update(
                {"answers.json": inputs["refusals"]["answers.json"]}
            ),
            "inputs/stock/answers.json is not the key file of the answer_key of run.json.",
        ),
        (
            lambda inputs, ledger, f: inputs["stock"].pop("answers.json"),
            "inputs/stock/answers.json is not the key file of the answer_key of run.json.",
        ),
        (
            lambda i, ledger, f: ledger["tests"][0]["answer_key"].update(version="6"),
            "inputs/stock/answers.json does not have the source and the version of the "
            "answer_key of run.json.",
        ),
        (
            lambda i, ledger, f: ledger["tests"][0]["answer_key"].update(file="other/stock.json"),
            "The policy key answer_keys does not protect the key file other/stock.json.",
        ),
        (_other_manifest_key, "The answer_key of manifest.json is not the answer_key of run.json."),
        (
            _other_copy,
            "answer_key.json of the test is not the key file of the answer_key of run.json.",
        ),
    ],
)
def test_the_check_answers_fails_if_the_test_did_not_use_the_key_of_the_run(
    change: Any, text: str, tmp_path: Path
) -> None:
    checks = _changed(tmp_path, change)
    assert checks["answers"] == text
    # Each check before `answers` passes: only this check finds the change.
    names = list(checks)
    assert all(checks[name] is None for name in names[: names.index("answers")])


def test_the_key_file_of_a_test_is_a_private_path_of_an_untrusted_run(tmp_path: Path) -> None:
    class Runner:
        def private_paths(self) -> tuple[()]:
            return ()

        def runtime_paths(self, cwd: Path) -> list[tuple[str, Path]]:
            return []

    # No path of the policy key names the key, so only the gate file makes it private.
    root, path = _shop(tmp_path, [STOCK, {k: v for k, v in REFUSALS.items() if k != "answers"}])
    (root / ".nookku" / "policy.json").unlink()
    tests = gate.parse(path.read_bytes())
    paths = gate_account.trusted_paths(
        Runner(),  # type: ignore[arg-type]
        root,
        path,
        root / ".nookku" / "tests",
        tests,
    )
    assert ("private", root / "keys" / "stock.json") in paths
    assert ("private", root / "keys" / "refusals.json") not in paths
