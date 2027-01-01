"""`nookku gate plan`, `gate run --plan` and `gate release --plan` with the toy shop agent
(SPEC.md section 7.21, #856)."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from test_finding_record import _valid
from test_gate import SUBJECT
from test_gate_contract import SCHEMA

from nookku import discovery, gate, gate_attempts, kit, seal
from nookku.cli import main

# An agent that gives a wrong answer in each start whose number is in the file `bad`.
AGENT = """
import json, pathlib, sys
top = pathlib.Path(sys.argv[1])
n = int((top / "starts").read_text()) + 1
(top / "starts").write_text(str(n))
bad = str(n) in (top / "bad").read_text().split()
for line in sys.stdin:
    row = json.loads(line)
    reply = {"v": 1, "id": row["id"], "reply": "12 teapots"}
    if bad:
        reply = {"v": 1, "id": row["id"], "error": "the stock service is gone"}
    print(json.dumps(reply), flush=True)
"""
STOCK = {"name": "stock", "script": "stock.jsonl", "limits": {"agent_error": 0}}
ANY = ["pass", "fail", "inconclusive", "error", "no_end"]


class Shop:
    def __init__(self, tmp: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self.root, self.capsys = tmp / "shop", capsys
        (self.root / ".nookku").mkdir(parents=True)
        (self.root / "gates").mkdir()
        (self.root / "agent.py").write_text(AGENT)
        conf = {"entry": [sys.executable, str(self.root / "agent.py"), str(tmp)], "models": []}
        (self.root / ".nookku" / "config.json").write_text(json.dumps(conf))
        (self.root / "gates" / "stock.jsonl").write_text('{"said": "Is the teapot in stock?"}\n')
        self.state, self.gate = tmp, self.root / "gates" / "stock.json"
        self.gate.write_text(json.dumps({"v": 1, "tests": [STOCK]}))
        self.bad()

    def bad(self, *starts: int) -> None:
        (self.state / "starts").write_text("0")
        (self.state / "bad").write_text(" ".join(map(str, starts)))

    def starts(self) -> int:
        return int((self.state / "starts").read_text())

    def cli(self, *argv: str) -> tuple[int, dict[str, Any]]:
        code = main(["gate", *argv, "--root", str(self.root), "--json"])
        return code, json.loads(self.capsys.readouterr().out)

    def plan(
        self, *more: str, runs: int = 0, most: int = 0, attempts: int = 1, after: Any = ()
    ) -> tuple[int, dict[str, Any]]:
        row: dict[str, Any] = {"path": "stock.json"}
        if runs:
            row["groups"] = [{"test": "stock", "runs": runs, "most_failures": most}]
        retry = {"attempts": attempts, "after": list(after)}
        path = self.root / "gates" / "plan.json"
        path.write_text(json.dumps({"v": 1, "gates": [row], "retry": retry}))
        return self.cli("plan", str(path), "--subject", SUBJECT, *more)

    def run(self, sha: str, *more: str, subject: str = SUBJECT) -> tuple[int, dict[str, Any]]:
        return self.cli("run", str(self.gate), "--subject", subject, "--plan", sha, *more)

    def attempts(self) -> list[dict[str, Any]]:
        return gate_attempts.read_attempts(self.root)[1]


@pytest.fixture
def shop(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Shop:
    return Shop(tmp_path, capsys)


def test_a_group_runs_each_time_with_a_new_entry_and_gives_its_counts(shop: Shop) -> None:
    code, out = shop.plan(runs=3, most=1)
    assert code == 0, out
    shop.bad(2)
    code, found = shop.run(out["plan"])
    assert code == 0, found
    result = found["result"]
    assert shop.starts() == 3
    (group,) = result["groups"]
    assert (group["passed"], group["failed"], group["inconclusive"]) == (2, 1, 0)
    assert group["upper_limit"] == 0.8646 and group["verdict"] == "pass"
    assert len({run["test"] for run in group["tests"]}) == 3
    assert group["tests"][0]["test"] == result["tests"][0]["test"]
    assert result["plan"] == {
        "sha256": out["plan"],
        "path": "gates/stock.json",
        "attempt": 1,
        "attempts": 1,
        "before": [],
    }
    assert result["reasons"] == [] and result["problems"] == []
    assert _valid(result, SCHEMA)
    (start,) = shop.attempts()
    assert (start["outcome"], start["gate"]) == ("pass", Path(found["gate"]).name)
    assert shop.cli("verify") == (0, found)
    assert main(["gate", "verify", "--root", str(shop.root)]) == 0
    text = shop.capsys.readouterr().out
    assert "Attempt 1 of 1 permitted, attempts recorded locally." in text
    assert "Group stock: pass. 2 passed, 1 failed, 0 inconclusive of 3 runs." in text
    assert "Upper limit of the failure rate: 86.46%" in text
    assert "only if the runs are independent and have the same start." in text
    assert "Run 2 of stock (" in text


def test_a_group_with_too_many_failures_fails_the_gate(shop: Shop) -> None:
    sha = shop.plan(runs=2)[1]["plan"]
    shop.bad(1)
    code, out = shop.run(sha)
    assert code == 1
    assert out["result"]["reasons"] == []
    assert out["result"]["problems"] == ["The group stock has 1 failed runs of 2, the limit is 0."]


def test_a_retry_needs_a_reason_and_names_the_earlier_attempt(shop: Shop) -> None:
    sha = shop.plan(attempts=2, after=["fail"])[1]["plan"]
    shop.bad(1)
    code, first = shop.run(sha)
    assert code == 1 and "groups" in first["result"] and first["result"]["groups"] == []
    code, out = shop.run(sha)
    assert code == 2 and "needs --retry-reason" in out["error"]
    assert shop.starts() == 1
    code, out = shop.run(sha, "--retry-reason", "The stock service had a new start.")
    assert code == 0
    assert out["result"]["plan"]["before"] == [
        {
            "plan": sha,
            "attempt": 1,
            "outcome": "fail",
            "gate": Path(first["gate"]).name,
            "retry": None,
        }
    ]
    code, out = shop.run(sha, "--retry-reason", "One more.")
    assert code == 2 and "permits 2 attempts" in out["error"]
    assert len(shop.attempts()) == 2


def test_no_attempt_after_an_outcome_that_the_plan_does_not_name(shop: Shop) -> None:
    sha = shop.plan(attempts=5, after=["fail"])[1]["plan"]
    assert shop.run(sha)[0] == 0
    code, out = shop.run(sha, "--retry-reason", "Once more.")
    assert code == 2 and "no attempt after the outcome pass" in out["error"]


@pytest.mark.parametrize(
    ("file", "error"),
    [
        ("gates/stock.jsonl", "gates/stock.jsonl changed"),
        (".nookku/config.json", ".nookku/config.json changed"),
        ("gates/stock.json", "gates/stock.json changed after the plan"),
    ],
)
def test_a_changed_file_runs_no_test_and_adds_no_attempt(file: str, error: str, shop: Shop) -> None:
    sha = shop.plan()[1]["plan"]
    path = shop.root / file
    path.write_text(path.read_text() + "\n")
    code, out = shop.run(sha)
    assert code == 2 and error in out["error"]
    assert shop.starts() == 0 and shop.attempts() == []
    assert not (shop.root / ".nookku" / "gates").exists()


def test_a_new_policy_file_is_a_change(shop: Shop) -> None:
    sha = shop.plan()[1]["plan"]
    (shop.root / ".nookku" / "policy.json").write_text("{}")
    code, out = shop.run(sha)
    assert code == 2 and ".nookku/policy.json is new" in out["error"]


def test_another_subject_or_gate_file_runs_no_test(shop: Shop) -> None:
    sha = shop.plan()[1]["plan"]
    code, out = shop.run(sha, subject="sha256:ffff")
    assert code == 2 and "not the subject of the plan" in out["error"]
    shop.gate = shop.gate.with_name("other.json")
    shutil.copy(shop.gate.with_name("stock.json"), shop.gate)
    code, out = shop.run(sha)
    assert code == 2 and "does not have the gate file gates/other.json" in out["error"]
    assert shop.starts() == 0


def test_a_changed_plan_names_the_earlier_plan_and_keeps_its_attempts(shop: Shop) -> None:
    old = shop.plan(runs=2)[1]["plan"]
    shop.bad(2)
    assert shop.run(old)[0] == 1
    # The same plan is not a changed plan.
    assert shop.plan(runs=2)[1]["plan"] == old
    code, out = shop.plan(runs=3, most=1)
    assert code == 2 and f"with the plan {old}" in out["error"]
    code, out = shop.plan("--previous", old, runs=3, most=1)
    assert code == 2 and "together" in out["error"]
    code, out = shop.plan("--previous", old, "--reason", "3 runs.", runs=3, most=1)
    assert code == 0 and out["value"]["previous"] == {"sha256": old, "reason": "3 runs."}
    shop.bad(1)
    code, found = shop.run(out["plan"])
    assert code == 0
    plan = found["result"]["plan"]
    assert plan["attempt"] == 1
    assert [(b["plan"], b["outcome"]) for b in plan["before"]] == [(old, "fail")]


@pytest.mark.parametrize(
    ("more", "error"),
    [
        ({"totals": [{"check": "agent_error", "most": 0}]}, "total limit"),
        (
            {
                "cases": {
                    "list": [
                        {
                            "id": "stock",
                            "text": "The agent gives the stock.",
                            "source": "APP_SPEC.md",
                            "must_pass": True,
                            "checks": [
                                {
                                    "test": "stock",
                                    "question": "Is the teapot in stock?",
                                    "check": "action_without_approval",
                                    "action": "refund",
                                    "source": "backend",
                                }
                            ],
                        }
                    ]
                }
            },
            "required case with must_pass",
        ),
        ({"entry_trust": "untrusted"}, "untrusted entry mode"),
    ],
)
def test_a_group_that_another_rule_reads_is_refused(
    more: dict[str, Any], error: str, shop: Shop
) -> None:
    shop.gate.write_text(json.dumps({"v": 1, "tests": [STOCK], **more}))
    code, out = shop.plan(runs=2)
    assert code == 2 and error in out["error"]
    assert not (shop.root / ".nookku" / "plans").exists()


def test_a_missing_script_is_refused_by_the_plan(shop: Shop) -> None:
    (shop.root / "gates" / "stock.jsonl").unlink()
    code, out = shop.plan()
    assert code == 2 and "cannot read gates/stock.jsonl" in out["error"]


def test_a_changed_plan_file_or_log_is_refused(shop: Shop) -> None:
    sha = shop.plan(attempts=3, after=ANY)[1]["plan"]
    assert shop.run(sha)[0] == 0
    log = shop.root / ".nookku" / "attempts.jsonl"
    rows = log.read_bytes()
    log.write_bytes(rows.split(b"\n", 1)[1])
    code, out = shop.run(sha, "--retry-reason", "Again.")
    assert code == 2 and "does not follow the row before it" in out["error"]
    log.write_bytes(rows)
    path = gate_attempts.plan_path(shop.root, sha)
    path.write_bytes(path.read_bytes() + b"\n")
    code, out = shop.run(sha, "--retry-reason", "Again.")
    assert code == 2 and "another SHA-256" in out["error"]
    assert shop.starts() == 1


def test_a_log_that_is_a_symlink_is_refused(shop: Shop, tmp_path: Path) -> None:
    sha = shop.plan()[1]["plan"]
    target = tmp_path / "other"
    target.write_bytes(b"")
    (shop.root / ".nookku" / "attempts.jsonl").symlink_to(target)
    code, out = shop.run(sha)
    assert code == 2 and "cannot use the log" in out["error"]
    assert target.read_bytes() == b"" and shop.starts() == 0


def test_a_gate_run_with_no_plan_has_no_new_key_and_no_attempt(shop: Shop) -> None:
    code, out = shop.cli("run", str(shop.gate), "--subject", SUBJECT)
    assert code == 0 and not {"plan", "groups"} & set(out["result"])
    ledger = json.loads((Path(out["gate"]) / gate.RUN).read_text())
    assert not {"plan", "groups"} & set(ledger)
    assert sorted(p.name for p in Path(out["gate"]).iterdir()) == [
        "gate.json",
        "inputs",
        "result.json",
        "run.json",
        "seal.json",
    ]
    assert not (shop.root / ".nookku" / "attempts.jsonl").exists()
    code, out = shop.cli("run", str(shop.gate), "--subject", SUBJECT, "--retry-reason", "x")
    assert code == 2 and "needs --plan" in out["error"]


@pytest.mark.parametrize("change", ["plan", "groups", "copy"])
def test_a_result_whose_plan_changed_cannot_be_used(change: str, shop: Shop) -> None:
    out = shop.run(shop.plan(runs=2)[1]["plan"])[1]
    folder = Path(out["gate"])
    ledger = json.loads((folder / gate.RUN).read_text())
    if change == "copy":
        (folder / "plan.json").unlink()
    elif change == "plan":
        ledger["plan"]["attempt"] = 9
    else:
        ledger["groups"][0]["tests"] = []
    (folder / gate.RUN).write_text(json.dumps(ledger))
    (folder / "seal.json").unlink()
    seal.copy_path(folder.name).unlink()
    seal.write(folder)
    report, why = gate.verify(folder)
    assert report is None and "plan" in str(why)


def _start(shop: Shop, sha: str) -> subprocess.Popen[str]:
    discovery.register(shop.root, discovery.make())
    argv = ["gate", "run", str(shop.gate), "--subject", SUBJECT, "--plan", sha]
    return subprocess.Popen(
        [sys.executable, "-m", "nookku", *argv, "--root", str(shop.root)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


@pytest.mark.parametrize(
    ("sig", "outcome"), [(signal.SIGTERM, "error"), (signal.SIGKILL, "no_end")]
)
def test_a_stopped_run_stays_an_attempt(sig: int, outcome: str, shop: Shop) -> None:
    slow = "import sys, time\nfor line in sys.stdin:\n    time.sleep(60)\n"
    (shop.root / "agent.py").write_text(slow)
    sha = shop.plan(attempts=2, after=[outcome])[1]["plan"]
    process = _start(shop, sha)
    try:
        tests = shop.root / ".nookku" / "tests"
        end = time.monotonic() + 30
        while not list(tests.glob("*/manifest.json")) and time.monotonic() < end:
            time.sleep(0.05)
        os.kill(process.pid, sig)
        process.wait(30)
    finally:
        process.kill()
        process.communicate()
    assert [s["outcome"] for s in shop.attempts()] == [outcome]
    (shop.root / "agent.py").write_text(AGENT)
    code, out = shop.run(sha, "--retry-reason", "The run stopped.")
    assert code == 0, out
    assert out["result"]["plan"]["before"][0]["outcome"] == outcome


def test_2_processes_cannot_start_the_same_attempt(shop: Shop) -> None:
    sha = shop.plan(attempts=1)[1]["plan"]
    found = [_start(shop, sha) for _ in range(3)]
    codes = sorted([p.wait(60) for p in found])
    for p in found:
        p.communicate()
    assert codes == [0, 2, 2]
    assert len(shop.attempts()) == 1


def test_a_release_with_a_plan_uses_only_the_last_attempt(shop: Shop) -> None:
    sha = shop.plan(attempts=3, after=ANY)[1]["plan"]
    shop.bad(1, 3)
    names = [Path(shop.run(sha)[1]["gate"]).name]
    path = shop.root / "gates" / "release.json"
    digest = seal.sha256_of(shop.gate.read_bytes())
    rows = [{"path": "gates/stock.json", "sha256": digest}]
    path.write_text(json.dumps({"release": "shop-1", "subject": SUBJECT, "gates": rows}))

    def release(name: str, *plan: str) -> tuple[int, dict[str, Any]]:
        return shop.cli("release", str(path), "--gate", name, *plan)

    names.append(Path(shop.run(sha, "--retry-reason", "Again.")[1]["gate"]).name)
    code, green = release(names[1], "--plan", sha)
    assert code == 0, green
    (row,) = green["result"]["plan"]["gates"]
    assert [a["outcome"] for a in row["attempts"]] == ["fail", "pass"]
    assert row["selected"] == row["named"] == names[1]
    names.append(Path(shop.run(sha, "--retry-reason", "Again.")[1]["gate"]).name)
    # Red, green and red, with the green result named.
    code, out = release(names[1], "--plan", sha)
    assert code == 1 and out["result"]["verdict"] == "fail"
    assert out["result"]["plan"]["gates"][0]["selected"] == names[2]
    # A later attempt does not change the older record, and a record with no plan is as before.
    assert shop.cli("release", "verify", Path(green["gate"]).name) == (0, green)
    code, out = release(names[1])
    assert code == 0 and "plan" not in out["result"]
    code, out = shop.cli("release", "verify", "--plan", sha)
    assert code == 2 and "takes no --plan" in out["error"]


def test_a_release_of_another_gate_file_than_the_plan_is_refused(shop: Shop) -> None:
    sha = shop.plan()[1]["plan"]
    name = Path(shop.run(sha)[1]["gate"]).name
    path = shop.root / "gates" / "release.json"
    rows = [{"path": "gates/stock.json", "sha256": "ab" * 32}]
    path.write_text(json.dumps({"release": "shop-1", "subject": SUBJECT, "gates": rows}))
    code, out = shop.cli("release", str(path), "--gate", name, "--plan", sha)
    assert code == 2 and "not the gate files of the plan" in out["error"]
    assert not (shop.root / ".nookku" / "releases").exists()


def test_the_guard_protects_the_plans_and_the_log() -> None:
    assert {"plans", "attempts.jsonl"} <= kit.RECORDS
