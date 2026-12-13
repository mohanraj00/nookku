"""The pod runner with a pod starter in the test process (SPEC.md section 7.15, "A run with the
pod runner"). The entry is a toy shop agent."""

from __future__ import annotations

import ast
import contextlib
import json
import os
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pod_fake import IMAGE, FakeStarter

from nookku import gate_trust, pod_entry, pod_frames, pod_stop, runner_pod
from nookku.runner_account import AccountError
from nookku.runner_pod import PodError, PodNotStopped, PodRunner

AGENT = """import json, os, sys, time
scratch = os.environ["NOOKKU_TEST_DIR"]
first = {"argv": sys.argv, "cwd": os.getcwd(), "env": dict(os.environ)}
sys.stdout.write(json.dumps(first) + "\\n")
sys.stdout.flush()
for line in sys.stdin.buffer:
    if line.startswith(b"file "):
        name, _, text = line[5:].rstrip(b"\\n").decode().partition("=")
        path = os.path.join(scratch, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as out:
            out.write(text)
    elif line.startswith(b"link "):
        os.makedirs(os.path.join(scratch, "app-state"), exist_ok=True)
        os.symlink("/etc/hosts", os.path.join(scratch, "app-state", "link"))
    elif line.startswith(b"exit "):
        os._exit(int(line[5:]))
    elif line.startswith(b"kill"):
        os.kill(os.getppid(), 9)
        # The signal can stop the runner late, so write nothing after it.
        time.sleep(600)
    elif line.startswith(b"sleep"):
        time.sleep(600)
    sys.stderr.buffer.write(b"err " + line)
    sys.stderr.buffer.flush()
    sys.stdout.buffer.write(line)
    sys.stdout.buffer.flush()
sys.exit(7)
"""


@pytest.fixture(autouse=True)
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner_pod, "POLL", 0.02)


@pytest.fixture
def starter(tmp_path: Path) -> Iterator[FakeStarter]:
    starter = FakeStarter(tmp_path / "pods")
    yield starter
    starter.close()


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    root = tmp_path / "shop"
    root.mkdir()
    (root / "agent.py").write_text(AGENT)
    return root


class Entry:
    """One entry of a toy shop test in a pod of the test pod starter."""

    def __init__(self, runner: PodRunner, shop: Path, env: dict[str, str] | None = None) -> None:
        self.runner = runner
        self.scratch = runner.scratch()
        self.proc = runner.start(
            [sys.executable, "agent.py", "stock", ""], shop, self.scratch, env or {}
        )
        assert self.proc.stdout is not None and self.proc.stderr is not None
        # The bridge reads the 2 output streams all the time, and this test does the same.
        self.errors = bytearray()
        self.log = threading.Thread(target=self._drain, args=(self.proc.stderr,), daemon=True)
        self.log.start()
        self.first = json.loads(self.proc.stdout.readline())

    def _drain(self, source: Any) -> None:
        for data in iter(lambda: os.read(source.fileno(), 65536), b""):
            self.errors.extend(data)

    def say(self, line: bytes) -> bytes:
        assert self.proc.stdout is not None and self.proc.stdin is not None
        self.proc.stdin.write(line)
        self.proc.stdin.flush()
        return self.proc.stdout.readline()

    def stop(self, grace: float = 5.0) -> None:
        self.runner.stop(self.proc, grace)


@pytest.fixture
def runner(starter: FakeStarter, shop: Path) -> Iterator[PodRunner]:
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        yield runner


def test_the_runner_text_uses_only_the_standard_library() -> None:
    compile(runner_pod.TEXT, "runner", "exec")
    assert "def send_files" in runner_pod.TEXT
    tree = ast.parse(Path(pod_entry.__file__).read_text())
    names = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        (node.module or "").split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    }
    assert names <= set(sys.stdlib_module_names)
    # Linux permits 131,072 bytes for one argument of a command.
    assert len(runner_pod.TEXT.encode("utf-8")) < 131072
    assert pod_entry.STOP == pod_stop.STOP_EXIT
    assert pod_entry.DATA == pod_frames.DATA


