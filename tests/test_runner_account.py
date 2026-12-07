"""Check the second-account runner without using sudo."""

import io
import json
import os
import signal
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from nookku import entry_probe as probe
from nookku import runner_account as account


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def read(self) -> float:
        return self.now

    def wait(self, seconds: float) -> None:
        self.now += seconds


def test_exit_zero_then_two_empty_scans_proves_the_stop() -> None:
    events = []
    account._prove_stop(lambda _: events.append("kill") or 0, lambda _: events.append("scan") or [])
    assert events == ["kill", "scan", "scan"]


@pytest.mark.parametrize("code", [-signal.SIGKILL, 128 + signal.SIGKILL, 1, None])
def test_empty_scans_do_not_prove_the_stop_after_a_bad_kill(code: int | None) -> None:
    clock = Clock()
    scans = []

    def scan(_: float) -> list[int]:
        scans.append(clock.now)
        return []

    with pytest.raises(account.NotStopped, match=r"not stopped.*\[\]") as error:
        account._prove_stop(lambda _: code, scan, clock=clock.read, sleep=clock.wait)
    assert error.value.pids == []
    assert len(scans) > 2 and clock.now == 10.0


@pytest.mark.parametrize("round_scans", [([784],), ([], [784])])
def test_a_live_process_in_either_scan_needs_a_new_round(
    round_scans: tuple[list[int], ...],
) -> None:
    clock = Clock()
    scans = iter([*round_scans, [], []])
    events = []

    def scan(_: float) -> list[int]:
        events.append("scan")
        return next(scans)

    account._prove_stop(
        lambda _: events.append("kill") or 0,
        scan,
        clock=clock.read,
        sleep=clock.wait,
    )
    assert events == ["kill", *["scan"] * len(round_scans), "kill", "scan", "scan"]


def test_the_limit_reports_the_pids_even_when_no_kill_proves_a_stop() -> None:
    clock = Clock()
    waits = []

    def kill(wait: float) -> None:
        waits.append(wait)
        clock.wait(wait)
        return None

    with pytest.raises(account.NotStopped, match=r"\[784\]") as error:
        account._prove_stop(kill, lambda _: [784], clock=clock.read, sleep=clock.wait)
    assert error.value.pids == [784]
    assert clock.now == 10.0 and len(waits) > 1


def test_exit_zero_at_the_limit_is_too_late() -> None:
    clock = Clock()

    def kill(_: float) -> int:
        clock.now = 10.0
        return 0

    with pytest.raises(account.NotStopped):
        account._prove_stop(kill, lambda *_: [], clock=clock.read, sleep=clock.wait)


@pytest.mark.parametrize("prctl_status", [0, -1])
def test_kill_disables_dumping_before_signaling(
    monkeypatch: pytest.MonkeyPatch,
    prctl_status: int,
) -> None:
    calls = []

    def prctl(*args: int) -> int:
        calls.append(args)
        return prctl_status

    with monkeypatch.context() as patch:
        patch.setitem(
            sys.modules, "ctypes", SimpleNamespace(CDLL=lambda _: SimpleNamespace(prctl=prctl))
        )
        patch.setattr(os, "kill", lambda *args: calls.append(args))
        if prctl_status:
            with pytest.raises(SystemExit) as error:
                exec(account.KILL, {})
            assert error.value.code == 1
        else:
            exec(account.KILL, {})
    assert calls[0] == (4, 0, 0, 0, 0)
    assert calls[1:] == ([] if prctl_status else [(-1, signal.SIGKILL)])


def _status(path: Path, uids: str, state: str = "S", threads: int = 1) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"Name:\tshop: stock\nState:\t{state} (shop)\nUid:\t{uids}\nThreads:\t{threads}\n"
    )


