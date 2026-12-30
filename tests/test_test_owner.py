"""The owner of a scripted test and its time limit (SPEC.md sections 7.10 and 7.15, #859)."""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from test_bridge import project

from nookku import bridge, bridge_runtime, discovery, runner, seal, state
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


def test_the_owner_writes_no_row_after_the_seal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner can be slow after the last reply, for example on a computer with much work."""
    root = shop(tmp_path)
    send = bridge.send

    def slow(cur: dict[str, Any], *given: Any, **more: Any) -> Any:
        result = send(cur, *given, **more)
        wait_for((Path(cur["dir"]) / seal.SEAL).exists, "the test folder has no seal")
        return result

    monkeypatch.setattr(bridge, "send", slow)
    limit = Limit(3.0)
    passed, lines, folder = bridge.run_script(root, root / "stock.jsonl", limit=limit)
    assert not passed and limit.fired
    assert seal.verify(folder)["intact"]
    assert "Turns: 0 of 1 messages" in lines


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


def test_the_preparation_of_a_test_is_a_part_of_the_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = shop(tmp_path)
    prepare = bridge._prepare_start

    def slow(*given: Any) -> Any:
        out = prepare(*given)
        time.sleep(0.4)
        return out

    monkeypatch.setattr(bridge, "_prepare_start", slow)
    before = set(state._children)
    limit = Limit(0.3)
    with pytest.raises(bridge.BridgeError, match="the time limit ended before the start"):
        bridge.run_script(root, root / "stock.jsonl", limit=limit)
    assert limit.fired and set(state._children) == before
    assert not (root / "pids").exists()


def test_the_cleanup_of_a_failed_start_is_not_a_part_of_the_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = project(tmp_path, [sys.executable, "-c", "raise SystemExit(3)"])
    (root / "stock.jsonl").write_text(json.dumps({"said": "Do you have teapots?"}) + "\n")
    limit = Limit(600.0)
    release = bridge.release

    def slow(*given: Any) -> None:
        release(*given)
        limit._end = 0.0

    monkeypatch.setattr(bridge, "release", slow)
    with pytest.raises(bridge.BridgeError, match="the test did not start"):
        bridge.run_script(root, root / "stock.jsonl", limit=limit)
    assert not limit.fired


@pytest.mark.parametrize("signalled", [True, False])
def test_a_later_stop_signal_does_not_interrupt_the_end_of_the_entry(signalled: bool) -> None:
    """The start can fail because of a signal or because of an error."""
    stop = bridge._StopStart()
    ended = []

    def end() -> None:
        stop(signal.SIGTERM, None)
        ended.append("entry")

    if signalled:
        with pytest.raises(SystemExit):
            stop(signal.SIGTERM, None)
        stop(signal.SIGTERM, None)
    stop.last(end)
    assert ended == ["entry"]


def test_a_stop_signal_before_the_bridge_has_the_process_stops_the_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = shop(tmp_path)
    folder, _ = bridge._prepare_start(root, None, root / "stock.jsonl", None, None, None, None)
    monkeypatch.setattr(bridge, "stop_start", bridge._StopStart())
    popen, made = subprocess.Popen, []

    def signalled(argv: Any, *given: Any, **more: Any) -> Any:
        proc = popen(argv, *given, **more)
        if list(argv)[-1:] == ["clerk.py"]:
            made.append(proc)
            bridge.stop_start(signal.SIGTERM, None)
        return proc

    monkeypatch.setattr(subprocess, "Popen", signalled)
    with pytest.raises(SystemExit), bridge_runtime.running(root, folder.name, None):
        pass
    [proc] = made
    wait_for(lambda: not running(proc.pid), "the entry still runs")


def test_a_message_that_waits_at_the_limit_is_not_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    limit = Limit(600.0)
    sent = []

    def send(cur: Any, said: str, **_: Any) -> tuple[str, bool]:
        sent.append(said)
        limit.fired = True
        return "", False

    monkeypatch.setattr(bridge, "send", send)
    start = time.monotonic()
    results = bridge._send_pair({}, "Do you have teapots?", "And cups?", 600.0, limit)
    assert results == [("", False)] and sent == ["Do you have teapots?"]
    assert time.monotonic() - start < WAIT


def test_an_entry_that_reads_slowly_gets_the_full_time_after_the_close(tmp_path: Path) -> None:
    """The time for a normal end starts after the close, not at the first try of the close."""
    code = (
        "import pathlib, sys, time; time.sleep(1); sys.stdin.buffer.read(); time.sleep(1);"
        "pathlib.Path('done').write_text('')"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", code], cwd=tmp_path, stdin=subprocess.PIPE, start_new_session=True
    )
    pipe = proc.stdin
    assert pipe is not None
    writer = threading.Thread(target=pipe.write, args=(b"teapot " * 100_000,), daemon=True)
    writer.start()
    time.sleep(0.3)
    assert runner.TRUSTED.stop(proc, 3.0) is None
    assert proc.returncode == 0 and (tmp_path / "done").exists()


def test_a_test_closes_the_pipe_of_its_bridge(tmp_path: Path) -> None:
    clerk = Path(__file__).resolve().parent.parent / "examples" / "toy-shop" / "agent.py"
    root = project(tmp_path, [sys.executable, str(clerk)])
    (root / "stock.jsonl").write_text(json.dumps({"said": "Do you have teapots?"}) + "\n")
    before = set(state._children)
    bridge.run_script(root, root / "stock.jsonl")
    [new] = set(state._children) - before
    pipe = state._children[new].stdin
    assert pipe is not None and pipe.closed
