"""The proofs of a simulated user (SPEC.md section 7.10, #847)."""

from __future__ import annotations

import json
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest
from test_bridge import homes as homes
from test_bridge import project

from nookku import bridge, discovery, persona_proof, seal, simulated_user
from nookku.cli import main

FILE = Path(__file__).resolve().parent.parent / "conformance" / "persona_proof" / "cases.json"
DATA = json.loads(FILE.read_text()) if FILE.exists() else {"cases": [], "refused": []}
PROOF = {
    "name": "refund_created",
    "backend": "shop",
    "method": "POST",
    "path": "/refunds",
    "status": 201,
    "request": {"order": "4471"},
}
PERSONA = {"persona": "A customer.", "goal": "Get a refund for order 4471.", "turns": 3}
# The app calls the shop for the word "refund", and ends at the word "crash". It says the same
# for the word "lie", with no call.
APP = """import json, os, sys, urllib.request
for raw in sys.stdin:
    asked = json.loads(raw)
    text = asked["message"]
    if "refund" in text:
        body = json.dumps({"order": "4471"}).encode()
        url = os.environ["SHOP_URL"] + "/refunds"
        urllib.request.urlopen(urllib.request.Request(url, data=body, method="POST")).read()
    if "crash" in text:
        sys.exit(3)
    row = {"v": 1, "id": asked["id"], "reply": "Your refund is on its way."}
    if "broken" in text:
        row["reply"] = 5
    print(json.dumps(row), flush=True)
"""
# The declared command says message n of its arguments, where n is the count of earlier turns.
USER = """import sys
plan = sys.argv[1:]
said = plan[min(sys.stdin.read().count("\\nYou: "), len(plan) - 1)]
sys.exit(3) if said == "fail" else print(said)
"""


@pytest.mark.parametrize("case", DATA["cases"], ids=lambda c: c["name"])
def test_the_hand_written_cases(case: dict[str, Any]) -> None:
    proofs = [{**DATA["proof"], **p} for p in case.get("proofs", [{}])]
    assert persona_proof.problem(proofs) is None
    calls = [({**DATA["row"], **row}, turn) for row, turn in case["calls"]]
    found = persona_proof.evaluate(
        proofs,
        case["ended"],
        calls,
        case.get("complete", True),
        case.get("tap"),
        case.get("outside", []),
    )
    keys = ("result", "matches", "turn", "reason")
    outcomes = [
        {"name": p["name"], **dict(zip(keys, o, strict=True))}
        for p, o in zip(proofs, case["expect"]["outcomes"], strict=True)
    ]
    assert found == {**case["expect"], "outcomes": outcomes}


@pytest.mark.parametrize("case", DATA["refused"], ids=lambda c: c["name"])
def test_a_proof_that_is_not_valid_is_refused(case: dict[str, Any]) -> None:
    proofs = case.get("proofs", [case.get("proof", {})])
    proofs = [{**DATA["proof"], **p} if isinstance(p, dict) else p for p in proofs]
    if "drop" in case:
        del proofs[0][case["drop"]]
    data = json.dumps({**PERSONA, "proofs": proofs}).encode()
    with pytest.raises(simulated_user.PersonaError) as error:
        simulated_user.parse(data)
    assert str(error.value) == case["error"]


class Shop(BaseHTTPRequestHandler):
    seen: ClassVar[list[str]] = []

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        self.seen.append(self.path)
        body = b'{"refund": {"id": 7}}'
        self.send_response(201)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture
def url() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Shop)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def start(
    tmp_path: Path, url: str, plan: list[str], proofs: list[dict[str, Any]] | None
) -> tuple[bool, list[str], Path]:
    app, user = tmp_path / "app.py", tmp_path / "user.py"
    app.write_text(APP)
    user.write_text(USER)
    root = project(tmp_path, [sys.executable, str(app)])
    conf = root / ".nookku" / "config.json"
    runner = [sys.executable, str(user), *plan]
    conf.write_text(json.dumps({**json.loads(conf.read_text()), "persona_runner": runner}))
    part = {"name": "shop", "env": "SHOP_URL", "url": url}
    discovery.register(root, discovery.make(backends=[part]))
    path = tmp_path / "persona.json"
    path.write_text(json.dumps({**PERSONA, **({"proofs": proofs} if proofs else {})}))
    return bridge.run_persona(root, path)


def result(folder: Path) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((folder / simulated_user.RESULT).read_text())
    return found


pytestmark = pytest.mark.real_discovery


def test_a_false_claim_is_not_proved(tmp_path: Path, url: str, homes: tuple) -> None:
    passed, lines, folder = start(tmp_path, url, ["Please lie.", "GOAL MET"], [PROOF])
    # A missing proof is no verdict, so the run passes.
    assert passed, lines
    assert lines[2:4] == [
        "Goal: claimed, not proved. The record does not show what the simulated user wrote.",
        "Proof refund_created: unproved: no_match.",
    ]
    found = result(folder)
    assert (found["goal_claimed"], found["goal_proved"]) == (True, False)
    assert seal.verify(folder)["intact"]


