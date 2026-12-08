"""Check the entry boundary on a Linux host with a dedicated test account."""

import contextlib
import json
import os
import secrets
import select
import signal
import stat
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from nookku import runner_account as account

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="the entry account needs Linux")
CHECKOUT = Path(__file__).resolve().parents[1]
TOY_ENV = {"LANG": "C.UTF-8", "SHOP_KEY": "toy-token"}


def _entry_setting(
    variable: str = "NOOKKU_TEST_ENTRY_ACCOUNT",
    description: str = "the dedicated Linux test account",
) -> str:
    value = os.environ.get(variable)
    if not value:
        reason = f"set {variable} to {description}"
        if os.environ.get("NOOKKU_TEST_REQUIRE_ENTRY_ACCOUNT") == "1":
            pytest.fail(reason)
        pytest.skip(reason)
    return value


@pytest.fixture
def runner() -> Iterator[account.AccountRunner]:
    with account.AccountRunner(_entry_setting()) as runner:
        runner.check_idle()
        try:
            yield runner
        finally:
            runner.stop_all()
            if runner._scratch is not None:
                runner.discard(runner._scratch)


def _start(
    runner: account.AccountRunner,
    script: str,
    *args: str,
) -> tuple[Path, subprocess.Popen[bytes]]:
    scratch = runner.scratch()
    proc = runner.start(
        [account.PYTHON, "-I", "-S", "-c", script, *args],
        CHECKOUT,
        scratch,
        TOY_ENV,
    )
    return scratch, proc


def _line(proc: subprocess.Popen[bytes]) -> bytes:
    assert proc.stdout is not None
    assert select.select([proc.stdout], [], [], 10)[0], "the toy shop sent no reply"
    line = proc.stdout.readline()
    assert line, "the toy shop exited before its reply"
    return line


def _exit(proc: subprocess.Popen[bytes]) -> None:
    with contextlib.ExitStack() as stack:
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            if pipe is not None and not pipe.closed:
                stack.enter_context(pipe)
        proc.wait(timeout=10)


def _end(runner: account.AccountRunner, proc: subprocess.Popen[bytes]) -> None:
    if proc.stdin is not None:
        with contextlib.suppress(BrokenPipeError):
            proc.stdin.close()
    try:
        runner.stop_all()
    finally:
        _exit(proc)


REPORT = """
import json, os, stat, sys
from pathlib import Path
def can_write(path):
    try:
        with open(path, "xb") as out:
            out.write(b"change")
    except PermissionError:
        return False
    return True
fds = [int(fd) for fd in os.listdir("/proc/self/fd") if os.path.exists("/proc/self/fd/" + fd)]
answer = {
    "uid": os.getuid(), "cwd": os.getcwd(), "env": dict(os.environ),
    "fds": sorted(fds), "pipes": all(stat.S_ISFIFO(os.fstat(fd).st_mode) for fd in fds),
    "mode": stat.S_IMODE(Path.home().stat().st_mode),
    "request": sys.stdin.buffer.readline().decode(),
    "can_write": can_write(sys.argv[1]),
}
print(json.dumps(answer), flush=True)
directory = Path.home() / "app-state"
directory.mkdir()
(directory / "stock").write_bytes(b"mug\\x00")
"""


def test_start_has_only_its_environment_and_collect_copies_the_files(
    runner: account.AccountRunner,
    tmp_path: Path,
) -> None:
    # The file must not exist before the entry tries to create it.
    point = CHECKOUT / f".toy-stock-{tmp_path.name}"
    assert not point.exists()
    scratch, proc = _start(runner, REPORT, str(point))
    try:
        assert proc.stdin is not None
        proc.stdin.write(b"stock request\n")
        proc.stdin.flush()
        facts = json.loads(_line(proc))
        assert facts == {
            "uid": runner.uid,
            "cwd": str(CHECKOUT),
            "env": {
                **TOY_ENV,
                "HOME": str(scratch),
                "TMPDIR": str(scratch),
                "NOOKKU_TEST_DIR": str(scratch),
            },
            "fds": [0, 1, 2],
            "pipes": True,
            "mode": 0o700,
            "request": "stock request\n",
            "can_write": False,
        }
        proc.wait(timeout=10)
        runner.stop_all()
        assert runner.collect(scratch, tmp_path) == ["app-state/stock"]
        stock = tmp_path / "app-state/stock"
        assert stock.read_bytes() == b"mug\x00"
        assert stat.S_IMODE(stock.stat().st_mode) == 0o600
    finally:
        point.unlink(missing_ok=True)
        _end(runner, proc)


