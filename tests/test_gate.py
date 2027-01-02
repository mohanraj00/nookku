from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

import pytest

from nookku import (
    commands,
    gate,
    gate_access,
    gate_coverage,
    gate_evidence,
    gate_file,
    gate_proofs,
    gate_variants,
    record,
    replay,
    script,
    seal,
    verdict,
)
from nookku.cli import main

ROOT = Path(__file__).resolve().parent.parent
TOY_SHOP = ROOT / "examples" / "toy-shop" / "agent.py"
TOY_SPEC = ROOT / "examples" / "toy-shop-full" / "APP_SPEC.md"
REFUND = ["What is your refund policy?", "Do you ship to Pune?"]
PRICE = ["What is the price of the blue mug?", "Is the teapot in stock?"]
SUBJECT = "sha256:ab12cd34"
ALL_CASES = sorted(p for p in (ROOT / "conformance" / "gate").iterdir() if p.is_dir())
# A case of a refused gate file has expect_error.json in place of expect_result.json.
CASES = [c for c in ALL_CASES if not (c / "expect_error.json").exists()]
REFUSED = [c for c in ALL_CASES if (c / "expect_error.json").exists()]


def _shop(tmp_path: Path, tests: list[dict]) -> tuple[Path, Path]:
    """A toy shop project with 2 scripts and a gate file with the given tests."""
    root = tmp_path / "shop"
    (root / ".nookku").mkdir(parents=True)
    shutil.copy(TOY_SPEC, root / "APP_SPEC.md")
    conf = {
        "entry": [sys.executable, str(TOY_SHOP)],
        "entries": {"shop": [sys.executable, str(TOY_SHOP)]},
        "models": [],
        "spec": ["APP_SPEC.md"],
    }
    (root / ".nookku" / "config.json").write_text(json.dumps(conf))
    (root / "gates" / "scripts").mkdir(parents=True)
    for name, messages in (("refund", REFUND), ("price", PRICE)):
        text = "".join(json.dumps({"said": m}) + "\n" for m in messages)
        (root / "gates" / "scripts" / f"{name}.jsonl").write_text(text)
    path = root / "gates" / "gate.json"
    path.write_text(json.dumps({"v": 1, "tests": tests}))
    return root, path


def _run(root: Path, path: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict]:
    argv = ["gate", "run", str(path), "--subject", SUBJECT, "--root", str(root), "--json"]
    code = main(argv)
    return code, json.loads(capsys.readouterr().out)


TWO = [
    {"name": "refund", "script": "scripts/refund.jsonl", "entry": "shop"},
    {"name": "price", "script": "scripts/price.jsonl", "limits": {"agent_error": 0}},
]


def test_a_gate_with_2_passing_tests_passes_and_names_the_subject(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO)
    code, out = _run(root, path, capsys)
    assert code == 0, out
    result = out["result"]
    assert result["verdict"] == "pass"
    assert result["subject"] == SUBJECT
    assert [t["name"] for t in result["tests"]] == ["refund", "price"]
    checks = [c["check"] for c in result["tests"][0]["checks"]]
    assert checks == [
        "missing_test",
        "evidence",
        "script",
        "entry",
        "verdict",
        "limits",
        "audit",
        "turns",
        "codex_hooks",
    ]
    folder = Path(out["gate"])
    assert folder.parent == root / ".nookku" / "gates"
    # The result is plain JSON, and the seal covers each file of the folder.
    assert json.loads((folder / gate.RESULT).read_text()) == result
    sealed = json.loads((folder / seal.SEAL).read_text())["files"]
    assert {gate.GATE_FILE, gate.RUN, gate.RESULT, "inputs/refund/script.jsonl"} <= set(sealed)
    assert main(["gate", "verify", "--root", str(root)]) == 0


def test_gate_run_reports_a_link_in_the_result_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO[:1])

    def run_script(*args, **kwargs):
        [folder] = gate.folder_of(root).iterdir()
        (folder / "run-link.json").symlink_to(gate.RUN)
        return 1, [], None

    monkeypatch.setattr(gate.bridge, "run_script", run_script)
    argv = ["gate", "run", str(path), "--subject", SUBJECT, "--root", str(root), "--json"]
    assert main(argv) == 1
    out, err = capsys.readouterr()
    error = (
        "Cannot seal the gate result. run-link.json is a symbolic link. "
        "Use a regular file or folder"
    )
    assert err == f"nookku: {error}\n"
    assert json.loads(out) == {"error": error}
    [folder] = gate.folder_of(root).iterdir()
    assert not (folder / seal.SEAL).exists()
    assert not seal.copy_path(folder.name).exists()


def test_a_test_that_changes_a_later_script_does_not_change_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO)
    price = root / "gates" / "scripts" / "price.jsonl"
    declared = price.read_bytes()
    real = gate.bridge.run_script
    seen: list[bytes] = []

    def run_script(*args: object, **kwargs: object) -> object:
        seen.append(Path(str(args[1])).read_bytes())
        price.write_text(json.dumps({"said": "a changed message"}) + "\n")
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(gate.bridge, "run_script", run_script)
    code, out = _run(root, path, capsys)
    assert code == 0, out
    assert seen[1] == declared
    folder = (
        Path(out["gate"])
        if Path(out["gate"]).is_dir()
        else root / ".nookku" / "gates" / out["gate"]
    )
    assert (folder / "inputs" / "price" / "script.jsonl").read_bytes() == declared


def test_a_test_that_changes_the_config_fails_the_later_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO)
    config = root / ".nookku" / "config.json"
    real = gate.bridge.run_script
    calls: list[int] = []

    def run_script(*args: object, **kwargs: object) -> object:
        out = real(*args, **kwargs)  # type: ignore[arg-type]
        if not calls:
            # The first entry puts another start into the config for the next test.
            data = json.loads(config.read_text())
            data["entry"] = [*data["entry"], "--other"]
            config.write_text(json.dumps(data))
        calls.append(1)
        return out

    monkeypatch.setattr(gate.bridge, "run_script", run_script)
    code, out = _run(root, path, capsys)
    assert code == 1, out
    assert out["result"]["reasons"] == [{"test": "price", "check": "entry"}]


def _folder(root: Path, out: dict) -> Path:
    gate_id = Path(out["gate"])
    return gate_id if gate_id.is_dir() else root / ".nookku" / "gates" / out["gate"]


def test_a_test_that_changes_a_later_snapshot_stops_the_later_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO)
    declared = (root / "gates" / "scripts" / "price.jsonl").read_bytes()
    real = gate.bridge.run_script

    def run_script(*args: object, **kwargs: object) -> object:
        out = real(*args, **kwargs)  # type: ignore[arg-type]
        # The first entry writes another script into the snapshot of the next test.
        later = Path(str(args[1])).parent.parent / "price" / "script.jsonl"
        later.write_text(json.dumps({"said": "a changed message"}) + "\n")
        return out

    monkeypatch.setattr(gate.bridge, "run_script", run_script)
    code, out = _run(root, path, capsys)
    assert code == 1, out
    assert out["result"]["reasons"] == [{"test": "price", "check": "missing_test"}]
    folder = _folder(root, out)
    assert (folder / "inputs" / "price" / "script.jsonl").read_bytes() == declared
    assert gate.verify(folder)[1] is None


def test_a_snapshot_change_after_the_check_fails_the_script_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO)
    declared = (root / "gates" / "scripts" / "price.jsonl").read_bytes()
    real = gate.bridge.run_script

    def run_script(*args: object, **kwargs: object) -> object:
        snapshot = Path(str(args[1]))
        if snapshot.parent.name == "price":
            # A process of the first entry changes the snapshot after the gate compared it.
            snapshot.write_text(json.dumps({"said": "a changed message"}) + "\n")
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(gate.bridge, "run_script", run_script)
    code, out = _run(root, path, capsys)
    assert code == 1, out
    assert {"test": "price", "check": "script"} in out["result"]["reasons"]
    folder = _folder(root, out)
    assert (folder / "inputs" / "price" / "script.jsonl").read_bytes() == declared
    assert gate.verify(folder)[1] is None


def test_a_test_that_breaks_a_gate_limit_fails_the_gate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The toy shop gives the fallback reply 2 times, and the gate allows 0 repeated replies.
    tests = [{"name": "refund", "script": "scripts/refund.jsonl"}]
    root, path = _shop(tmp_path, tests)
    text = "".join(json.dumps({"said": m}) + "\n" for m in ["Hello", "Hello again"])
    (root / "gates" / "scripts" / "refund.jsonl").write_text(text)
    tests[0]["limits"] = {"repeated_reply": 0}
    path.write_text(json.dumps({"v": 1, "tests": tests}))
    code, out = _run(root, path, capsys)
    assert code == 1, out
    result = out["result"]
    assert result["verdict"] == "fail"
    assert result["reasons"] == [{"test": "refund", "check": "limits"}]
    limits = next(c for c in result["tests"][0]["checks"] if c["check"] == "limits")
    assert limits["text"] == "repeated_reply: 1, the limit is 0."
    assert main(["gate", "verify", "--root", str(root)]) == 1