def test_proc_reads_all_four_uids_and_checks_a_zombie_leaders_threads(tmp_path: Path) -> None:
    _status(tmp_path / "1/status", "0 0 0 0")
    for index in range(4):
        ids = ["1"] * 4
        ids[index] = "784"
        _status(tmp_path / str(12 + index) / "status", " ".join(ids))
    _status(tmp_path / "16/status", "784 784 784 784", "Z")
    _status(tmp_path / "17/status", "784 784 784 784", "Z", 2)
    _status(tmp_path / "17/task/18/status", "784 784 784 784")
    _status(tmp_path / "19/status", "784 784 784 784", "Z", 2)
    _status(tmp_path / "19/task/20/status", "784 784 784 784", "Z")
    _status(tmp_path / "21/status", "784 784 784 784", "Z", 2)
    _status(tmp_path / "22/status", "1 1 1 1", threads=2)
    _status(tmp_path / "22/task/23/status", "1 1 1 784")
    (tmp_path / "24").mkdir()  # It exited after the directory scan.
    assert account.scan_processes(tmp_path, 784) == [12, 13, 14, 15, 17, 21, 22]


@pytest.mark.parametrize("failure", [FileNotFoundError, PermissionError])
def test_proc_refuses_when_pid_one_is_hidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: type[OSError]
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> str:
        raise failure

    monkeypatch.setattr(Path, "read_text", refuse)
    with pytest.raises(account.AccountError, match="/proc/1/status"):
        account.scan_processes(tmp_path, 784)


def test_proc_refuses_a_status_missing_a_uid(tmp_path: Path) -> None:
    _status(tmp_path / "1/status", "0 0 0 0")
    _status(tmp_path / "17/status", "0 784 0")
    with pytest.raises(account.AccountError, match="cannot read the process list"):
        account.scan_processes(tmp_path, 784)


@pytest.mark.parametrize("scope", [None, "0", "bad"])
def test_ptrace_refuses_a_missing_zero_or_invalid_setting(
    tmp_path: Path,
    scope: str | None,
) -> None:
    if scope is not None:
        path = tmp_path / "sys/kernel/yama/ptrace_scope"
        path.parent.mkdir(parents=True)
        path.write_text(scope)
    with pytest.raises(account.AccountError, match="nonzero ptrace_scope"):
        account._check_ptrace(tmp_path)


def test_ptrace_refuses_an_unreadable_setting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> str:
        raise PermissionError

    monkeypatch.setattr(Path, "read_text", refuse)
    with pytest.raises(account.AccountError, match="nonzero ptrace_scope"):
        account._check_ptrace(tmp_path)


