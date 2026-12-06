"""The start and the stop of the code under test (runner.py)."""

import contextlib
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from nookku import verifier
from nookku.runner import TRUSTED
from nookku.stdio import Agent

# The entry writes its facts to stdout, then each step of its stop to stderr, which is app.log.
ENTRY = """
import json, os, signal, sys, time
def term(*_):
    print("SIGTERM", file=sys.stderr, flush=True)
    if sys.argv[1] == "sigterm":
        sys.exit(0)
signal.signal(signal.SIGTERM, term)
facts = {"pid": os.getpid(), "group": os.getpgid(0), "session": os.getsid(0)}
print(json.dumps({**facts, "cwd": os.getcwd(), "env": dict(os.environ)}), flush=True)
sys.stdin.read()
print("stdin closed", file=sys.stderr, flush=True)
while sys.argv[1] != "stdin":
    time.sleep(0.05)
"""


def _agent(folder: Path, until: str, env: dict[str, str] | None = None) -> tuple[Agent, dict]:
    argv = [sys.executable, "-c", ENTRY, until]
    agent = Agent(argv, folder, folder / "app.log", env=env)
    agent.start()
    return agent, json.loads(agent._lines.get(timeout=30) or b"{}")


@pytest.mark.parametrize("env", [None, {"SHOP": "north", "CITY": "new"}])
def test_the_entry_gets_the_environment_and_the_added_variables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: dict[str, str] | None
) -> None:
    monkeypatch.setenv("CITY", "old")
    agent, facts = _agent(tmp_path, "stdin", env)
    agent.stop()
    # The system can add a variable at the start of a process, for example on macOS.
    want = {**os.environ, **(env or {})}
    assert {k: facts["env"].get(k) for k in want} == want
    assert facts["cwd"] == os.path.realpath(tmp_path)


def test_the_entry_has_its_own_session_and_process_group(tmp_path: Path) -> None:
    agent, facts = _agent(tmp_path, "stdin")
    agent.stop()
    assert agent.proc is not None
    assert facts["pid"] == facts["group"] == facts["session"] == agent.proc.pid


@pytest.mark.parametrize(
    ("until", "steps", "code"),
    [
        ("stdin", ["stdin closed"], 0),
        ("sigterm", ["stdin closed", "SIGTERM"], 0),
        ("sigkill", ["stdin closed", "SIGTERM"], -signal.SIGKILL),
    ],
)
def test_the_stop_order_and_the_app_log(
    tmp_path: Path, until: str, steps: list[str], code: int
) -> None:
    # app.log keeps the lines that it has before the start.
    (tmp_path / "app.log").write_text("before\n")
    agent, _ = _agent(tmp_path, until)
    agent.stop(grace=5.0 if until == "stdin" else 1.0)
    assert agent.proc is not None and agent.proc.returncode == code
    assert (tmp_path / "app.log").read_text().splitlines() == ["before", *steps]


def test_a_verifier_stops_a_child_that_holds_stdout_after_its_entry_exits(tmp_path: Path) -> None:
    script = (
        "import subprocess, sys\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "open('child', 'w').write(str(child.pid))\n"
    )
    claim: verifier.Claim = {"id": "mug", "text": "The mug is in stock.", "seeded": False}
    argv = [sys.executable, "-c", script]
    assert verifier._verify(argv, tmp_path, claim, 5.0) == ("error", "timeout")
    child = (tmp_path / "child").read_text()
    alive = subprocess.run(["ps", "-o", "stat=", "-p", child], capture_output=True, text=True)
    assert alive.stdout.strip()[:1] in ("", "Z")


# The entry starts a child that ignores SIGTERM and writes the time to a file again and again. The
# child does not hold the stdout of the entry.
PARENT = """
import signal, subprocess, sys, time
child = (
    "import signal, sys, time\\n"
    "signal.signal(signal.SIGTERM, signal.SIG_IGN)\\n"
    "print('ready', flush=True)\\n"
    "while True:\\n"
    "    open(sys.argv[1], 'a').write('x')\\n"
    "    time.sleep(0.02)\\n"
)
if sys.argv[1] == "sigkill":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
proc = subprocess.Popen([sys.executable, "-c", child, sys.argv[2]], stdout=subprocess.PIPE)
proc.stdout.readline()
print(proc.pid, flush=True)
line = sys.stdin.readline()
if sys.argv[1] == "crash" and line:
    sys.exit(3)
while sys.argv[1] in ("sigterm", "sigkill"):
    time.sleep(0.05)
"""


def _runs(pid: int) -> bool:
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return out.stdout.strip()[:1] not in ("", "Z")


@pytest.mark.parametrize("end", ["stdin", "sigterm", "sigkill", "crash"])
def test_a_child_of_the_entry_stops_with_each_end_of_the_entry(tmp_path: Path, end: str) -> None:
    argv = [sys.executable, "-c", PARENT, end, str(tmp_path / "beat")]
    agent = Agent(argv, tmp_path, tmp_path / "app.log", timeout=30)
    agent.start()
    child = int(agent._lines.get(timeout=30) or b"0")
    try:
        assert _runs(child)
        if end == "crash":
            # The tap sees the crash during the turn. The child stops before the end of the test.
            assert agent.ask(b"{}", "m-1", lambda _: None) == (
                "exited",
                "the agent exited (code 3)",
            )
        agent.stop(grace=5.0 if end in ("stdin", "crash") else 1.0)
        # The caller writes the seal after stop(), so no wait is permitted here.
        size = (tmp_path / "beat").stat().st_size
        assert not _runs(child)
        assert (tmp_path / "beat").stat().st_size == size
    finally:
        with contextlib.suppress(OSError):
            os.kill(child, signal.SIGKILL)


def test_no_signal_goes_to_the_group_id_after_the_process_is_reaped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The system keeps the pid of a process that is not reaped. After that, it can give the pid,
    # and thus the group id, to a new process.
    reaped = []
    argv = [sys.executable, "-c", "pass"]
    proc = TRUSTED.start(argv, tmp_path, subprocess.DEVNULL)
    monkeypatch.setattr(os, "killpg", lambda pid, sig: reaped.append((sig, proc.returncode)))
    assert TRUSTED.wait(proc, 30) == 0
    assert reaped == [(signal.SIGKILL, None)]
    TRUSTED.kill(proc)
    assert TRUSTED.poll(proc) == 0
    assert reaped == [(signal.SIGKILL, None)]
