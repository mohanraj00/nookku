"""The fault variants of a gate run, from the command to the sealed result (SPEC.md section 7.15,
"Fault variants", #859). The cases `variant_*` of conformance/gate/ give each result."""

from __future__ import annotations

import json
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from test_test_owner import running, wait_for

from nookku import discovery, gate, gate_release, gate_variants, policy, seal
from nookku.child import argv as child_argv
from nookku.cli import main

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "toy-shop-variants"
SUBJECT = "sha256:ab12cd34"
DIGESTS = {"old-stock": "sha256:0ld", "no-refusal": "sha256:n0"}
# A clerk that starts a helper, writes both pids and never answers.
SLOW = """
import os, pathlib, subprocess, sys, time
helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
pathlib.Path("pids").write_text(f"{os.getpid()} {helper.pid}")
time.sleep(600)
"""


def shop(tmp_path: Path, change: Any = None, **entries: list[str]) -> Path:
    """A copy of the example with its config. `change` gets the gate file and changes it."""
    root = tmp_path / "shop"
    shutil.copytree(EXAMPLE, root)
    (root / ".nookku").mkdir(exist_ok=True)
    faults = {name: [sys.executable, "faults.py", name] for name in DIGESTS}
    conf = {"entry": [sys.executable, "agent.py"], "entries": faults | entries, "models": []}
    (root / ".nookku" / "config.json").write_text(json.dumps(conf))
    policy.set_key(root, "answer_keys", "keys")
    if change is not None:
        top = json.loads((root / "gate.json").read_text())
        change(top)
        (root / "gate.json").write_text(json.dumps(top))
    return root


def arguments(root: Path, digests: dict[str, str] | None = None) -> list[str]:
    given = DIGESTS if digests is None else digests
    options = [part for name, d in given.items() for part in ("--variant", f"{name}={d}")]
    file = str(root / "gate.json")
    return ["gate", "run", file, "--subject", SUBJECT, "--root", str(root), "--json", *options]


def run(
    root: Path, capsys: pytest.CaptureFixture[str], digests: dict[str, str] | None = None
) -> tuple[int, dict[str, Any]]:
    code = main(arguments(root, digests))
    return code, json.loads(capsys.readouterr().out)


def results(out: dict[str, Any]) -> list[tuple[str, str]]:
    return [(v["result"], v["reason"]) for v in out["result"]["variants"]]


def only(name: str) -> Any:
    def change(top: dict[str, Any]) -> None:
        top["variants"] = [v for v in top["variants"] if v["name"] == name]

    return change


