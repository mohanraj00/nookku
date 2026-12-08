"""Check the second-account runner without using sudo."""

import errno
import io
import json
import os
import signal
import stat
import subprocess
import sys
from collections.abc import Iterator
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
    monkeypatch.setattr(account, "ETC", tmp_path / "etc", raising=False)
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
        ("at", 0, "\n", "jobs"),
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
    ("case", "name", "want"),
    [
        ("file", "shop", "linger-jobs"),
        ("file-during-loginctl", "shop", "linger-jobs"),
        ("account-directory", "shop", "linger-jobs"),
        ("account-link", "shop", "linger-jobs"),
        ("no-file", "Shop_1.test-user", "clear"),
        ("no-file-loginctl-no", "shop", "clear"),
        ("no-file-loginctl-yes", "shop", "linger-jobs"),
        ("no-file-loginctl-error", "shop", "linger-unknown"),
        ("no-linger-folder", "shop", "clear"),
        ("no-systemd-folder", "shop", "linger-unknown"),
        ("systemd-file", "shop", "linger-unknown"),
        ("linger-file", "shop", "linger-unknown"),
        ("linger-link", "shop", "linger-unknown"),
        ("denied", "shop", "linger-unknown"),
        ("no-file", "shop@local", "linger-unknown"),
        ("no-file", "shop$", "linger-unknown"),
    ],
)
def test_jobs_checks_the_linger_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    case: str,
    name: str,
    want: str,
) -> None:
    systemd = tmp_path / "systemd"
    linger = systemd / "linger"
    marker = linger / name
    if case == "systemd-file":
        systemd.touch()
    elif case != "no-systemd-folder":
        systemd.mkdir()
        if case == "linger-file":
            linger.touch()
        elif case == "linger-link":
            target = tmp_path / "other"
            target.mkdir()
            linger.symlink_to(target)
        elif case != "no-linger-folder":
            linger.mkdir()
    if case == "file":
        marker.touch()
    elif case == "account-directory":
        marker.mkdir()
    elif case == "account-link":
        marker.symlink_to(tmp_path / "missing")
    elif case == "denied":
        lstat = Path.lstat

        def deny_marker(path: Path) -> os.stat_result:
            if path == marker:
                raise PermissionError(errno.EACCES, "Permission denied", path)
            return lstat(path)

        monkeypatch.setattr(Path, "lstat", deny_marker)

    def tool(*args: str) -> tuple[int, str]:
        if args in (("/usr/bin/crontab", "-l"), ("/usr/bin/atq",)):
            return 0, ""
        assert args == ("/usr/bin/loginctl", "show-user", "-p", "Linger", "784")
        if case == "file-during-loginctl":
            marker.touch()
        if case == "no-file-loginctl-no":
            return 0, "Linger=no\n"
        if case == "no-file-loginctl-yes":
            return 0, "Linger=yes\n"
        if case == "no-file-loginctl-error":
            return 1, "Failed to connect to bus\n"
        return 1, "Failed to get user: User ID 784 is not logged in or lingering\n"

    monkeypatch.setattr(probe, "SYSTEMD_STATE", systemd)
    monkeypatch.setattr(probe, "_tool", tool)
    monkeypatch.setattr(os, "getuid", lambda: 784)
    probe._main(["jobs", name])
    assert capsys.readouterr().out == f"{want}\n"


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
        (
            "rights",
            b"sudo-unknown",
            r"cannot check the sudo rights.*sudo\.ws.*Defaults:shop listpw=never",
        ),
        ("rights", b"docker-rights", "can write the Docker socket"),
        ("rights", b"docker-unknown", "cannot check access to the Docker socket"),
        ("jobs", b"", "job check gave no clear answer"),
        ("rights", b"", "rights check gave no clear answer"),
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
    monkeypatch.setattr(
        runner, "_probe", lambda action, *_: reason if operation == action else b"clear\n"
    )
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
        probe, "_access", lambda path, mode: path == target.resolve() and mode == os.W_OK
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
    assert child.stdout == b""
    assert child.stderr == b"cannot start the command: No such file or directory\n"
    # The message of this error names a character of the value.
    start = account._packet([sys.executable], tmp_path, {"SHOP_KEY": "toy-token\ud800"})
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