def test_a_missing_script_fails_the_gate_with_missing_test(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tests = [*TWO, {"name": "returns", "script": "scripts/returns.jsonl"}]
    root, path = _shop(tmp_path, tests)
    code, out = _run(root, path, capsys)
    assert code == 1, out
    result = out["result"]
    assert result["reasons"] == [{"test": "returns", "check": "missing_test"}]
    assert [t["verdict"] for t in result["tests"]] == ["pass", "pass", "fail"]
    assert result["tests"][2]["test"] is None


def test_a_test_with_the_key_answer_key_is_refused_and_runs_no_test(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tests = [{"name": "refund", "script": "scripts/refund.jsonl", "answer_key": "key.json"}]
    root, path = _shop(tmp_path, tests)
    (path.parent / "key.json").write_text("{}")
    assert main(["gate", "run", str(path), "--subject", SUBJECT, "--root", str(root)]) == 2
    out = capsys.readouterr()
    assert f"test 1 {gate_file.REMOVED_ANSWER_KEY}" in out.out + out.err
    assert not (root / ".nookku" / "gates").exists()
    assert not (root / ".nookku" / "tests").exists()


def test_verify_cannot_use_an_older_gate_folder_with_the_key_answer_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Nookku 0.6.1 accepted the key, so its gate folder can have a sealed gate.json with it.
    root, path = _shop(tmp_path, TWO[:1])
    code, out = _run(root, path, capsys)
    assert code == 0, out
    folder = Path(out["gate"])
    older = {"v": 1, "tests": [{**TWO[0], "answer_key": "key.json"}]}
    (folder / gate.GATE_FILE).write_text(json.dumps(older))
    seal.write(folder)
    report, why = gate.verify(folder)
    assert report is None
    assert why == f"{gate.GATE_FILE} is not valid: test 1 {gate_file.REMOVED_ANSWER_KEY}"
    assert main(["gate", "verify", folder.name, "--root", str(root)]) == 2
    assert why in capsys.readouterr().out


def test_a_replay_of_the_same_agent_passes_and_a_changed_reply_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO[:1])
    code, out = _run(root, path, capsys)
    assert code == 0, out
    base = out["result"]["tests"][0]["test"]
    # The seeded fault: a second entry of the toy shop changes the reply of turn 2.
    changed = root / "changed_agent.py"
    changed.write_text(TOY_SHOP.read_text().replace("Chennai and Pune.", "Chennai only."))
    conf = json.loads((root / ".nookku" / "config.json").read_text())
    conf["entries"]["changed"] = [sys.executable, str(changed)]
    (root / ".nookku" / "config.json").write_text(json.dumps(conf))
    replay = {"base": base, "changed": 0}
    tests = [
        {"name": "same", "script": "scripts/refund.jsonl", "entry": "shop", "replay": replay},
        {"name": "fault", "script": "scripts/refund.jsonl", "entry": "changed", "replay": replay},
    ]
    path.write_text(json.dumps({"v": 1, "tests": tests}))
    code, out = _run(root, path, capsys)
    assert code == 1, out
    result = out["result"]
    assert result["reasons"] == [{"test": "fault", "check": "changed_turns"}]
    same, fault = result["tests"]
    assert same["verdict"] == "pass"
    assert same["replay"] == {
        "base": base,
        "test": same["test"],
        "most": 0,
        "changed": 0,
        "turns": [],
    }
    assert fault["replay"]["turns"] == [2]
    assert fault["checks"][-1]["text"] == "1 changed turns, the limit is 0. The turns: 2."
    # The ledger pins the base records before test 1, and the verify of the gate still passes.
    ledger = json.loads((Path(out["gate"]) / gate.RUN).read_text())
    assert set(ledger["tests"][0]["replay"]["files"]) == {"relay.jsonl", "tap.jsonl"}
    assert gate.verify(_folder(root, out))[1] is None


def test_a_base_that_changes_after_the_run_fails_missing_base(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO[:1])
    _, out = _run(root, path, capsys)
    base = out["result"]["tests"][0]["test"]
    replay = {"base": base, "changed": 0}
    path.write_text(json.dumps({"v": 1, "tests": [{**TWO[0], "replay": replay}]}))
    code, out = _run(root, path, capsys)
    assert code == 0, out
    with (root / ".nookku" / "tests" / base / "tap.jsonl").open("a") as fh:
        fh.write("\n")
    folder = _folder(root, out)
    _, problem = gate.verify(folder)
    assert problem is not None and "missing_base" in problem


def test_a_replay_that_breaks_a_rule_is_refused() -> None:
    for given, error in (
        ({"base": "t-1"}, 'the keys "base" and "changed", and optional "recorded"'),
        ({"base": "t-1", "changed": 0, "live": True}, 'and optional "recorded"'),
        ({"base": "t-1", "changed": 0, "recorded": 1}, "the replay recorded must be true or false"),
        ({"base": "../t", "changed": 0}, "the replay base must be a test id"),
        ({"base": "t-1", "changed": -1}, "the replay changed must be a whole number"),
    ):
        test = {"name": "a", "script": "s.jsonl", "replay": given}
        with pytest.raises(gate.GateError, match=re.escape(error)):
            gate.parse(json.dumps({"v": 1, "tests": [test]}).encode())


def test_a_change_after_the_run_breaks_the_verify(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO)
    code, out = _run(root, path, capsys)
    assert code == 0, out
    folder = Path(out["gate"])
    result = folder / gate.RESULT
    original = result.read_bytes()
    result.write_text(original.decode().replace('"fail"', '"pass"'))
    # A change of the folder and of both seals: the verify computes the result again.
    data = json.loads(original)
    data["tests"][0]["checks"][0]["text"] = "changed"
    result.write_text(json.dumps(data))
    seal.write(folder)
    report, why = gate.verify(folder)
    assert report is None
    assert why == f"{gate.RESULT} is not the result of the sealed files and the test folders."
    # The verify of a changed result.json is not a pass, so the exit code is 2.
    assert main(["gate", "verify", folder.name, "--root", str(root)]) == 2
    result.write_bytes(original)
    seal.write(folder)
    assert gate.verify(folder)[0] is not None
    # A rebuild of a test changes its seal, and the gate pins the old files.
    test = root / ".nookku" / "tests" / data["tests"][0]["test"]
    (test / "verdict.json").write_text((test / "verdict.json").read_text() + " ")
    seal.update(test, ["verdict.json"])
    report, why = gate.verify(folder)
    assert report is None
    assert "The new result has refund evidence: verdict.json in the copy of the test seal" in why
    capsys.readouterr()
    assert main(["gate", "verify", folder.name, "--root", str(root)]) == 2


def test_a_broken_seal_of_the_gate_cannot_be_used(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO[:1])
    _run(root, path, capsys)
    folder = gate.find(root, None)
    assert folder is not None
    (folder / gate.RUN).write_text("{}")
    assert main(["gate", "verify", str(folder), "--root", str(root)]) == 2
    assert "cannot be used" in capsys.readouterr().out
    shutil.rmtree(seal.home() / "seals")
    (folder / gate.RUN).unlink()
    assert gate.verify(folder)[0] is None


ONE = b'{"v": 1, "tests": [%s]}'
PROOF = b'{"v": 1, "tests": [{"name": "a", "script": "s"}], "proofs": [%s]}'


def test_2_projects_in_the_same_second_get_different_gate_ids(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Both projects share NOOKKU_HOME, so the seal copies share one folder.
    monkeypatch.setenv("NOOKKU_HOME", str(tmp_path / "home"))
    names = {gate._new_folder(tmp_path / p).name for p in ("a", "b", "a")}
    assert len(names) == 3
    assert all(name.startswith(gate.PREFIX) for name in names)


# A gate file with 1 test and one more top key, for the total limits and the groups (#757).
TOTALS = b'{"v": 1, "tests": [{"name": "a", "script": "s"}], %s}'
SAME = b'{"check": "agent_error", "most": 0}'


@pytest.mark.parametrize(
    "data, error",
    [
        (b"[]", 'the keys "v" and "tests"'),
        (b'{"v": 2, "tests": []}', "version must be 1"),
        (b'{"v": true, "tests": []}', "version must be 1"),
        (b'{"v": 1, "tests": []}', "1 to 200 tests"),
        (b'{"v": 1, "v": 1, "tests": []}', "occurs 2 times"),
        (b'{"v": 1, "tests": [{"name": "a"}]}', "has no script"),
        (b'{"v": 1, "tests": [{"name": "a/b", "script": "s"}]}', "form of a test id"),
        (b'{"v": 1, "tests": [{"name": "a", "script": "/s"}]}', "relative"),
        (b'{"v": 1, "tests": [{"name": "a", "script": "s", "proofs": []}]}', "proofs"),
        (ONE % b'{"name": "a", "script": "s"}, {"name": "a", "script": "s"}', "earlier"),
        (ONE % b'{"name": "a", "script": "s", "limits": {"tone": 0}}', "not a check"),
        (ONE % b'{"name": "a", "script": "s", "limits": {"agent_error": -1}}', "whole"),
        (b"\xff", "not UTF-8"),
        (b'{"v": 1, "tests": [], "more": 1}', 'optional "proofs"'),
        (TOTALS % b'"totals": {}', "a list of 0 to 200 total limits"),
        (TOTALS % b'"totals": [{"check": "agent_error"}]', '"check" and "most"'),
        (TOTALS % b'"totals": [{"check": "agent_error", "most": 0, "rate": 1}]', '"group"'),
        (TOTALS % b'"totals": [{"check": "tone", "most": 0}]', "not a check of the trace"),
        (TOTALS % b'"totals": [{"check": "agent_error", "most": 0.5}]', "most is not a whole"),
        (TOTALS % b'"totals": [{"check": "agent_error", "most": 0, "group": "g"}]', "of a group"),
        (TOTALS % (b'"totals": [' + SAME + b", " + SAME + b"]"), "an earlier total limit"),
        (TOTALS % b'"groups": []', "an object with 0 to 200 groups"),
        (TOTALS % b'"groups": {"a/b": ["a"]}', "form of a test id"),
        (TOTALS % b'"groups": {"g": []}', "1 or more test names"),
        (TOTALS % b'"groups": {"g": ["b"]}', "not the name of a test"),
        (TOTALS % b'"groups": {"g": ["a", "a"]}', "names one test 2 times"),
        (ONE % b'{"name": "a", "script": "s"}, {"name": "A", "script": "s"}', "an earlier test"),
        (PROOF % b'{"path": "a"}', '"max_age"'),
        (PROOF % b'{"path": "/a", "max_age": 1}', "relative"),
        (PROOF % b'{"path": "a", "max_age": 0}', "from 1"),
        (PROOF % b'{"path": "a", "max_age": true}', "from 1"),
        (PROOF % b'{"path": "a", "max_age": 1}, {"path": "a", "max_age": 1}', "earlier"),
        (PROOF % b'{"path": "a", "max_age": 1, "bound": {"field": []}}', '"field" and "most"'),
        (PROOF % b'{"path": "a", "max_age": 1, "bound": {"field": [], "most": 1}}', "1 to 32"),
        (PROOF % b'{"path": "a", "max_age": 1, "bound": {"field": [1], "most": 1}}', "keys"),
        (PROOF % b'{"path": "a", "max_age": 1, "bound": {"field": ["e"], "most": "1"}}', "number"),
        (PROOF % b'{"path": "a", "max_age": 1, "bound": {"field": ["e"], "most": NaN}}', "number"),
    ],
)
def test_a_gate_file_that_breaks_a_rule_is_refused(data: bytes, error: str) -> None:
    with pytest.raises(gate.GateError, match=error):
        gate.parse(data)


def test_a_bad_gate_file_or_subject_runs_no_test(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO)
    for subject in ("", "a\nb", "x" * 513):
        argv = ["gate", "run", str(path), "--subject", subject, "--root", str(root)]
        assert main(argv) == 2
    path.write_text("{}")
    assert main(["gate", "run", str(path), "--subject", SUBJECT, "--root", str(root)]) == 2
    assert not (root / ".nookku" / "gates").exists()
    assert not (root / ".nookku" / "tests").exists()
    capsys.readouterr()


@pytest.mark.parametrize(
    "command, denied",
    [
        ("nookku gate run gate.json --subject x", True),
        ("nookku gate --root . run gate.json --subject x", True),
        ("nookku gate verify", False),
        ("nookku gate verify gate-20261112-101010 --json", False),
    ],
)
def test_the_relay_denies_a_gate_run_of_the_model(command: str, denied: bool) -> None:
    assert (commands.drive(command) is not None) == denied


def _case_key(given: dict) -> tuple[dict, bytes] | None:
    """The manifest key `answer_key` and the bytes of the key file of a case test, or None."""
    if "answer_key" not in given:
        return None
    key = given["answer_key"]
    data = key["text"].encode("utf-8")
    text = json.loads(key["text"])
    record = {
        "file": key["file"],
        "sha256": seal.sha256_of(data),
        "source": text["source"],
        "version": text["version"],
        "field": key["field"],
        "match": key["match"],
        "tolerance": key["tolerance"],
    }
    return record, data


# The keys of a trace item that a case does not give.
TRACE_ITEM = {"error": None, "exit_code": None, "kind": "http", "role": None, "turn": None}


def _case_test(folder: Path, given: dict, rules: dict | None = None) -> bytes:
    """A sealed test folder with the records of a case, and the bytes of its script. `rules`
    gives the policy keys of the manifest."""
    folder.mkdir(parents=True)
    during = given.get("during") or [None] * len(given["messages"])
    rows = [
        {"said": m} if after is None else {"said": m, "during": after}
        for m, after in zip(given["messages"], during, strict=True)
    ]
    body = "".join(json.dumps(r) + "\n" for r in rows).encode()
    manifest = {
        "test": folder.name,
        "entry": given["entry"],
        "entry_name": given["entry_name"],
        "policy": rules or {},
        "config_sha256": {},
        "spec": [],
        "script": {"source": None, "file": "script.jsonl", "sha256": script.sha256(body)},
        "verdict": {"limits": given["limits"], "unread": []},
    }
    if "entry_trust" in given:
        for key in ("entry_trust", "entry_stopped", "entry_supplied"):
            manifest[key] = given[key]
    if "entry_exit" in given:
        manifest["entry_exit"] = given["entry_exit"]
    if "recorded" in given:
        # A test with the recorded backends of a base: the manifest key of SPEC.md section 7.10,
        # with the SHA-256 of each record of the base folder that the bridge copies.
        base = folder.parent / given["recorded"]
        files = {
            n: seal.sha256_of((base / n).read_bytes())
            for n in replay.COPIED
            if (base / n).is_file()
        }
        manifest["replay"] = {"base": given["recorded"], "files": files, "ignore": {}}
    key = _case_key(given)
    if key is not None:
        # The bridge writes the manifest key and the copy of the key file (SPEC.md 7.17).
        manifest["answer_key"] = key[0]
        (folder / "answer_key.json").write_bytes(key[1])
    if "compared_records" in given:
        manifest["compared_records"] = given["compared_records"]
    (folder / "manifest.json").write_text(json.dumps(manifest))
    counts = given["counts"]
    if "other_counts" in given:
        counts = dict.fromkeys(verdict.CHECKS, given["other_counts"]) | counts
    findings = {"counts": counts}
    for key in (
        "second_messages",
        "outside_failures",
        "answers",
        "findings",
        "retrieval",
        "approvals",
        "no_source",
    ):
        if key in given:
            findings[key] = given[key]
    (folder / "findings.json").write_text(json.dumps(findings))
    if "adjudications" in given:
        # The rows of `nookku adjudicate` (SPEC.md section 7.17). The verdict then has the key
        # `adjudications`, and the seal covers the file.
        text = "".join(json.dumps(row) + "\n" for row in given["adjudications"])
        (folder / "adjudications.jsonl").write_text(text)
    verdict.build(folder)
    (folder / "audit.json").write_text(json.dumps(given["audit"]))
    _records(folder, given["messages"], given["replies"], given.get("tap"))
    (folder / "script.jsonl").write_bytes(body)
    if given.get("backend"):
        text = "".join(json.dumps(row) + "\n" for row in given["backend"])
        (folder / "backend.jsonl").write_text(text)
    if "trace" in given:
        # The items of the trace, for a gate file with variants (SPEC.md section 7.15) and for
        # the compared records of a replay check (section 7.23).
        _case_trace(folder, given["trace"])
    seal.write(folder)
    if "change" in given:
        with (folder / given["change"]).open("a") as fh:
            fh.write("\n")
    return body


def test_a_text_turn_is_not_the_structured_message_of_the_script() -> None:
    cases = ROOT / "conformance" / "cases" / "structured_clean"
    script = (cases / "script.jsonl").read_bytes()
    rows = [{**json.loads(x), "ok": True} for x in (cases / "relay.jsonl").open()]
    relay = "\n".join(map(json.dumps, rows)).encode()
    assert gate._all_answered(script, relay)
    del rows[0]["structured_input"]
    assert not gate._all_answered(script, "\n".join(map(json.dumps, rows)).encode())
    # The same text, sent as a text message by the script, is not a structured turn.
    texts = "".join(json.dumps({"said": r["said"]}) + "\n" for r in rows).encode()
    assert not gate._all_answered(texts, relay)


def _records(folder: Path, messages: list, oks: list, tap: list | None) -> None:
    """The relay record of a case test and, if the case gives the reply of each turn, the tap
    record."""
    relay = record.Writer(folder / "relay.jsonl")
    for m, ok in zip(messages, oks, strict=True):
        relay.append({"type": "turn", "harness": "script", "said": m, "shown": "", "ok": ok})
    if tap is None:
        return
    exchanges = record.Writer(folder / "tap.jsonl")
    for m, reply in zip(messages, tap, strict=True):
        # A case of an access group gives the times of each turn with its reply.
        more = reply if isinstance(reply, dict) else {"reply": reply}
        exchanges.append({"type": "exchange", "input": m, "status": 200, **more})


def _case_trace(folder: Path, items: list[dict]) -> None:
    text = "".join(json.dumps({**TRACE_ITEM, **item}) + "\n" for item in items)
    (folder / "trace.jsonl").write_text(text)


def _case_base(folder: Path, given: dict) -> None:
    """A sealed base test of a replay check, with its relay and tap records. If the case gives
    `backend`, the rows of its backend record, the base also has `manifest.json` and
    `backend.jsonl`: the files of a test with the recorded backends. If the case gives `change`,
    a file name, that file changes after the seal, so the seal is not intact."""
    folder.mkdir(parents=True)
    _records(folder, given["messages"], [True] * len(given["messages"]), given["tap"])
    if "backend" in given:
        (folder / "manifest.json").write_text(json.dumps({"test": folder.name}))
        rows = record.Writer(folder / "backend.jsonl")
        for row in given["backend"]:
            rows.append(row)
    if "trace" in given:
        _case_trace(folder, given["trace"])
    seal.write(folder)
    if "change" in given:
        with (folder / given["change"]).open("a") as fh:
            fh.write("\n")


def _case_rows(
    given: dict, declared: list, tests_dir: Path, prefix: str, inputs: dict, linked: set
) -> list[dict]:
    """The ledger rows of the declared tests of a case, with a sealed test folder for each test
    that ran. `linked` names each test whose row pins trace.jsonl."""
    rows = []
    for test in declared:
        name = test["name"]
        want = test["replay"]
        records = "compared_records" in given["tests"].get(name, {})
        pin = (
            None
            if want is None
            else gate.base_pin(tests_dir, want["base"], want["recorded"], records=records)
        )
        if name not in given["tests"]:
            rows.append(gate.ledger_row(name, None, given["errors"][name], None, pin))
            continue
        folder = tests_dir / f"{prefix}{name}"
        rules = given.get("policy", {})
        inputs[name] = {"script.jsonl": _case_test(folder, given["tests"][name], rules)}
        if "persona" in given["tests"][name]:
            inputs[name]["persona"] = given["tests"][name]["persona"].encode("utf-8")
        pinned = {"entry": given["tests"][name]["entry"], "policy": rules, "spec": []}
        pinned["config_sha256"] = {}
        if "entry_trust" in given:
            pinned["verdict_limits"] = sorted(given["tests"][name]["limits"])
        # Only a test with the key `answers` of the gate file has the copy of its key in
        # inputs/ and the key `answer_key` in its ledger row (SPEC.md section 7.15).
        key = _case_key(given["tests"][name]) if test["answers"] is not None else None
        if key is not None:
            inputs[name][gate.ANSWERS_COPY] = key[1]
        own = None if key is None else key[0]
        extra = ("trace.jsonl",) if name in linked else ()
        extra += gate_access.FILES if "access" in given else ()
        rows.append(gate.ledger_row(name, folder, None, pinned, pin, own, extra))
    return rows


def _plan_copy(case: Path, data: bytes) -> bytes | None:
    """The fixed plan of a case with the key `plan` (SPEC.md section 7.21)."""
    given = json.loads((case / "case.json").read_text(encoding="utf-8"))
    if "plan" not in given:
        return None
    gate_row = {"path": "gates/gate.json", "sha256": seal.sha256_of(data), "content": {}}
    plan = {
        "v": 1,
        "subject": given["subject"],
        "gates": [gate_row | {"groups": given["plan"]["groups"]}],
        "retry": given["plan"]["retry"],
        "previous": None,
    }
    return json.dumps(plan).encode()


def _case_run(case: Path, tmp_path: Path) -> tuple[bytes, dict, dict, dict]:
    """The gate file, the inputs, the ledger and the proof copies of a case, with a sealed test
    folder for each test that ran."""
    given = json.loads((case / "case.json").read_text(encoding="utf-8"))
    data = (case / "gate.json").read_bytes()
    tests_dir = tmp_path / "tests"
    for base, records in given.get("bases", {}).items():
        _case_base(tests_dir / base, records)
    inputs: dict = {}
    linked = {v["expect"]["test"] for v in gate.parse_variants(data)}
    rows = _case_rows(given, gate.parse(data), tests_dir, "t-", inputs, linked)
    proof_rows, copies = [], {}
    for n, proof in enumerate(gate.parse_proofs(data), 1):
        found = given["proofs"][proof["path"]]
        body = None if found["text"] is None else found["text"].encode("utf-8")
        row = gate.proof_row(
            proof["path"], body, found["modified"], found["checked"], found["error"]
        )
        proof_rows.append(row)
        if body is not None:
            copies[n] = body
    ledger = {
        "v": 1,
        "gate": "gate-case",
        "subject": given["subject"],
        "tests_dir": str(tests_dir),
        "tests": rows,
        "proofs": proof_rows,
    }
    if "entry_trust" in given:
        ledger["entry_trust"] = given["entry_trust"]
    if (case / "previous.json").exists():
        # The caller gives the SHA-256 of the earlier gate file (SPEC.md section 7.15, #857).
        ledger["previous_cases"] = seal.sha256_of((case / "previous.json").read_bytes())
    if "access" in given:
        ledger["access"] = [
            {"name": g["name"], "marker_sha256": seal.sha256_of(g["marker"].encode())}
            for g in given["access"]
        ]
    if "plan" in given:
        declared = gate.parse(data)
        ledger["plan"] = given["plan"] | {
            "sha256": seal.sha256_of(_plan_copy(case, data) or b""),
            "path": "gates/gate.json",
            "attempts": given["plan"]["retry"]["attempts"],
        }
        for key in ("groups", "retry"):
            del ledger["plan"][key]
        ledger["groups"] = []
        for name, runs in given["runs"].items():
            own = [t for t in declared if t["name"] == name]
            later = [
                _case_rows({**given, "tests": {name: ran}}, own, tests_dir, f"r{n}-", {}, set())
                for n, ran in enumerate(runs, 2)
            ]
            ledger["groups"].append(
                {"test": name, "tests": [row for rows in later for row in rows]}
            )
    if "variants" in given:
        ledger["variants"] = []
        for variant, ran in zip(gate.parse_variants(data), given["variants"], strict=True):
            name = variant["name"]
            known = [*ran["tests"], *ran.get("errors", {})]
            declared = [t for t in gate.parse(data) if t["name"] in known]
            row = {"name": name, "digest": ran["digest"], "timeout": ran["timeout"]}
            # The input copies of the normal subject stay the declared copies.
            case = {**given, "tests": ran["tests"], "errors": ran.get("errors", {})}
            row["tests"] = _case_rows(case, declared, tests_dir, f"v-{name}-", {}, set(known))
            ledger["variants"].append(row)
    return data, inputs, ledger, copies


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_each_case_gives_its_result(case: Path, tmp_path: Path) -> None:
    data, inputs, ledger, copies = _case_run(case, tmp_path)
    expect = json.loads((case / "expect_result.json").read_text(encoding="utf-8"))
    expect["gate_sha256"] = seal.sha256_of(data)
    evidence = gate.read_evidence(ledger)
    previous = case / "previous.json"
    old = previous.read_bytes() if previous.exists() else None
    if old is not None:
        expect["cases"]["previous_sha256"] = seal.sha256_of(old)
    plan = _plan_copy(case, data)
    if plan is not None:
        expect["plan"]["sha256"] = seal.sha256_of(plan)
    covered: list[str] = []
    found = gate.compute("gate-case", data, inputs, ledger, evidence, copies, old, covered, plan)
    assert found == expect
    # The result is the same with no summary.
    again = gate.compute("gate-case", data, inputs, ledger, evidence, copies, old, plan_copy=plan)
    assert again == expect
    # The summary and the line of the verdict have 10 lines at most.
    assert covered[0] == gate_coverage.HEAD and len(covered) <= 9
    if (case / "expect_coverage.json").exists():
        assert covered == json.loads((case / "expect_coverage.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", REFUSED, ids=[c.name for c in REFUSED])
def test_each_refused_case_gives_its_error(case: Path) -> None:
    expect = json.loads((case / "expect_error.json").read_text(encoding="utf-8"))
    with pytest.raises(gate.GateError) as e:
        data = (case / "gate.json").read_bytes()
        gate_access.parse(data, gate.parse(data))
    assert str(e.value) == expect["error"]


@pytest.mark.parametrize(
    "name, code, lines",
    [
        # A result with no inconclusive test has the form of an earlier version, and it verifies.
        ("pass", 0, ["Gate verdict: pass."]),
        ("fail", 1, ["Gate verdict: fail."]),
        (
            "inconclusive_provider_limit",
            3,
            [
                "Outside failure in stock: provider_limit, 2 calls, 0 retried.",
                "Inconclusive tests: 1. Run the gate again.",
                "Gate verdict: inconclusive.",
            ],
        ),
        # A call that a good call followed keeps the verdict, and the result records it.
        (
            "outside_failure_retried",
            0,
            [
                "Outside failure in stock: provider_limit, 1 calls, 1 retried.",
                "Gate verdict: pass.",
            ],
        ),
        ("inconclusive_and_fail", 1, ["Inconclusive tests: 1.", "Gate verdict: fail."]),
    ],
)
def test_verify_gives_an_inconclusive_result_its_own_exit_code(
    name: str, code: int, lines: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data, inputs, ledger, copies = _case_run(ROOT / "conformance" / "gate" / name, tmp_path)
    folder = tmp_path / "gates" / "gate-case"
    for test, files in inputs.items():
        (folder / "inputs" / test).mkdir(parents=True)
        for file, body in files.items():
            (folder / "inputs" / test / file).write_bytes(body)
    (folder / "gate.json").write_bytes(data)
    (folder / "run.json").write_text(json.dumps(ledger))
    result = gate.compute("gate-case", data, inputs, ledger, gate.read_evidence(ledger), copies)
    assert ("inconclusive" in result) == (name.startswith("inconclusive"))
    (folder / "result.json").write_text(json.dumps(result))
    seal.write(folder)
    assert main(["gate", "verify", str(folder), "--root", str(tmp_path)]) == code
    shown = capsys.readouterr().out
    assert [line for line in lines if line not in shown] == []


def test_the_cases_cover_a_pass_a_fail_and_a_missing_test() -> None:
    assert {c.name for c in CASES} >= {"pass", "fail", "missing_test"}
    refused = {"refused_answer_key", "refused_answers_tolerance"}
    variants = {"check", "entry_trust", "limit", "time_limit"}
    assert {c.name for c in REFUSED} == refused | {f"refused_variant_{v}" for v in variants} | {
        "refused_cases_id",
        "refused_cases_removed",
        "refused_access_recorded",
        "refused_access_one_variable",
    }
    answers = {"answers_two_keys", "answers_question_not_asked", "answers_app_spec_key"}
    assert {c.name for c in CASES} >= answers | {"answers_key_changed"}
    proofs = {"proof_pass", "proof_missing", "proof_stale", "proof_above_limit"}
    assert {c.name for c in CASES} >= proofs


def test_the_cases_give_each_result_of_a_variant() -> None:
    """One case for each row of the table of SPEC.md section 7.15, "Fault variants"."""
    given = set()
    for case in CASES:
        result = json.loads((case / "expect_result.json").read_text(encoding="utf-8"))
        given |= {(v["reason"], v["result"]) for v in result.get("variants", [])}
    assert given == {(reason, row[0]) for reason, row in gate_variants.REASONS.items()}


def test_an_untrusted_group_needs_a_backend_outside_the_entry(tmp_path: Path) -> None:
    data, inputs, ledger, copies = _case_run(
        ROOT / "conformance" / "gate" / "access_pass", tmp_path
    )
    evidence = gate.read_evidence(ledger)
    result = gate.compute("gate-case", data, inputs, ledger, evidence, copies)
    groups = gate_access.parse(data, gate.parse(data))
    # No record shows where the backend runs, so its rows are not evidence.
    gate_access.add(result, groups, inputs, ledger, evidence, untrusted=True)
    assert result["access"][0]["reason"] == "request_not_recorded"
    assert result["verdict"] == "inconclusive"


def test_a_ledger_with_another_marker_is_refused(tmp_path: Path) -> None:
    data, inputs, ledger, copies = _case_run(
        ROOT / "conformance" / "gate" / "access_pass", tmp_path
    )
    ledger["access"][0]["marker_sha256"] = "0" * 64
    with pytest.raises(gate.GateError, match="does not have the marker"):
        gate.compute("gate-case", data, inputs, ledger, gate.read_evidence(ledger), copies)


def test_the_cases_give_each_reason_of_an_access_group() -> None:
    """One case for each row of the table of SPEC.md section 7.22."""
    given = set()
    for case in CASES:
        result = json.loads((case / "expect_result.json").read_text(encoding="utf-8"))
        given |= {(g["reason"], g["result"]) for g in result.get("access", [])}
    reasons = {(reason, row[0]) for reason, row in gate_access.REASONS.items()}
    assert given == reasons | {("denied", "pass")}


def test_a_turn_with_a_unicode_line_separator_is_one_turn() -> None:
    text = "Hello\u2028world \u2029 and \u0085"
    data = (
        json.dumps({"type": "turn", "said": text, "ok": True}, ensure_ascii=False) + "\n"
    ).encode()
    assert gate._turns(data) == [(text, True, False)]


MEASURE = "reports/measure.json"


def _proofs(path: Path, proofs: list[dict]) -> None:
    """Add proof files to the gate file of _shop."""
    data = json.loads(path.read_text())
    path.write_text(json.dumps({**data, "proofs": proofs}))


def _measure(root: Path, name: str, bound: float, age: int = 0) -> dict:
    """A proof file in the gates folder with the field error_bound, and its declaration."""
    file = root / "gates" / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps({"run": {"error_bound": bound}}))
    if age:
        old = time.time() - age
        os.utime(file, (old, old))
    return {
        "path": name,
        "max_age": 86400,
        "bound": {"field": ["run", "error_bound"], "most": 0.05},
    }


def test_a_fresh_proof_file_in_its_bound_passes_and_the_seal_covers_its_copy(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO[1:])
    _proofs(path, [_measure(root, MEASURE, 0.03)])
    code, out = _run(root, path, capsys)
    assert code == 0, out
    body = (root / "gates" / MEASURE).read_bytes()
    [proof] = out["result"]["proofs"]
    assert proof["path"] == MEASURE and proof["value"] == 0.03
    assert (proof["verdict"], proof["failures"]) == ("pass", [])
    assert proof["sha256"] == seal.sha256_of(body) and 0 <= proof["age"] <= 86400
    folder = Path(out["gate"])
    assert (folder / gate.PROOFS / "1").read_bytes() == body
    assert "proofs/1" in json.loads((folder / seal.SEAL).read_text())["files"]
    [row] = json.loads((folder / gate.RUN).read_text())["proofs"]
    assert row["sha256"] == proof["sha256"] and row["error"] is None
    assert row["checked"] - row["modified"] == proof["age"]
    assert main(["gate", "verify", folder.name, "--root", str(root)]) == 0
    assert f"Proof file {MEASURE}: pass." in capsys.readouterr().out


def test_a_missing_stale_or_above_limit_proof_file_fails_the_gate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO[1:])
    declared = [
        {"path": "reports/none.json", "max_age": 86400},
        _measure(root, "reports/old.json", 0.03, age=3 * 86400),
        _measure(root, "reports/wide.json", 0.08),
        {**_measure(root, "reports/text.json", 0.03), "bound": {"field": ["x"], "most": 1}},
    ]
    _proofs(path, declared)
    code, out = _run(root, path, capsys)
    assert code == 1, out
    result = out["result"]
    assert result["verdict"] == "fail"
    assert all(t["verdict"] == "pass" for t in result["tests"])
    assert result["reasons"] == [
        {"proof": "reports/none.json", "check": "missing"},
        {"proof": "reports/old.json", "check": "stale"},
        {"proof": "reports/wide.json", "check": "above_limit"},
        {"proof": "reports/text.json", "check": "above_limit"},
    ]
    none, old, wide, text = result["proofs"]
    assert none["sha256"] is None and none["failures"][0]["text"].startswith("The file is missing")
    assert old["failures"][0]["text"].endswith("seconds old, the limit is 86400.")
    assert wide["failures"] == [
        {"reason": "above_limit", "text": "The value is 0.08, the limit is 0.05."}
    ]
    assert text["failures"][0]["text"] == 'The file has no field ["x"].'
    assert main(["gate", "verify", "--root", str(root)]) == 1


def test_a_change_of_a_proof_copy_breaks_the_verify(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO[1:])
    _proofs(path, [_measure(root, MEASURE, 0.03)])
    _, out = _run(root, path, capsys)
    folder = Path(out["gate"])
    (folder / gate.PROOFS / "1").write_text(json.dumps({"run": {"error_bound": 0.01}}))
    seal.write(folder)
    report, why = gate.verify(folder)
    assert report is None
    assert why is not None and why.startswith(f"{gate.RESULT} is not the result")
    # The copy of a later read of the project file does not count: the run pinned its bytes.
    (folder / gate.PROOFS / "1").unlink()
    seal.write(folder)
    assert gate.verify(folder)[0] is None


def test_a_proof_file_that_is_a_pipe_is_missing_and_the_read_does_not_wait(
    tmp_path: Path,
) -> None:
    pipe = tmp_path / "measure.json"
    os.mkfifo(pipe)
    assert gate.read_proof(pipe) == (None, None, "the path is not a regular file")
    assert gate.read_proof(tmp_path / "none")[2].startswith("cannot read the file")
    assert gate.read_proof(tmp_path)[2] is not None


PERSONA = {"persona": "A customer with a return of a damaged mug.", "goal": "Get a refund."}


def _persona(path: Path, name: str, value: object) -> str:
    """Write a persona file next to the gate file and give its path in the gate file."""
    (path.parent / "personas").mkdir(exist_ok=True)
    body = value if isinstance(value, str) else json.dumps(value)
    (path.parent / "personas" / f"{name}.json").write_text(body)
    return f"personas/{name}.json"


def test_a_persona_set_names_the_persona_of_each_test_in_the_result(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, [])
    tests = [
        {**TWO[0], "persona": _persona(path, "refund", {**PERSONA, "turns": 2})},
        {
            **TWO[1],
            "persona": _persona(
                path, "price", {"persona": "A new customer.", "goal": "Get the price.", "turns": 1}
            ),
        },
    ]
    path.write_text(json.dumps({"v": 1, "tests": tests}))
    code, out = _run(root, path, capsys)
    assert code == 0, out
    first = out["result"]["tests"][0]["persona"]
    body = (path.parent / "personas" / "refund.json").read_bytes()
    assert first == {**PERSONA, "sha256": seal.sha256_of(body)}
    assert out["result"]["tests"][1]["persona"]["persona"] == "A new customer."
    folder = Path(out["gate"])
    assert (folder / "inputs" / "refund" / "persona").read_bytes() == body
    assert gate.verify(folder) == (out["result"], None)
    lines = gate.summary(out["result"])
    assert lines[0].startswith("refund (") and ", persona: A customer with a return" in lines[0]


def test_a_test_with_no_persona_has_no_persona_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO[1:])
    _, out = _run(root, path, capsys)
    assert "persona" not in out["result"]["tests"][0]
    assert "persona" not in gate.summary(out["result"])[0]


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        json.dumps({"persona": "A customer.", "goal": "Get a refund."}),
        json.dumps({**PERSONA, "turns": 2, "name": "extra"}),
        json.dumps({**PERSONA, "persona": " ", "turns": 2}),
    ],
)
def test_a_persona_file_that_breaks_the_rule_stops_its_test(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], body: str
) -> None:
    root, path = _shop(tmp_path, [])
    tests = [{**TWO[1], "persona": _persona(path, "price", body)}]
    path.write_text(json.dumps({"v": 1, "tests": tests}))
    code, out = _run(root, path, capsys)
    assert code == 1, out
    result = out["result"]
    assert result["reasons"] == [{"test": "price", "check": "missing_test"}]
    assert result["tests"][0]["test"] is None
    # The copy of a file that breaks the rule is not in inputs/, so the result has no persona.
    assert result["tests"][0]["persona"] is None
    row = json.loads((Path(out["gate"]) / gate.RUN).read_text())["tests"][0]
    assert row["error"].startswith("persona personas/price.json: ")


