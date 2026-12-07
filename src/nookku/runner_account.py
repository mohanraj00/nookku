"""Run an entry as a second account on Linux."""

from __future__ import annotations

import inspect
import json
import os
import secrets
import selectors
import shutil
import stat
import struct
import subprocess
import sys
import sysconfig
import time
from collections.abc import Callable, Sequence
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from types import TracebackType
from typing import IO

from nookku import entry_probe as probe

if os.name == "posix":
    import fcntl
    import pwd

PYTHON = "/usr/bin/python3"
PROC = Path("/proc")
SCRATCH = Path("/tmp")
STOP_LIMIT = 10.0
POLL = 0.02
KILL_WAIT = 1.0
HELPER_WAIT = 10.0
PROBE = inspect.getsource(probe)
KILL = """\
import ctypes
if ctypes.CDLL(None).prctl(4, 0, 0, 0, 0) != 0:  # PR_SET_DUMPABLE
    raise SystemExit(1)
import os
import signal
os.kill(-1, signal.SIGKILL)
"""
BOOT = """\
import json
import os
import struct
import sys

def read(size):
    data = bytearray()
    while len(data) < size:
        block = os.read(0, min(65536, size - len(data)))
        if not block:
            raise ValueError
        data.extend(block)
    return data

try:
    length, = struct.unpack("!I", read(4))
    what = json.loads(read(length))
    os.umask(0o027)
    os.chdir(what["cwd"])
    os.execvpe(what["argv"][0], what["argv"], what["env"])
except (OSError, ValueError, TypeError):
    sys.exit(1)
"""


class AccountError(RuntimeError):
    """The entry account cannot run or its data cannot be used."""


class NotStopped(AccountError):
    """The stop was not proved in its time limit."""

    def __init__(self, pids: list[int]) -> None:
        self.pids = pids
        super().__init__(
            f"the entry account is not stopped. Remaining process IDs: {pids}. "
            "Check sudo access and end any remaining processes"
        )


def _status(path: Path) -> dict[str, list[str]]:
    fields = {}
    for line in path.read_text(encoding="ascii", errors="replace").splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields[key] = value.split()
    return fields


def _process_status(path: Path) -> tuple[set[int], str, int]:
    fields = _status(path)
    uids = fields["Uid"]
    state = fields["State"][0]
    (threads,) = fields["Threads"]
    if len(uids) != 4 or any(not uid.isascii() or not uid.isdecimal() for uid in uids):
        raise ValueError
    if len(state) != 1 or state not in "RSDZTWtXxKWPIN" or int(threads) < 1:
        raise ValueError
    return {int(uid) for uid in uids}, state, int(threads)


def _process_has_uid(
    folder: Path,
    uid: int,
    status: tuple[set[int], str, int],
    deadline: float,
) -> bool:
    uids, state, threads = status
    if uid in uids and state != "Z":
        return True
    if threads == 1:
        return False
    # A zombie leader can have a live thread. A thread can also have a different user ID.
    seen = 1
    try:
        for task in (folder / "task").iterdir():
            if time.monotonic() >= deadline:
                break
            if not task.name.isdecimal() or task.name == folder.name:
                continue
            try:
                task_uids, task_state, _ = _process_status(task / "status")
            except FileNotFoundError:
                continue
            seen += 1
            if task_state != "Z" and (uid in uids or uid in task_uids):
                return True
    except FileNotFoundError:
        pass  # Linux can remove the task list when the first thread ends.
    return uid in uids and seen < threads