def test_the_entry_gets_the_start_object_and_the_streams_carry_each_byte(
    runner: PodRunner, starter: FakeStarter, shop: Path
) -> None:
    test = Entry(runner, shop, {"SHOP_MODE": "toy"})
    request = starter.requests[0]
    assert set(request) == {"runner", "address", "limits"}
    assert request["runner"] == runner_pod.TEXT
    assert set(request["address"]) == {"host", "port", "token"}
    assert len(request["address"]["token"]) >= 43
    assert request["limits"] == {"deadline": runner_pod.DEADLINE}
    pod = starter.pods["nookku-entry-00000001"]
    # The runner made the scratch folder of the entry in the scratch mount, for its own user.
    made = pod.folder / "scratch" / pod_entry.FOLDER
    assert stat.S_IMODE(made.stat().st_mode) == 0o700 and made.stat().st_uid == os.getuid()
    scratch = str(made)
    assert test.first["argv"] == ["agent.py", "stock", ""]
    assert Path(test.first["cwd"]) == (pod.folder / "project").resolve()
    env = test.first["env"]
    assert env["SHOP_MODE"] == "toy"
    assert env["HOME"] == env["TMPDIR"] == env["NOOKKU_TEST_DIR"] == scratch
    # The environment is the start object and the 3 scratch variables. Python can add its own.
    assert not [name for name in env if name.startswith("NOOKKU_RUNNER_")]
    line = bytes(n for n in range(256) if n != 10) + b"\r\n"
    assert test.say(line) == line
    large = b"m" * (3 * pod_frames.DATA) + b"\n"
    assert test.say(large) == large
    assert test.proc.poll() is None
    test.stop()
    test.log.join(5)
    assert bytes(test.errors) == b"err " + line + b"err " + large
    assert test.proc.returncode == 7
    assert test.proc.stdout is not None and test.proc.stdout.read() == b""
    record = runner.record
    assert record is not None and gate_trust.pod_record(record)
    assert record["uid"] == pod.created["metadata"]["uid"]
    assert record["image"] == IMAGE
    assert record["container_id"].startswith("containerd://")
    assert pod.deleted
    # A second stop call after a proven stop changes nothing.
    test.stop()
    assert runner.record == record
    assert runner.collect(test.scratch, shop.parent) == []


def test_each_entry_pod_gets_a_new_token(
    runner: PodRunner, starter: FakeStarter, shop: Path
) -> None:
    for _ in range(2):
        test = Entry(runner, shop)
        test.stop()
        runner.discard(test.scratch)
    one, two = (request["address"]["token"] for request in starter.requests)
    assert one != two
    assert all(pod.deleted for pod in starter.pods.values())


def test_the_project_copy_has_no_state_folder_no_git_folder_and_no_answer_key(
    starter: FakeStarter, shop: Path
) -> None:
    for name in (
        ".nookku/tests/t1/tap.jsonl",
        ".git/config",
        "keys/returns.json",
        "data/stock.json",
    ):
        (shop / name).parent.mkdir(parents=True, exist_ok=True)
        (shop / name).write_text(name)
    (shop / "apps").mkdir()
    os.link(shop / "keys/returns.json", shop / "apps/returns-copy.json")
    os.symlink("/etc/hosts", shop / "hosts")
    os.mkfifo(shop / "pipe")
    (shop / "run.sh").write_text("#!/bin/sh\n")
    (shop / "run.sh").chmod(0o755)
    with PodRunner(starter) as runner:
        runner.project(shop, ["keys"], ["keys"])
        test = Entry(runner, shop)
        test.stop()
    project = starter.pods["nookku-entry-00000001"].folder / "project"
    found = sorted(path.relative_to(project).as_posix() for path in project.rglob("*"))
    assert found == ["agent.py", "apps", "data", "data/stock.json", "hosts", "run.sh"]
    assert os.readlink(project / "hosts") == "/etc/hosts"
    assert (project / "data/stock.json").read_text() == "data/stock.json"
    assert os.access(project / "run.sh", os.X_OK)