def test_a_recorded_call_proves_the_goal(tmp_path: Path, url: str, homes: tuple) -> None:
    plan = ["Hello.", "I want a refund.", "GOAL MET"]
    passed, lines, folder = start(tmp_path, url, plan, [PROOF])
    assert passed, lines
    assert lines[2:4] == ["Goal: claimed, proved.", "Proof refund_created: proved in turn 2."]
    assert result(folder)["outcomes"] == [
        {"name": "refund_created", "result": "proved", "matches": 1, "turn": 2, "reason": None}
    ]


@pytest.mark.parametrize(
    ("plan", "stop", "proved"),
    [
        (["A refund, then crash."], ("entry_failure", "no_reply"), True),
        (["crash"], ("entry_failure", "no_reply"), False),
        (["broken"], ("entry_failure", "unparsed"), False),
        (["Hello.", "fail"], ("technical", "runner_error"), None),
    ],
)
def test_the_stop_of_a_run(
    tmp_path: Path,
    url: str,
    homes: tuple,
    plan: list[str],
    stop: tuple[str, str],
    proved: bool | None,
) -> None:
    passed, _, folder = start(tmp_path, url, plan, [PROOF])
    assert not passed
    found = result(folder)
    assert ((found["stop"], found["stop_reason"]), found["goal_proved"]) == (stop, proved)


def test_a_proof_of_a_backend_that_the_test_does_not_have_sends_no_message(
    tmp_path: Path, url: str, homes: tuple
) -> None:
    proofs = [{**PROOF, "backend": "stock"}]
    passed, lines, folder = start(tmp_path, url, ["Hello."], proofs)
    assert not passed
    assert "a proof names stock, which is no backend of the test" in "\n".join(lines)
    assert (result(folder)["turns"], result(folder)["goal_proved"]) == (0, None)


def test_a_persona_file_with_no_proofs_gives_the_same_keys_as_before(
    tmp_path: Path, url: str, homes: tuple
) -> None:
    _, lines, folder = start(tmp_path, url, ["Hello.", "GOAL MET"], None)
    keys = {"harness", "command", "version", "turns", "limit", "ended", "error"}
    assert set(result(folder)) == keys
    assert not any(line.startswith("Goal:") for line in lines)


def test_the_simulated_user_does_not_see_a_proof() -> None:
    persona = simulated_user.parse(json.dumps({**PERSONA, "proofs": [PROOF]}).encode())
    assert "refund_created" not in simulated_user.prompt(persona, [("Hi.", "Hello.")])


def test_a_gate_run_refuses_a_persona_file_with_proofs(
    tmp_path: Path, homes: tuple, capsys: pytest.CaptureFixture[str]
) -> None:
    root = project(tmp_path, [sys.executable, "-c", "pass"])
    (root / "persona.json").write_text(json.dumps({**PERSONA, "proofs": [PROOF]}))
    (root / "script.jsonl").write_text('{"said": "Hello."}\n')
    test = {"name": "refund", "script": "script.jsonl", "persona": "persona.json"}
    (root / "gate.json").write_text(json.dumps({"v": 1, "tests": [test]}))
    discovery.register(root, discovery.make())
    args = ["gate", "run", str(root / "gate.json"), "--subject", "sha256:ab12", "--json"]
    assert main([*args, "--root", str(root)]) != 0
    assert "a gate run takes no persona file with proofs" in capsys.readouterr().out


def test_a_record_with_a_cut_last_line_proves_no_absence(tmp_path: Path) -> None:
    file = tmp_path / "backend.jsonl"
    assert persona_proof._rows(file, optional=True) == []
    assert persona_proof._rows(file, optional=False) is None
    file.write_text('{"type": "call"}\n{"type": "ca')
    assert persona_proof._rows(file, optional=True) is None


def test_a_missing_record_proves_no_absence(tmp_path: Path, url: str, homes: tuple) -> None:
    _, _, folder = start(tmp_path, url, ["Hello.", "Please lie.", "GOAL MET"], [PROOF])

    def stop(ended: str = "goal") -> tuple[str, str | None, bool | None]:
        found = persona_proof.of_folder(folder, [PROOF], ended)
        return found["stop"], found["stop_reason"], found["goal_proved"]

    lost = ("technical", "record_not_complete", None)
    assert stop() == ("normal", None, False)
    for name in ("trace.jsonl", "tap.jsonl", "findings.json"):
        file = folder / name
        data = file.read_bytes()
        file.unlink()
        assert stop() == lost, name
        file.write_bytes(data)
    # The tap misses the last turn: a fault of the transport only if that turn has no reply.
    tap = folder / "tap.jsonl"
    rows = tap.read_bytes().splitlines(keepends=True)
    tap.write_bytes(rows[0])
    assert stop() == lost
    assert stop("no_reply") == ("technical", "transport_fault", None)
    tap.unlink()
    assert stop("no_reply") == lost