def scan_processes(proc: Path, uid: int, wait: float = float("inf")) -> list[int]:
    """Read the live processes with any of the four user IDs until the wait ends."""
    deadline = time.monotonic() + wait
    try:
        first = _process_status(proc / "1/status")
    except (OSError, ValueError, KeyError, IndexError):
        raise AccountError("cannot read /proc/1/status. Give the gate access to /proc") from None
    found = []
    try:
        for folder in proc.iterdir():
            if time.monotonic() >= deadline:
                break
            if not folder.name.isascii() or not folder.name.isdecimal():
                continue
            try:
                status = first if folder.name == "1" else _process_status(folder / "status")
                if _process_has_uid(folder, uid, status, deadline):
                    found.append(int(folder.name))
            except FileNotFoundError:
                # The process exited while the gate read /proc.
                continue
    except (OSError, ValueError, KeyError, IndexError):
        raise AccountError("cannot read the process list. Give the gate access to /proc") from None
    return sorted(found)


def _check_ptrace(proc: Path) -> None:
    try:
        scope = (proc / "sys/kernel/yama/ptrace_scope").read_text().strip()
    except (OSError, UnicodeError):
        scope = ""
    if scope not in ("1", "2", "3"):
        raise AccountError("cannot use the entry account. Set a readable, nonzero ptrace_scope")