def test_an_older_result_with_no_persona_still_verifies(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, [])
    tests = [{**TWO[1], "persona": _persona(path, "price", {**PERSONA, "turns": 1})}]
    path.write_text(json.dumps({"v": 1, "tests": tests}))
    _, out = _run(root, path, capsys)
    folder = Path(out["gate"])
    # Nookku 0.5.9 and older wrote no key persona in result.json.
    older = json.loads((folder / gate.RESULT).read_text())
    del older["tests"][0]["persona"]
    (folder / gate.RESULT).write_text(json.dumps(older, indent=1) + "\n")
    seal.write(folder)
    assert gate.verify(folder) == (older, None)
    # A persona that is not the persona of the copy is not an older result.
    older["tests"][0]["persona"] = {**PERSONA, "sha256": "0" * 64}
    (folder / gate.RESULT).write_text(json.dumps(older, indent=1) + "\n")
    seal.write(folder)
    report, problem = gate.verify(folder)
    assert report is None and problem and problem.startswith("result.json is not the result")


def test_a_gate_with_no_proof_files_keeps_the_result_format_of_0_5_7(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO[1:])
    code, out = _run(root, path, capsys)
    assert code == 0, out
    folder = Path(out["gate"])
    # A gate folder of Nookku 0.5.7 has no key "proofs" in run.json and in result.json.
    assert "proofs" not in json.loads((folder / gate.RUN).read_text())
    assert "proofs" not in json.loads((folder / gate.RESULT).read_text())
    assert not (folder / gate.PROOFS).exists()
    assert gate.verify(folder)[0] is not None
    # An empty list is a declaration: the result then has an empty list.
    _proofs(path, [])
    _, out = _run(root, path, capsys)
    assert out["result"]["proofs"] == []