FORKS = """
import os, select, sys
kind = sys.argv[1]
if os.fork() != 0:
    sys.stdin.buffer.read()
    sys.exit(0)
if kind != "child":
    os.setsid()
    if os.fork() != 0:
        os._exit(0)
print("ready", flush=True)
if kind == "chain":
    while not select.select([0], [], [], 0.004)[0]:
        # Each child takes the place of its parent. Keep at most two live here.
        if os.fork() != 0:
            os._exit(0)
else:
    sys.stdin.buffer.read()
"""


@pytest.mark.parametrize("kind", ["child", "double-fork", "chain"])
def test_the_stop_ends_each_kind_of_child(runner: account.AccountRunner, kind: str) -> None:
    _, proc = _start(runner, FORKS, kind)
    try:
        assert _line(proc) == b"ready\n"
        runner.stop_all()
        assert runner._scan() == []
        # Every descendant had stdout. EOF also checks the chain that can evade a scan.
        assert proc.stdout is not None
        assert select.select([proc.stdout], [], [], 5)[0]
        assert proc.stdout.read(1) == b""
    finally:
        _end(runner, proc)


REFUSE_STOP = """
import json, select, socket, sys
from pathlib import Path
with socket.socket(socket.AF_UNIX) as listen:
    listen.bind(str(Path.home() / "stop.sock"))
    listen.listen()
    print("ready", flush=True)
    while True:
        ready, _, _ = select.select([0, listen], [], [])
        if 0 in ready:
            break
        conn, _ = listen.accept()
        with conn:
            result = []
            for name in sys.argv[1:]:
                try:
                    with open(name, "ab") as out:
                        out.write(b"change")
                except PermissionError:
                    result.append(False)
                else:
                    result.append(True)
            conn.sendall(b"stop")
        print(json.dumps(result), flush=True)
"""


# This command stops itself on request from the toy shop. It uses a test socket to
# select the command. It sends no signal to any other process.
STOP_ON_REQUEST = """
import os, signal, socket, sys
with socket.socket(socket.AF_UNIX) as conn:
    conn.connect(sys.argv[1])
    if conn.recv(4) != b"stop":
        sys.exit(1)
os.kill(os.getpid(), signal.SIGSTOP)
sys.exit(1)
"""