def _ready_runner(runner: account.AccountRunner, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "_scan", lambda *_: [])
    monkeypatch.setattr(runner, "_kill", lambda _: 0)


@pytest.mark.parametrize(
    ("kind", "refuses"),
    [
        ("mapped", False),
        ("mapped", True),
        ("purelib", True),
        ("platlib", True),
        ("helper", True),
        ("user-site", True),
        ("pythonpath", True),
        ("pth", True),
        ("gate-cwd", True),
    ],
)
def test_start_checks_runtime_paths(
    runner: account.AccountRunner,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    refuses: bool,
) -> None:
    _preflight(tmp_path, monkeypatch)
    _ready_runner(runner, monkeypatch)
    mapped = tmp_path / "stock library.so"
    mapped.touch()
    row = f"1000-2000 r-xp 00000000 08:01 42 {mapped}\n"
    (tmp_path / "self/maps").write_text(row * 2 + "2000-3000 rw-p 00000000 00:00 0 [heap]\n")
    helper = tmp_path / "helper"
    runtime = {name: str(tmp_path / name) for name in ("purelib", "platlib", "stdlib")}
    monkeypatch.setattr(account.sysconfig, "get_paths", lambda: runtime)
    monkeypatch.setattr(account.sysconfig, "get_path", runtime.__getitem__)
    monkeypatch.setattr(account, "SCRATCH", tmp_path)
    gate_cwd = tmp_path / "gate-cwd"
    gate_cwd.mkdir()
    monkeypatch.chdir(gate_cwd)
    gate_cwd = Path.cwd()
    checkout = tmp_path / "checkout"
    import_paths = [tmp_path / name for name in ("user-site", "pythonpath", "pth")]
    monkeypatch.setattr(sys, "path", ["", *map(str, import_paths), str(import_paths[0])])
    blocked = str(mapped) if kind == "mapped" else str(tmp_path / kind)
    if kind == "gate-cwd":
        blocked = str(gate_cwd)

    def reply(action: str, *params: str) -> bytes:
        if action == "stdlib":
            return json.dumps(str(helper)).encode()
        if action in ("jobs", "rights"):
            return b"clear\n"
        if action != "paths":
            return b""
        checks = json.loads(params[0])
        for mode, path in (
            ("write", mapped),
            ("tree", helper),
            ("tree", tmp_path / "purelib"),
            ("tree", tmp_path / "platlib"),
            ("tree", tmp_path / "stdlib"),
            ("tree", checkout),
            ("tree", gate_cwd),
            *(("tree", path) for path in import_paths),
        ):
            assert checks.count([mode, str(path)]) == 1
        return json.dumps(["write", blocked] if refuses else None).encode()

    monkeypatch.setattr(runner, "_probe", reply)
    monkeypatch.setattr(runner, "_spawn", lambda *_args, **_kwargs: pytest.fail("entry started"))
    with runner:
        scratch = runner.scratch()
        if refuses:
            with pytest.raises(account.AccountError, match="can write") as failure:
                runner.start(["/bin/true"], checkout, scratch, {})
            assert blocked in str(failure.value)
        else:
            started = SimpleNamespace(stdin=io.BytesIO())
            monkeypatch.setattr(runner, "_spawn", lambda *_args, **_kwargs: started)
            monkeypatch.setattr(account, "_write_packet", lambda *_: None)
            assert runner.start(["/bin/true"], checkout, scratch, {}) is started