def test_a_very_large_integer_gives_a_compare_and_not_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    big = 10**400
    assert gate_proofs.field_value(json.dumps({"e": big}).encode(), ["e"]) == (big, None)
    root, path = _shop(tmp_path, TWO[1:])
    file = root / "gates" / MEASURE
    file.parent.mkdir(parents=True)
    file.write_text(json.dumps({"e": big}))
    declared = [
        {"path": MEASURE, "max_age": 86400, "bound": {"field": ["e"], "most": 0.05}},
        {"path": MEASURE + "x", "max_age": 86400, "bound": {"field": ["e"], "most": big}},
    ]
    shutil.copy(file, root / "gates" / (MEASURE + "x"))
    _proofs(path, declared)
    code, out = _run(root, path, capsys)
    assert code == 1, out
    above, same = out["result"]["proofs"]
    assert above["value"] == big and above["failures"][0]["reason"] == "above_limit"
    assert (same["verdict"], same["value"]) == ("pass", big)
    assert main(["gate", "verify", "--root", str(root)]) == 1


TIMED = b'{"said": "a"}\n{"said": "b", "during": 0.5}\n{"said": "c"}\n{"said": "d", "during": 1}\n'


@pytest.mark.parametrize(
    ("script_bytes", "findings", "late"),
    [
        (TIMED, {"second_messages": [{"turn": 2}, {"turn": 4}]}, []),
        (TIMED, {"second_messages": [{"turn": 2}, "x", {"turn": "4"}]}, [4]),
        (TIMED, {"second_messages": "all"}, [2, 4]),
        (TIMED, {}, [2, 4]),
        (TIMED, None, [2, 4]),
        (TIMED, [], [2, 4]),
        # A script with no `during` has no check.
        (b'{"said": "a"}\n{"said": "b"}\n', {}, None),
        # The check `turns` fails for a script that is not valid.
        (b"not a script", {}, None),
        (None, {}, None),
    ],
)
def test_a_message_with_during_needs_its_row_in_the_findings(
    script_bytes: bytes | None, findings: object, late: list[int] | None
) -> None:
    data = None if findings is None else json.dumps(findings).encode()
    assert gate._late_messages(script_bytes, data) == late


# A gate test with an answer key whose answer gives more than one reply field (#755). The
# agent gives the count 12 and the status in_stock for each message.
FIELDS_AGENT = f"""
import json, runpy, sys
answer = runpy.run_path({str(TOY_SHOP)!r})["answer"]
for raw in sys.stdin.buffer:
    request = json.loads(raw)
    text = json.dumps({{"reply": answer(request["message"]), "count": 12, "status": "in_stock"}})
    sys.stdout.write(json.dumps({{"v": 1, "id": request["id"], "reply": text}}) + "\\n")
    sys.stdout.flush()
"""
FIELDS_SECTION = """
## Answer key

| File | Field | Match | Tolerance |
|---|---|---|---|
| `keys/stock.json` | `count` | number | 0 |
"""