def test_the_bridge_copies_the_files_of_the_entry_before_the_stop(
    runner: PodRunner, shop: Path, tmp_path: Path
) -> None:
    test = Entry(runner, shop)
    session = ".claude/projects/toy-shop/0b9d2a4e-6c1f-4e8a-9d3b-5f7a1c2e4b60.jsonl"
    for name in ("app-state/orders.jsonl", "app-state/events/2026.log", session, "notes.txt"):
        test.say(f"file {name}=from {name}\n".encode())
    to = tmp_path / "test-folder"
    to.mkdir()
    with pytest.raises(AccountError, match="proven stop"):
        runner.collect(test.scratch, to)
    test.stop()
    names = runner.collect(test.scratch, to)
    assert sorted(names) == sorted(["app-state/orders.jsonl", "app-state/events/2026.log", session])
    for name in names:
        assert (to / name).read_text() == f"from {name}"
    assert not (to / "notes.txt").exists()
    assert sorted(path.name for path in to.iterdir()) == [".claude", "app-state"]


def test_a_link_in_the_files_of_the_entry_gives_no_copy(
    runner: PodRunner, shop: Path, tmp_path: Path
) -> None:
    test = Entry(runner, shop)
    test.say(b"file app-state/orders.jsonl=1\n")
    test.say(b"link \n")
    to = tmp_path / "test-folder"
    to.mkdir()
    test.stop()
    # The stop is proven, and the copy fails.
    assert runner.record is not None
    with pytest.raises(AccountError, match="invalid entry file stream"):
        runner.collect(test.scratch, to)
    assert list(to.iterdir()) == []


def _stream(lines: list[tuple[dict[str, Any], bytes]], end: bool = True) -> str:
    """A change of the runner program: it sends this file stream, not the files of the entry."""
    data = b"".join(json.dumps(header).encode() + b"\n" + body for header, body in lines)
    data += b'{"end": true}\n' if end else b""
    return f"    link.write({data!r})\n    link.send(b'f')\n    return\n"


def _with_files(text: str, body: str) -> str:
    mark = "def files(link: Link, scratch: str) -> None:\n"
    assert mark in text
    return text.replace(mark, mark + body, 1)


@pytest.mark.parametrize(
    "lines",
    [
        [({"type": "file", "name": "app-state/../manifest.json", "size": 1}, b"x")],
        [({"type": "file", "name": "tap.jsonl", "size": 1}, b"x")],
        [({"type": "file", "name": "/etc/passwd", "size": 1}, b"x")],
        [({"type": "file", "name": "app-state/large.bin", "size": 64 * 1024**2 + 1}, b"")],
        [({"type": "link", "name": "app-state/orders.jsonl", "size": 0}, b"")],
        [({"type": "file", "name": "app-state/a", "size": 1}, b"x")] * 2,
    ],
    ids=["parent_part", "record_name", "absolute_name", "large_size", "link_type", "same_name"],
)
def test_a_file_with_a_bad_name_or_a_size_above_the_limit_gives_no_copy(
    lines: list[tuple[dict[str, Any], bytes]], starter: FakeStarter, shop: Path, tmp_path: Path
) -> None:
    good = ({"type": "file", "name": "app-state/orders.jsonl", "size": 2}, b"ok")
    starter.text = lambda text: _with_files(text, _stream([good, *lines]))
    to = tmp_path / "test-folder"
    to.mkdir()
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        test = Entry(runner, shop)
        test.stop()
        assert runner.record is not None
        with pytest.raises(AccountError, match="invalid entry file stream"):
            runner.collect(test.scratch, to)
    assert list(to.iterdir()) == []
    assert not (to.parent / "manifest.json").exists()


def test_a_file_stream_that_does_not_end_in_the_time_limit_gives_no_copy(
    starter: FakeStarter, shop: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner_pod, "COLLECT_LIMIT", 0.3)
    starter.text = lambda text: _with_files(text, "    return\n")
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        test = Entry(runner, shop)
        test.stop()
        assert runner.record is not None
        with pytest.raises(PodError, match="timed out"):
            runner.collect(test.scratch, tmp_path)


