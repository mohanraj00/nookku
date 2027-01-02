"""The group run of persona files and its report (SPEC.md section 7.24, #847)."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
from test_bridge import homes as homes
from test_bridge import project
from test_persona_proof import APP, PERSONA, PROOF, USER
from test_persona_proof import url as url

from nookku import discovery, persona_compare, persona_group, seal
from nookku.cli import main

pytestmark = pytest.mark.real_discovery
FILE = Path(__file__).resolve().parent.parent / "conformance" / "persona_group" / "cases.json"
DATA = json.loads(FILE.read_text()) if FILE.exists() else {"cases": [], "refused": []}
RESULTS = {True: "proved", False: "unproved", None: "inconclusive"}


@pytest.mark.parametrize("case", DATA["cases"], ids=lambda c: c["name"])
def test_the_hand_written_reports(case: dict[str, Any]) -> None:
    runs = [
        {
            "test": None,
            "goal_claimed": claimed,
            "goal_proved": proved,
            "stop": stop,
            "stop_reason": None,
            "turns": turns,
            "results": [RESULTS[proved]],
        }
        for count, proved, claimed, stop, turns in case["runs"]
        for _ in range(count)
    ]
    row = persona_group.persona_row("refund", "ab", ["refund_created"], runs)
    assert row["goal"] == case["goal"]
    assert row["outcomes"] == [{"name": "refund_created", **case["goal"]}]
    assert {k: row[k] for k in case["expect"]} == case["expect"]
    assert row["repeated_requests"] == "unavailable"


@pytest.mark.parametrize("case", DATA["refused"], ids=lambda c: c["name"])
def test_a_group_file_that_is_not_valid_is_refused(case: dict[str, Any]) -> None:
    with pytest.raises(persona_group.GroupError) as error:
        persona_group.parse(json.dumps(case["group"]).encode())
    assert str(error.value) == case["error"]


@pytest.mark.parametrize("case", DATA.get("compare", []), ids=lambda c: c["name"])
def test_the_hand_written_comparisons(case: dict[str, Any]) -> None:
    goals = []
    for proved, count in (case["a"], case["b"]):
        rows = [("proved", "normal")] * proved + [("unproved", "normal")] * (count - proved)
        goals.append(persona_group.counts(rows))
    found = persona_compare._with_range(goals[0], goals[1])
    assert (found["difference"], found["range"]) == (case["difference"], case["range"])


@pytest.mark.parametrize("case", DATA.get("no_compare", []), ids=lambda c: c["name"])
def test_2_reports_that_are_not_the_same_measurement_are_refused(case: dict[str, Any]) -> None:
    persona = {"name": "refund", "sha256": "ab", "goal": {"runs": 10}}
    runner = {"harness": "command", "command": ["a"]}
    a = {"run": "persona-1", "runner": runner, "prompt_sha256": "ab", "personas": [persona]}
    b = {**a, "run": "persona-2"}
    assert persona_compare.refusal(a, b) is None
    b = {**b, **case.get("change", {}), "personas": [{**persona, **case.get("persona", {})}]}
    assert persona_compare.refusal(a, b) == case["error"]


def make(tmp_path: Path, url: str, plan: list[str], personas: dict[str, tuple[dict, int]]) -> Path:
    """A project with the toy app, a toy user with the plan, and a group file."""
    app, user = tmp_path / "app.py", tmp_path / "user.py"
    app.write_text(APP)
    user.write_text(USER)
    root = project(tmp_path, [sys.executable, str(app)])
    conf = root / ".nookku" / "config.json"
    runner = [sys.executable, str(user), *plan]
    conf.write_text(json.dumps({**json.loads(conf.read_text()), "persona_runner": runner}))
    discovery.register(
        root, discovery.make(backends=[{"name": "shop", "env": "SHOP_URL", "url": url}])
    )
    rows = []
    for name, (persona, repeats) in personas.items():
        (root / f"{name}.json").write_text(json.dumps(persona))
        rows.append({"name": name, "persona": f"{name}.json", "repeats": repeats})
    (root / "group.json").write_text(json.dumps({"v": 1, "personas": rows}))
    return root


def command(root: Path, *args: str) -> int:
    return main(["persona", *args, "--root", str(root), "--json"])


def run(root: Path) -> int:
    return command(root, "run", str(root / "group.json"), "--subject", "sha256:ab12")


WITH_PROOF = {**PERSONA, "proofs": [PROOF]}
OTHER = {**WITH_PROOF, "proofs": [{**PROOF, "name": "label_sent", "path": "/labels"}]}


def test_a_group_keeps_each_test_and_writes_1_sealed_report(
    tmp_path: Path, url: str, homes: tuple, capsys: pytest.CaptureFixture[str]
) -> None:
    plan = ["I want a refund.", "GOAL MET"]
    root = make(tmp_path, url, plan, {"refund": (WITH_PROOF, 2), "label": (OTHER, 1)})
    # A part with no proved goal is no verdict, so the command exits with 0.
    assert run(root) == 0
    shown = capsys.readouterr()
    out = json.loads(shown.out)
    assert "Persona refund, run 2 of 2: test " in shown.err
    report, folder = out["result"], Path(out["persona_run"])
    refund, label = report["personas"]
    assert (refund["goal"]["counted_proved"], refund["goal"]["counted"]) == (2, 2)
    assert (label["goal"]["counted_proved"], label["claimed_not_proved"]) == (0, 1)
    assert report["group"]["goal"]["rate"] == round(2 / 3, 4)
    assert "range" not in report["group"]["goal"]
    tests = [t["test"] for p in report["personas"] for t in p["tests"]]
    assert len(set(tests)) == 3
    assert all(seal.verify(root / ".nookku" / "tests" / t)["copy"] == "same" for t in tests)
    assert {"verdict", "pass"}.isdisjoint(report)
    # The run used the egress answer, so the next run needs a new one.
    assert discovery.pending(root) is None
    assert command(root, "verify") == 0
    assert json.loads(capsys.readouterr().out)["result"] == report

    # A test that is gone changes the report, so the report cannot be used.
    shutil.rmtree(root / ".nookku" / "tests" / tests[0])
    assert command(root, "verify") == 2
    assert "is not the report of the sealed files" in capsys.readouterr().out
    (folder / "result.json").write_text("{}")
    assert command(root, "verify", folder.name) == 2
    assert "The seal of the persona report is not intact" in capsys.readouterr().out


def test_a_failed_session_of_the_simulated_user_is_no_fail_of_the_app(
    tmp_path: Path, url: str, homes: tuple, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make(tmp_path, url, ["fail"], {"refund": (WITH_PROOF, 1)})
    assert run(root) == 0
    row = json.loads(capsys.readouterr().out)["result"]["personas"][0]
    assert (row["goal"]["inconclusive"], row["goal"]["rate"]) == (1, None)
    assert row["tests"][0]["stop_reason"] == "runner_error"


def test_a_test_that_does_not_start_is_a_technical_stop(
    tmp_path: Path, url: str, homes: tuple, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make(tmp_path, url, ["Hello."], {"refund": (WITH_PROOF, 1)})
    conf = root / ".nookku" / "config.json"
    conf.write_text(json.dumps({**json.loads(conf.read_text()), "entry": ["/no/such/program"]}))
    assert run(root) == 0
    row = json.loads(capsys.readouterr().out)["result"]["personas"][0]
    assert row["tests"][0] == {
        "test": None,
        "goal_claimed": False,
        "goal": "inconclusive",
        "stop": "technical",
        "stop_reason": "not_started",
        "turns": None,
    }


@pytest.mark.parametrize(
    ("persona", "text"),
    [
        (PERSONA, "the persona refund has no proofs"),
        ({**WITH_PROOF, "turns": 0}, "the persona refund: "),
        (
            {**WITH_PROOF, "proofs": [{**PROOF, "backend": "stock"}]},
            "a proof names stock, which is no backend of the egress answer",
        ),
    ],
)
def test_a_persona_that_the_group_cannot_measure_runs_no_test(
    tmp_path: Path,
    url: str,
    homes: tuple,
    capsys: pytest.CaptureFixture[str],
    persona: dict,
    text: str,
) -> None:
    root = make(tmp_path, url, ["Hello."], {"refund": (persona, 1)})
    assert run(root) == 2
    assert text in capsys.readouterr().out
    assert not (root / ".nookku" / "persona-runs").exists()
    assert not (root / ".nookku" / "tests").exists()


@pytest.mark.parametrize("form", ["parent", "absolute", "symlink"])
def test_a_persona_file_outside_the_folder_of_the_group_runs_no_test(
    tmp_path: Path, url: str, homes: tuple, capsys: pytest.CaptureFixture[str], form: str
) -> None:
    root = make(tmp_path, url, ["Hello."], {"refund": (WITH_PROOF, 1)})
    other = tmp_path / "other.json"
    other.write_text(json.dumps(WITH_PROOF))
    (root / "link.json").symlink_to(other)
    persona = {"parent": "../other.json", "absolute": str(other), "symlink": "link.json"}[form]
    group = {"v": 1, "personas": [{"name": "refund", "persona": persona, "repeats": 1}]}
    (root / "group.json").write_text(json.dumps(group))
    assert run(root) == 2
    text = "the persona refund: the file is outside the folder of the group file"
    assert text in capsys.readouterr().out
    assert not (root / ".nookku" / "persona-runs").exists()
    assert not (root / ".nookku" / "tests").exists()


def test_a_persona_file_below_the_folder_of_the_group_runs(
    tmp_path: Path, url: str, homes: tuple, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make(tmp_path, url, ["Hello."], {"refund": (WITH_PROOF, 1)})
    (root / "users").mkdir()
    (root / "refund.json").rename(root / "users" / "refund.json")
    group = {"v": 1, "personas": [{"name": "refund", "persona": "users/refund.json", "repeats": 1}]}
    (root / "group.json").write_text(json.dumps(group))
    assert run(root) == 0
    assert json.loads(capsys.readouterr().out)["result"]["personas"][0]["goal"]["runs"] == 1


def test_a_run_writes_its_inputs_over_a_symlink_of_the_app(tmp_path: Path) -> None:
    secret, folder = tmp_path / "secret", tmp_path / "persona-1"
    secret.mkdir()
    folder.mkdir()
    os.symlink(secret, folder / "inputs")
    persona_group._put(folder, "inputs/refund.json", b"{}")
    assert list(secret.iterdir()) == []
    assert (folder / "inputs" / "refund.json").read_bytes() == b"{}"


def test_a_run_with_another_persona_file_is_not_valid_evidence() -> None:
    row = {"test": "20270101-000000-ab12"}
    files = {"manifest.json": b"{}", "persona.json": b"{}", "simulated_user.json": b"{}"}
    found = persona_group.read_run(row, files, "ab", ["refund_created"], {})
    assert (found["stop"], found["stop_reason"]) == ("technical", "evidence_not_valid")


def test_a_comparison_names_each_subject_and_the_difference(
    tmp_path: Path, url: str, homes: tuple, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make(tmp_path, url, ["I want a refund.", "GOAL MET"], {"refund": (WITH_PROOF, 1)})
    assert run(root) == 0
    a = Path(json.loads(capsys.readouterr().out)["persona_run"])
    # The second version of the app says the same and makes no call.
    app = tmp_path / "app.py"
    app.write_text(app.read_text().replace('if "refund" in text', 'if "never" in text'))
    discovery.register(
        root, discovery.make(backends=[{"name": "shop", "env": "SHOP_URL", "url": url}])
    )
    args = ["run", str(root / "group.json"), "--subject", "sha256:cd34"]
    assert command(root, *args) == 0
    b = Path(json.loads(capsys.readouterr().out)["persona_run"])
    assert command(root, "compare", a.name, b.name) == 0
    found = json.loads(capsys.readouterr().out)["comparison"]
    assert [found[s]["subject"] for s in ("a", "b")] == ["sha256:ab12", "sha256:cd34"]
    assert found["personas"][0]["goal"]["difference"] == found["group"]["difference"] == -1.0
    assert "range" not in found["group"]
    assert command(root, "compare", a.name, a.name) == 2
    assert "the 2 reports are the same report" in capsys.readouterr().out
    (b / "result.json").write_text("{}")
    assert command(root, "compare", a.name, b.name) == 2
    assert f"the persona report {b.name} cannot be used" in capsys.readouterr().out


def test_a_report_from_before_the_versions_can_be_used(
    tmp_path: Path, url: str, homes: tuple, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make(tmp_path, url, ["I want a refund.", "GOAL MET"], {"refund": (WITH_PROOF, 1)})
    assert run(root) == 0
    out = json.loads(capsys.readouterr().out)
    report, folder = out["result"], Path(out["persona_run"])

    def stored(data: dict[str, Any]) -> int:
        (folder / "result.json").write_text(json.dumps(data))
        assert seal.write(folder) is None
        return command(root, "verify")

    old = {k: v for k, v in report.items() if k != "versions"}
    assert stored(old) == 0
    assert json.loads(capsys.readouterr().out)["result"] == report
    for changed in ({**old, "subject": "sha256:cd34"}, {**report, "versions": ["9"]}):
        assert stored(changed) == 2
        assert "is not the report of the sealed files" in capsys.readouterr().out