def test_a_gate_checks_each_field_of_an_answer(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tests = [{"name": "price", "script": "scripts/price.jsonl"}]
    root, path = _shop(tmp_path, tests)
    agent = tmp_path / "fields.py"
    agent.write_text(FIELDS_AGENT)
    conf = json.loads((root / ".nookku" / "config.json").read_text())
    conf["entry"] = [sys.executable, str(agent)]
    (root / ".nookku" / "config.json").write_text(json.dumps(conf))
    with (root / "APP_SPEC.md").open("a") as spec:
        spec.write(FIELDS_SECTION)
    key = {
        "source": "the stock list of the toy shop",
        "version": "1",
        "answers": [
            {
                "question": question,
                "fields": [
                    {"field": "count", "answer": 12},
                    {"field": "status", "answer": status, "match": "exact"},
                ],
            }
            for question, status in zip(PRICE, ["in_stock", "sold_out"], strict=True)
        ],
    }
    (root / "keys").mkdir()
    (root / "keys" / "stock.json").write_text(json.dumps(key))
    tests[0]["limits"] = {"answer_key_mismatch": 0}
    path.write_text(json.dumps({"v": 1, "tests": tests}))
    code, out = _run(root, path, capsys)
    assert code == 1, out
    result = out["result"]
    assert result["reasons"] == [{"test": "price", "check": "limits"}]
    limits = next(c for c in result["tests"][0]["checks"] if c["check"] == "limits")
    assert limits["text"] == "answer_key_mismatch: 1, the limit is 0."
    assert gate.verify(_folder(root, out))[1] is None
    assert main(["gate", "verify", "--root", str(root)]) == 1


# A toy shop app that asks its stock service for each message. TOY_WORD plants a changed reply,
# and TOY_SKU plants a request that the base test did not make.
STOCK_APP = """
import json, os, sys, urllib.request

sku = os.environ.get("TOY_SKU", "teapot-set")
for raw in sys.stdin.buffer:
    request = json.loads(raw)
    try:
        with urllib.request.urlopen(os.environ["STOCK_URL"] + "/stock?sku=" + sku, timeout=5) as r:
            left = json.loads(r.read())["left"]
    except OSError:
        left = "No"
    word = os.environ.get("TOY_WORD", "left")
    out = {"v": 1, "id": request["id"], "reply": f"{left} teapot sets {word}."}
    sys.stdout.write(json.dumps(out) + "\\n")
    sys.stdout.flush()
"""


def _stock_shop(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> tuple[Path, Path, str]:
    """A toy shop project with a stock service, and the base test of one live gate run. The
    service stops before the return, so a later live call fails."""
    from toy_stock_server import StockServer

    from nookku import discovery

    root = tmp_path / "shop"
    (root / ".nookku").mkdir(parents=True)
    conf = {"entry": [sys.executable, "-c", STOCK_APP], "models": []}
    (root / ".nookku" / "config.json").write_text(json.dumps(conf))
    (root / "gates" / "scripts").mkdir(parents=True)
    text = '{"said": "Do you have the teapot set?"}\n{"said": "And now?"}\n'
    (root / "gates" / "scripts" / "stock.jsonl").write_text(text)
    path = root / "gates" / "gate.json"
    path.write_text(
        json.dumps({"v": 1, "tests": [{"name": "stock", "script": "scripts/stock.jsonl"}]})
    )
    with StockServer() as stock:
        backends = [{"name": "stock", "env": "STOCK_URL", "url": stock.url}]
        discovery.register(root, discovery.make(backends=backends))
        code, out = _run(root, path, capsys)
    assert code == 0, out
    return root, path, out["result"]["tests"][0]["test"]


def _recorded(path: Path, base: str, **more: object) -> None:
    replay = {"base": base, "changed": 0, "recorded": True}
    test = {"name": "stock", "script": "scripts/stock.jsonl", "replay": replay, **more}
    path.write_text(json.dumps({"v": 1, "tests": [test]}))


def test_a_recorded_test_calls_no_backend_and_the_result_names_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path, base = _stock_shop(tmp_path, capsys)
    _recorded(path, base)
    code, out = _run(root, path, capsys)
    assert code == 0, out
    test = out["result"]["tests"][0]
    assert test["replay"] == {
        "base": base,
        "test": test["test"],
        "most": 0,
        "changed": 0,
        "turns": [],
        "recorded": True,
    }
    assert [c["check"] for c in test["checks"]][-3:] == [
        "missing_base",
        "recorded",
        "changed_turns",
    ]
    folder = _folder(root, out)
    # The ledger pins the manifest and each record of the base that the players use.
    pin = json.loads((folder / gate.RUN).read_text())["tests"][0]["replay"]
    assert pin["recorded"] is True
    assert set(pin["files"]) == {"manifest.json", "relay.jsonl", "tap.jsonl", "backend.jsonl"}
    manifest = json.loads((root / ".nookku" / "tests" / test["test"] / "manifest.json").read_text())
    assert manifest["replay"]["base"] == base
    assert manifest["replay"]["files"] == {
        n: sha for n, sha in pin["files"].items() if n != "manifest.json"
    }
    assert main(["gate", "verify", "--root", str(root)]) == 0
    assert f"recorded backends of {base}): pass." in capsys.readouterr().out


def test_a_changed_reply_or_a_miss_of_a_recorded_test_fails_the_gate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, path, base = _stock_shop(tmp_path, capsys)
    _recorded(path, base)
    # The planted change: the app uses another word in each reply.
    monkeypatch.setenv("TOY_WORD", "in stock")
    code, out = _run(root, path, capsys)
    assert code == 1, out
    reasons = [{"test": "stock", "check": c} for c in ("verdict", "changed_turns")]
    assert out["result"]["reasons"] == reasons
    checks = {c["check"]: c["text"] for c in out["result"]["tests"][0]["checks"]}
    assert checks["verdict"] == "Verdict: fail. replay_changed: 2, the limit is 0."
    assert out["result"]["tests"][0]["replay"]["turns"] == [1, 2]
    assert gate.verify(_folder(root, out))[1] is None
    # The planted miss: the app asks for a product that the base test did not ask for.
    monkeypatch.delenv("TOY_WORD")
    monkeypatch.setenv("TOY_SKU", "blue-mug")
    code, out = _run(root, path, capsys)
    assert code == 1, out
    checks = {c["check"]: c["text"] for c in out["result"]["tests"][0]["checks"]}
    assert "replay_miss: 2, the limit is 0." in checks["verdict"]
    assert gate.verify(_folder(root, out))[1] is None


def test_a_recorded_test_with_a_base_that_is_not_sealed_does_not_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path, base = _stock_shop(tmp_path, capsys)
    _recorded(path, base)
    code, out = _run(root, path, capsys)
    assert code == 0, out
    passed = _folder(root, out)
    with (root / ".nookku" / "tests" / base / "backend.jsonl").open("a") as fh:
        fh.write("\n")
    # The result of the earlier run cannot be used: the base is not the pinned base.
    _, problem = gate.verify(passed)
    assert problem is not None and "missing_base" in problem
    # A new run refuses the start of the test, and no test folder is made.
    before = sorted(p.name for p in (root / ".nookku" / "tests").iterdir())
    code, out = _run(root, path, capsys)
    assert code == 1, out
    test = out["result"]["tests"][0]
    assert test["test"] is None
    assert test["checks"] == [
        {
            "check": "missing_test",
            "verdict": "fail",
            "text": f"the test did not start: the seal of the base test {base} is not intact "
            "with a same copy (SPEC.md section 7.4), so the replay cannot trust its records",
        }
    ]
    assert test["replay"]["recorded"] is True and test["replay"]["changed"] is None
    assert sorted(p.name for p in (root / ".nookku" / "tests").iterdir()) == before
    assert gate.verify(_folder(root, out))[1] is None


def test_a_recorded_test_with_no_base_does_not_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO[:1])
    replay = {"base": "20261101-101500-3f2a", "changed": 0, "recorded": True}
    path.write_text(json.dumps({"v": 1, "tests": [{**TWO[0], "replay": replay}]}))
    code, out = _run(root, path, capsys)
    assert code == 1, out
    assert out["result"]["reasons"] == [{"test": "refund", "check": "missing_test"}]
    assert "20261101-101500-3f2a" in out["result"]["tests"][0]["checks"][0]["text"]


def _changed_case(tmp_path: Path, change: object) -> dict:
    """The result of the case recorded_pass after `change` changed its case data."""
    source = ROOT / "conformance" / "gate" / "recorded_pass"
    case = tmp_path / "case"
    shutil.copytree(source, case)
    given = json.loads((case / "case.json").read_text())
    change(given)  # type: ignore[operator]
    (case / "case.json").write_text(json.dumps(given))
    data, inputs, ledger, copies = _case_run(case, tmp_path)
    return gate.compute("gate-case", data, inputs, ledger, gate.read_evidence(ledger), copies)


def test_a_test_that_used_the_records_of_another_base_fails_the_check_recorded(
    tmp_path: Path,
) -> None:
    def other_base(given: dict) -> None:
        # The manifest of the test names another base test, with another backend record.
        other = json.loads(json.dumps(given["bases"]["t-base"]))
        other["backend"][0]["status"] = 500
        given["bases"]["t-other"] = other
        given["tests"]["stock"]["recorded"] = "t-other"

    result = _changed_case(tmp_path, other_base)
    assert result["reasons"] == [{"test": "stock", "check": "recorded"}]
    checks = {c["check"]: c["text"] for c in result["tests"][0]["checks"]}
    assert checks["recorded"] == (
        "The manifest of the test does not name the pinned records of the base test t-base as "
        "the source of its recorded backends."
    )
    # The test still has the check changed_turns.
    assert checks["changed_turns"] is None


def test_a_live_test_does_not_pass_as_a_recorded_test(tmp_path: Path) -> None:
    def live(given: dict) -> None:
        del given["tests"]["stock"]["recorded"]

    result = _changed_case(tmp_path, live)
    assert result["reasons"] == [{"test": "stock", "check": "recorded"}]


def test_a_ledger_that_does_not_record_the_recorded_backends_fails_missing_base(
    tmp_path: Path,
) -> None:
    case = ROOT / "conformance" / "gate" / "recorded_pass"
    data, inputs, ledger, copies = _case_run(case, tmp_path)
    del ledger["tests"][0]["replay"]["recorded"]
    result = gate.compute("gate-case", data, inputs, ledger, gate.read_evidence(ledger), copies)
    checks = {c["check"]: c["text"] for c in result["tests"][0]["checks"]}
    assert checks["missing_base"] == (
        "The ledger does not record the declared use of the recorded backends."
    )
    assert "recorded" not in checks and "changed_turns" not in checks


def test_a_gate_file_with_no_recorded_key_gives_the_result_and_the_ledger_of_before() -> None:
    replay = {"base": "t-base", "changed": 0}
    test = {"name": "a", "script": "s.jsonl", "replay": replay}
    for value in (replay, {**replay, "recorded": False}):
        parsed = gate.parse(json.dumps({"v": 1, "tests": [{**test, "replay": value}]}).encode())
        assert parsed[0]["replay"] == {**replay, "recorded": False}
    # The pin of a test with no recorded backends has no key `recorded` and only 2 files.
    assert gate.base_pin(Path("no-tests"), "t-base") == {"base": "t-base", "files": {}}


# A help desk agent that answers with no source locator (SPEC.md section 8.6, citation_missing).
UNCITED_AGENT = f"""
import json, runpy, sys
answer = runpy.run_path({str(TOY_SHOP)!r})["answer"]
for raw in sys.stdin.buffer:
    request = json.loads(raw)
    text = json.dumps({{"kind": "answer", "text": answer(request["message"]), "sources": []}})
    sys.stdout.write(json.dumps({{"v": 1, "id": request["id"], "reply": text}}) + "\\n")
    sys.stdout.flush()
"""


def test_a_gate_limit_counts_the_replies_with_no_locator(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tests = [{"name": "price", "script": "scripts/price.jsonl"}]
    root, path = _shop(tmp_path, tests)
    agent = tmp_path / "uncited.py"
    agent.write_text(UNCITED_AGENT)
    conf = json.loads((root / ".nookku" / "config.json").read_text())
    conf["entry"] = [sys.executable, str(agent)]
    conf["citation_field"] = "sources"
    conf["citation_required"] = {"kind": "answer"}
    (root / ".nookku" / "config.json").write_text(json.dumps(conf))
    tests[0]["limits"] = {"citation_missing": 0}
    path.write_text(json.dumps({"v": 1, "tests": tests}))
    code, out = _run(root, path, capsys)
    assert code == 1, out
    result = out["result"]
    assert result["reasons"] == [{"test": "price", "check": "limits"}]
    limits = next(c for c in result["tests"][0]["checks"] if c["check"] == "limits")
    assert limits["text"] == f"citation_missing: {len(PRICE)}, the limit is 0."
    assert gate.verify(_folder(root, out))[1] is None
    assert main(["gate", "verify", "--root", str(root)]) == 1


# The same agent, which answers in plain text.
PLAIN_AGENT = UNCITED_AGENT.replace(
    'json.dumps({"kind": "answer", "text": answer(request["message"]), "sources": []})',
    'answer(request["message"])',
)


@pytest.mark.parametrize("on", [True, False])
def test_a_gate_limit_counts_the_plain_text_replies_only_with_the_json_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], on: bool
) -> None:
    assert "sources" not in PLAIN_AGENT
    tests = [{"name": "price", "script": "scripts/price.jsonl", "limits": {"citation_missing": 0}}]
    root, path = _shop(tmp_path, tests)
    agent = tmp_path / "plain.py"
    agent.write_text(PLAIN_AGENT)
    conf = json.loads((root / ".nookku" / "config.json").read_text())
    conf["entry"] = [sys.executable, str(agent)]
    conf["citation_field"] = "sources"
    conf["citation_required"] = {"kind": "answer"}
    conf["citation_required_json"] = on
    (root / ".nookku" / "config.json").write_text(json.dumps(conf))
    code, out = _run(root, path, capsys)
    result = out["result"]
    folder = root / ".nookku" / "tests" / result["tests"][0]["test"]
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["trace"].get("citation_required_json") is (True if on else None)
    limits = next(c for c in result["tests"][0]["checks"] if c["check"] == "limits")
    if on:
        assert code == 1, out
        assert result["reasons"] == [{"test": "price", "check": "limits"}]
        assert limits["text"] == f"citation_missing: {len(PRICE)}, the limit is 0."
    else:
        # The control: with no key, the same agent passes.
        assert (code, result["verdict"], limits["verdict"]) == (0, "pass", "pass"), out
    assert gate.verify(_folder(root, out))[1] is None
    assert main(["gate", "verify", "--root", str(root)]) == int(on)


