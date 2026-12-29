"""The end of the entry in the record of a test (SPEC.md sections 7.2 and 8.6, #861)."""

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from test_bridge import project

from nookku import bridge, entry_exit, gate
from nookku.runner import TRUSTED

# A toy shop clerk that answers each message. Then it runs its last line.
CLERK = """
import json, os, signal, sys, time
if {ignore}:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
for line in sys.stdin:
    row = json.loads(line)
    print(json.dumps({{"v": 1, "id": row["id"], "reply": "We have 12 teapots."}}), flush=True)
{last}
"""


def shop(folder: Path, last: str, ignore: bool = False) -> Path:
    root = project(folder, [sys.executable, "clerk.py"])
    (root / "clerk.py").write_text(CLERK.format(last=last, ignore=ignore))
    (root / "stock.jsonl").write_text(json.dumps({"said": "Do you have teapots?"}) + "\n")
    return root


def run(root: Path) -> tuple[bool, list[str], dict[str, Any], dict[str, Any]]:
    passed, lines, folder = bridge.run_script(root, root / "stock.jsonl")
    manifest = json.loads((folder / "manifest.json").read_text())
    findings = json.loads((folder / "findings.json").read_text())
    return passed, lines, manifest, findings


@pytest.mark.parametrize(
    "last, end, detail",
    [
        ("sys.exit(1)", {"code": 1, "signal": None, "stopped_by": None}, "exit code 1"),
        ("sys.exit(0)", {"code": 0, "signal": None, "stopped_by": None}, None),
        (
            "os.kill(os.getpid(), signal.SIGKILL)",
            {"code": None, "signal": "SIGKILL", "stopped_by": None},
            "signal SIGKILL",
        ),
    ],
)
def test_the_record_gives_how_the_entry_ended_by_itself(
    tmp_path: Path, last: str, end: dict, detail: str | None
) -> None:
    root = shop(tmp_path, last)
    passed, lines, manifest, findings = run(root)
    assert passed  # With no limit of the class, the end of the entry fails no verdict.
    assert manifest["entry_exit"] == end
    found = [f for f in findings["findings"] if f["check"] == "entry_failed"]
    if detail is None:
        assert found == []
    else:
        assert found == [
            {"check": "entry_failed", "turn": None, "detail": f"the entry ended with {detail}"}
        ]
        assert any(detail in line for line in lines)


@pytest.mark.parametrize("ignore, sent", [(False, "SIGTERM"), (True, "SIGKILL")])
def test_an_entry_that_nookku_stops_did_not_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ignore: bool, sent: str
) -> None:
    real = TRUSTED.stop
    monkeypatch.setattr(TRUSTED, "stop", lambda proc, grace: real(proc, 0.3))
    root = shop(tmp_path, "time.sleep(60)", ignore)
    passed, lines, manifest, findings = run(root)
    assert passed
    assert manifest["entry_exit"] == {"code": None, "signal": sent, "stopped_by": sent}
    assert findings["counts"]["entry_failed"] == 0
    assert not any(line.startswith("Entry:") for line in lines)


@pytest.mark.parametrize("last, verdict", [("sys.exit(1)", "fail"), ("sys.exit(0)", "pass")])
def test_with_a_limit_the_end_of_the_entry_decides_the_test_and_the_gate(
    tmp_path: Path, last: str, verdict: str
) -> None:
    root = shop(tmp_path, last)
    (root / "APP_SPEC.md").write_text(
        "## Verdict\n\n| Finding | Most |\n|---|---|\n| `entry_failed` | 0 |\n"
    )
    config = root / ".nookku" / "config.json"
    config.write_text(json.dumps({**json.loads(config.read_text()), "spec": ["APP_SPEC.md"]}))
    passed, _, _ = bridge.run_script(root, root / "stock.jsonl", gate=True)
    assert passed == (verdict == "pass")
    (root / "gate.json").write_text(
        json.dumps({"v": 1, "tests": [{"name": "stock", "script": "stock.jsonl"}]})
    )
    folder, _ = gate.run(root, root / "gate.json", "sha256:4471")
    result = json.loads((folder / "result.json").read_text())
    assert result["verdict"] == verdict
    checks = {c["check"]: c["verdict"] for c in result["tests"][0]["checks"]}
    assert checks["verdict"] == verdict


def test_an_entry_that_crashes_during_a_turn_gives_its_code(tmp_path: Path) -> None:
    root = shop(tmp_path, "")
    (root / "clerk.py").write_text("import sys\nsys.stdin.readline()\nsys.exit(3)\n")
    passed, _, manifest, findings = run(root)
    assert not passed
    assert manifest["entry_exit"] == {"code": 3, "signal": None, "stopped_by": None}
    assert findings["counts"]["entry_failed"] == 1


@pytest.mark.parametrize(
    "value",
    [
        None,
        1,
        {"code": 1},
        {"code": True, "signal": None, "stopped_by": None},
        {"code": -9, "signal": None, "stopped_by": None},
        {"code": 0, "signal": "SIGKILL", "stopped_by": None},
        {"code": None, "signal": None, "stopped_by": None},
        {"code": None, "signal": "", "stopped_by": None},
        {"code": 0, "signal": None, "stopped_by": 15},
    ],
)
def test_a_value_with_another_form_is_not_known(value: Any) -> None:
    assert entry_exit.known({"entry_exit": value}) is None
    assert entry_exit.failure({"entry_exit": value}) is None
    assert entry_exit.line({"entry_exit": value}) == "Entry: the exit code is not available."
