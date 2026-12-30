"""The owner of a scripted test and its time limit (SPEC.md sections 7.10 and 7.15, #859)."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from test_bridge import project

from nookku import bridge, discovery, seal, state
from nookku.bridge_script import Limit
from nookku.child import argv as child_argv

# A toy shop clerk that starts a helper and then never answers. Each one writes its pid.
SLOW_CLERK = """
import os, pathlib, subprocess, sys, time
helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
pathlib.Path("pids").write_text(f"{os.getpid()} {helper.pid}")
sys.stdin.readline()
pathlib.Path("asked").write_text("")
time.sleep(600)
"""
WAIT = 40.0


def shop(folder: Path) -> Path:
    root = project(folder, [sys.executable, "clerk.py"])
    (root / "clerk.py").write_text(SLOW_CLERK)
    (root / "stock.jsonl").write_text(json.dumps({"said": "Do you have teapots?"}) + "\n")
    # A command in another process does not get the answer of conftest.py.
    discovery.register(root, discovery.make())
    return root


def wait_for(ready, what: str) -> None:
    end = time.monotonic() + WAIT
    while not ready():
        assert time.monotonic() < end, what
        time.sleep(0.1)


def running(pid: int) -> bool:
    """True if the process runs. A process that nobody reaped does not run."""
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return bool(out.stdout.strip()) and not out.stdout.strip().startswith("Z")


@pytest.mark.parametrize("sig", [signal.SIGKILL, signal.SIGTERM])
def test_the_entry_and_its_helper_stop_when_the_owner_ends(tmp_path: Path, sig: int) -> None:
    root = shop(tmp_path)
    argv = child_argv("run", "--script", str(root / "stock.jsonl"), "--root", str(root))
    owner = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        wait_for((root / "asked").exists, "the entry got no message")
        [folder] = state.tests_dir(root).iterdir()
        pids = [int(p) for p in (root / "pids").read_text().split()]
        assert all(running(p) for p in pids)
    finally:
        owner.send_signal(sig)
        owner.communicate()
    wait_for(lambda: not any(running(p) for p in pids), f"{pids} still run")
    wait_for((folder / seal.SEAL).exists, "the test folder has no seal")
    assert bridge.current(root) is None


def test_a_limit_ends_the_test_and_each_process_of_the_entry(tmp_path: Path) -> None:
    root = shop(tmp_path)
    limit = Limit(3.0)
    passed, _, folder = bridge.run_script(root, root / "stock.jsonl", limit=limit)
    assert not passed
    assert limit.fired and limit.expired()
    assert not any(running(int(p)) for p in (root / "pids").read_text().split())
    assert seal.verify(folder)["intact"]
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["entry_exit"]["stopped_by"] == "SIGTERM"


def test_a_stop_signal_during_the_start_stops_the_entry(tmp_path: Path) -> None:
    root = shop(tmp_path)
    folder, _ = bridge._prepare_start(root, None, root / "stock.jsonl", None, None, None, None)
    argv = child_argv("bridge", "--root", str(root), "--test", folder.name)
    child = subprocess.Popen(argv, cwd=root, stdin=subprocess.DEVNULL, start_new_session=True)
    wait_for((root / "pids").exists, "the entry did not start")
    os.kill(child.pid, signal.SIGTERM)
    child.wait(WAIT)
    pids = [int(p) for p in (root / "pids").read_text().split()]
    wait_for(lambda: not any(running(p) for p in pids), f"{pids} still run")


def test_a_stop_signal_waits_while_the_entry_starts() -> None:
    stop = bridge._StopStart()
    seen = []
    with pytest.raises(SystemExit), stop.held():
        stop(signal.SIGTERM, None)
        # The bridge has the process of the entry only at the end of this block.
        seen.append("entry")
    assert seen == ["entry"]
    with pytest.raises(SystemExit):
        bridge._StopStart()(signal.SIGTERM, None)


def test_a_full_stdin_pipe_does_not_stop_the_end_of_the_entry(tmp_path: Path) -> None:
    root = shop(tmp_path)
    # The entry never reads, and the message is larger than the pipe.
    slow = SLOW_CLERK.replace("sys.stdin.readline()\n", "")
    (root / "clerk.py").write_text(slow)
    (root / "stock.jsonl").write_text(json.dumps({"said": "teapot " * 100_000}) + "\n")
    start = time.monotonic()
    limit = Limit(3.0)
    passed, _, folder = bridge.run_script(root, root / "stock.jsonl", limit=limit)
    assert not passed and limit.fired
    assert time.monotonic() - start < WAIT
    pids = [int(p) for p in (root / "pids").read_text().split()]
    assert not any(running(p) for p in pids)
    assert (folder / seal.SEAL).exists()


def test_the_start_of_a_test_is_a_part_of_the_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = shop(tmp_path)
    given = []

    def start(*_: object, wait: float, **__: object) -> dict:
        given.append(wait)
        time.sleep(wait)
        raise bridge.BridgeError("the test did not start")

    monkeypatch.setattr(bridge, "start", start)
    limit = Limit(0.3)
    with pytest.raises(bridge.BridgeError):
        bridge.run_script(root, root / "stock.jsonl", limit=limit)
    assert given[0] <= 0.3 and limit.fired


def test_a_test_closes_the_pipe_of_its_bridge(tmp_path: Path) -> None:
    clerk = Path(__file__).resolve().parent.parent / "examples" / "toy-shop" / "agent.py"
    root = project(tmp_path, [sys.executable, str(clerk)])
    (root / "stock.jsonl").write_text(json.dumps({"said": "Do you have teapots?"}) + "\n")
    before = set(state._children)
    bridge.run_script(root, root / "stock.jsonl")
    [new] = set(state._children) - before
    pipe = state._children[new].stdin
    assert pipe is not None and pipe.closed