def _prove_stop(
    kill: Callable[[float], int | None],
    scan: Callable[[float], list[int]],
    *,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    deadline = clock() + STOP_LIMIT
    found: list[int] = []
    while (left := deadline - clock()) > 0:
        code = kill(min(left, KILL_WAIT))
        left = deadline - clock()
        if left <= 0:
            break
        found = scan(left)
        left = deadline - clock()
        if code == 0 and not found and left > 0:
            found = scan(left)
            if not found and clock() < deadline:
                return
        sleep(max(0, min(POLL, deadline - clock())))
    raise NotStopped(found)


def _packet(argv: Sequence[str], cwd: Path, env: dict[str, str]) -> bytes:
    try:
        if not argv or any("\0" in item for item in argv) or not cwd.is_absolute():
            raise ValueError
        if any(not key or "=" in key or "\0" in key or "\0" in value for key, value in env.items()):
            raise ValueError
        data = json.dumps({"argv": list(argv), "cwd": str(cwd), "env": env}).encode("ascii")
        return struct.pack("!I", len(data)) + data
    except (TypeError, ValueError, struct.error):
        raise AccountError(
            "invalid entry start object. Check the command and environment"
        ) from None


def _write_packet(pipe: IO[bytes], packet: bytes) -> None:
    fd = pipe.fileno()
    os.set_blocking(fd, False)
    deadline = time.monotonic() + HELPER_WAIT
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(fd, selectors.EVENT_WRITE)
            pending = memoryview(packet)
            while pending:
                left = deadline - time.monotonic()
                if left <= 0 or not selector.select(left):
                    raise AccountError("the entry did not read its start object")
                try:
                    pending = pending[os.write(fd, pending) :]
                except BlockingIOError:
                    continue
    finally:
        os.set_blocking(fd, True)


def _read_header(source: IO[bytes]) -> dict[str, object]:
    line = source.readline(probe.HEADER_BYTES + 1)
    if not line.endswith(b"\n") or len(line) > probe.HEADER_BYTES:
        raise ValueError
    data = json.loads(line.decode("ascii"))
    if not isinstance(data, dict):
        raise ValueError
    return data


def _read_files(source: IO[bytes], folder: Path) -> list[str]:
    """Check the stream and write new files in an empty trusted folder."""
    names: dict[str, None] = {}
    total = 0
    try:
        while True:
            frame = _read_header(source)
            if frame.keys() == {"end"} and frame["end"] is True:
                break
            name, size = frame.get("name"), frame.get("size")
            if (
                frame.get("type") != "file"
                or frame.keys() != {"type", "name", "size"}
                or not isinstance(name, str)
                or not probe.valid_name(name)
                or name in names
                or type(size) is not int
                or not 0 <= size <= probe.FILE_BYTES
                or len(names) >= probe.FILE_COUNT
                or total + size > probe.TOTAL_BYTES
            ):
                raise ValueError
            names[name] = None
            total += size
            target = folder / name
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as out:
                os.fchmod(out.fileno(), 0o600)
                left = size
                while left:
                    block = source.read(min(left, probe.BLOCK))
                    if not block:
                        raise ValueError
                    out.write(block)
                    left -= len(block)
        if source.read(1):
            raise ValueError
    except (OSError, ValueError, RecursionError):
        raise AccountError(
            "invalid entry file stream. Check the scratch files and copy limits"
        ) from None
    return list(names)


_JOB_ERRORS = {
    "cron-jobs": "the entry account has a cron job. Remove the job",
    "at-jobs": "the entry account has an at job. Remove the job",
    "linger-jobs": "the entry account has linger enabled. Disable linger",
    "cron-unknown": "cannot check cron jobs. Check crontab access",
    "at-unknown": "cannot check at jobs. Check atq access",
    "linger-unknown": "cannot check linger. Check loginctl access",
}
_RIGHTS_ERRORS = {
    "sudo-rights": "the entry account can use sudo. Remove its sudo rights",
    "sudo-unknown": "cannot check the sudo rights of the entry account. Check sudo access",
    "docker-rights": "the entry account can write the Docker socket. Remove its access",
}


class AccountRunner:
    """Use a dedicated entry account. Hold the lock for the life of the runner.

    Make scratch and start one entry. Then stop all its processes and collect the files.
    The caller uses check_paths to check other paths it will trust during the test.
    """

    account: str
    uid: int
    _stopped: bool
    _used_scratch: bool

    def __init__(self, account: str) -> None:
        if sys.platform != "linux":
            raise AccountError("the second-account runner needs Linux. Use a Linux host")
        try:
            user = pwd.getpwnam(account)
        except KeyError:
            raise AccountError(
                "the entry account does not exist. Create it on the Linux host"
            ) from None
        if user.pw_uid in (0, os.getuid(), os.geteuid()):
            raise AccountError("use an entry account other than root or the gate account")
        self.account = user.pw_name
        self.uid = user.pw_uid
        self._lock: int | None = None
        self._stopped = False
        self._scratch: Path | None = None
        self._used_scratch = False
        self._pending: list[subprocess.Popen[bytes]] = []

    def __enter__(self) -> AccountRunner:
        if self._lock is not None:
            raise AccountError("this runner already holds the entry account lock")
        fd = None
        try:
            home = Path(pwd.getpwuid(os.getuid()).pw_dir)
            folder = home / ".nookku"
            folder.mkdir(mode=0o700, exist_ok=True)
            parent = os.open(folder, probe.DIR_FLAGS)
            try:
                info = os.fstat(parent)
                if info.st_uid != os.getuid() or info.st_mode & 0o022:
                    raise PermissionError
                name = f"entry-{self.uid}.lock"
                fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=parent)
                info = os.fstat(fd)
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_uid != os.getuid()
                    or info.st_nlink != 1
                ):
                    raise PermissionError
            finally:
                os.close(parent)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (KeyError, OSError) as error:
            if fd is not None:
                os.close(fd)
            if isinstance(error, BlockingIOError):
                raise AccountError("another run holds the entry account lock") from None
            raise AccountError(
                "cannot lock the entry account. Check the gate home folder"
            ) from None
        self._lock = fd
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        assert self._lock is not None
        self._stopped = False
        os.close(self._lock)
        self._lock = None

    def _require_lock(self) -> None:
        if self._lock is None:
            raise AccountError("take the entry account lock before use")

    def _require_stop(self) -> None:
        self._require_lock()
        if not self._stopped:
            raise AccountError("the entry account needs a proven stop first")

    def _scan(self, wait: float = float("inf")) -> list[int]:
        return scan_processes(PROC, self.uid, wait)

    def _spawn(
        self,
        code: str,
        *args: str,
        stdin: int = subprocess.DEVNULL,
        stdout: int = subprocess.DEVNULL,
        stderr: int = subprocess.DEVNULL,
    ) -> subprocess.Popen[bytes]:
        # Start outside the checkout. Sudo must leave the three descriptors as pipes or devnull.
        argv = [probe.SUDO, "-n", "-u", self.account, "--", PYTHON, "-I", "-S", "-c", code, *args]
        try:
            return subprocess.Popen(
                argv,
                cwd="/",
                env=probe.TOOL_ENV,
                stdin=stdin,
                stdout=stdout,
                stderr=stderr,
                close_fds=True,
                start_new_session=True,
            )
        except OSError:
            raise AccountError("cannot start the entry account. Check sudo and Python") from None

    def _kill(self, timeout: float) -> int | None:
        self._pending = [proc for proc in self._pending if proc.poll() is None]
        child = self._spawn(KILL)
        try:
            return child.wait(timeout)
        except subprocess.TimeoutExpired:
            self._abandon(child)
            return None

    def _abandon(self, proc: subprocess.Popen[bytes]) -> None:
        self._stopped = False
        with suppress(ProcessLookupError, PermissionError):
            proc.kill()
        self._pending.append(proc)

    def stop_all(self) -> None:
        """Prove that all processes of the entry account stopped."""
        self._require_lock()
        self._stopped = False
        _check_ptrace(PROC)
        _prove_stop(self._kill, self._scan)
        self._stopped = True
        self._pending = [proc for proc in self._pending if proc.poll() is None]

    def _probe(self, *args: str) -> bytes:
        self._require_stop()
        proc = self._spawn(PROBE, *args, stdout=subprocess.PIPE)
        try:
            out, _ = proc.communicate(timeout=HELPER_WAIT)
        except subprocess.TimeoutExpired:
            self._abandon(proc)
            raise AccountError("the entry probe timed out. Check the entry account") from None
        if proc.returncode:
            raise AccountError("the entry probe failed. Check sudo, Python and the probe paths")
        return out

    def _check_jobs(self) -> None:
        reason = self._probe("jobs", self.account).strip().decode("ascii", errors="replace")
        if reason:
            raise AccountError(_JOB_ERRORS.get(reason, "the entry job check gave no clear answer"))

    def check_idle(self) -> None:
        """Check the account before each test. Refuse if a process or job is present."""
        self._require_lock()
        self._stopped = False
        _check_ptrace(PROC)
        try:
            nnp = _status(PROC / "self/status").get("NoNewPrivs")
        except OSError:
            nnp = None
        if nnp != ["0"] or not os.access(probe.SUDO, os.X_OK):
            raise AccountError("the entry account needs sudo. Use a Linux host that permits sudo")
        pids = self._scan()
        if pids:
            raise AccountError(f"the entry account has live process IDs {pids}. Stop them first")
        self.stop_all()
        try:
            self._check_jobs()
            rights = self._probe("rights", self.account).strip().decode("ascii", errors="replace")
            if rights:
                raise AccountError(
                    _RIGHTS_ERRORS.get(rights, "the entry rights check gave no clear answer")
                )
        except AccountError:
            self._stopped = False
            raise

    def check_paths(
        self,
        *,
        readable: Sequence[Path] = (),
        protected: Sequence[Path] = (),
        private: Sequence[Path] = (),
        trees: Sequence[Path] = (),
    ) -> None:
        """Use the entry account to check the paths that the caller supplies."""
        checks = [
            (mode, str(path.absolute()))
            for mode, paths in (
                ("read", readable),
                ("write", protected),
                ("private", private),
                ("tree", trees),
            )
            for path in paths
        ]
        out = self._probe("paths", json.dumps(checks))
        try:
            error = json.loads(out)
        except (ValueError, RecursionError):
            raise AccountError("the entry path probe gave no clear answer") from None
        if error is None:
            return
        if isinstance(error, list) and len(error) == 2 and all(isinstance(v, str) for v in error):
            kind, path = error
            if kind == "read":
                raise AccountError(f"the entry account cannot read {path!r}. Give it read access")
            if kind in ("write", "private"):
                right = "write" if kind == "write" else "read"
                raise AccountError(f"the entry account can {right} {path!r}. Remove that access")
        raise AccountError("the entry path probe gave no clear answer")

    def scratch(self) -> Path:
        """Check the account and make a private, empty scratch folder."""
        self._require_lock()
        if self._scratch is not None:
            raise AccountError("finish the current entry scratch folder before the next test")
        self.check_idle()
        folder = SCRATCH / f"nookku-entry-{secrets.token_hex(16)}"
        self._probe("scratch", str(folder))
        self._scratch = folder
        self._used_scratch = False
        return folder

    def _require_scratch(self, scratch: Path) -> None:
        self._require_stop()
        if self._scratch is None or scratch != self._scratch:
            raise AccountError("use the scratch folder of this runner")

    def start(
        self,
        argv: Sequence[str],
        cwd: Path,
        scratch: Path,
        env: dict[str, str],
        stderr: int = subprocess.PIPE,
    ) -> subprocess.Popen[bytes]:
        """Start the entry with the given variables and its scratch variables."""
        self._require_scratch(scratch)
        if self._used_scratch:
            raise AccountError("make a new scratch folder for each test")
        if stderr not in (subprocess.PIPE, subprocess.DEVNULL):
            raise AccountError("use a pipe or devnull for the entry error stream")
        where = str(scratch)
        full_env = {**env, "HOME": where, "TMPDIR": where, "NOOKKU_TEST_DIR": where}
        packet = _packet(argv, cwd, full_env)
        helper_python = Path(PYTHON)
        self.check_paths(
            readable=(cwd, helper_python),
            protected=(helper_python, Path(sys.executable)),
            trees=(cwd, Path(__file__).parent, Path(sysconfig.get_path("stdlib"))),
        )
        self._stopped = False
        self._used_scratch = True
        proc = self._spawn(
            BOOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
        )
        assert proc.stdin is not None
        try:
            _write_packet(proc.stdin, packet)
        except (AccountError, OSError):
            with suppress(OSError):
                proc.stdin.close()
            self._abandon(proc)
            raise AccountError("cannot send the entry start object. Check sudo") from None
        return proc

    def discard(self, scratch: Path) -> None:
        """Remove the scratch folder after a proven stop."""
        self._require_scratch(scratch)
        self._probe("remove", str(scratch))
        self._scratch = None

    def collect(self, scratch: Path, to: Path) -> list[str]:
        """Copy the entry files into a protected test folder, then remove scratch."""
        self._require_scratch(scratch)
        self._check_jobs()
        self.check_paths(protected=(to,))
        moved: list[Path] = []
        try:
            with TemporaryDirectory(dir=to) as tmp:
                stage = Path(tmp)
                proc = self._spawn(PROBE, "collect", str(scratch), stdout=subprocess.PIPE)
                assert proc.stdout is not None
                try:
                    with proc.stdout:
                        names = _read_files(proc.stdout, stage)
                    if proc.wait(HELPER_WAIT):
                        raise AccountError("the entry file copy failed. Check the scratch files")
                finally:
                    if proc.poll() is None:
                        self._abandon(proc)
                roots = sorted(stage.iterdir())
                if any(os.path.lexists(to / path.name) for path in roots):
                    raise AccountError("the test folder already has entry files")
                for path in roots:
                    target = to / path.name
                    path.rename(target)
                    moved.append(target)
                self.discard(scratch)
        except (OSError, subprocess.TimeoutExpired, AccountError) as error:
            for path in moved:
                # The gate made these folders and the entry account cannot change them.
                shutil.rmtree(path)
            if isinstance(error, AccountError):
                raise
            raise AccountError("cannot finish the entry file copy. Check the test folder") from None
        return names