def test_a_file_frame_before_the_bridge_asks_closes_the_connection(
    starter: FakeStarter, shop: Path
) -> None:
    mark = '    kind, payload = link.read()\n    if kind != b"S":'
    starter.text = lambda text: text.replace(mark, "    link.send(b'F', b'x')\n" + mark, 1)
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        scratch = runner.scratch()
        proc = runner.start([sys.executable, "agent.py"], shop, scratch, {})
        assert proc.stdout is not None and proc.stdout.read() == b""
        with pytest.raises(subprocess.TimeoutExpired):
            proc.wait(timeout=5)
        runner.stop(proc, 0)
        # The runner ends with the code 3 after the bridge closed the connection.
        assert runner.record is not None


@pytest.mark.parametrize(
    ("frame", "about"),
    [
        ("link.sock.sendall(b'O' + struct.pack('!I', 2 * DATA))", "a frame above its limit"),
        ("link.send(b'z', b'')", "an unknown kind"),
        ("link.send(b'S', b'{}')", "a kind of the bridge"),
        ("link.send(b'X', b'{\"code\": 1000}')", "an exit object that is not valid"),
        ("link.send(b'o'); link.send(b'O', b'late')", "output after the end of the output"),
    ],
)
def test_a_frame_that_breaks_a_rule_closes_the_connection(
    frame: str, about: str, starter: FakeStarter, shop: Path
) -> None:
    mark = '    kind, payload = link.read()\n    if kind != b"S":'
    starter.text = lambda text: text.replace(mark, f"    {frame}\n" + mark, 1)
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        scratch = runner.scratch()
        proc = runner.start([sys.executable, "agent.py"], shop, scratch, {})
        assert proc.stdout is not None and proc.stdout.read() == b"", about
        assert proc.poll() is None
        runner.stop(proc, 0)
        assert runner.record is not None


def test_a_closed_connection_is_the_end_of_the_entry_and_the_stop_is_not_proven(
    runner: PodRunner, shop: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner_pod, "STOP_LIMIT", 0.3)
    test = Entry(runner, shop)
    # The entry stops its runner with a signal: the container ends with another exit code.
    assert test.say(b"kill\n") == b""
    with pytest.raises(subprocess.TimeoutExpired):
        test.proc.wait(timeout=5)
    with pytest.raises(PodNotStopped, match=pod_stop.NOT_STOP_EXIT):
        test.stop()
    assert runner.record is None
    # A second stop call does not give a proof.
    with pytest.raises(PodNotStopped, match="no stop proof"):
        test.stop()
    with pytest.raises(PodError, match="no proven stop"):
        runner.scratch()
    with pytest.raises(PodError, match="proven stop"):
        runner.collect(test.scratch, shop.parent)


def test_an_entry_that_does_not_stop_gets_the_stop_of_its_container(
    runner: PodRunner, shop: Path
) -> None:
    test = Entry(runner, shop)
    assert test.proc.stdin is not None
    test.proc.stdin.write(b"sleep\n")
    started = time.monotonic()
    test.stop(grace=0.2)
    assert time.monotonic() - started < 30
    # The runner stops the entry before the file copy. Its exit can come before the stop.
    assert test.proc.returncode in (None, -signal.SIGKILL)
    assert runner.record is not None


def _other_uid(pod: dict[str, Any]) -> None:
    pod["metadata"]["uid"] = "00000000-0000-4000-8000-000000000000"


def _restarted(pod: dict[str, Any]) -> None:
    pod["status"]["containerStatuses"][0]["restartCount"] = 1


def _ephemeral(pod: dict[str, Any]) -> None:
    pod["spec"]["ephemeralContainers"] = [{"name": "debug"}]


def _other_container(pod: dict[str, Any]) -> None:
    state = pod["status"]["containerStatuses"][0]["state"]
    if "terminated" in state:
        pod["status"]["containerStatuses"][0]["containerID"] = "containerd://" + "0" * 64


def _no_image(pod: dict[str, Any]) -> None:
    pod["status"]["containerStatuses"][0].pop("imageID", None)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (_other_uid, pod_stop.OTHER_POD),
        (_restarted, pod_stop.RESTARTED),
        (_ephemeral, pod_stop.EPHEMERAL),
        (_other_container, pod_stop.OTHER_CONTAINER),
        (_no_image, "no image ID"),
    ],
)
def test_a_stop_that_the_proof_refuses_is_not_a_stop(
    change: Any,
    reason: str,
    starter: FakeStarter,
    shop: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner_pod, "STOP_LIMIT", 0.3)
    with pytest.raises(PodNotStopped, match=reason), PodRunner(starter) as runner:
        runner.project(shop, [], [])
        test = Entry(runner, shop)
        starter.change = change
        try:
            test.stop()
        finally:
            assert runner.record is None
            # The bridge deletes a pod with no proven stop, and the runner starts no later test.
            assert starter.pods["nookku-entry-00000001"].deleted
            with pytest.raises(PodError, match="no proven stop"):
                runner.check_idle()


