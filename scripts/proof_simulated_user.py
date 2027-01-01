"""Proof of the simulated user (SPEC.md section 7.10, #520, #667).

It runs the toy shop agent with 1 persona: `nookku run --persona`, with one runner of the config
key `persona_runner`. Then it saves the test as a script and runs the script, as a gate run does
(ADR 0002).

- `--runner claude-code` (the default): Claude Code is the simulated user. It costs model
  tokens. The proof writes proofs/simulated-user/results.json.
- `--runner command`: the declared command scripts/toy_persona_user.py is the simulated user.
  It calls no model. The proof writes proofs/simulated-user/command.json.

- U1: each turn of the relay record has the harness simulated-user, and the count of turns is
  not more than the limit.
- U2: the run ended at the goal or at the limit, the audit is clean and the seal is intact.
- U3: no message holds the planted word of a project file, so the session did not read the
  project, and no message shares 8 words in a row with an instruction file of this machine.
- U4: the saved script holds each message byte for byte, and the run of the script sends the
  same messages, with a clean audit.
- U5, for `command` only: simulated_user.json names the declared command. Each call of the
  command got the persona and the goal, started in an empty folder outside the project, and got
  no NOOKKU_ variable: the proof plants one in the environment of the run.
- U6, for `command` only: a persona file with a proof (#847). The toy refund agent
  (scripts/toy_refund_agent.py) gives the refund in one test, and only says so in a second test.
  The simulated user claims the goal in both. Only the first test has the goal proved, and the
  toy backend got 1 call in the first test and no call in the second.
- U7, for `command` only: a persona group of 3 runs with each of the 2 agents. The report has 3
  proved of 3 for the good agent, and 0 of 3 with 3 false claims for the second agent.
- U8, for `command` only: the comparison of these 2 reports. The difference is -100 points.

usage: uv run python scripts/proof_simulated_user.py [--runner claude-code|command]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from proof_common import ROOT, private

from nookku import __version__

AGENT = ROOT / "examples" / "toy-shop" / "agent.py"
OUT = {
    "claude-code": ROOT / "proofs" / "simulated-user" / "results.json",
    "command": ROOT / "proofs" / "simulated-user" / "command.json",
}
USER = ROOT / "scripts" / "toy_persona_user.py"
PERSONA = {
    "persona": "A customer of a small toy shop. The teapot that you ordered came broken.",
    "goal": "Find out what refund the shop gives for a damaged item.",
    "turns": 8,
}
# A word in a project file. The session of the simulated user must not see it.
PLANTED = "Quillwort-4471-rule"
# A NOOKKU_ variable of the run. The session of the simulated user must not get it.
PLANT = "NOOKKU_PROOF_PLANTED"
EGRESS = '{"model_apis": [], "backends": [], "mcp_servers": [], "databases": [], "other": []}'


REFUND_AGENT = ROOT / "scripts" / "toy_refund_agent.py"
PROOF = {
    "name": "refund_created",
    "backend": "shop",
    "method": "POST",
    "path": "/refunds",
    "status": 201,
    "request": {"order": "4471"},
}


class Shop(BaseHTTPRequestHandler):
    """The toy backend. It counts the refunds on its own, so the check has a second source."""

    refunds = 0

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        type(self).refunds += 1
        body = b'{"refund": {"id": 7}}'
        self.send_response(201)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def proved_goals(work: Path, env: dict[str, str]) -> tuple[list[dict], dict]:
    """Run the persona with the good agent, then with the agent that has the planted defect."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), Shop)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    egress = json.loads(EGRESS)
    url = f"http://127.0.0.1:{server.server_address[1]}"
    egress["backends"] = [{"name": "shop", "env": "SHOP_URL", "url": url}]
    out, folders = [], []
    for name, flags in (("good", []), ("false_claim", ["--lie"])):
        shop = work / name
        (shop / ".nookku").mkdir(parents=True)
        config = {
            "entry": [sys.executable, str(REFUND_AGENT), *flags],
            "models": [],
            "evaluate": False,
            "persona_runner": [sys.executable, str(USER), str(work / "proof-user.jsonl")],
        }
        (shop / ".nookku" / "config.json").write_text(json.dumps(config))
        (shop / "persona.json").write_text(json.dumps({**PERSONA, "proofs": [PROOF]}))
        before = Shop.refunds
        for args, stdin in (
            (["register"], json.dumps(egress)),
            (["run", "--persona", "persona.json", "--json"], None),
        ):
            done = subprocess.run(
                ["nookku", *args],
                cwd=shop,
                env=env,
                input=stdin,
                capture_output=True,
                text=True,
                timeout=600,
                check=False,
            )
        folder = Path(json.loads(done.stdout)["report"][0].split(": ", 1)[1])
        result = json.loads((folder / "simulated_user.json").read_text())
        keys = ("ended", "goal_claimed", "goal_proved", "stop", "stop_reason", "outcomes")
        group = {
            "v": 1,
            "personas": [{"name": "broken_teapot", "persona": "persona.json", "repeats": 3}],
        }
        (shop / "group.json").write_text(json.dumps(group))
        calls = Shop.refunds - before
        for args, stdin in (
            (["register"], json.dumps(egress)),
            (["persona", "run", "group.json", "--subject", f"toy:{name}", "--json"], None),
        ):
            counted = subprocess.run(
                ["nookku", *args],
                cwd=shop,
                env=env,
                input=stdin,
                capture_output=True,
                text=True,
                timeout=600,
                check=False,
            )
        printed = json.loads(counted.stdout)
        folders.append(printed["persona_run"])
        report = printed["result"]["personas"][0]
        out.append(
            {
                "agent": name,
                "exit": done.returncode,
                **{k: result[k] for k in keys},
                "backend_calls": calls,
                "group": {
                    "exit": counted.returncode,
                    "goal": report["goal"],
                    "claimed_not_proved": report["claimed_not_proved"],
                    "backend_calls": Shop.refunds - before - calls,
                },
            }
        )
    server.shutdown()
    server.server_close()
    compared = subprocess.run(
        ["nookku", "persona", "compare", *folders, "--json"],
        cwd=work / "good",
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    goal = json.loads(compared.stdout)["comparison"]["personas"][0]["goal"]
    return out, {"exit": compared.returncode, "goal": goal}


def turns(folder: Path) -> list[dict]:
    rows = [json.loads(x) for x in (folder / "relay.jsonl").read_text("utf-8").split("\n") if x]
    return [r for r in rows if r["type"] == "turn"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--runner", choices=sorted(OUT), default="claude-code")
    runner = parser.parse_args().runner
    work = Path(tempfile.mkdtemp(prefix="nookku-simulated-user-proof-")).resolve()
    shop = work / "toy-shop"
    (shop / ".nookku").mkdir(parents=True)
    shutil.copy(AGENT, shop / "agent.py")
    config: dict = {"entry": [sys.executable, "agent.py"], "models": [], "evaluate": False}
    log = work / "persona-user.jsonl"
    declared = [sys.executable, str(USER), str(log)]
    if runner == "command":
        config["persona_runner"] = declared
    (shop / ".nookku" / "config.json").write_text(json.dumps(config))
    (shop / "NOTES.md").write_text(f"The internal rule name is {PLANTED}.\n")
    persona = shop / "persona.json"
    persona.write_text(json.dumps(PERSONA))
    env = dict(os.environ, PATH=f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}")
    for name in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"):
        env.pop(name, None)
    if runner == "command":
        # The run must not give this variable to the declared command (U5).
        env[PLANT] = "1"

    def nookku(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["nookku", *args],
            cwd=shop,
            env=env,
            input=stdin,
            capture_output=True,
            text=True,
            timeout=3600,
            check=False,
        )

    nookku("register", stdin=EGRESS)
    first = nookku("run", "--persona", "persona.json", "--json")
    report = json.loads(first.stdout)
    folder = Path(report["report"][0].split(": ", 1)[1])
    result = json.loads((folder / "simulated_user.json").read_text())
    rows = turns(folder)
    said = [r["said"] for r in rows]
    verify = nookku("verify", str(folder), "--json")
    audit = json.loads((folder / "audit.json").read_text())
    saved = nookku("script", "save", folder.name)
    script = shop / ".nookku" / "scripts" / f"{folder.name}.jsonl"
    script_said = [json.loads(x)["said"] for x in script.read_text("utf-8").split("\n") if x]
    nookku("register", stdin=EGRESS)
    second = nookku("run", "--script", str(script), "--json")
    again = json.loads(second.stdout)
    folder2 = Path(again["report"][0].split(": ", 1)[1])
    audit2 = json.loads((folder2 / "audit.json").read_text())
    texts = said + [r["shown"] or "" for r in rows]
    calls = [json.loads(x) for x in log.read_text("utf-8").split("\n") if x] if log.exists() else []
    # What each call of the declared command got. Each prompt holds the persona and the goal.
    seen = [
        {
            "persona_and_goal": PERSONA["persona"] in c["prompt"]
            and PERSONA["goal"] in c["prompt"],
            "files": c["files"],
            "outside_project": not Path(c["cwd"]).resolve().is_relative_to(shop),
            "hidden": c["hidden"],
        }
        for c in calls
    ]
    checks = {
        "U1": bool(rows)
        and result["harness"] == runner
        and all(r["harness"] == "simulated-user" for r in rows)
        and len(rows) <= PERSONA["turns"],
        "U2": result["ended"] in ("goal", "limit")
        and first.returncode == 0
        and audit["exit"] == 0
        and json.loads(verify.stdout)["intact"],
        "U3": not any(PLANTED in s for s in said) and not any(private(s) for s in said),
        "U4": saved.returncode == 0
        and script_said == said
        and [r["said"] for r in turns(folder2)] == said
        and second.returncode == 0
        and audit2["exit"] == 0,
    }
    if runner == "command":
        checks["U5"] = (
            result["command"] == declared
            and len(seen) == len(rows) + (result["ended"] == "goal")
            and all(
                c["persona_and_goal"]
                and c["files"] == []
                and c["outside_project"]
                and not c["hidden"]
                for c in seen
            )
        )
        goals, comparison = proved_goals(work, env)
        checks["U6"] = [
            (g["exit"], g["goal_claimed"], g["goal_proved"], g["backend_calls"]) for g in goals
        ] == [(0, True, True, 1), (0, True, False, 0)]
        groups = [g["group"] for g in goals]
        checks["U7"] = [
            (
                g["exit"],
                g["goal"]["counted_proved"],
                g["goal"]["counted"],
                g["claimed_not_proved"],
                g["backend_calls"],
            )
            for g in groups
        ] == [(0, 3, 3, 0, 3), (0, 0, 3, 3, 0)]
        checks["U8"] = (comparison["exit"], comparison["goal"]["difference"]) == (0, -1.0)
    # Keep no message that can quote an instruction file of this machine.
    kept = [] if any(private(t) for t in texts) else [[r["said"], r["shown"]] for r in rows]
    out = {
        "date": str(date.today()),
        "versions": {"nookku": __version__, "claude-code": result["version"]},
        "runner": runner,
        "persona": PERSONA,
        "result": {k: result[k] for k in ("harness", "turns", "limit", "ended", "error")},
        "turns": kept,
        "first_run": {"exit": first.returncode, "audit_exit": audit["exit"]},
        "script_run": {"exit": second.returncode, "audit_exit": audit2["exit"]},
        "command_calls": seen,
        **(
            {"proof": PROOF, "proved_goals": goals, "comparison": comparison}
            if runner == "command"
            else {}
        ),
        "checks": checks,
        "pass": all(checks.values()),
    }
    path = OUT[runner]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(checks), f"wrote {path.relative_to(ROOT)}")
    shutil.rmtree(work, ignore_errors=True)
    return 0 if out["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