def _totals(path: Path, tests: list[dict], totals: list[dict], groups: dict | None = None) -> None:
    data: dict = {"v": 1, "tests": tests, "totals": totals}
    if groups is not None:
        data["groups"] = groups
    path.write_text(json.dumps(data))


def test_a_total_limit_of_a_gate_run_passes_and_verifies(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO)
    groups = {"policy": ["refund"], "both": ["price", "refund"]}
    totals = [
        {"check": "agent_error", "most": 0},
        {"check": "repeated_reply", "most": 0, "group": "policy"},
        {"check": "repeated_reply", "most": 3, "group": "both"},
    ]
    _totals(path, TWO, totals, groups)
    code, out = _run(root, path, capsys)
    assert code == 0, out
    found = out["result"]["totals"]
    assert [(t["check"], t["group"], t["tests"], t["count"], t["verdict"]) for t in found] == [
        ("agent_error", None, 2, 0, "pass"),
        ("repeated_reply", "policy", 1, 0, "pass"),
        ("repeated_reply", "both", 2, 0, "pass"),
    ]
    assert main(["gate", "verify", "--root", str(root)]) == 0
    assert "Total repeated_reply in the group policy: 0, pass. The limit is 0." in (
        capsys.readouterr().out
    )


def test_a_total_above_its_limit_fails_a_gate_whose_tests_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The toy shop gives its fallback reply 2 times in each test: 1 repeated reply for each.
    root, path = _shop(tmp_path, TWO)
    text = "".join(json.dumps({"said": m}) + "\n" for m in ["Hello", "Hello again"])
    for name in ("refund", "price"):
        (root / "gates" / "scripts" / f"{name}.jsonl").write_text(text)
    _totals(path, TWO, [{"check": "repeated_reply", "most": 1}])
    code, out = _run(root, path, capsys)
    assert code == 1, out
    result = out["result"]
    assert [t["verdict"] for t in result["tests"]] == ["pass", "pass"]
    assert result["reasons"] == []
    text = "The total of repeated_reply in all tests is 2, the limit is 1."
    assert result["problems"] == [text]
    assert result["totals"][0]["text"] == text and result["totals"][0]["verdict"] == "fail"
    assert gate.verify(_folder(root, out))[1] is None
    assert main(["gate", "verify", "--root", str(root)]) == 1


def test_a_test_that_did_not_run_makes_its_total_not_provable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tests = [*TWO, {"name": "returns", "script": "scripts/returns.jsonl"}]
    root, path = _shop(tmp_path, tests)
    _totals(path, tests, [{"check": "agent_error", "most": 5}])
    code, out = _run(root, path, capsys)
    assert code == 1, out
    total = out["result"]["totals"][0]
    assert total["count"] is None and total["verdict"] is None
    assert total["unproved"] == ["returns"]
    # The test that did not run is the reason. The total adds no problem.
    assert out["result"]["reasons"] == [{"test": "returns", "check": "missing_test"}]
    assert out["result"]["problems"] == []


def test_a_passing_test_with_no_count_fails_its_total(tmp_path: Path) -> None:
    # The findings of the case tests have no count of repeated_reply.
    case = tmp_path / "case"
    shutil.copytree(ROOT / "conformance" / "gate" / "total_at_limit", case)
    data = json.loads((case / "gate.json").read_text())
    data["totals"] = [{"check": "repeated_reply", "most": 9}]
    (case / "gate.json").write_text(json.dumps(data))
    data, inputs, ledger, copies = _case_run(case, tmp_path)
    result = gate.compute("gate-case", data, inputs, ledger, gate.read_evidence(ledger), copies)
    assert [t["verdict"] for t in result["tests"]] == ["pass", "pass", "pass"]
    assert result["verdict"] == "fail"
    assert result["problems"] == [
        "The total of repeated_reply in all tests is not provable. These tests give no count: "
        "teapot, mug, kettle."
    ]


@pytest.mark.parametrize("check", ["script", "entry"])
def test_a_test_with_a_failed_check_before_its_verdict_gives_no_count(
    check: str, tmp_path: Path
) -> None:
    # verdict.json of the test mug is the computed verdict, but the test is not the declared
    # one: the findings can be those of another script or another entry (#780).
    case = tmp_path / "case"
    shutil.copytree(ROOT / "conformance" / "gate" / "total_at_limit", case)
    data, inputs, ledger, copies = _case_run(case, tmp_path)
    if check == "script":
        inputs["mug"]["script.jsonl"] = b'{"said": "What is the price of product mug?"}\n'
    else:
        ledger["tests"][1]["entry"] = ["python", "other.py"]
    result = gate.compute("gate-case", data, inputs, ledger, gate.read_evidence(ledger), copies)
    # Another script also fails the check `turns`.
    assert result["reasons"][0] == {"test": "mug", "check": check}
    total = result["totals"][0]
    assert total["count"] is None and total["verdict"] is None
    assert total["unproved"] == ["mug"]
    # The failed test is the reason. The total adds no problem.
    assert result["problems"] == []


def test_a_gate_file_with_no_totals_has_no_key_totals_in_the_result(tmp_path: Path) -> None:
    case = ROOT / "conformance" / "gate" / "pass"
    data, inputs, ledger, copies = _case_run(case, tmp_path)
    result = gate.compute("gate-case", data, inputs, ledger, gate.read_evidence(ledger), copies)
    assert "totals" not in result
    assert gate.parse_totals(data) == []
    # A group with no total limit is valid, and it changes no result.
    more = json.dumps({**json.loads(data), "groups": {"all": ["refund"]}}).encode()
    assert gate.parse_totals(more) == []


def test_the_tests_of_a_group_are_in_the_order_of_the_gate_file() -> None:
    tests = [{"name": n, "script": "s.jsonl"} for n in ("a", "b", "c")]
    data = {"v": 1, "tests": tests, "groups": {"g": ["c", "a"]}}
    data["totals"] = [{"check": "agent_error", "most": 1, "group": "g"}]
    assert gate.parse_totals(json.dumps(data).encode()) == [
        {"check": "agent_error", "group": "g", "most": 1, "tests": ["a", "c"]}
    ]


ENTRY_TRUST_CASES = json.loads(
    (ROOT / "conformance" / "gate_entry_trust" / "verify.json").read_text()
)
ACCOUNT_MODE = {"mode": "untrusted", "runner": "account"}
# The entry pod of a test of the pod runner (SPEC.md section 7.15, "The pod runner").
POD_RECORD = {
    "uid": "5b0e2f0c-6d1a-4a57-9c3e-2f8a1d4b7e10",
    "image": "registry.example/toy-shop@sha256:" + "9f" * 32,
    "container_id": "containerd://" + "3c" * 32,
}
# The values of `stored` that make the check entry_trust of test 1 fail.
BAD_MANIFESTS = ("trusted_manifest", "no_stop", "no_pod_record", "empty_container_id")


@pytest.mark.parametrize("case", ENTRY_TRUST_CASES, ids=[c["name"] for c in ENTRY_TRUST_CASES])
def test_entry_trust_conformance(
    case: dict, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = ROOT / "conformance" / "gate" / ("fail" if case["name"] == "old_fail" else "pass")
    data, inputs, ledger, _ = _case_run(source, tmp_path)
    top = json.loads(data)
    expect = json.loads((source / "expect_result.json").read_bytes())
    stored = case["stored"]
    runner = case.get("runner", "account")
    mode = {"mode": "untrusted", "runner": runner}
    if case["mode"]:
        ledger["entry_trust"] = mode
        expect["entry_trust"] = mode
        if case["limits"]:
            top["tests"][0]["limits"] = case["limits"]
        for n, (row, test) in enumerate(zip(ledger["tests"], expect["tests"], strict=True)):
            path = Path(ledger["tests_dir"]) / row["test"]
            row["verdict_limits"] = []
            manifest_file = path / "manifest.json"
            manifest = json.loads(manifest_file.read_bytes())
            own = case.get("manifest_runner", runner) if n == 0 else runner
            bad = n == 0 and (stored in BAD_MANIFESTS or own != runner)
            if n or stored != "trusted_manifest":
                manifest["entry_trust"] = {"mode": "untrusted", "runner": own}
                manifest["entry_stopped"] = not (n == 0 and stored == "no_stop")
                manifest["entry_supplied"] = []
                if own == "pod" and not (n == 0 and stored == "no_pod_record"):
                    manifest["entry_pod"] = dict(POD_RECORD)
                    if n == 0 and stored == "empty_container_id":
                        manifest["entry_pod"]["container_id"] = ""
            manifest_file.write_text(json.dumps(manifest))
            if n == 0 and case["limits"]:
                findings = path / "findings.json"
                report = json.loads(findings.read_bytes())
                report["counts"].update(dict.fromkeys(case["limits"], 0))
                findings.write_text(json.dumps(report))
                verdict.build(path)
                for file in ("findings.json", "verdict.json"):
                    row["files"][file] = seal.sha256_of((path / file).read_bytes())
            seal.write(path)
            row["files"]["manifest.json"] = seal.sha256_of(manifest_file.read_bytes())
            test["entry_supplied"] = case["checks"] if n == 0 else []
            test["checks"].insert(
                4,
                {
                    "check": "entry_trust",
                    "verdict": "fail" if bad else "pass",
                    "text": "The test does not record the gate entry mode and a proven stop."
                    if bad
                    else None,
                },
            )
            if bad:
                test["verdict"] = expect["verdict"] = "fail"
                expect["reasons"] = [{"test": test["name"], "check": "entry_trust"}]
    data = json.dumps(top).encode()
    expect["gate_sha256"] = seal.sha256_of(data)
    computed = gate.compute("gate-case", data, inputs, ledger, gate.read_evidence(ledger))
    assert computed == expect
    first = expect["tests"][0]
    if stored == "missing_mode":
        del expect["entry_trust"]
    if stored == "missing_list":
        del first["entry_supplied"]
    if stored == "invalid_list":
        first["entry_supplied"] = ""
    if stored == "empty_list":
        first["entry_supplied"] = []
    if stored == "other_runner":
        other = "account" if runner == "pod" else "pod"
        expect["entry_trust"] = {"mode": "untrusted", "runner": other}
    folder = tmp_path / ".nookku/gates/gate-case"
    for name, files in inputs.items():
        path = folder / "inputs" / name
        path.mkdir(parents=True)
        for file, body in files.items():
            (path / file).write_bytes(body)
    for name, body in (
        ("gate.json", data),
        ("run.json", json.dumps(ledger).encode()),
        ("result.json", json.dumps(expect).encode()),
    ):
        (folder / name).write_bytes(body)
    if case["name"].startswith("unknown_") or case["name"].endswith("_verdict_limits"):
        for file in ("run.json", "result.json") if "unknown" in case["name"] else ("run.json",):
            path = folder / file
            bad = json.loads(path.read_bytes())
            if case["name"].startswith("unknown_"):
                bad["entry_trust"] = case["value"]
                if file == "run.json":
                    bad["tests"] = 1  # Refuse the mode before reading any evidence.
            elif "value" in case:
                bad["tests"][0]["verdict_limits"] = case["value"]
            else:
                del bad["tests"][0]["verdict_limits"]
            original = path.read_bytes()
            path.write_text(json.dumps(bad))
            seal.write(folder)
            for flags in ([], ["--entry-trust", "untrusted"]):
                args = ["gate", "verify", str(folder), *flags]
                assert main(args) == 2
                text = capsys.readouterr().out
                assert main([*args, "--json"]) == 2
                error = json.loads(capsys.readouterr().out)["error"]
                for output in (text, error):
                    assert file in output
                    assert "gate.json is not valid" not in output
            path.write_bytes(original)
        return
    seal.write(folder)
    args = ["gate", "verify", str(folder), "--root", str(tmp_path)]
    for flags, code in zip(([], ["--entry-trust", "untrusted"]), case["exit"], strict=True):
        assert main([*args, *flags]) == code
        output = capsys.readouterr().out
        if case["name"].startswith("old_") and not flags:
            # An older result has the lines of before, and the summary before the verdict (#855).
            covered: list[str] = []
            gate.verify(folder, None, covered)
            assert covered[0] == gate_coverage.HEAD
            lines = gate.summary(expect, covered)
            assert output.splitlines() == [f"Gate gate-case: {folder}", *lines]
            assert [line for line in lines if line not in covered] == gate.summary(expect)
        if case["checks"] or stored == "missing_list":
            assert first["name"] in output
            assert all(name in output for name in case["checks"])
    assert main([*args, "--no-entry-supplied"]) == 2
    assert "--entry-trust untrusted" in capsys.readouterr().out
    strict = [*args, "--entry-trust", "untrusted", "--no-entry-supplied"]
    assert main(strict) == (2 if case["checks"] else case["exit"][1])
    if case["checks"]:
        output = capsys.readouterr().out
        assert first["name"] in output and all(name in output for name in case["checks"])
    if case["mode"]:
        from nookku import gate_release

        facts = gate_release.read_gate(tmp_path, folder.name)
        assert (facts["result"] is not None) == (case["exit"][0] != 2 and not case["checks"])
        release = {
            "release": "toy-shop",
            "subject": ledger["subject"],
            "gates": [{"path": "gate.json", "sha256": computed["gate_sha256"]}],
        }
        recorded = gate_release.compute(
            "release-case", json.dumps(release).encode(), [folder.name], {folder.name: facts}
        )
        if facts["result"] is not None:
            assert recorded["gates"][0]["entry_trust"] == mode
        else:
            assert recorded["refused"][0]["reason"] == "not_verified"


def test_macos_refuses_before_files_or_processes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO[:1])
    if sys.platform != "darwin":
        monkeypatch.setattr(sys, "platform", "darwin")
    (root / ".nookku").rename(root / ".verbatim-relay")
    before = {p: p.read_bytes() if p.is_file() else None for p in root.rglob("*")}

    def started(*args: object, **kwargs: object) -> None:
        pytest.fail("the refusal started a process")

    monkeypatch.setattr("subprocess.Popen", started)
    args = ["gate", "run", str(path), "--subject", SUBJECT, "--root", str(root)]
    assert main([*args, "--entry-account", "shop"]) == 2
    assert "the second-account runner needs Linux. Use a Linux host" in capsys.readouterr().out
    assert {p: p.read_bytes() if p.is_file() else None for p in root.rglob("*")} == before