def test_a_runner_with_another_exit_code_gives_no_proof(
    starter: FakeStarter, shop: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner_pod, "STOP_LIMIT", 0.3)
    starter.text = lambda text: text.replace("STOP = 3\n", "STOP = 255\n", 1)
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        test = Entry(runner, shop)
        with pytest.raises(PodNotStopped, match=pod_stop.NOT_STOP_EXIT):
            test.stop()


def test_a_read_that_fails_gives_no_proof(
    runner: PodRunner, starter: FakeStarter, shop: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner_pod, "STOP_LIMIT", 0.3)
    test = Entry(runner, shop)
    starter.fail.add("read")
    with pytest.raises(PodNotStopped, match="the pod starter cannot read the entry pod"):
        test.stop()


def test_the_stop_is_proven_when_the_delete_fails(
    runner: PodRunner, starter: FakeStarter, shop: Path
) -> None:
    test = Entry(runner, shop)
    starter.fail.add("delete")
    test.stop()
    assert runner.record is not None
    # The bridge writes the failed delete to bridge.log of the test.
    assert runner.delete_error is not None and "cannot delete the entry pod" in runner.delete_error
    starter.fail.clear()
    runner.collect(test.scratch, shop.parent)
    runner.scratch()
    assert runner.delete_error is None