def test_path_check_skips_covered_trees_and_keeps_linked_paths(
    runner: account.AccountRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path.resolve()
    shop = base / "shop"
    stock = shop / "stock"
    stock.mkdir(parents=True)
    store = base / "store"
    store.symlink_to(shop, target_is_directory=True)
    supplies = base / "supplies"
    supplies.mkdir()
    link = shop / "supplies"
    link.symlink_to(supplies, target_is_directory=True)
    stock_link = store / "stock"
    stock_via_parent = stock / ".." / ".." / "supplies"

    def reply(action: str, data: str) -> bytes:
        assert action == "paths"
        assert json.loads(data) == [
            ["tree", str(path)] for path in (stock_link, shop, link, store, stock_via_parent)
        ]
        return b"null"

    monkeypatch.setattr(runner, "_probe", reply)
    runner.check_paths(trees=(stock, stock_link, shop, link, shop, store, stock_via_parent))


@pytest.mark.parametrize("name", ["/toy/stock.so (deleted)", "stock.so", "/toy/stock\\012.so", ""])
def test_start_refuses_an_unclear_file_mapping(
    runner: account.AccountRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    _preflight(tmp_path, monkeypatch)
    _ready_runner(runner, monkeypatch)
    (tmp_path / "self/maps").write_text(f"1000-2000 r-xp 00000000 08:01 42 {name}\n")
    monkeypatch.setattr(account, "SCRATCH", tmp_path)
    monkeypatch.setattr(
        runner, "_probe", lambda action, *_: b'"/toy/stdlib"' if action == "stdlib" else b"clear\n"
    )
    monkeypatch.setattr(runner, "_spawn", lambda *_args, **_kwargs: pytest.fail("entry started"))
    with runner:
        scratch = runner.scratch()
        with pytest.raises(account.AccountError, match="/proc/self/maps"):
            runner.start(["/bin/true"], tmp_path, scratch, {})


def test_path_probe_reports_its_own_stdlib(capsys: pytest.CaptureFixture[str]) -> None:
    probe._main(["stdlib"])
    assert json.loads(capsys.readouterr().out) == account.sysconfig.get_path("stdlib")


@pytest.mark.parametrize(
    ("code", "output", "want"),
    [
        (0, "", "sudo-rights"),
        (1, "Sorry, user shop may not run sudo on toy.", ""),
        (1, "sudo: Sorry, user shop may not run sudo on toy.", ""),
        (1, "Sorry, user shop is not allowed to run sudo on toy.", ""),
        (1, "shop is not in the sudoers file.", ""),
        (1, "shop is not in the sudoers file.\n", ""),
        (1, "shop is not in the sudoers file.\n\n", "sudo-unknown"),
        (1, "sudo: a password is required", "sudo-unknown"),
        (1, "a password is required", "sudo-unknown"),
        (1, "sudo: interactive authentication is required", "sudo-unknown"),
        (1, "interactive authentication is required", "sudo-unknown"),
        (2, "sudo: interactive authentication is required", "sudo-unknown"),
        (2, "Sorry, user shop may not run sudo on toy.", "sudo-unknown"),
        (1, "Sorry, user shop may not run sudo on toy. Warning.", "sudo-unknown"),
        (1, "sudo: Sorry, user other may not run sudo on toy.", "sudo-unknown"),
        (1, "sudo: se requiere una contraseña", "sudo-unknown"),
        (1, "sudo: a policy error", "sudo-unknown"),
        (1, "sudo: sudo: a password is required", "sudo-unknown"),
    ],
)
def test_sudo_output(monkeypatch: pytest.MonkeyPatch, code: int, output: str, want: str) -> None:
    monkeypatch.setattr(probe, "_tool", lambda *_: (code, output))
    monkeypatch.setattr(probe, "_access", lambda *_: False)
    assert probe._rights("shop") == want


@pytest.mark.parametrize(
    "error",
    [subprocess.TimeoutExpired([probe.SUDO, "-n", "-l"], 2), OSError(errno.EIO, "I/O error")],
)
def test_sudo_tool_failure_is_unknown(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise error

    monkeypatch.setattr(subprocess, "run", fail)
    assert probe._rights("shop") == "sudo-unknown"


@pytest.mark.parametrize(
    ("access_errno", "want"),
    [(0, "docker-rights"), (errno.ENOENT, ""), (errno.EACCES, ""), (errno.EIO, "docker-unknown")],
)
def test_docker_socket_access(
    monkeypatch: pytest.MonkeyPatch, access_errno: int, want: str
) -> None:
    monkeypatch.setattr(probe, "_tool", lambda *_: (1, "shop is not in the sudoers file."))
    monkeypatch.setattr(probe, "_access_errno", lambda *_: access_errno)
    assert probe._rights("shop") == want


@pytest.mark.parametrize("mode", ["write", "private", "tree"])
@pytest.mark.parametrize("access_errno", [errno.EACCES, errno.EIO])
def test_path_probe_checks_the_access_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, access_errno: int
) -> None:
    monkeypatch.setattr(os, "getuid", lambda: -1)
    monkeypatch.setattr(probe, "_access_errno", lambda *_: access_errno)
    if access_errno == errno.EACCES:
        assert probe._path_error(mode, tmp_path.resolve()) is None
    else:
        with pytest.raises(OSError) as failure:
            probe._path_error(mode, tmp_path.resolve())
        assert failure.value.errno == errno.EIO


def test_access_reads_the_os_error(tmp_path: Path) -> None:
    path = tmp_path / "stock"
    assert probe._access(tmp_path, os.R_OK)
    assert not probe._access(path, os.R_OK)
    path.symlink_to(path.name)
    with pytest.raises(OSError) as failure:
        probe._access(path, os.R_OK)
    assert failure.value.errno == errno.ELOOP


@pytest.mark.parametrize("action", ["jobs", "rights"])
def test_probe_reports_a_clear_answer(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], action: str
) -> None:
    monkeypatch.setattr(probe, f"_{action}", lambda _: "")
    probe._main([action, "shop"])
    assert capsys.readouterr().out == "clear\n"


@pytest.mark.parametrize("failure", [FileNotFoundError, ProcessLookupError, PermissionError])
@pytest.mark.parametrize(
    "name", ["1/status", "17/status", "19/task/20/status", "22/task", "22/task/23/status"]
)
def test_scan_skips_only_a_process_or_thread_that_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: type[OSError], name: str
) -> None:
    _status(tmp_path / "1/status", "0 0 0 0")
    _status(tmp_path / "17/status", "1 1 1 1")
    _status(tmp_path / "19/status", "784 784 784 784", "Z", 2)
    _status(tmp_path / "19/task/20/status", "1 1 1 1")
    _status(tmp_path / "22/status", "1 1 1 1", threads=2)
    _status(tmp_path / "22/task/23/status", "1 1 1 1")
    _status(tmp_path / "24/status", "784 784 784 784")
    read = Path.read_text
    iterdir = Path.iterdir

    def status(path: Path, **kwargs: str) -> str:
        if path == tmp_path / name:
            raise failure
        return read(path, **kwargs)

    def children(path: Path) -> Iterator[Path]:
        if path == tmp_path / name:
            raise failure
        return iterdir(path)

    monkeypatch.setattr(Path, "read_text", status)
    monkeypatch.setattr(Path, "iterdir", children)
    if name == "1/status" or failure is PermissionError:
        with pytest.raises(account.AccountError, match="cannot read"):
            account.scan_processes(tmp_path, 784)
    else:
        # An exec can remove thread 20's ID. The process can still have the entry UID.
        assert account.scan_processes(tmp_path, 784) == [19, 24]