@pytest.mark.parametrize("both", [False, True])
def test_an_account_run_moves_the_old_state_folder(
    both: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO[:1])
    old, new = root / ".verbatim-relay", root / ".nookku"
    new.rename(old)
    if both:
        new.mkdir()
    ran = []

    def run(*args: object) -> None:
        ran.append((old.exists(), (new / "config.json").is_file()))
        raise gate.GateError("the toy run stops here")

    monkeypatch.setattr(gate, "AccountRunner", contextlib.nullcontext)
    monkeypatch.setattr(gate, "_run", run)
    args = ["gate", "run", str(path), "--subject", SUBJECT, "--root", str(root)]
    assert main([*args, "--entry-account", "shop"]) == 2
    output = capsys.readouterr().out
    if both:
        assert ran == [] and "both exist" in output
    else:
        assert ran == [(False, True)] and "the toy run stops here" in output


def test_a_gate_file_can_require_an_entry_account(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, path = _shop(tmp_path, TWO[:1])

    def started(*args: object, **kwargs: object) -> None:
        pytest.fail("the refusal started a test")

    monkeypatch.setattr(gate.bridge, "run_script", started)
    data = json.loads(path.read_bytes())
    path.write_text(json.dumps({**data, "entry_trust": "untrusted"}))
    args = ["gate", "run", str(path), "--subject", SUBJECT, "--root", str(root)]
    assert main(args) == 2
    assert "requires --entry-account" in capsys.readouterr().out
    assert not gate.folder_of(root).exists()


def test_entry_supplied_uses_app_gate_and_scoped_total_limits(tmp_path: Path) -> None:
    data, inputs, ledger, _ = _case_run(ROOT / "conformance/gate/untrusted_pass", tmp_path)
    top = json.loads(data)
    top["tests"][0]["limits"] = {"citation_not_read": 0}
    top["groups"] = {"prices": ["price"]}
    top["totals"] = [{"group": "prices", "check": "tool_error", "most": 0}]
    ledger["tests"][0]["verdict_limits"] = ["reply_not_from_model", "answer_key_missing"]
    evidence = gate.read_evidence(ledger)
    report = gate.compute("gate-case", json.dumps(top).encode(), inputs, ledger, evidence)
    assert [row["entry_supplied"] for row in report["tests"]] == [
        ["citation_not_read", "reply_not_from_model"],
        ["tool_error"],
    ]


def test_entry_supplied_keeps_the_app_limit_if_a_test_has_no_seal(tmp_path: Path) -> None:
    data, inputs, ledger, _ = _case_run(ROOT / "conformance/gate/untrusted_pass", tmp_path)
    ledger["tests"][0].update(
        test=None, error="the copy failed", verdict_limits=["trace_points_unread"]
    )
    report = gate.compute("gate-case", data, inputs, ledger, gate.read_evidence(ledger))
    assert report["tests"][0]["entry_supplied"] == ["trace_points_unread"]
    assert report["verdict"] == "fail"


def test_differential_run_has_no_entry_account_option(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as error:
        main(
            [
                "differential",
                "run",
                "--script",
                "shop.jsonl",
                "--entry-a",
                "old",
                "--subject-a",
                "sha256:ab12",
                "--entry-b",
                "new",
                "--subject-b",
                "sha256:cd34",
                "--match",
                "exact",
                "--entry-account",
                "shop",
            ]
        )
    assert error.value.code == 2
    assert "unrecognized arguments: --entry-account" in capsys.readouterr().err


def test_an_untrusted_result_names_the_compared_records_as_entry_supplied(tmp_path: Path) -> None:
    """The entry can supply each item of the compare (SPEC.md section 7.23)."""
    case = tmp_path / "case"
    shutil.copytree(ROOT / "conformance" / "gate" / "replay_records_changed", case)
    trust = {"mode": "untrusted", "runner": "account"}
    for file, where in (("gate.json", "untrusted"), ("case.json", trust)):
        value = json.loads((case / file).read_text())
        value["entry_trust"] = where
        (case / file).write_text(json.dumps(value))
    data, inputs, ledger, _ = _case_run(case, tmp_path)
    evidence = gate.read_evidence(ledger)
    result = gate.compute("gate-case", data, inputs, ledger, evidence)
    supplied = result["tests"][0]["entry_supplied"]
    assert {"replay_record_changed", "replay_record_no_data"} <= set(supplied)
    del ledger["tests"][0]["replay"]["records"]
    result = gate.compute("gate-case", data, inputs, ledger, evidence)
    assert "replay_record_changed" not in result["tests"][0]["entry_supplied"]


def test_a_ledger_that_does_not_declare_the_compared_records_fails_the_check(
    tmp_path: Path,
) -> None:
    case = ROOT / "conformance" / "gate" / "replay_records_pass"
    data, inputs, ledger, _ = _case_run(case, tmp_path)
    del ledger["tests"][0]["replay"]["records"]
    result = gate.compute("gate-case", data, inputs, ledger, gate.read_evidence(ledger))
    text = "The ledger and the manifest do not declare the same compared records."
    last = {"check": "changed_records", "verdict": "fail", "text": text}
    assert result["tests"][0]["checks"][-1] == last


EVIDENCE_CASES = json.loads((ROOT / "conformance/gate_entry_trust/evidence.json").read_bytes())


def _entry_evidence_records(path: Path, case: dict) -> dict:
    from nookku import discovery

    source, fault = case["source"], case.get("fault")
    reply = '{"sources":["mugs/blue"]}'
    what = case.get("limit")
    times = [(10, 20)]
    messages = ["Is the mug in stock?"]
    replies = [reply]
    if what in ("action_without_approval", "call_cut"):
        messages.append("Yes")
        times = [(10, 20), (15 if what == "call_cut" else 21, 30)]
        replies[0] = '{"interrupt":"Approve the stock change?"}'
        replies.append(reply)
    path.joinpath("tap.jsonl").unlink(missing_ok=True)
    path.joinpath("relay.jsonl").unlink(missing_ok=True)
    for message, said, (start, end) in zip(messages, replies, times, strict=True):
        record.Writer(path / "tap.jsonl").append(
            {
                "type": "exchange",
                "input": message,
                "reply": said,
                "status": 200,
                "ts": end,
                "started": start,
            }
        )
        record.Writer(path / "relay.jsonl").append(
            {"type": "turn", "harness": "script", "said": message, "shown": "", "ok": True}
        )
    path.joinpath("script.jsonl").write_text(
        "".join(json.dumps({"said": m}) + "\n" for m in messages)
    )

    def rows(file: str, *data: dict) -> None:
        path.joinpath(file).write_text("".join(json.dumps(r) + "\n" for r in data))

    answer = discovery.make()
    manifest = json.loads(path.joinpath("manifest.json").read_bytes())
    manifest["script"]["sha256"] = seal.sha256_of(path.joinpath("script.jsonl").read_bytes())
    manifest["trace"] = {"citation_field": "sources"}
    manifest["model_sessions"] = []
    manifest["models"] = ["claude-code"] if source == "session" else []
    target = "stock"
    now = 22 if what == "action_without_approval" else 12
    url, body = "http://127.0.0.1:8888", {"text": "mugs/blue", "size": 9}
    if source == "backend":
        answer["backends"] = [{"name": target, "url": url, "env": "STOCK_URL"}]
        rows(
            "backend.jsonl",
            {
                "type": "call",
                "backend": target,
                "started": now,
                "status": 200,
                "method": "GET",
                "path": "/stock",
                "response_body": body,
            },
        )
    if source in ("model_api", "model_request"):
        target = "openai"
        answer["model_apis"] = [{"api": target, "url": url, "env": "STOCK_URL"}]
        response = "The mug is out of stock." if fault == "different_text" else "mugs/blue"
        call = {
            "type": "call",
            "api": target,
            "path": "/v1/chat/completions",
            "status": 200,
            "started": now,
            "ts": now + 1,
            "result": {"text": response},
        }
        if source == "model_request":
            call["result"]["tool_calls"] = [{"id": "stock", "name": "stock", "input": {}}]
            request = json.dumps(
                {"messages": [{"role": "tool", "tool_call_id": "stock", "content": "mugs/blue"}]}
            )
            rows(
                "model_api.jsonl",
                call,
                {**call, "ts": now + 2, "request_body": {"text": request, "size": len(request)}},
            )
        else:
            rows("model_api.jsonl", call)
    if source in ("mcp", "stdio"):
        stdio = source == "stdio"
        answer["mcp_servers"] = [
            {
                "name": target,
                "transport": "stdio" if stdio else "http",
                "command": ["shop"] if stdio else None,
                "env": None if stdio else "STOCK_URL",
                "url": None if stdio else url,
            }
        ]
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "read"}}
        result = {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {"content": [{"type": "text", "text": "mugs/blue"}]},
        }
        if stdio:
            rows(
                "mcp.jsonl",
                *(
                    {
                        "type": "message",
                        "server": target,
                        "ts": now + n,
                        "direction": direction,
                        "body": {"size": len(json.dumps(message)), "text": json.dumps(message)},
                    }
                    for n, (direction, message) in enumerate(
                        [("to_server", call), ("from_server", result)]
                    )
                ),
            )
        else:
            if fault == "elicitation":
                ask = {
                    "jsonrpc": "2.0",
                    "id": "accept",
                    "method": "elicitation/create",
                    "params": {"message": "Approve the stock change?"},
                }
                accept = {"jsonrpc": "2.0", "id": "accept", "result": {"action": "accept"}}
                pairs = [(now, call, ask), (now + 2, accept, result)]
            else:
                pairs = [(now, call, result)]
            rows(
                "mcp.jsonl",
                *(
                    {
                        "type": "call",
                        "transport": "http",
                        "server": target,
                        "started": ts,
                        "ts": ts + 1,
                        "request_body": {"size": len(json.dumps(up)), "text": json.dumps(up)},
                        "response_body": {"size": len(json.dumps(down)), "text": json.dumps(down)},
                    }
                    for ts, up, down in pairs
                ),
            )
    if source in ("database", "driver"):
        answer["databases"] = [
            {
                "name": target,
                "kind": "postgres",
                "env": "STOCK_URL",
                "address": None,
                "record": "proxy" if source == "database" else "driver",
            }
        ]
        if source == "database":
            rows(
                "database.jsonl",
                *(
                    {
                        "type": "message",
                        "database": target,
                        "connection": 1,
                        "ts": now + n,
                        "direction": "to_server" if n == 0 else "from_server",
                        "tag": tag,
                        "fields": fields,
                    }
                    for n, (tag, fields) in enumerate(
                        [
                            ("Q", {"query": "select stock"}),
                            ("D", {"values": ["mugs/blue"]}),
                            ("C", {"tag": "SELECT 1"}),
                            ("Z", {}),
                        ]
                    )
                ),
            )
    if source == "session":
        manifest["model_sessions"] = [
            {
                "harness": "claude-code",
                "session": "stock",
                "file": "stock-session.jsonl",
                "inferred": False,
            }
        ]
        use = {"type": "tool_use", "id": "stock", "name": "Read"}
        got = {"type": "tool_result", "tool_use_id": "stock", "content": "mugs/blue"}
        stamp = f"1970-01-01T00:00:{now:02}+00:00"
        rows(
            "stock-session.jsonl",
            {
                "type": "assistant",
                "timestamp": stamp,
                "version": "2.1.332",
                "message": {"content": [{"type": "text", "text": "mugs/blue"}, use]},
            },
            {"type": "user", "timestamp": stamp, "message": {"content": [got]}},
        )
    if source == "span" or case.get("span"):
        # A tool span of the app with the locator (SPEC.md section 8.6, "Citation evidence").
        rows(
            "otel.jsonl",
            {
                "v": 1,
                "type": "span",
                "received": now + 1,
                "service": "toy-shop",
                "resource": {"service.name": "toy-shop"},
                "scope": "toy-shop",
                "trace_id": "0af7651916cd43dd8448eb211c80319c",
                "span_id": "b7ad6b7169203331",
                "parent_span_id": None,
                "name": "execute_tool stock",
                "start": now,
                "end": now + 0.5,
                "attributes": {
                    "gen_ai.operation.name": "execute_tool",
                    "gen_ai.tool.name": "stock",
                    "gen_ai.tool.call.result": "mugs/blue",
                },
                "events": [],
                "status": {"code": 0, "message": None},
            },
        )
    if "citation_evidence" in case:
        manifest["trace"]["citation_evidence"] = case["citation_evidence"]
    manifest["egress"] = {"answer": answer, "proxies": {}}
    if what == "missing_trace_point":
        names = {"session": "assistant", "backend": "stock GET /stock", "model_api": "openai"}
        manifest["trace_points"] = [
            {
                "name": names[source],
                "source": source,
                "when": "Each Read tool call" if fault == "each_call" else "Each turn",
            }
        ]
    if what == "action_without_approval":
        names = {"session": "Read", "backend": "stock GET /stock", "mcp": "mcp__stock__read"}
        elicitation = fault == "elicitation"
        manifest["approvals"] = [
            {
                "source": source,
                "action": names[source],
                "by": "elicitation" if elicitation else "message",
                "approval": "stock" if elicitation else "Yes",
                "interrupt": "" if elicitation else "interrupt",
                "bind": "",
            }
        ]
    local = {"address": "127.0.0.1", "listener": {"uid": 42, "inode": 123}}
    before, after = [local], [local]
    if fault == "changed_listener":
        after = [{**local, "listener": {"uid": 42, "inode": 124}}]
    if fault == "entry_listener":
        before = after = [{**local, "listener": {"uid": 43, "inode": 123}}]
    if fault == "different_addresses":
        after = [{**local, "address": "127.0.0.2"}]
    if fault == "mixed_addresses":
        before = after = [local, {"address": "192.0.2.1", "listener": None}]
    target_row = {"before": before, "after": None if fault == "failed_after" else after}
    if fault == "missing_after":
        del target_row["after"]
    observations = {
        "v": 1,
        "entry_uid": 43,
        "targets": {} if fault == "missing_target" else {target: target_row},
    }
    if fault != "missing_file":
        path.joinpath("entry-targets.json").write_text(
            "bad" if fault == "invalid_file" else json.dumps(observations)
        )
    return manifest