def test_a_process_that_prevents_the_stop_cannot_write_trusted_files(
    runner: account.AccountRunner,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checkout = CHECKOUT / f".toy-stock-{tmp_path.name}"
    records = tmp_path / "records"
    records.mkdir(mode=0o700)
    sealed = records / "seal.json"
    sealed.write_bytes(b'{"stock":"mug"}\n')
    assert not checkout.exists()
    scratch, proc = _start(
        runner,
        REFUSE_STOP,
        str(checkout),
        str(records / "tap.jsonl"),
        str(sealed),
    )
    try:
        assert _line(proc) == b"ready\n"
        code = STOP_ON_REQUEST.replace("sys.argv[1]", repr(str(scratch / "stop.sock")))
        with monkeypatch.context() as patch:
            patch.setattr(account, "KILL", code)
            with pytest.raises(account.NotStopped, match="not stopped") as failure:
                runner.stop_all()
            assert failure.value.pids
            assert json.loads(_line(proc)) == [False, False, False]
            assert not checkout.exists()
            assert not (records / "tap.jsonl").exists()
            assert sealed.read_bytes() == b'{"stock":"mug"}\n'
            with pytest.raises(account.AccountError, match="proven stop"):
                runner.collect(scratch, tmp_path)
    finally:
        checkout.unlink(missing_ok=True)
        _end(runner, proc)


def test_linger_refuses_the_test_account(runner: account.AccountRunner) -> None:
    # Check the real refusal with the same account that can set its linger flag.
    try:
        _set_linger(runner, "enable-linger")
        runner.stop_all()
        with pytest.raises(account.AccountError, match="has linger enabled"):
            runner._check_jobs()
    finally:
        _set_linger(runner, "disable-linger")
        runner.stop_all()
        deadline = time.monotonic() + account.STOP_LIMIT
        while True:
            try:
                runner.check_idle()
                break
            except account.AccountError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(account.POLL)


def _set_linger(runner: account.AccountRunner, action: str) -> None:
    code = (
        "import os, sys\n"
        'os.execve("/usr/bin/loginctl", ["/usr/bin/loginctl", *sys.argv[1:]], {"LANG": "C"})\n'
    )
    proc = runner._spawn(code, action, runner.account)
    assert proc.wait(timeout=10) == 0


def test_a_new_gate_recovers_only_the_recorded_scratch() -> None:
    name = _entry_setting()
    crash = """
import json, os, secrets, sys
from nookku.runner_account import AccountRunner
runner = AccountRunner(sys.argv[1])
runner.__enter__()
scratch = runner.scratch()
other = scratch.with_name("nookku-entry-" + secrets.token_hex(16))
runner._probe("scratch", str(other))
print(json.dumps([str(scratch), str(other)]), flush=True)
os._exit(0)
"""
    result = subprocess.run(
        [sys.executable, "-c", crash, name], capture_output=True, check=True, timeout=60
    )
    scratch, other = map(Path, json.loads(result.stdout))
    assert scratch.is_dir() and other.is_dir()
    with account.AccountRunner(name) as runner:
        try:
            new = runner.scratch()
            assert new not in (scratch, other) and new.is_dir()
            assert not scratch.exists()
            assert other.is_dir()
            runner.discard(new)
        finally:
            runner.stop_all()
            runner._probe("remove", str(other))


def test_a_new_gate_clears_the_record_if_the_scratch_folder_was_not_made() -> None:
    name = _entry_setting()
    crash = """
import json, os, sys
from nookku.runner_account import AccountRunner
with AccountRunner(sys.argv[1]) as runner:
    probe = runner._probe
    def exit_before_mkdir(action, *args):
        if action == "scratch":
            print(json.dumps([str(runner._record), args[0]]), flush=True)
            os._exit(0)
        return probe(action, *args)
    runner._probe = exit_before_mkdir
    runner.scratch()
"""
    result = subprocess.run(
        [sys.executable, "-c", crash, name], capture_output=True, check=True, timeout=60
    )
    record, old = map(Path, json.loads(result.stdout))
    assert record.read_bytes() == os.fsencode(old)
    assert not old.exists()
    with account.AccountRunner(name) as runner:
        runner.check_idle()
        assert not record.exists()
        new = runner.scratch()
        try:
            assert new != old and new.is_dir()
            assert record.read_bytes() == os.fsencode(new)
            assert not old.exists()
        finally:
            runner.discard(new)
        assert not record.exists()


def test_a_new_gate_keeps_a_record_and_folder_owned_by_the_gate() -> None:
    name = _entry_setting()
    old = account.SCRATCH / f"nookku-entry-{secrets.token_hex(16)}"
    old.mkdir(mode=0o700)
    stock = old / "stock"
    try:
        with account.AccountRunner(name) as runner:
            runner.check_idle()
            stock.write_bytes(b"mug")
            record = runner._record
            runner._write_scratch_record(old)
        with account.AccountRunner(name) as runner:
            try:
                with pytest.raises(account.AccountError) as failure:
                    runner.scratch()
                assert str(record) in str(failure.value)
                assert old.is_dir()
                assert stock.read_bytes() == b"mug"
                assert record.read_bytes() == os.fsencode(old)
            finally:
                if runner._scratch is not None:
                    runner.discard(runner._scratch)
                elif record.exists() and record.read_bytes() == os.fsencode(old):
                    record.unlink()
    finally:
        stock.unlink(missing_ok=True)
        with contextlib.suppress(FileNotFoundError):
            old.rmdir()


def test_idle_refuses_an_account_with_a_range_before_sudo(monkeypatch: pytest.MonkeyPatch) -> None:
    name = _entry_setting("NOOKKU_TEST_RANGE_ACCOUNT")
    with account.AccountRunner(name) as runner:
        monkeypatch.setattr(runner, "_spawn", lambda *_a, **_kw: pytest.fail("started sudo"))
        with pytest.raises(account.AccountError, match=r"/etc/sub(uid|gid)\b") as failure:
            runner.check_idle()
        message = str(failure.value)
        assert "Remove the range with usermod" in message
        assert "use a system account with no range" in message


def test_idle_refuses_the_sudo_cases() -> None:
    raw = _entry_setting("NOOKKU_TEST_SUDO_CASES", "a JSON object with the sudo test accounts")
    cases = json.loads(raw)
    assert isinstance(cases, dict) and cases, "NOOKKU_TEST_SUDO_CASES needs at least one account"
    messages = {"rights": "can use sudo", "unknown": "cannot check the sudo rights"}
    for name, result in cases.items():
        assert name and result in ("rights", "unknown"), f"invalid sudo case for {name!r}"
        with account.AccountRunner(name) as runner:
            with pytest.raises(account.AccountError) as failure:
                runner.check_idle()
            assert messages[result] in str(failure.value), f"{name}: {failure.value}"


def test_collect_removes_a_read_only_scratch_folder(
    runner: account.AccountRunner, tmp_path: Path
) -> None:
    script = """
from pathlib import Path
stock = Path.home() / "app-state" / "stock"
stock.parent.mkdir()
stock.write_bytes(b"mug")
stock.parent.chmod(0o500)
(Path.home() / "closed").mkdir(mode=0)
"""
    scratch, proc = _start(runner, script)
    try:
        assert proc.wait(timeout=10) == 0
        runner.stop_all()
        assert runner.collect(scratch, tmp_path) == ["app-state/stock"]
        assert (tmp_path / "app-state/stock").read_bytes() == b"mug"
        assert not scratch.exists()
    finally:
        _end(runner, proc)


def test_entry_gets_default_sigpipe(runner: account.AccountRunner) -> None:
    scratch = runner.scratch()
    proc = runner.start(["/bin/sh", "-c", "kill -PIPE $$; exit 33"], CHECKOUT, scratch, TOY_ENV)
    try:
        assert proc.wait(timeout=10) in (-signal.SIGPIPE, 128 + signal.SIGPIPE)
    finally:
        _end(runner, proc)


@pytest.mark.parametrize("responds", [True, False])
def test_stop_gives_the_entry_time_to_end(runner: account.AccountRunner, responds: bool) -> None:
    script = """
import select, sys
print("ready", flush=True)
sys.stdin.buffer.read()
if sys.argv[1] == "slow":
    select.select([], [], [], 60)
print("closed", flush=True)
"""
    _, proc = _start(runner, script, "ready" if responds else "slow")
    try:
        assert _line(proc) == b"ready\n"
        runner.stop(proc, grace=2)
        assert runner._stopped and runner._scan() == []
        assert proc.stdout is not None
        assert proc.stdout.read() == (b"closed\n" if responds else b"")
        assert proc.returncode is not None and (proc.returncode == 0) == responds
    finally:
        _end(runner, proc)