@pytest.mark.parametrize(
    "kind",
    [
        "valid",
        "missing",
        "bad-path",
        "newline",
        "record-link",
        "hardlink",
        "folder-link",
        "other-folder-owner",
        "other-record-owner",
        "record-folder",
    ],
)
def test_scratch_recovers_only_the_recorded_folder_after_a_stop(
    runner: account.AccountRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    _preflight(tmp_path, monkeypatch)
    events = []
    monkeypatch.setattr(runner, "_scan", lambda *_: [])
    monkeypatch.setattr(runner, "_kill", lambda _: events.append("stop") or 0)
    tmp = tmp_path / "tmp"
    tmp.mkdir()
    monkeypatch.setattr(account, "SCRATCH", tmp)
    old = tmp / ("nookku-entry-" + "a" * 32)
    other = tmp / ("nookku-entry-" + "b" * 32)
    other.mkdir()
    record = tmp_path / ".nookku/entry-784.scratch"
    real_stat = os.stat

    def owned(path, *args, **kwargs):
        info = real_stat(path, *args, **kwargs)
        if (kind == "other-folder-owner" and path == old.name) or (
            kind == "other-record-owner" and path == record.name
        ):
            return SimpleNamespace(st_mode=info.st_mode, st_uid=os.getuid() + 1)
        return info

    def reply(action: str, *params: str) -> bytes:
        if action == "remove":
            assert events[0] == "stop"
            assert params == (str(old),)
            events.append("remove")
            try:
                probe._main(["remove", *params])
            except (OSError, ValueError):
                raise account.AccountError("remove failed") from None
        if action == "scratch":
            path = Path(params[0])
            assert record.read_bytes() == os.fsencode(path)
            assert stat.S_IMODE(record.stat().st_mode) == 0o600
            assert not path.exists()
            path.mkdir()
        return b"clear\n" if action in ("jobs", "rights") else b""

    monkeypatch.setattr(runner, "_probe", reply)
    with runner:
        source = other if kind == "bad-path" else old
        if kind == "bad-path":
            source = tmp / "other"
        data = os.fsencode(source) + (b"\n" if kind == "newline" else b"")
        record.write_bytes(data)
        record.chmod(0o600)
        if kind == "record-link":
            record.rename(record.with_suffix(".toy"))
            record.symlink_to(record.with_suffix(".toy"))
        if kind == "hardlink":
            record.with_suffix(".toy").hardlink_to(record)
        if kind == "record-folder":
            record.unlink()
            record.mkdir()
        if kind == "folder-link":
            old.symlink_to(other)
        elif kind != "missing":
            old.mkdir()
        monkeypatch.setattr(os, "stat", owned)
        if kind in ("valid", "missing"):
            new = runner.scratch()
            assert new.is_dir() and new != old
            assert not old.exists()
            assert events == ["stop", "remove"]
        else:
            with pytest.raises(account.AccountError, match=r"entry-784\.scratch"):
                runner.scratch()
            assert os.path.lexists(old) and os.path.lexists(record)
        assert other.is_dir()


def test_discard_clears_the_record_only_after_remove(
    runner: account.AccountRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _preflight(tmp_path, monkeypatch)
    _ready_runner(runner, monkeypatch)
    monkeypatch.setattr(account, "SCRATCH", tmp_path)
    record = tmp_path / ".nookku/entry-784.scratch"
    fail = True

    def reply(action: str, *params: str) -> bytes:
        if action == "remove":
            assert record.read_bytes() == os.fsencode(params[0])
            if fail:
                raise account.AccountError("remove failed")
        return b"clear\n" if action in ("jobs", "rights") else b""

    monkeypatch.setattr(runner, "_probe", reply)
    with runner:
        scratch = runner.scratch()
        record.write_bytes(os.fsencode(scratch.with_name("nookku-entry-" + "b" * 32)))
        with pytest.raises(account.AccountError, match=r"entry-784\.scratch"):
            runner.discard(scratch)
        record.write_bytes(os.fsencode(scratch))
        with pytest.raises(account.AccountError, match=r"entry-784\.scratch"):
            runner.discard(scratch)
        assert record.exists()
        fail = False
        runner.discard(scratch)
        assert not record.exists()


@pytest.mark.parametrize("sync_fails", [True, False])
def test_scratch_syncs_the_record_before_it_makes_the_folder(
    runner: account.AccountRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sync_fails: bool
) -> None:
    _preflight(tmp_path, monkeypatch)
    _ready_runner(runner, monkeypatch)
    monkeypatch.setattr(account, "SCRATCH", tmp_path)
    synced = []
    real_sync = os.fsync

    def fsync(fd: int) -> None:
        synced.append("dir" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file")
        if sync_fails:
            raise OSError
        real_sync(fd)

    def reply(action: str, *_: str) -> bytes:
        if action == "scratch":
            assert not sync_fails
            assert synced == ["file", "dir"]
        return b"clear\n" if action in ("jobs", "rights") else b""

    with runner:
        monkeypatch.setattr(os, "fsync", fsync)
        monkeypatch.setattr(runner, "_probe", reply)
        if sync_fails:
            with pytest.raises(account.AccountError, match="cannot write scratch record"):
                runner.scratch()
            assert not (tmp_path / ".nookku/entry-784.scratch").exists()
        else:
            runner.scratch()


def test_remove_restores_owner_rights_and_leaves_link_targets(tmp_path: Path) -> None:
    scratch = tmp_path / "scratch"
    stock = scratch / "stock"
    other = tmp_path / "other"
    other.mkdir()
    (other / "mug").touch()
    stock.mkdir(parents=True)
    (stock / "shelf").symlink_to(other)
    stock.chmod(0o500)
    scratch.chmod(0o500)
    try:
        probe._main(["remove", str(scratch)])
        assert not scratch.exists()
        assert (other / "mug").exists()
    finally:
        for folder in (scratch, stock):
            if folder.exists():
                folder.chmod(0o700)


def test_boot_restores_default_signals(tmp_path: Path) -> None:
    child = subprocess.run(
        [sys.executable, "-I", "-S", "-c", account.BOOT],
        input=account._packet(["/bin/sh", "-c", "kill -PIPE $$; exit 33"], tmp_path, {}),
        capture_output=True,
        check=False,
    )
    assert child.returncode == -signal.SIGPIPE

    def exec_entry(*_args: object) -> None:
        assert signal.getsignal(signal.SIGPIPE) == signal.SIG_DFL
        assert signal.getsignal(signal.SIGXFSZ) == signal.SIG_DFL

    packet = io.BytesIO(account._packet(["/bin/true"], tmp_path, {}))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "read", lambda _fd, size: packet.read(size))
        patch.setattr(os, "umask", lambda *_: None)
        patch.setattr(os, "chdir", lambda *_: None)
        patch.setattr(os, "execvpe", exec_entry)
        old = {sig: signal.signal(sig, signal.SIG_IGN) for sig in (signal.SIGPIPE, signal.SIGXFSZ)}
        try:
            exec(account.BOOT, {})
        finally:
            for sig, handler in old.items():
                signal.signal(sig, handler)


@pytest.mark.parametrize("kind", ["proved", "success", "failed", "scan-error", "active-error"])
def test_exit_proves_the_stop_before_unlocking(
    runner: account.AccountRunner, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    events = []

    def stop() -> None:
        assert runner._lock is not None
        events.append("stop")
        if kind in ("failed", "active-error"):
            raise account.NotStopped([784])
        if kind == "scan-error":
            raise account.AccountError("cannot read the process list")

    failure = RuntimeError("toy shop failed")
    monkeypatch.setattr(runner, "stop_all", stop)
    with runner:
        runner._used_scratch = False
    assert not events
    if kind == "active-error":
        with pytest.raises(RuntimeError, match="toy shop failed") as caught, runner:
            runner._used_scratch = True
            raise failure
        assert caught.value is failure
        assert "not stopped" in failure.__notes__[0]
    elif kind in ("failed", "scan-error"):
        with pytest.raises(account.NotStopped), runner:
            runner._used_scratch = True
    else:
        with runner:
            runner._used_scratch = True
            runner._stopped = kind == "proved"
    assert events == ([] if kind == "proved" else ["stop"])
    assert runner._lock is None


@pytest.mark.parametrize("kind", ["normal", "slow", "no-proof", "no-reap"])
def test_stop_closes_stdin_then_waits_for_proof_and_reaps(
    runner: account.AccountRunner, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    waits = []
    read, write = os.pipe()
    with os.fdopen(read, "rb"), os.fdopen(write, "wb") as stdin:

        def wait(timeout: float) -> int:
            assert stdin.closed
            waits.append(timeout)
            if (len(waits) == 1 and kind == "slow") or (len(waits) == 2 and kind == "no-reap"):
                raise subprocess.TimeoutExpired("toy", timeout)
            return 0

        def prove() -> None:
            assert waits == [0.25]
            assert not runner._stopped
            if kind == "no-proof":
                raise account.NotStopped([784])
            runner._stopped = True

        monkeypatch.setattr(runner, "stop_all", prove)
        proc = SimpleNamespace(stdin=stdin, wait=wait)
        with runner:
            if kind in ("no-proof", "no-reap"):
                with pytest.raises(account.AccountError):
                    runner.stop(proc, 0.25)
            else:
                runner.stop(proc, 0.25)
            assert runner._stopped == (kind != "no-proof")
        assert len(waits) == 2 and 0 < waits[1] <= account.STOP_LIMIT


@pytest.mark.parametrize("file", ["subuid", "subgid"])
@pytest.mark.parametrize("kind", ["name", "uid", "other", "missing", "unreadable"])
def test_idle_refuses_subordinate_id_ranges(
    runner: account.AccountRunner,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    file: str,
    kind: str,
) -> None:
    _preflight(tmp_path, monkeypatch)
    _ready_runner(runner, monkeypatch)
    etc = tmp_path / "etc"
    etc.mkdir()
    monkeypatch.setattr(account, "ETC", etc, raising=False)
    rule = etc / file
    if kind == "unreadable":
        rule.mkdir()
    elif kind != "missing":
        who = {"name": "shop", "uid": "784", "other": "other"}[kind]
        rule.write_text(f"{who}:100000:65536\n")
    monkeypatch.setattr(runner, "_probe", lambda *_: b"clear\n")
    with runner:
        if kind in ("name", "uid", "unreadable"):
            with pytest.raises(account.AccountError, match=file) as failure:
                runner.check_idle()
            if kind != "unreadable":
                message = str(failure.value)
                assert "Remove the range with usermod" in message
                assert "use a system account with no range" in message
        else:
            runner.check_idle()
            assert runner._stopped


@pytest.mark.parametrize(
    ("config", "refuses"),
    [
        (None, False),
        ("passwd: files\n# subid: plugin\n", False),
        ("  subid: files # local ranges\n", False),
        ("subid: plugin\n", True),
        ("subid: files plugin\n", True),
        ("subid: files\nsubid: plugin\n", True),
        ("subid: # no source\n", True),
    ],
)
def test_subordinate_id_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, config: str | None, refuses: bool
) -> None:
    monkeypatch.setattr(account, "ETC", tmp_path)
    if config is not None:
        (tmp_path / "nsswitch.conf").write_text(config)
    if refuses:
        with pytest.raises(account.AccountError, match=r"nsswitch\.conf.*subid"):
            account._check_subids("shop", 784)
    else:
        account._check_subids("shop", 784)


def test_idle_refuses_unreadable_nsswitch_before_sudo(
    runner: account.AccountRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _preflight(tmp_path, monkeypatch)
    (tmp_path / "etc" / "nsswitch.conf").mkdir(parents=True)
    monkeypatch.setattr(runner, "_spawn", lambda *_: pytest.fail("started sudo"))
    with runner, pytest.raises(account.AccountError, match=r"cannot read .*nsswitch\.conf"):
        runner.check_idle()


@pytest.mark.parametrize("file", ["nsswitch.conf", "subuid", "subgid"])
def test_subordinate_id_files_refuse_a_read_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, file: str
) -> None:
    class FailedRead(io.BytesIO):
        def __iter__(self) -> Iterator[bytes]:
            raise FileNotFoundError

    real_open = Path.open

    def opened(path: Path, *args, **kwargs):
        return FailedRead() if path.name == file else real_open(path, *args, **kwargs)

    monkeypatch.setattr(account, "ETC", tmp_path)
    monkeypatch.setattr(Path, "open", opened)
    with pytest.raises(account.AccountError, match=rf"cannot read .*{file}"):
        account._check_subids("shop", 784)


def test_path_probe_has_its_own_time_limit(
    runner: account.AccountRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    waits = []

    def communicate(timeout: float) -> tuple[bytes, None]:
        waits.append(timeout)
        return b"null", None

    child = SimpleNamespace(communicate=communicate, returncode=0)
    monkeypatch.setattr(runner, "_spawn", lambda *_args, **_kwargs: child)
    with runner:
        runner._stopped = True
        runner.check_paths()
        runner._probe("jobs", "shop")
    assert waits == [60, account.HELPER_WAIT]


def test_collect_has_its_own_time_limit() -> None:
    assert account.COLLECT_LIMIT == 60


@pytest.mark.parametrize("point", ["header", "body", "end", "exit", "clear"])
def test_collect_has_one_deadline(
    runner: account.AccountRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, point: str
) -> None:
    stream = _file() + END
    parts = {
        "header": stream[:5],
        "body": stream[: -len(END) - 1],
        "end": stream,
        "exit": stream,
        "clear": stream,
    }
    read, write = os.pipe()
    os.set_blocking(read, False)
    with os.fdopen(read, "rb") as pipe, os.fdopen(write, "wb") as sender:
        sender.write(parts[point])
        sender.flush()
        if point in ("exit", "clear"):
            sender.close()
        killed = []
        clock = Clock()
        limit = 5.0

        def wait(timeout: float) -> int:
            assert 0 < timeout < limit
            if point == "exit":
                raise subprocess.TimeoutExpired("toy", timeout)
            return 0

        def select(_selector: object, delay: float):
            # Time passes even if the helper sends bytes before the deadline.
            assert delay == limit - clock.now > 0
            clock.wait(1)
            if clock.now == 1 or point in ("exit", "clear"):
                return [object()]
            clock.wait(delay - 1)
            return []

        child = SimpleNamespace(
            stdout=pipe,
            wait=wait,
            poll=lambda: None if point != "clear" else 0,
            kill=lambda: killed.append(True),
        )
        monkeypatch.setattr(account, "COLLECT_LIMIT", limit, raising=False)
        monkeypatch.setattr(account.time, "monotonic", clock.read)
        monkeypatch.setattr(account.selectors.DefaultSelector, "select", select)
        monkeypatch.setattr(runner, "_spawn", lambda *_args, **_kwargs: child)
        monkeypatch.setattr(runner, "_probe", lambda *_: b"clear\n")
        monkeypatch.setattr(runner, "check_paths", lambda **_: None)
        monkeypatch.setattr(runner, "discard", lambda _: None)
        monkeypatch.setattr(runner, "stop_all", lambda: None)
        monkeypatch.setattr(account, "SCRATCH", tmp_path)
        with runner:
            runner._stopped = True
            runner._scratch = tmp_path / ("nookku-entry-" + "a" * 32)
            runner._write_scratch_record(runner._scratch)
            if point == "clear":
                assert runner.collect(runner._scratch, tmp_path) == ["app-state/stock"]
                assert not killed
            else:
                with pytest.raises(account.AccountError, match="timed out"):
                    runner.collect(runner._scratch, tmp_path)
                assert killed == [True] and not (tmp_path / "app-state").exists()


@pytest.mark.parametrize("cleanup_fails", [False, True])
def test_collect_keeps_good_copies_when_only_cleanup_fails(
    runner: account.AccountRunner,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    cleanup_fails: bool,
) -> None:
    _preflight(tmp_path, monkeypatch)
    _ready_runner(runner, monkeypatch)
    monkeypatch.setattr(account, "SCRATCH", tmp_path)
    record = tmp_path / ".nookku/entry-784.scratch"

    def reply(action: str, *_params: str) -> bytes:
        if action == "remove" and cleanup_fails:
            raise account.AccountError("remove failed")
        if action in ("jobs", "rights"):
            return b"clear\n"
        return b"null" if action == "paths" else b""

    monkeypatch.setattr(runner, "_probe", reply)
    read, write = os.pipe()
    with os.fdopen(write, "wb") as sender:
        sender.write(_file() + END)
    with os.fdopen(read, "rb") as pipe, runner:
        child = SimpleNamespace(stdout=pipe, wait=lambda *_: 0, poll=lambda: 0)
        monkeypatch.setattr(runner, "_spawn", lambda *_args, **_kwargs: child)
        scratch = runner.scratch()
        if cleanup_fails:
            with pytest.raises(account.AccountError, match=r"copies were kept.*entry-784\.scratch"):
                runner.collect(scratch, tmp_path)
        else:
            assert runner.collect(scratch, tmp_path) == ["app-state/stock"]
        assert (tmp_path / "app-state/stock").read_bytes() == b"mug"
        assert record.exists() == cleanup_fails


def test_copy_makes_each_folder_private(tmp_path: Path) -> None:
    old = os.umask(0)
    try:
        name = ".codex/sessions/2026/12/07/rollout-shop.jsonl"
        assert account._read_files(io.BytesIO(_file(name) + END), tmp_path) == [name]
    finally:
        os.umask(old)
    folders = [path for path in tmp_path.rglob("*") if path.is_dir()]
    assert len(folders) == 5
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o700 for path in folders)