def test_the_gate_passes_only_with_each_planted_fault_found(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = shop(tmp_path)
    code, out = run(root, capsys)
    assert code == 0, out
    result = out["result"]
    assert (result["verdict"], result["normal_verdict"]) == ("pass", "pass")
    assert results(out) == [("found", "zero_limit")] * 2
    old, free = result["variants"]
    assert [t["name"] for t in old["tests"]] == ["stock"]
    assert (old["questions"], old["questions_total"], old["tests_total"]) == (2, 3, 2)
    assert old["text"].endswith("The variant ran 1 of 2 tests.")
    assert [t["name"] for t in free["tests"]] == ["stock", "refusals"]
    assert [v["digest"] for v in result["variants"]] == list(DIGESTS.values())
    # Each test of a variant has its own sealed folder, and the result verifies.
    ids = [t["test"] for v in result["variants"] for t in v["tests"]]
    assert len({*ids, *(t["test"] for t in result["tests"])}) == 5
    assert main(["gate", "verify", out["gate"], "--root", str(root)]) == 0
    assert "Variant old-stock: found." in capsys.readouterr().out
    # A change of the record of a variant makes the result not usable.
    with (root / ".nookku" / "tests" / ids[0] / "trace.jsonl").open("a") as fh:
        fh.write("\n")
    assert main(["gate", "verify", out["gate"], "--root", str(root)]) == 2


def test_a_deleted_question_makes_the_gate_fail(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = shop(tmp_path, only("old-stock"))
    said = (root / "scripts" / "stock.jsonl").read_text().splitlines()[0]
    (root / "scripts" / "stock.jsonl").write_text(said + "\n")
    key = json.loads((root / "keys" / "stock.json").read_text())
    key["answers"] = key["answers"][:1]
    (root / "keys" / "stock.json").write_text(json.dumps(key))
    code, out = run(root, capsys, {"old-stock": "sha256:0ld"})
    assert code == 1, out
    assert out["result"]["normal_verdict"] == "pass"
    assert results(out) == [("missed", "question_absent")]
    assert out["result"]["reasons"] == []
    # The variant did not run, because no run can give the finding.
    assert out["result"]["variants"][0]["tests"] == [{"name": "stock", "test": None}]


def test_a_variant_with_no_fault_is_missed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixed = [sys.executable, "agent.py", "corrected"]
    root = shop(tmp_path, only("old-stock"), **{"old-stock": fixed})
    code, out = run(root, capsys, {"old-stock": "sha256:0ld"})
    assert (code, results(out)) == (1, [("missed", "no_finding")])


@pytest.mark.parametrize(
    ("program", "expected"),
    [
        ("raise SystemExit(3)", {("not_started", "start_failed"), ("run_error", "no_reply")}),
        ("import sys; sys.stdin.readline(); raise SystemExit(3)", {("run_error", "no_reply")}),
    ],
)
def test_an_error_of_a_variant_is_never_found(
    program: str, expected: set, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = [sys.executable, "-c", program]
    root = shop(tmp_path, only("old-stock"), **{"old-stock": broken})
    code, out = run(root, capsys, {"old-stock": "sha256:0ld"})
    assert code == 1
    assert set(results(out)) <= expected, out


def test_a_variant_that_ends_at_its_time_limit_leaves_no_process(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def change(top: dict[str, Any]) -> None:
        only("no-refusal")(top)
        top["variants"][0]["timeout_seconds"] = 3

    root = shop(tmp_path, change, **{"no-refusal": [sys.executable, "-c", SLOW]})
    code, out = run(root, capsys, {"no-refusal": "sha256:n0"})
    assert (code, results(out)) == (1, [("timeout", "time_limit")])
    # The limit ended the first test, so the second test did not start.
    tests = out["result"]["variants"][0]["tests"]
    assert tests[0]["test"] is not None and tests[1] == {"name": "refusals", "test": None}
    pids = [int(p) for p in (root / "pids").read_text().split()]
    wait_for(lambda: not any(running(p) for p in pids), f"{pids} still run")


def test_no_variant_runs_if_the_normal_subject_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = shop(tmp_path)
    source = (root / "agent.py").read_text()
    (root / "agent.py").write_text(source.replace('"teapot": 4', '"teapot": 5'))
    code, out = run(root, capsys)
    assert (code, out["result"]["normal_verdict"]) == (1, "fail")
    assert results(out) == [("not_started", "normal_not_passed")] * 2
    assert out["result"]["problems"] == []


def test_a_gate_file_with_no_variant_has_no_new_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = shop(tmp_path, lambda top: top.pop("variants"))
    code, out = run(root, capsys, {})
    assert code == 0
    assert not {"variants", "normal_verdict"} & set(out["result"])
    ledger = json.loads((Path(out["gate"]) / "run.json").read_text())
    assert "variants" not in ledger
    assert all("trace.jsonl" not in row["files"] for row in ledger["tests"])


@pytest.mark.parametrize(
    ("digests", "error"),
    [
        ({}, "give the digest of each variant: --variant old-stock=DIGEST"),
        (DIGESTS | {"new-stock": "x"}, 'the gate file has no variant "new-stock"'),
        (DIGESTS | {"old-stock": SUBJECT}, "the digest of the variant old-stock is the subject"),
    ],
)
def test_a_wrong_digest_is_refused_before_the_run(
    digests: dict, error: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = shop(tmp_path)
    code, out = run(root, capsys, digests)
    assert (code, out) == (2, {"error": error})
    assert not (root / ".nookku" / "gates").exists()
    assert not (root / ".nookku" / "tests").exists()


@pytest.mark.parametrize(
    ("more", "error"),
    [
        (["--variant", "old-stock=again"], "--variant names old-stock 2 times"),
        (["--variant", "old-stock"], "--variant must have the form NAME=DIGEST: old-stock"),
    ],
)
def test_a_wrong_variant_option_is_refused(
    more: list, error: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = shop(tmp_path)
    assert main([*arguments(root), *more]) == 2
    assert json.loads(capsys.readouterr().out) == {"error": error}


def test_the_normal_command_is_not_a_variant(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = shop(tmp_path, **{"old-stock": [sys.executable, "agent.py"]})
    code, out = run(root, capsys)
    assert (code, out["error"]) == (2, "the variant old-stock has the command of the normal entry")


def test_a_question_that_occurs_2_times_needs_its_turn(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = shop(tmp_path, only("old-stock"))
    script = root / "scripts" / "stock.jsonl"
    script.write_text(script.read_text() + json.dumps({"said": "How many teapots?"}) + "\n")
    digest = {"old-stock": "sha256:0ld"}
    code, out = run(root, capsys, digest)
    assert code == 2 and out["error"].endswith("2 times. Give the turn")
    top = json.loads((root / "gate.json").read_text())
    top["variants"][0]["expect"]["turn"] = 3
    (root / "gate.json").write_text(json.dumps(top))
    code, out = run(root, capsys, digest)
    assert (code, results(out)) == (0, [("found", "zero_limit")]), out


def test_a_variant_is_never_the_subject_of_a_release(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = shop(tmp_path)
    code, out = run(root, capsys)
    assert code == 0
    digest = DIGESTS["old-stock"]
    result = json.loads((Path(out["gate"]) / "result.json").read_text())
    assert gate_variants.subject_is_variant(SUBJECT, [None, result]) is None
    release = root / "release.json"
    row = {"path": "gate.json", "sha256": seal.sha256_of((root / "gate.json").read_bytes())}
    release.write_text(json.dumps({"release": "shop-2.4.0", "subject": digest, "gates": [row]}))
    name = Path(out["gate"]).name
    argv = ["gate", "release", str(release), "--gate", name, "--root", str(root)]
    assert main(argv) == 2
    assert "is the fault variant old-stock" in capsys.readouterr().out
    assert not any((root / ".nookku").glob("releases/*"))
    with pytest.raises(gate_release.ReleaseError):
        gate_release.run(root, release, [name])


@pytest.mark.real_discovery
def test_the_variants_pass_after_a_real_register(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The run removes the egress answer before the variants, so their pins do not have it."""
    root = shop(tmp_path)
    answer = tmp_path / "egress.json"
    answer.write_text(json.dumps(discovery.make()))
    assert main(["register", "--file", str(answer), "--root", str(root)]) == 0
    capsys.readouterr()
    code, out = run(root, capsys)
    assert code == 0, out
    assert [r for r, _ in results(out)] == ["found", "found"]
    assert not discovery.path(root).exists()
    ledger = json.loads((Path(out["gate"]) / "run.json").read_text())
    assert all("discovery.json" in row["config_sha256"] for row in ledger["tests"])
    for variant in ledger["variants"]:
        for row in variant["tests"]:
            assert sorted(row["config_sha256"]) == ["config.json", "policy.json"]
    assert main(["gate", "verify", Path(out["gate"]).name, "--root", str(root)]) == 0


def test_a_variant_that_changes_the_config_is_not_a_find(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The entry of the first test changes config.json, so the second test has another config."""
    code = (
        "import sys; sys.path.insert(0, '.'); import agent, faults;"
        "open('.nookku/config.json', 'a').write(chr(10)); agent.serve(faults.no_refusal)"
    )
    root = shop(tmp_path, only("no-refusal"), **{"no-refusal": [sys.executable, "-c", code]})
    status, out = run(root, capsys, {"no-refusal": "sha256:n0"})
    assert status == 1
    assert results(out) == [("run_error", "record_not_valid")]
    assert {"test": "refusals", "check": "entry"} in out["result"]["variants"][0]["failed"]


def test_a_stopped_gate_run_leaves_no_process_and_no_result(tmp_path: Path) -> None:
    root = shop(tmp_path, only("no-refusal"), **{"no-refusal": [sys.executable, "-c", SLOW]})
    discovery.register(root, discovery.make())
    argv = child_argv(*arguments(root, {"no-refusal": "sha256:n0"}))
    program = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        wait_for((root / "pids").exists, "the variant did not start")
        wait_for(lambda: len((root / "pids").read_text().split()) == 2, "no pids")
        pids = [int(p) for p in (root / "pids").read_text().split()]
    finally:
        program.send_signal(signal.SIGTERM)
        _, error = program.communicate(timeout=60)
    assert program.returncode == -signal.SIGTERM
    assert "the gate run stopped. It has no result." in error
    wait_for(lambda: not any(running(p) for p in pids), f"{pids} still run")
    [folder] = (root / ".nookku" / "gates").iterdir()
    assert not (folder / gate.RESULT).exists() and not (folder / seal.SEAL).exists()


@pytest.mark.parametrize("number", [0, 1])
def test_a_changed_trace_of_each_test_of_a_variant_is_not_a_find(
    number: int, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The run pins the trace of each test, also if somebody makes a new seal of the test."""
    root = shop(tmp_path, only("no-refusal"))
    code, out = run(root, capsys, {"no-refusal": "sha256:n0"})
    assert code == 0, out
    test = root / ".nookku" / "tests" / out["result"]["variants"][0]["tests"][number]["test"]
    with (test / "trace.jsonl").open("a") as fh:
        fh.write("\n")
    (test / seal.SEAL).unlink()
    seal.copy_path(test.name).unlink()
    seal.write(test)
    folder = Path(out["gate"])
    ledger = json.loads((folder / "run.json").read_text())
    inputs = {
        p.name: {f.name: f.read_bytes() for f in p.iterdir()} for p in (folder / "inputs").iterdir()
    }
    data = (folder / "gate.json").read_bytes()
    result = gate.compute(folder.name, data, inputs, ledger, gate.read_evidence(ledger))
    [variant] = result["variants"]
    assert (variant["result"], variant["reason"]) == ("run_error", "record_not_valid")
    ledger["variants"][0]["tests"][0]["test"] = []
    with pytest.raises(gate.LedgerError, match="is not a test id"):
        gate.compute(folder.name, data, inputs, ledger, gate.read_evidence(ledger))


def test_a_proof_file_never_reads_the_egress_answer_of_the_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The run removes its egress answer before it reads the proof files."""

    def change(top: dict[str, Any]) -> None:
        top.pop("variants")
        top["proofs"] = [{"path": ".nookku/discovery.json", "max_age": 3600}]

    root = shop(tmp_path, change)
    discovery.register(root, discovery.make())
    assert discovery.path(root) == root / ".nookku" / "discovery.json"
    code, out = run(root, capsys, {})
    assert code == 1
    assert out["result"]["reasons"] == [{"proof": ".nookku/discovery.json", "check": "missing"}]


def test_a_signal_after_the_result_does_not_stop_a_complete_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = shop(tmp_path, lambda top: top.pop("variants"))
    write = seal.write

    def late(folder: Path) -> Any:
        done = write(folder)
        if folder.name.startswith(gate.PREFIX):
            signal.raise_signal(signal.SIGTERM)
        return done

    monkeypatch.setattr(seal, "write", late)
    verify = gate.verify

    def later(*given: Any) -> Any:
        # The signal protection also covers the check and the output of the result.
        signal.raise_signal(signal.SIGTERM)
        return verify(*given)

    monkeypatch.setattr(gate, "verify", later)
    code, out = run(root, capsys, {})
    assert code == 0 and out["result"]["verdict"] == "pass"