@pytest.mark.parametrize("case", EVIDENCE_CASES, ids=[c["case"] for c in EVIDENCE_CASES])
def test_gate_computes_entry_evidence(
    case: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nookku import trace

    data, inputs, ledger, _ = _case_run(ROOT / "conformance/gate/pass", tmp_path)
    top = json.loads(data)
    name = top["tests"][0]["name"]
    top["tests"] = [top["tests"][0]]
    ledger["tests"] = ledger["tests"][:1]
    folder = Path(ledger["tests_dir"]) / ledger["tests"][0]["test"]
    manifest = _entry_evidence_records(folder, case)
    inputs[name]["script.jsonl"] = folder.joinpath("script.jsonl").read_bytes()
    limits = dict.fromkeys(case.get("limits", [case.get("limit")]), 0)
    scope = case.get("scope", "gate")
    if scope == "gate":
        top["tests"][0]["limits"] = limits
    if scope == "total":
        top["totals"] = [{"check": case["limit"], "most": 0}]
    if scope == "app" and case["limit"] in trace.CHECKS:
        manifest["verdict"]["limits"].update(limits)
    if case.get("recorded"):
        base = folder.with_name("t-stock-base")
        shutil.copytree(folder, base)
        base_manifest = {
            **manifest,
            "test": base.name,
            "entry_trust": ACCOUNT_MODE,
            "entry_stopped": True,
        }
        (base / "manifest.json").write_text(json.dumps(base_manifest))
        seal.write(base)
        top["tests"][0]["replay"] = {"base": base.name, "changed": 0, "recorded": True}
        manifest["replay"] = {"base": base.name, "ignore": {}}
        (folder / replay.BASE).mkdir()
        for file in replay.COPIED:
            if (base / file).exists():
                shutil.copyfile(base / file, folder / replay.BASE / file)
        manifest["replay"]["files"] = replay.base_files(folder)
        (folder / "entry-targets.json").unlink()
        raw = folder / "backend.jsonl"
        raw.write_text(
            json.dumps(
                {**json.loads(raw.read_bytes()), "replay": {"line": 1, "miss": None, "ignored": []}}
            )
            + "\n"
        )
    data = json.dumps(top).encode()
    verdicts = []
    for untrusted in (False, True):
        if untrusted:
            # This claim is deliberately unrelated to the expected list.
            manifest.update(
                entry_trust=ACCOUNT_MODE, entry_stopped=True, entry_supplied=["some-file"]
            )
            ledger["entry_trust"] = ACCOUNT_MODE
        pinned = {key: manifest[key] for key in gate.PINNED}
        if untrusted:
            pinned["verdict_limits"] = sorted(limits) if scope == "app" else []
        (folder / "manifest.json").write_text(json.dumps(manifest))
        trace.build(folder)
        verdict.build(folder)
        seal.write(folder)
        base_pin = (
            gate.base_pin(folder.parent, base.name, True, untrusted)
            if case.get("recorded")
            else None
        )
        ledger["tests"] = [gate.ledger_row(name, folder, None, pinned, base_pin)]
        evidence = gate.read_evidence(ledger)
        if untrusted and case.get("fault") in ("missing_pin", "changed_proxy"):
            if case["fault"] == "missing_pin":
                del ledger["tests"][0]["files"]["backend.jsonl"]
            else:
                evidence[folder.name]["files"]["backend.jsonl"] += b" "
        result = gate.compute("gate-case", data, inputs, ledger, evidence)
        verdicts.append(result["verdict"])
        if untrusted:
            expected = sorted(limits) if case["listed"] else []
            assert result["tests"][0]["entry_supplied"] == expected
            with monkeypatch.context() as patch:
                # The wide rule had no case-specific proof. The rest of the result is the same.
                patch.setattr(gate_evidence, "proved_entry_checks", lambda *args: set())
                wide = gate.compute("gate-case", data, inputs, ledger, evidence)
            del wide["tests"][0]["entry_supplied"]
            del result["tests"][0]["entry_supplied"]
            assert result == wide
        else:
            assert "entry_supplied" not in result["tests"][0]
    assert verdicts == [case.get("verdict", "pass")] * 2


def test_gate_verify_refuses_app_citation_evidence_with_no_entry_supplied(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """With citation_evidence `app`, a locator that only a tool span of the app resolves gives
    no finding in the untrusted mode. The gate result names citation_not_read as entry-supplied,
    and `--no-entry-supplied` refuses the result (SPEC.md sections 7.15 and 8.6, #819)."""
    from nookku import trace

    case = next(c for c in EVIDENCE_CASES if c["case"] == "app_span_result")
    data, inputs, ledger, _ = _case_run(ROOT / "conformance/gate/pass", tmp_path)
    top = json.loads(data)
    name = top["tests"][0]["name"]
    top["tests"] = [{**top["tests"][0], "limits": {"citation_not_read": 0}}]
    folder = Path(ledger["tests_dir"]) / ledger["tests"][0]["test"]
    manifest = _entry_evidence_records(folder, case)
    inputs = {name: {**inputs[name], "script.jsonl": (folder / "script.jsonl").read_bytes()}}
    manifest.update(entry_trust=ACCOUNT_MODE, entry_stopped=True, entry_supplied=[])
    ledger["entry_trust"] = ACCOUNT_MODE
    (folder / "manifest.json").write_text(json.dumps(manifest))
    report = trace.build(folder)
    assert report["counts"]["citation_not_read"] == 0
    assert [(r["evidence"], r["source"]) for r in report["citations"]] == [
        ("app", {"file": "otel.jsonl", "line": 1})
    ]
    assert verdict.build(folder)["citation_evidence"] == {"app_only": 1}
    seal.write(folder)
    pinned = {**{key: manifest[key] for key in gate.PINNED}, "verdict_limits": []}
    ledger["tests"] = [gate.ledger_row(name, folder, None, pinned, None)]
    data = json.dumps(top).encode()
    result = gate.compute("gate-case", data, inputs, ledger, gate.read_evidence(ledger))
    assert result["verdict"] == "pass"
    assert result["tests"][0]["entry_supplied"] == ["citation_not_read"]
    out = tmp_path / ".nookku/gates/gate-case"
    for file, body in inputs[name].items():
        path = out / "inputs" / name / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    (out / "gate.json").write_bytes(data)
    (out / "run.json").write_text(json.dumps(ledger))
    (out / "result.json").write_text(json.dumps(result))
    seal.write(out)
    # The verify computes the verdict again from the sealed files of the test.
    args = ["gate", "verify", str(out), "--root", str(tmp_path), "--entry-trust", "untrusted"]
    assert main(args) == 0
    assert "citation_not_read" in capsys.readouterr().out
    assert main([*args, "--no-entry-supplied"]) == 2
    assert "citation_not_read" in capsys.readouterr().out


@pytest.mark.parametrize(
    "extra,expected",
    [
        ("", {"uid": 42, "inode": 123}),
        ("0100007F:22B8", None),
        ("00000000:22B8", None),
        ("00000000:22B9", {"uid": 42, "inode": 123}),
    ],
)
def test_target_check_finds_one_possible_listener(extra: str, expected: dict | None) -> None:
    import ipaddress

    from nookku import gate_targets

    header = "sl local_address rem_address st tx_queue rx_queue tr tm->when retrnsmt uid inode"
    tcp = f"{header}\n 0: 0100007F:22B8 00000000:0000 0A 0:0 0:0 0 42 0 123"
    if extra:
        tcp += f"\n 1: {extra} 00000000:0000 0A 0:0 0:0 0 43 0 124"
    assert (
        gate_targets._listener(ipaddress.ip_address("127.0.0.1"), 8888, (tcp, header)) == expected
    )


@pytest.mark.parametrize("family", ["ipv4", "ipv6"])
def test_target_probe_uses_tcp_only(family: str, monkeypatch: pytest.MonkeyPatch) -> None:
    import socket

    from nookku import gate_targets

    if family == "ipv4":
        host, kind, bound = "127.0.0.1", socket.AF_INET, "0100007F"
        destination: tuple = (host, 8888)
    else:
        host, kind, bound = "::1", socket.AF_INET6, "00000000000000000000000001000000"
        destination = (host, 8888, 0, 0)
    accepted = []

    class Connection:
        def __enter__(self) -> Connection:
            return self

        def __exit__(self, *unused: object) -> None:
            pass

        def settimeout(self, seconds: float) -> None:
            assert 0 < seconds <= gate_targets.WAIT

        def connect(self, address: tuple) -> None:
            accepted.append(address)

        def getsockname(self) -> tuple:
            return destination

    def open_socket(family: int, sock_type: int, proto: int) -> Connection:
        assert (family, sock_type, proto) == (kind, socket.SOCK_STREAM, socket.IPPROTO_TCP)
        return Connection()

    def resolve(hostname: str, port: int, *, type: int, proto: int) -> list[tuple]:
        assert (hostname, port, type, proto) == (host, 8888, socket.SOCK_STREAM, socket.IPPROTO_TCP)
        return [(kind, type, proto, "", destination)]

    header = "sl local_address rem_address st tx_queue rx_queue tr tm->when retrnsmt uid inode"
    one = f"{header}\n0: {bound}:22B8 00000000:0000 0A 0:0 0:0 0 42 0 123"
    tables = (one, header) if family == "ipv4" else (header, one)
    monkeypatch.setattr(gate_targets, "_tcp_tables", lambda: tables)
    monkeypatch.setattr(socket, "socket", open_socket)
    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    observation = [{"address": host, "listener": {"uid": 42, "inode": 123}}]
    assert gate_targets.observe({"stock": (host, 8888)}) == {"stock": observation}
    assert accepted == [destination]
