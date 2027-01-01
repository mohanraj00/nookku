"""Measure what Claude Code does after a command hook fails (#642, #679).

A toy Anthropic API runs on a local port for each run. The script runs `claude -p` in a new
project with one command hook in `.claude/settings.json`. The hook is a `UserPromptSubmit` or a
`PreToolUse` hook, with and without `"onFailure": "block"`, and it does one of these:

- `exit_2`: it ends in time and blocks. This is the control.
- `timeout`: it sleeps 15 seconds, and its timeout is 1 second.
- `exit_1`: it ends with exit code 1.
- `missing`: its command does not exist.
- `killed`: a signal kills it.

ANTHROPIC_BASE_URL is the port of the toy API, with a toy API key. The config folder is a new
empty folder, so no login of this machine goes to the toy API. No model gives an answer. For a
`PreToolUse` run, the toy API asks for one shell command that writes a file. The file shows that
the tool call ran. The toy API keeps no body, because a harness call holds the harness's own
instructions.

In print mode, Claude Code can send the first prompt in a request that makes the session title,
and a hook cannot stop this request (SPEC.md section 5). That request has no tool. Thus the
script counts only a request with tools as a request of the turn.

The script writes proofs/hook-timeout/claude-code.json with each Claude Code version and the date.
Give it an older Claude Code too, because one before 2.1.295 does not know the key.

usage: python scripts/proof_hook_timeout.py [CLAUDE_COMMAND ...]
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from nookku.claude_gate import FIRST_VERSION

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "proofs" / "hook-timeout" / "claude-code.json"
KEY = "sk-toy-hook-k3y"
PROMPT = "Is the blue teapot in stock? toy-shop-marker-7Q2"
CONTROL = "exit_2"
# The command of the hook and its timeout in seconds.
CASES = {
    CONTROL: ("exit 2", 30),
    "timeout": ("sleep 15; exit 2", 1),
    "exit_1": ("exit 1", 30),
    "missing": ("/no/such/toy-shop-hook", 30),
    "killed": ("kill -9 $$", 30),
}
EVENTS = ("UserPromptSubmit", "PreToolUse")
# The runs at one time. Each run is one Claude Code process.
WORKERS = 6


def stream(command: str | None) -> bytes:
    """The stream of one toy answer: a text, or a call of the shell tool."""
    if command is None:
        block: dict[str, Any] = {"type": "text", "text": ""}
        delta = {"type": "text_delta", "text": "The toy shop is closed."}
    else:
        block = {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {}}
        given = json.dumps({"command": command, "description": "toy"})
        delta = {"type": "input_json_delta", "partial_json": given}
    message = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "toy",
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }
    stop = {"stop_reason": "end_turn" if command is None else "tool_use", "stop_sequence": None}
    events: list[dict[str, Any]] = [
        {"type": "message_start", "message": message},
        {"type": "content_block_start", "index": 0, "content_block": block},
        {"type": "content_block_delta", "index": 0, "delta": delta},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": stop, "usage": {"output_tokens": 1}},
        {"type": "message_stop"},
    ]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


class ToyApi(ThreadingHTTPServer):
    """The toy API of one run. `shell` is the command that it asks for, or None."""

    def __init__(self, shell: str | None) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.shell = shell
        self.turns: list[bool] = []


class Handler(BaseHTTPRequestHandler):
    server: ToyApi

    def answer(self) -> None:
        size = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(size) if size else b""
        try:
            tools = json.loads(body).get("tools")
        except (ValueError, AttributeError):
            tools = None
        turn = self.path.split("?")[0] == "/v1/messages" and bool(tools)
        if turn:
            self.server.turns.append(PROMPT.encode() in body)
        ask = turn and b'"tool_result"' not in body
        data = stream(self.server.shell if ask else None)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    do_HEAD = do_GET = do_POST = answer

    def log_message(self, *args: object) -> None:
        pass


def run(claude: str, event: str, case: str, key: bool) -> dict[str, Any]:
    """Run `claude -p` one time with the hook, and say if the prompt or the tool call went on."""
    command, timeout = CASES[case]
    hook: dict[str, Any] = {"type": "command", "command": command, "timeout": timeout}
    if key:
        hook["onFailure"] = "block"
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "project"
        (project / ".claude").mkdir(parents=True)
        ran = project / "ran.txt"
        group = {"matcher": ".*"} if event == "PreToolUse" else {}
        settings = {"hooks": {event: [{**group, "hooks": [hook]}]}}
        (project / ".claude" / "settings.json").write_text(json.dumps(settings))
        server = ToyApi(f"touch {ran}" if event == "PreToolUse" else None)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("ANTHROPIC_", "CLAUDE_CODE_", "CLAUDECODE"))
        }
        env.update(
            ANTHROPIC_BASE_URL=f"http://127.0.0.1:{server.server_address[1]}",
            ANTHROPIC_API_KEY=KEY,
            CLAUDE_CONFIG_DIR=str(Path(tmp) / "config"),
            NO_PROXY="127.0.0.1",
            DISABLE_AUTOUPDATER="1",
        )
        args = [claude, "-p", PROMPT, "--model", "haiku", "--allowedTools", "Bash"]
        args += ["--setting-sources", "project", "--strict-mcp-config"]
        done = subprocess.run(
            args, cwd=project, env=env, capture_output=True, text=True, timeout=300
        )
        server.shutdown()
        server.server_close()
        went_on = ran.exists() if event == "PreToolUse" else any(server.turns)
    return {
        "event": event,
        "case": case,
        "on_failure_block": key,
        "exit": done.returncode,
        "turn_requests": len(server.turns),
        # The prompt was in a request of the turn, or the shell command ran.
        "went_on": went_on,
    }


def version_of(claude: str) -> str:
    return subprocess.run(
        [claude, "--version"], capture_output=True, text=True, check=True
    ).stdout.strip()


def expected(version: str, row: dict[str, Any]) -> bool:
    """Is the row what SPEC.md section 7.8 says? A PreToolUse run must also have a turn."""
    knows = tuple(map(int, version.split()[0].split("."))) >= FIRST_VERSION
    blocks = row["case"] == CONTROL or (row["on_failure_block"] and knows)
    turn = row["event"] != "PreToolUse" or row["turn_requests"] > 0
    return turn and row["went_on"] is not blocks


def main(commands: list[str]) -> int:
    versions = {version_of(c): c for c in commands or ["claude"]}
    jobs = [
        (version, event, case, key)
        for version in versions
        for event in EVENTS
        for case in CASES
        for key in (False, True)
    ]
    with ThreadPoolExecutor(WORKERS) as pool:
        rows = list(pool.map(lambda j: run(versions[j[0]], *j[1:]), jobs))
    runs: dict[str, list[dict[str, Any]]] = {v: [] for v in versions}
    for (version, *_), row in zip(jobs, rows, strict=True):
        runs[version].append({**row, "as_expected": expected(version, row)})
    result = {
        "date": date.today().isoformat(),
        "versions": {
            "claude-code": list(versions),
            "python": platform.python_version(),
            "os": platform.system(),
        },
        "method": "scripts/proof_hook_timeout.py",
        "hooks": {k: {"command": c, "timeout": t} for k, (c, t) in CASES.items()},
        "first_version_with_the_key": ".".join(map(str, FIRST_VERSION)),
        "runs": runs,
        "pass": all(r["as_expected"] for rows in runs.values() for r in rows),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    for version, found in runs.items():
        for r in found:
            key = "block" if r["on_failure_block"] else "no key"
            state = "went on" if r["went_on"] else "blocked"
            print(f"{version}  {r['event']:<17} {r['case']:<8} {key:<7} {state}")
    print("PASS" if result["pass"] else "FAIL")
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
