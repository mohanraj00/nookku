"""`nookku gate compare` (SPEC.md section 7.25, #872).

The cases of conformance/gate_compare/ give the attempts and the expected result by hand. The
other tests run real gates of examples/toy-shop-catalogue/ with a short workload.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import shutil
import sys
from fractions import Fraction
from math import comb
from pathlib import Path
from typing import Any

import pytest
from test_finding_record import _valid

from nookku import commands, discovery, gate, gate_compare, gate_environment, policy, seal
from nookku import operation_attempts as attempts
from nookku.cli import main

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "conformance" / "gate_compare"
GIVEN: dict[str, Any] = json.loads((DATA / "cases.json").read_text("utf-8"))
CASES: dict[str, Any] = GIVEN["cases"]
SCHEMA = json.loads((ROOT / "src" / "nookku" / "gate_compare.schema.json").read_text("utf-8"))
SECTION = (ROOT / "SPEC.md").read_text("utf-8").split("### 7.25 ")[1].split("\n### ")[0]
EXAMPLE = ROOT / "examples" / "toy-shop-catalogue"
MESSAGES = ["a", "b", "c", "d", "e", "f"]
GATE_SHA = "ab" * 32


def _script(messages: list[str]) -> bytes:
    return "".join(json.dumps({"said": m}) + "\n" for m in messages).encode()


def _records(run: list[Any] | None, messages: list[str]) -> tuple[bytes | None, ...]:
    """tap.jsonl, findings.json and backend.jsonl of one run of a case. Turns start each 1000 s."""
    if run is None:
        return (None, None, None)
    tap, answers, calls, turn = [], [], [], 0
    for n, (given, message) in enumerate(zip(run, messages, strict=True), 1):
        if given is None:
            continue
        turn += 1
        row = given if isinstance(given, dict) else {"seconds": given}
        start = 1000.0 * n
        error = row.get("error")
        out = {"type": "exchange", "input": message, "started": start}
        out |= {"ts": start + row["seconds"], "status": row.get("status", 200)}
        out |= {"reply": "a reply"} if error is None else {"reply": None, "error": error}
        tap.append(out)
        answer = row.get("answer", "match")
        if error is None and answer is not None:
            answers.append({"turn": turn, "question": message, "result": answer})
        for seconds, status, *why in row.get("calls", []):
            call = {"type": "call", "started": start, "ts": start + seconds, "status": status}
            calls.append(call | {"error": why[0] if why else None})
    lines = ["".join(json.dumps(r) + "\n" for r in rows).encode() for rows in (tap, calls)]
    return lines[0], json.dumps({"answers": answers}).encode(), lines[1]


def _side(name: str, case: dict[str, Any]) -> gate_compare.Side:
    messages = case.get("messages", MESSAGES)
    runs = case.get(name, GIVEN["baseline"])
    change = case.get("change", {}).get(name)
    before = [
        {"attempt": n, "outcome": outcome, "gate": None}
        for n, outcome in enumerate(case.get("earlier", {}).get(name, []), 1)
    ]
    other = case.get("other", {}).get(name, {})
    return gate_compare.Side(
        gate=f"gate-{name}",
        result={
            "subject": f"sha256:{name}",
            "gate_sha256": "cd" * 32 if change == "gate" else GATE_SHA,
            "verdict": case.get("gates", {}).get(name, "pass"),
            "plan": {"before": before},
        },
        result_sha256="ef" * 32,
        environment=None if other is None else GIVEN["environment"] | other,
        inputs={t: (_script(messages), b"other" if change == "answers" else b"key") for t in runs},
        runs={t: [_records(run, messages) for run in found] for t, found in runs.items()},  # type: ignore[misc]
    )


def _budget(case: dict[str, Any]) -> dict[str, Any]:
    fixed = {
        "script_sha256": seal.sha256_of(_script(case.get("messages", MESSAGES))),
        "answers_sha256": seal.sha256_of(b"key"),
    }
    common = GIVEN["operation"] | fixed | case.get("operation", {})
    common = copy.deepcopy(common)
    return {
        "v": 1,
        "gate_sha256": GATE_SHA,
        "seed": "872",
        "environment": dict(GIVEN["environment"]),
        "confidence": 0.95,
        "operations": [{"operation": t, "test": t} | common for t in case["candidate"]],
    }


def _compute(case: dict[str, Any]) -> tuple[dict[str, Any], bytes]:
    data = json.dumps(_budget(case)).encode()
    sides = [_side(name, case) for name in gate_compare.SIDES]
    return gate_compare.compute("compare-case", data, *sides)


@pytest.mark.parametrize("name", CASES)
def test_a_case_gives_the_result_that_a_person_wrote(name: str) -> None:
    case = CASES[name]
    result, lines = _compute(case)
    want = case["expect"]
    assert _valid(result, SCHEMA)
    assert result["verdict"] == want["verdict"]
    assert [f"{r['side']} {r['reason']}" for r in result["reasons"]] == want.get("reasons", [])
    assert [row["operation"] for row in result["operations"]] == list(want["operations"])
    for row in result["operations"]:
        expect, side = want["operations"][row["operation"]], row["candidate"]
        assert row["verdict"] == expect["verdict"]
        assert [r["reason"] for r in row["reasons"]] == expect["reasons"]
        assert {k: n for k, n in side["results"].items() if n} == expect["results"]
        assert side["attempts"] == sum(expect["results"].values())
        assert [limit["verdict"] for limit in row["limits"]] == expect["limits"]
        for key in ("retries", "failed_calls"):
            assert side[key] == expect.get(key, 0)
        if "baseline_seconds" in expect:
            assert row["limits"][0]["baseline"]["seconds"] == expect["baseline_seconds"]
        if "seconds" in expect:
            assert row["limits"][0]["candidate"]["seconds"] == expect["seconds"]
    # attempts.jsonl has one row for each attempt of both sides.
    rows = [json.loads(line) for line in lines.decode().splitlines()]
    counts = [row[s]["attempts"] for row in result["operations"] for s in gate_compare.SIDES]
    assert len(rows) == sum(counts)
    assert result["attempts_sha256"] == seal.sha256_of(lines)
    assert gate_compare.summary(result)[-1].startswith(f"Comparison verdict: {want['verdict']}.")


def test_the_cases_cover_each_reason_and_each_result() -> None:
    results = [_compute(case)[0] for case in CASES.values()]
    operations = [row for r in results for row in r["operations"]]
    seen = {x["reason"] for r in [*results, *operations] for x in r["reasons"]}
    assert seen == {*gate_compare.FAIL_REASONS, *gate_compare.OPEN_REASONS}
    found = {k for row in operations for k, n in row["candidate"]["results"].items() if n}
    assert found == set(attempts.RESULTS)


def test_the_schema_and_the_spec_name_each_field_reason_and_result() -> None:
    result = _compute(CASES["same_speed"])[0]
    row = result["operations"][0]
    shapes = SCHEMA["properties"]
    operation = shapes["operations"]["items"]["properties"]
    limit = operation["limits"]["items"]["properties"]
    for found, shape in (
        (result, shapes),
        (result["baseline"], shapes["baseline"]["properties"]),
        (row, operation),
        (row["candidate"], operation["candidate"]["properties"]),
        (row["limits"][0], limit),
    ):
        assert list(found) == list(shape)
    reasons = [*gate_compare.FAIL_REASONS, *gate_compare.OPEN_REASONS]
    assert shapes["reasons"]["items"]["properties"]["reason"]["enum"] == reasons
    budget = [*gate_compare.TOP_KEYS, *gate_compare.OPERATION_KEYS, *gate_compare.LIMIT_KEYS]
    names = [*result, *row, *row["candidate"], *row["limits"][0], *budget, *gate_compare.MOST]
    words = [*names, *reasons, *attempts.RESULTS, *attempts.STAGES, *gate_environment.read()]
    for name in {*words, "retries"}:
        assert f"`{name}`" in SECTION, name


def _exact(n: int, percentile: int, confidence: float) -> tuple[int | None, int | None]:
    """The ranks with exact fractions."""
    p, c = Fraction(percentile, 100), Fraction(str(confidence))
    total, low = Fraction(0), None
    for rank in range(1, n + 1):
        total += comb(n, rank - 1) * p ** (rank - 1) * (1 - p) ** (n - rank + 1)
        low = rank if total <= 1 - c else low
        if total >= c:
            return low, rank
    return low, None


def test_the_ranks_of_the_bounds_are_those_of_the_exact_binomial_sum() -> None:
    for row in json.loads((DATA / "ranks.json").read_text("utf-8")):
        n, q, c = row["n"], row["percentile"], row["confidence"]
        assert list(attempts.ranks(n, q, c)) == row["ranks"] == list(_exact(n, q, c))
    for n in (1, 2, 20, 71, 72, 200, 300):
        for q in attempts.PERCENTILES:
            assert attempts.ranks(n, q, 0.975) == _exact(n, q, 0.975)
    assert attempts.ranks(200, 95, 0.975) == (184, 197)
    assert attempts.ranks(0, 95, 0.975) == (None, None)


def test_a_second_message_ends_at_its_reply() -> None:
    rows = [
        {"type": "exchange", "input": "a", "started": 1.0, "ts": 5.0, "status": 200, "reply": "x"},
        {
            "type": "exchange",
            "input": "b",
            "started": 2.0,
            "ts": 5.0,
            "replied": 3.0,
            "status": 200,
            "reply": "y",
        },
    ]
    tap = "".join(json.dumps(r) + "\n" for r in rows).encode()
    found, window = attempts.read(_script(["a", "b"]), tap, None, None)
    assert [a["reply"] for a in found] == [4.0, 1.0]
    assert [a["backend"] for a in found] == [None, None]
    assert window == (2, 4.0)


@pytest.mark.parametrize("tap", [b"[]\n", b'{"type": "exchange", "input": "other"}\n', b"{\n"])
def test_a_record_that_does_not_fit_the_script_is_refused(tap: bytes) -> None:
    case = CASES["same_speed"]
    side = _side("candidate", case)._replace(runs={"lookup": [(tap, None, None)]})
    data = json.dumps(_budget(case)).encode()
    with pytest.raises(gate_compare.CompareError, match="run 1 of lookup in gate-candidate"):
        gate_compare.compute("", data, _side("baseline", case), side)


@pytest.mark.parametrize(
    ("where", "value", "text"),
    [
        (("v",), 2, "v of the budget"),
        (("more",), 1, "the budget must be an object"),
        (("gate_sha256",), "AB" * 32, "gate_sha256"),
        (("seed",), "", "seed"),
        (("environment", "host"), "shop", "environment must be an object"),
        (("environment", "cpus"), True, "cpus of environment"),
        (("confidence",), 1.0, "confidence"),
        (("operations",), [], "operations must be a list"),
        (("operations", 0, "script_sha256"), None, "script_sha256 of operation 1"),
        (("operations", 0, "least_attempts"), 0, "least_attempts of operation 1"),
        (("operations", 0, "most_failures"), -1, "most_failures of operation 1"),
        (("operations", 0, "most_failed_calls"), True, "most_failed_calls of operation 1"),
        (("operations", 0, "limits"), [], "limits of operation 1"),
        (("operations", 0, "limits", 0, "stage"), "tool", "stage of limit 1"),
        (("operations", 0, "limits", 0, "percentile"), 90, "percentile of limit 1"),
        (("operations", 0, "limits", 0, "most_ratio"), 0, "most_ratio of limit 1"),
        (("operations", 0, "limits", 0), {"stage": "reply", "percentile": 50}, "most_seconds"),
        (("operations", 0, "retries"), [1], "retries of operation 1"),
        (("operations", 0, "retries"), [3, 2], "must be in order"),
        (("operations", 0, "retries"), [2], "message 2 of lookup is not a retry"),
    ],
)
def test_a_budget_that_is_not_valid_is_refused(where: tuple, value: Any, text: str) -> None:
    case = CASES["same_speed"]
    budget = _budget(case)
    at: Any = budget
    for key in where[:-1]:
        at = at[key]
    at[where[-1]] = value
    with pytest.raises(gate.GateError, match=text):
        sides = [_side(name, case) for name in gate_compare.SIDES]
        gate_compare.compute("", json.dumps(budget).encode(), *sides)


def test_two_rows_for_one_operation_or_one_limit_are_refused() -> None:
    budget = _budget(CASES["same_speed"])
    row = budget["operations"][0]
    for change in (
        {"operations": [row, row | {"test": "other"}]},
        {"operations": [row, row | {"operation": "other"}]},
        {"operations": [row | {"limits": row["limits"] * 2}]},
    ):
        with pytest.raises(gate_compare.CompareError, match="have the same"):
            gate_compare.parse(json.dumps(budget | change).encode())


def _module(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, EXAMPLE / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_seed_gives_the_workload_of_the_example(tmp_path: Path) -> None:
    _module("workload").write(tmp_path)
    for part in ("scripts", "keys"):
        for path in sorted((tmp_path / part).iterdir()):
            assert path.read_bytes() == (EXAMPLE / part / path.name).read_bytes()


def _sha(path: Path) -> str:
    return seal.sha256_of(path.read_bytes())


def _gate(root: Path, version: str, url: str) -> str:
    """Run the gate of the shop for one version of the agent, and give the gate ID."""
    config = {"entry": [sys.executable, "agent.py", version], "models": [], "otel": False}
    (root / ".nookku" / "config.json").write_text(json.dumps(config))
    part = {"name": "catalogue", "env": "CATALOGUE_URL", "url": url}
    discovery.register(root, discovery.make(backends=[part]))
    folder, _ = gate.run(root, root / "gate.json", f"sha256:{version}")
    return folder.name


def _shop(root: Path, monkeypatch: pytest.MonkeyPatch, *versions: str) -> list[str]:
    """A shop with 6 messages for each operation, a budget, and a gate run of each version."""
    monkeypatch.setenv("NOOKKU_HOME", str(root.parent / "home"))
    shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns("__pycache__"))
    (root / ".nookku").mkdir()
    policy.set_key(root, "answer_keys", "keys")
    workload, service = _module("workload"), _module("service")
    workload.ATTEMPTS = 6
    workload.write(root)
    service.CUT_EACH = 5
    server = service.start()
    try:
        gates = [_gate(root, v, f"http://127.0.0.1:{server.server_address[1]}") for v in versions]
    finally:
        server.shutdown()
        server.server_close()
    limit = {"stage": "backend", "percentile": 50, "most_seconds": 60}
    rows = [
        {
            "operation": name,
            "test": name,
            "script_sha256": _sha(root / "scripts" / f"{name}.jsonl"),
            "answers_sha256": _sha(root / "keys" / f"{name}.json"),
            "limits": [limit],
            "least_attempts": 6,
            "most_failures": 0,
            "most_failed_calls": 0,
        }
        for name in ("lookup", "reserve")
    ]
    budget = {"v": 1, "gate_sha256": _sha(root / "gate.json"), "seed": "872", "confidence": 0.95}
    budget |= {"environment": gate_environment.read(), "operations": rows}
    (root / "budget.json").write_text(json.dumps(budget))
    return gates


def _compare(root: Path, *more: str) -> int:
    return main(["gate", "compare", *more, "--root", str(root)])


def test_a_comparison_of_real_gate_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "shop"
    old, new, cut = _shop(root, monkeypatch, "v1", "v2", "cut")
    budget = str(root / "budget.json")
    capsys.readouterr()

    assert _compare(root, budget, "--baseline", old, "--candidate", new, "--json") == 0
    shown = json.loads(capsys.readouterr().out)
    folder, result = Path(shown["gate"]), shown["result"]
    assert _valid(result, SCHEMA)
    assert folder.parent == root / ".nookku" / "comparisons"
    assert [result[s]["gate"] for s in gate_compare.SIDES] == [old, new]
    for row in result["operations"]:
        assert row["candidate"]["results"]["correct"] == row["candidate"]["calls"] == 6
        assert row["candidate"]["load_per_second"] > 0
        assert {t["stage"] for t in row["candidate"]["times"]} == {"backend", "reply"}
    assert _compare(root, "verify") == 0
    assert "Comparison verdict: pass." in capsys.readouterr().out

    # Each reply of the version `cut` is correct, but the app lost 1 stream of each operation.
    assert gate.verify(gate.folder_of(root) / cut)[0]["verdict"] == "pass"  # type: ignore[index]
    assert _compare(root, budget, "--baseline", old, "--candidate", cut) == 1
    out = capsys.readouterr().out
    assert "candidate: failed_calls. 1 failed backend calls, the limit is 0." in out

    # A computer that is not the one of the budget.
    other = json.loads(Path(budget).read_text())
    other["environment"]["cpus"] += 1
    (root / "other.json").write_text(json.dumps(other))
    assert _compare(root, str(root / "other.json"), "--baseline", old, "--candidate", new) == 3
    assert "baseline: other_environment. The run has cpus: " in capsys.readouterr().out

    # Another result with a new seal is not the result of the sealed budget.
    stored = json.loads((folder / gate_compare.RESULT).read_text())
    (folder / gate_compare.RESULT).write_text(json.dumps(stored | {"seed": "1"}))
    assert "seal of the comparison is not intact" in str(gate_compare.verify(root, folder)[1])
    seal.write(folder)
    assert "is not the result of the sealed budget" in str(gate_compare.verify(root, folder)[1])
    (folder / gate_compare.RESULT).write_text(json.dumps(stored))
    seal.write(folder)
    assert gate_compare.verify(root, folder)[0] == stored

    # A faster time in the tap record of a test, with a new seal of the test.
    run = json.loads((gate.folder_of(root) / new / gate.RUN).read_text())
    test = Path(run["tests_dir"]) / run["tests"][0]["test"]
    tap = (test / "tap.jsonl").read_text()
    (test / "tap.jsonl").write_text(tap.replace('"ts": ', '"ts": 0', 1))
    seal.write(test)
    assert _compare(root, "verify", folder.name) == 2
    assert "tap.jsonl is not the file of the seal" in capsys.readouterr().out


def test_a_gate_run_that_cannot_be_used_writes_no_comparison(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "shop"
    old, new = _shop(root, monkeypatch, "v1", "v2")
    budget = str(root / "budget.json")
    capsys.readouterr()
    pair = ("--baseline", old, "--candidate", new)
    for arguments, text in (
        ((budget, "--baseline", old), "name one gate run with --baseline"),
        ((budget, "more", *pair), "one budget file only"),
        (("verify", "--baseline", old), "verify takes no --baseline"),
        (("verify",), "no comparison"),
        ((str(root / "none.json"), *pair), "cannot read the budget"),
        ((budget, "--baseline", old, "--candidate", old), "are the same gate run"),
        ((budget, "--baseline", old, "--candidate", "latest"), "latest is not a gate ID"),
        ((budget, "--baseline", old, "--candidate", "gate-0"), "no gate folder gate-0"),
    ):
        assert _compare(root, *arguments) == 2, arguments
        assert text in capsys.readouterr().out
    # A run of Nookku 1.4.0 or older does not pin the tap record.
    folder = gate.folder_of(root) / new
    run = json.loads((folder / gate.RUN).read_text())
    for row in run["tests"]:
        del row["files"]["tap.jsonl"]
    (folder / gate.RUN).write_text(json.dumps(run))
    seal.write(folder)
    assert gate.verify(folder)[0] is not None
    assert _compare(root, budget, *pair) == 2
    assert "pins no tap.jsonl" in capsys.readouterr().out
    assert not gate_compare.folder_of(root).exists()


def test_the_relay_lets_only_the_verify_of_a_comparison_pass() -> None:
    assert commands.drive("nookku gate compare verify --json") is None
    for line in (
        "nookku gate compare budget.json --baseline gate-1 --candidate gate-2",
        "nookku gate compare --baseline verify budget.json",
        "nookku gate --root x compare verify",
    ):
        assert commands.drive(line) == "nookku gate", line


def test_a_time_before_the_start_is_not_a_fast_time() -> None:
    row = {"type": "exchange", "input": "a", "started": 9.0, "ts": 5.0, "status": 200}
    tap = json.dumps(row | {"reply": "x"}).encode()
    found, _ = attempts.read(_script(["a"]), tap, None, None)
    assert found[0]["reply"] is None
    call = json.dumps({"type": "call", "started": 9.0, "ts": 5.0, "status": 200}).encode()
    with pytest.raises(ValueError, match=r"backend\.jsonl has no valid time"):
        attempts.read(_script(["a"]), json.dumps(row | {"ts": 10.0}).encode(), None, call)


@pytest.mark.parametrize(
    ("row", "text"),
    [
        ({"name": "lookup", "test": "../x", "files": {}}, "not a test id"),
        ({"test": None}, "not valid"),
        ("row", "not valid"),
    ],
)
def test_a_ledger_row_that_is_not_valid_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, row: Any, text: str
) -> None:
    facts = {"result": {"subject": "s"}, "error": None, "result_sha256": None}
    monkeypatch.setattr(gate_compare.gate_release, "read_gate", lambda *_: facts)
    run = {"run.json": json.dumps({"tests": [row], "tests_dir": str(tmp_path)}).encode()}
    monkeypatch.setattr(gate, "sealed_files", lambda *_: (run, None))
    with pytest.raises(gate_compare.CompareError, match=text):
        gate_compare.read_side(tmp_path, "gate-1", ["lookup"])