@pytest.fixture
def runner(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> account.AccountRunner:
    with monkeypatch.context() as patch:
        patch.setattr(sys, "platform", "linux")
        patch.setattr(
            account.pwd,
            "getpwnam",
            lambda _: SimpleNamespace(pw_name="shop", pw_uid=784),
        )
        runner = account.AccountRunner("shop")
    monkeypatch.setattr(account.pwd, "getpwuid", lambda _: SimpleNamespace(pw_dir=str(tmp_path)))
    return runner


@pytest.mark.parametrize("uid", [None, 0, -1])
def test_account_refusals(monkeypatch: pytest.MonkeyPatch, uid: int | None) -> None:
    def user(_: str) -> SimpleNamespace:
        if uid is None:
            raise KeyError
        return SimpleNamespace(pw_name="shop", pw_uid=os.getuid() if uid == -1 else uid)

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(account.pwd, "getpwnam", user)
    with pytest.raises(account.AccountError, match=r"does not exist|other than root"):
        account.AccountRunner("shop")


def test_the_lock_refuses_a_second_runner(runner: account.AccountRunner) -> None:
    with runner, pytest.raises(account.AccountError, match="already holds"), runner:
        pytest.fail("the runner acquired its lock twice")


def test_the_lock_refuses_a_second_gate(
    runner: account.AccountRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(sys, "platform", "linux")
        patch.setattr(
            account.pwd,
            "getpwnam",
            lambda _: SimpleNamespace(pw_name="shop", pw_uid=784),
        )
        second = account.AccountRunner("shop")
    with runner, pytest.raises(account.AccountError, match="another run holds"), second:
        pytest.fail("two runners acquired the same lock")


def _preflight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, nnp: str = "0", sudo: bool = True
) -> None:
    path = tmp_path / "sys/kernel/yama/ptrace_scope"
    path.parent.mkdir(parents=True)
    path.write_text("1")
    own = tmp_path / "self/status"
    own.parent.mkdir()
    own.write_text(f"NoNewPrivs: {nnp}\n")
    monkeypatch.setattr(account, "PROC", tmp_path)
    monkeypatch.setattr(account.os, "access", lambda *_: sudo)


@pytest.mark.parametrize(("nnp", "sudo"), [("1", True), ("0", False), ("unknown", True)])
def test_idle_refuses_when_sudo_cannot_start(
    runner: account.AccountRunner,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    nnp: str,
    sudo: bool,
) -> None:
    _preflight(tmp_path, monkeypatch, nnp=nnp, sudo=sudo)
    with runner, pytest.raises(account.AccountError, match="needs sudo"):
        runner.check_idle()


def test_idle_refuses_a_process_before_any_sudo(
    runner: account.AccountRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _preflight(tmp_path, monkeypatch)
    _status(tmp_path / "1/status", "0 0 0 0")
    _status(tmp_path / "17/status", "784 784 784 784")
    monkeypatch.setattr(runner, "_spawn", lambda *_: pytest.fail("started sudo"))
    with runner, pytest.raises(account.AccountError, match=r"live process IDs \[17\]"):
        runner.check_idle()


@pytest.mark.parametrize(
    ("tool", "code", "output", "want"),
    [
        ("cron", 0, "@daily /bin/true", "jobs"),
        ("cron", 1, "no crontab for shop", "clear"),
        (
            "cron",
            1,
            "You (shop) are not allowed to use this program (crontab)\n"
            "See crontab(1) for more information",
            "clear",
        ),
        ("cron", 1, "Permission denied", "unknown"),
        ("at", 0, "1 Sat Dec 12 00:00:00 2026 a shop", "jobs"),
        ("at", 0, "", "clear"),
        ("at", 1, "You do not have permission to use atq.", "clear"),
        ("at", 1, "Permission denied", "unknown"),
    ],
)
def test_scheduler_output(tool: str, code: int, output: str, want: str) -> None:
    assert probe.job_state(tool, "shop", code, output) == want


@pytest.mark.parametrize(
    ("code", "out", "want"),
    [
        (0, "Linger=yes", "jobs"),
        (0, "Linger=no", "clear"),
        (1, "Failed to get user: User ID 784 is not logged in or lingering", "clear"),
        (1, "Failed to connect to bus", "unknown"),
        (0, "", "unknown"),
    ],
)
def test_linger_output(code: int, out: str, want: str) -> None:
    assert probe.linger_state(784, code, out) == want


@pytest.mark.parametrize(
    ("operation", "reason", "match"),
    [
        ("jobs", b"cron-jobs", "has a cron job"),
        ("jobs", b"at-jobs", "has an at job"),
        ("jobs", b"linger-jobs", "has linger"),
        ("jobs", b"cron-unknown", "cannot check cron"),
        ("jobs", b"at-unknown", "cannot check at"),
        ("jobs", b"linger-unknown", "cannot check linger"),
        ("rights", b"sudo-rights", "can use sudo"),
        ("rights", b"sudo-unknown", r"cannot check.*sudo"),
        ("rights", b"docker-rights", "can write the Docker socket"),
    ],
)
def test_idle_refuses_jobs_or_unclear_results(
    runner: account.AccountRunner,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    reason: bytes,
    match: str,
) -> None:
    _preflight(tmp_path, monkeypatch)
    monkeypatch.setattr(runner, "_scan", lambda *_: [])
    monkeypatch.setattr(runner, "_kill", lambda _: 0)
    monkeypatch.setattr(runner, "_probe", lambda action, *_: reason if operation == action else b"")
    with runner, pytest.raises(account.AccountError, match=match):
        runner.check_idle()
    assert not runner._stopped


@pytest.mark.parametrize(
    ("response", "match"),
    [
        (b'["read", "/shop"]', "cannot read"),
        (b'["write", "/shop"]', "can write"),
        (b'["private", "/shop"]', "can read"),
        (b"bad response", "no clear answer"),
    ],
)
def test_path_refusals(
    runner: account.AccountRunner, monkeypatch: pytest.MonkeyPatch, response: bytes, match: str
) -> None:
    monkeypatch.setattr(runner, "_probe", lambda *_: response)
    with pytest.raises(account.AccountError, match=match):
        runner.check_paths()


def test_the_probe_checks_the_target_of_a_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "stock"
    target.write_text("mug")
    link = tmp_path / "shelf"
    link.symlink_to(target)
    monkeypatch.setattr(os, "getuid", lambda: os.geteuid() + 1)
    monkeypatch.setattr(
        os, "access", lambda path, mode: path == target.resolve() and mode == os.W_OK
    )
    assert probe._path_error("write", link) == ("write", str(target.resolve()))


def test_start_and_collect_require_a_proven_stop(
    runner: account.AccountRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "_spawn", lambda *_: pytest.fail("started sudo"))
    with runner:
        with pytest.raises(account.AccountError, match="proven stop"):
            runner.start(["/bin/true"], tmp_path, tmp_path, {})
        with pytest.raises(account.AccountError, match="proven stop"):
            runner.collect(tmp_path, tmp_path)


def test_sudo_uses_isolated_python_clean_env_and_devnull(
    runner: account.AccountRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    def spawn(argv: list[str], **settings: object) -> None:
        assert argv == [
            "/usr/bin/sudo",
            "-n",
            "-u",
            "shop",
            "--",
            "/usr/bin/python3",
            "-I",
            "-S",
            "-c",
            "print('ready')",
            "toy",
        ]
        assert settings == {
            "cwd": "/",
            "env": {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C"},
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "close_fds": True,
            "start_new_session": True,
        }

    monkeypatch.setattr(subprocess, "Popen", spawn)
    runner._spawn("print('ready')", "toy")


def test_boot_reads_only_the_start_object_and_passes_no_other_variables(tmp_path: Path) -> None:
    entry = "import os, sys; print(os.environb[b'SHOP_KEY']); print(sys.stdin.buffer.read())"
    env = {"SHOP_KEY": "toy-token", "LC_ALL": "C.UTF-8"}
    start = account._packet([sys.executable, "-I", "-S", "-c", entry], tmp_path, env)
    command = [sys.executable, "-I", "-S", "-c", account.BOOT]
    assert all("toy-token" not in arg for arg in command)
    child = subprocess.run(
        command,
        input=start + b"first request\n",
        capture_output=True,
        check=True,
    )
    assert child.stdout == b"b'toy-token'\nb'first request\\n'\n"
    assert not child.stderr


def test_boot_errors_do_not_include_credentials(tmp_path: Path) -> None:
    start = account._packet(["/no/toy-shop"], tmp_path, {"SHOP_KEY": "toy-token"})
    child = subprocess.run(
        [sys.executable, "-I", "-S", "-c", account.BOOT], input=start, capture_output=True
    )
    assert child.returncode == 1
    assert child.stdout == child.stderr == b""
    with pytest.raises(account.AccountError) as error:
        account._packet(["/no/toy-shop"], tmp_path, {"SHOP_KEY": "toy-token\0bad"})
    assert "toy-token" not in str(error.value)


END = b'{"end":true}\n'


def _file(name: str = "app-state/stock", data: bytes = b"mug", size: int | None = None) -> bytes:
    header = {"type": "file", "name": name, "size": len(data) if size is None else size}
    return json.dumps(header).encode() + b"\n" + data


@pytest.mark.parametrize(
    "invalid",
    [
        _file("app-state/../outside") + END,
        _file("app-state//stock") + END,
        _file("app-state/sto\0ck") + END,
        _file("/app-state/stock") + END,
        _file(".claude/settings.json") + END,
        _file() + _file() + END,
        b'{"type":"link","name":"app-state/stock","size":0}\n' + END,
        _file(size=64 * 1024**2 + 1),
        _file(size=20),
        _file(),
        END + b"x",
        b'{"end":1}\n',
        _file("app-state/" + "stock/" * 32 + "mug") + END,
    ],
)
def test_collect_refuses_a_bad_stream(tmp_path: Path, invalid: bytes) -> None:
    with pytest.raises(account.AccountError, match="invalid entry file stream"):
        account._read_files(io.BytesIO(invalid), tmp_path)


def test_collect_refuses_total_or_file_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stream = _file() + _file("app-state/orders") + END
    monkeypatch.setattr(probe, "TOTAL_BYTES", 5)
    with pytest.raises(account.AccountError, match="invalid entry file stream"):
        account._read_files(io.BytesIO(stream), tmp_path / "total")
    monkeypatch.setattr(probe, "TOTAL_BYTES", 10)
    monkeypatch.setattr(probe, "FILE_COUNT", 1)
    with pytest.raises(account.AccountError, match="invalid entry file stream"):
        account._read_files(io.BytesIO(stream), tmp_path / "count")


@pytest.mark.parametrize("kind", ["link", "hardlink", "fifo", "root-link"])
def test_sender_refuses_links_and_special_files(tmp_path: Path, kind: str) -> None:
    state = tmp_path / "app-state"
    outside = tmp_path / "other"
    outside.mkdir()
    stock = outside / "stock"
    stock.write_bytes(b"mug")
    if kind == "root-link":
        state.symlink_to(outside)
    else:
        state.mkdir()
        item = state / "stock"
        if kind == "link":
            item.symlink_to(stock)
        elif kind == "hardlink":
            item.hardlink_to(stock)
        else:
            os.mkfifo(item)
    with pytest.raises(ValueError):
        probe.send_files(tmp_path, io.BytesIO())


def test_sender_and_reader_copy_only_test_files_and_keep_the_bytes(tmp_path: Path) -> None:
    scratch = tmp_path / "scratch"
    result = tmp_path / "result"
    files = {
        "app-state/stock": b"mug\x00\xff\n",
        ".claude/projects/toy/shop.jsonl": b"first session\n",
        ".codex/sessions/2026/12/07/rollout-shop.jsonl": b"second session\r\n",
    }
    for name, data in {
        **files,
        ".claude/settings.json": b"omit",
        ".claude/projects/shop/key": b"omit",
    }.items():
        path = scratch / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    stream = io.BytesIO()
    probe.send_files(scratch, stream)
    stream.seek(0)
    assert set(account._read_files(stream, result)) == set(files)
    for name, data in files.items():
        assert (result / name).read_bytes() == data
        assert stat.S_IMODE((result / name).stat().st_mode) == 0o600
    assert not (result / ".claude/settings.json").exists()


@pytest.mark.skipif(sys.platform not in ("linux", "darwin"), reason="requires Linux or macOS")
def test_macos_refuses_before_a_process_or_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbid(*_args: object, **_kwargs: object) -> None:
        pytest.fail("the runner tried to start a process, read an account or change a file")

    monkeypatch.setattr(sys, "platform", "darwin")
    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "Popen", forbid)
        patch.setattr(account.pwd, "getpwnam", forbid)
        patch.setattr(Path, "mkdir", forbid)
        patch.setattr(os, "open", forbid)
        with pytest.raises(account.AccountError, match="needs Linux"):
            account.AccountRunner("shop")
    assert list(tmp_path.iterdir()) == []