def test_an_error_of_the_pod_starter_that_is_not_an_os_error_does_not_skip_the_delete(
    runner: PodRunner, starter: FakeStarter, shop: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(pod: dict[str, Any]) -> None:
        raise RuntimeError("the toy client has a defect")

    monkeypatch.setattr(runner_pod, "STOP_LIMIT", 0.2)
    test = Entry(runner, shop)
    starter.change = broken
    with pytest.raises(PodNotStopped, match="cannot read the entry pod"):
        test.stop(grace=0)
    assert starter.pods["nookku-entry-00000001"].deleted
    with pytest.raises(PodError, match="no proven stop"):
        runner.scratch()


def test_a_create_answer_with_no_pod_name_deletes_the_pod_of_the_request(
    starter: FakeStarter, shop: Path
) -> None:
    def no_name(pod: dict[str, Any]) -> None:
        del pod["metadata"]["name"]

    starter.admit = no_name
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        scratch = runner.scratch()
        with pytest.raises(PodError, match="not the pod of the request"):
            runner.start([sys.executable, "agent.py"], shop, scratch, {})
        assert starter.pods["nookku-entry-00000001"].deleted


def test_a_failed_move_leaves_no_part_of_the_entry_files_in_the_test_folder(
    runner: PodRunner, shop: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    test = Entry(runner, shop)
    test.say(b"file app-state/orders.jsonl=mug\n")
    test.stop()
    to = tmp_path / "test-folder"
    to.mkdir()

    def part(source: str, target: str) -> None:
        # A move to another file system copies, and the copy can stop after a part.
        Path(target).mkdir()
        (Path(target) / "orders.jsonl").write_text("m")
        raise OSError("no space left on device")

    monkeypatch.setattr(runner_pod.shutil, "move", part)
    with pytest.raises(PodError, match="cannot finish the entry file copy"):
        runner.collect(test.scratch, to)
    assert list(to.iterdir()) == []


def _pair() -> tuple[runner_pod._Link, socket.socket]:
    ours, peer = socket.socketpair()
    for sock in (ours, peer):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    return runner_pod._Link(ours), peer


def test_a_frame_has_one_time_limit_for_a_runner_that_reads_slowly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner_pod, "SEND_LIMIT", 0.5)
    link, peer = _pair()
    done = threading.Event()

    def slow() -> None:
        # Each read takes bytes, so a limit for each send call does not end.
        with contextlib.suppress(OSError):
            while not done.wait(0.02) and peer.recv(1):
                pass

    reader = threading.Thread(target=slow, daemon=True)
    reader.start()
    started = time.monotonic()
    with pytest.raises(OSError):
        link.send(b"I", b"m" * pod_frames.DATA)
    assert 0.4 < time.monotonic() - started < 5
    # A part of the frame is on the connection, so the bridge closed it.
    assert link.sock.fileno() == -1
    done.set()
    peer.close()
    reader.join(5)


def test_the_stop_does_not_wait_for_a_frame_that_the_runner_does_not_take(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner_pod, "STOP_SEND", 0.3)
    link, peer = _pair()
    errors: list[BaseException] = []

    def blocked() -> None:
        try:
            link.send(b"I", b"m" * pod_frames.DATA)
        except OSError as error:
            errors.append(error)

    sender = threading.Thread(target=blocked, daemon=True)
    sender.start()
    time.sleep(0.2)
    assert sender.is_alive()
    # The time limit of a frame includes the wait for the frame before it.
    started = time.monotonic()
    with pytest.raises(OSError):
        link.send(b"i", limit=runner_pod.STOP_SEND)
    assert time.monotonic() - started < 5
    sender.join(5)
    assert not sender.is_alive() and len(errors) == 1
    peer.close()
    # The stop does not wait for the frame of another thread: it closes the connection.
    link, peer = _pair()
    sender = threading.Thread(target=blocked, daemon=True)
    sender.start()
    time.sleep(0.2)
    started = time.monotonic()
    link.quit()
    assert time.monotonic() - started < 2
    sender.join(5)
    assert not sender.is_alive() and len(errors) == 2
    peer.close()


def test_a_stop_tells_a_runner_that_reads_to_stop() -> None:
    link, peer = _pair()
    link.quit()
    assert peer.recv(16) == pod_frames.frame(b"Q")
    assert peer.recv(16) == b""
    peer.close()


def test_process_1_stops_each_other_process_before_the_file_copy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[tuple[int, int]] = []
    reaped: list[tuple[int, int]] = []

    def kill(pid: int, number: int) -> None:
        sent.append((pid, number))
        if len(sent) == 3:
            raise ProcessLookupError

    def reap(pid: int, options: int) -> tuple[int, int]:
        reaped.append((pid, options))
        return (4242, 9) if len(reaped) == 1 else (0, 0)

    entry = subprocess.Popen([sys.executable, "-c", "pass"])
    entry.wait()
    pod_entry.quiet(entry, True, kill, reap)
    assert sent == [(-1, signal.SIGKILL)] * 3
    assert reaped[0] == (-1, os.WNOHANG) and len(reaped) == 3
    # A process that does not end gives an error, and the runner then sends no file.
    monkeypatch.setattr(pod_entry, "QUIET", 0.2)
    with pytest.raises(TimeoutError):
        pod_entry.quiet(None, True, lambda pid, number: None, lambda pid, options: (0, 0))
    # Only process 1 of a container sends a signal to each process.
    with pytest.raises(RuntimeError):
        pod_entry.quiet(None, True)


def test_a_runner_that_is_not_process_1_stops_only_the_entry() -> None:
    entry = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    pod_entry.quiet(entry, False)
    assert entry.returncode == -signal.SIGKILL


def _hello(address: dict[str, Any], payload: bytes) -> socket.socket:
    sock = socket.create_connection((address["host"], address["port"]), timeout=5)
    sock.sendall(pod_frames.frame(b"H", payload))
    return sock


def test_a_connection_with_a_wrong_token_gets_no_byte_and_no_role(
    starter: FakeStarter, shop: Path
) -> None:
    socks: list[socket.socket] = []

    def before(address: dict[str, Any]) -> None:
        socks.append(_hello(address, pod_frames.hello("project", "toy-shop-token-1")))
        socks.append(_hello(address, pod_frames.hello("entry", address["token"])))
        socks.append(_hello(address, b"GET / HTTP/1.1"))

    starter.before = before
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        test = Entry(runner, shop)
        # The 3 connections came before the runner. The bridge closed each one and sent nothing.
        for sock in socks:
            assert sock.recv(1) == b""
        assert test.say(b"stock\n") == b"stock\n"
        # The entry can read the token. A second connection with the token gets no role.
        address = starter.requests[0]["address"]
        late = _hello(address, pod_frames.hello("entry", address["token"]))
        late.settimeout(0.3)
        with pytest.raises(TimeoutError):
            late.recv(1)
        assert test.say(b"mug\n") == b"mug\n"
        test.stop()
        assert runner.record is not None
        late.close()


def test_a_connection_with_no_hello_does_not_stop_the_start(
    starter: FakeStarter, shop: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner_pod, "HELLO_WAIT", 0.2)
    socks: list[socket.socket] = []

    def before(address: dict[str, Any]) -> None:
        socks.append(socket.create_connection((address["host"], address["port"]), timeout=5))

    starter.before = before
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        test = Entry(runner, shop)
        assert socks[0].recv(1) == b""
        test.stop()
        assert runner.record is not None


def test_a_hello_that_comes_1_byte_at_a_time_ends_at_the_time_limit(
    starter: FakeStarter, shop: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner_pod, "HELLO_WAIT", 0.3)
    closed: list[float] = []

    def slow(address: dict[str, Any]) -> None:
        sock = socket.create_connection((address["host"], address["port"]), timeout=5)
        started = time.monotonic()
        try:
            for byte in pod_frames.frame(b"H", pod_frames.hello("project", address["token"])):
                sock.sendall(bytes([byte]))
                time.sleep(0.05)
        except OSError:
            closed.append(time.monotonic() - started)

    starter.before = lambda address: threading.Thread(target=slow, args=(address,)).start()
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        test = Entry(runner, shop)
        test.stop()
        assert runner.record is not None
    deadline = time.monotonic() + 5
    while not closed and time.monotonic() < deadline:
        time.sleep(0.05)
    # Each byte came in time, but the hello did not come in the limit.
    assert closed and closed[0] < 3


def test_the_runner_stops_at_the_input_limit_of_an_entry_that_does_not_read(
    starter: FakeStarter, shop: Path
) -> None:
    starter.text = lambda text: text.replace("INPUT = 16 * 1024**2\n", "INPUT = 300000\n", 1)
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        test = Entry(runner, shop)
        assert test.proc.stdin is not None and test.proc.stdout is not None
        test.proc.stdin.write(b"sleep\n")
        # The entry reads no more input. The runner holds the bytes up to its limit.
        with contextlib.suppress(OSError):
            for _ in range(40):
                test.proc.stdin.write(b"m" * 100000)
                time.sleep(0.01)
        assert test.proc.stdout.read() == b""
        test.stop()
        # The runner ended with the code 3, so the stop has its proof.
        assert runner.record is not None


def test_a_runner_that_does_not_connect_in_the_time_limit_fails_the_start(
    starter: FakeStarter, shop: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner_pod, "START_LIMIT", 0.5)
    monkeypatch.setattr(runner_pod, "STOP_LIMIT", 0.3)
    starter.text = lambda text: "import time\ntime.sleep(600)\n"
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        scratch = runner.scratch()
        with pytest.raises(PodError, match="did not connect with the role project") as error:
            runner.start([sys.executable, "agent.py"], shop, scratch, {})
        # The pod did not run its runner, so the bridge cannot prove its stop.
        assert "the stop of the entry pod is not proven" in str(error.value)
        assert starter.pods["nookku-entry-00000001"].deleted
        with pytest.raises(PodError, match="no proven stop"):
            runner.check_idle()


def test_a_pod_with_no_running_entry_container_fails_the_start(
    starter: FakeStarter, shop: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner_pod, "SEEN_LIMIT", 0.3)
    monkeypatch.setattr(runner_pod, "STOP_LIMIT", 0.3)

    def waiting(pod: dict[str, Any]) -> None:
        status = pod["status"]["containerStatuses"][0]
        if "running" in status["state"]:
            status["state"] = {"waiting": {"reason": "ContainerCreating"}}

    starter.change = waiting
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        scratch = runner.scratch()
        with pytest.raises(PodError, match="did not show a running entry container"):
            runner.start([sys.executable, "agent.py"], shop, scratch, {})


def test_a_pod_that_an_admission_step_changed_fails_the_start(
    starter: FakeStarter, shop: Path
) -> None:
    def sidecar(pod: dict[str, Any]) -> None:
        pod["spec"]["containers"].append({"name": "proxy", "image": "registry.example/proxy:1"})

    starter.admit = sidecar
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        scratch = runner.scratch()
        with pytest.raises(PodError, match=r"not the pod of the request: .*spec\.containers"):
            runner.start([sys.executable, "agent.py"], shop, scratch, {})
        assert starter.pods["nookku-entry-00000001"].deleted
        runner.stop_all()
        runner.discard(scratch)
        with pytest.raises(PodError, match="no proven stop"):
            runner.scratch()


def test_a_pod_starter_that_cannot_create_the_pod_fails_the_start(
    runner: PodRunner, starter: FakeStarter, shop: Path
) -> None:
    starter.fail.add("create")
    scratch = runner.scratch()
    with pytest.raises(PodError, match="the pod starter cannot create the entry pod"):
        runner.start([sys.executable, "agent.py"], shop, scratch, {})
    assert starter.pods == {}
    # The request can have made a pod that the bridge cannot name.
    with pytest.raises(PodError, match="no proven stop"):
        runner.check_idle()


@pytest.mark.parametrize(
    ("argv", "env"),
    [
        ([], {}),
        (["agent\0.py"], {}),
        (["agent.py"], {"SHOP=MODE": "1"}),
        (["agent.py"], {"A": "\0"}),
    ],
)
def test_a_start_object_that_breaks_a_rule_starts_no_pod(
    argv: list[str], env: dict[str, str], runner: PodRunner, starter: FakeStarter, shop: Path
) -> None:
    scratch = runner.scratch()
    with pytest.raises(PodError, match="invalid entry start object"):
        runner.start(argv, shop, scratch, env)
    with pytest.raises(PodError, match="invalid entry start object"):
        runner.start(["agent.py"], shop.parent, scratch, {})
    assert starter.requests == []


def test_a_command_that_cannot_start_gives_the_text_of_the_system(
    runner: PodRunner, shop: Path
) -> None:
    scratch = runner.scratch()
    proc = runner.start(
        ["/nonexistent/toy-shop-agent"], shop, scratch, {"SHOP_KEY": "secret-value"}
    )
    assert proc.wait(timeout=10) == 1
    assert proc.stderr is not None
    text = proc.stderr.read()
    assert text.startswith(b"cannot start the command: ")
    assert b"secret-value" not in text
    runner.stop(proc, 0)
    assert runner.record is not None


def test_the_runner_stops_when_the_bridge_closes_the_listener(
    starter: FakeStarter, shop: Path
) -> None:
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        test = Entry(runner, shop)
        assert test.say(b"stock\n") == b"stock\n"
    # The end of the run stops a pod that a test left, and deletes it.
    pod = starter.pods["nookku-entry-00000001"]
    assert pod.deleted and pod.entry is not None and pod.entry.returncode == 3


def test_the_runner_needs_a_start_and_a_project_folder(starter: FakeStarter, shop: Path) -> None:
    runner = PodRunner(starter)
    with pytest.raises(PodError, match="start the pod runner"):
        runner.scratch()
    with runner:
        scratch = runner.scratch()
        with pytest.raises(PodError, match="give the project folder"):
            runner.start([sys.executable, "agent.py"], shop, scratch, {})
        with pytest.raises(PodError, match="use the scratch folder"):
            runner.start([sys.executable, "agent.py"], shop, Path("/tmp"), {})


def test_a_listener_address_that_the_host_does_not_have_fails_the_runner(tmp_path: Path) -> None:
    starter = FakeStarter(tmp_path)
    starter.host = "192.0.2.1"
    with pytest.raises(PodError, match="cannot listen"), PodRunner(starter):
        pass


def test_threads_of_an_ended_test_do_not_stay(runner: PodRunner, shop: Path) -> None:
    before = threading.active_count()
    test = Entry(runner, shop)
    test.stop()
    deadline = time.monotonic() + 5
    while threading.active_count() > before and time.monotonic() < deadline:
        time.sleep(0.05)
    assert threading.active_count() <= before
