"""Run an entry as a second account on Linux."""

from __future__ import annotations

import inspect
import io
import json
import os
import re
import secrets
import selectors
import shutil
import stat
import struct
import subprocess
import sys
import sysconfig
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from types import TracebackType
from typing import IO, TYPE_CHECKING

from nookku import entry_probe as probe

if TYPE_CHECKING:
    from _typeshed import WriteableBuffer

if os.name == "posix":
    import fcntl
    import pwd

PYTHON = "/usr/bin/python3"
PROC = Path("/proc")
ETC = Path("/etc")
SCRATCH = Path("/tmp")
STOP_LIMIT = 10.0
POLL = 0.02
KILL_WAIT = 1.0
HELPER_WAIT = 10.0
PATH_WAIT = 60.0
COLLECT_LIMIT = 60.0
SCRATCH_NAME = re.compile(r"nookku-entry-[0-9a-f]{32}")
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
import signal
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
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
    os.execvpe(what["argv"][0], what["argv"], what["env"])
except (OSError, ValueError, TypeError) as error:
    # Only the text of the system: another message can hold a value of the packet.
    if isinstance(error, OSError) and error.strerror:
        print("cannot start the command:", error.strerror, file=sys.stderr)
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
            except (FileNotFoundError, ProcessLookupError):
                continue
            seen += 1
            if task_state != "Z" and (uid in uids or uid in task_uids):
                return True
    except (FileNotFoundError, ProcessLookupError):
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
            except (FileNotFoundError, ProcessLookupError):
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


def _mapped_files() -> list[Path]:
    files: dict[Path, None] = {}
    try:
        for line in os.fsdecode((PROC / "self/maps").read_bytes()).split("\n"):
            if not line:
                continue
            _, _, _, device, inode, *names = line.split(None, 5)
            if (
                device == "00:00"
                and inode == "0"
                and (not names or (names[0].startswith("[") and names[0].endswith("]")))
            ):
                continue
            (name,) = names
            if not name.startswith("/") or name.endswith(" (deleted)") or "\\012" in name:
                raise ValueError
            path = Path(name)
            if path not in files and stat.S_ISREG(path.stat().st_mode):
                files[path] = None
    except (OSError, ValueError):
        raise AccountError(
            "cannot check the files in /proc/self/maps. Check the gate runtime"
        ) from None
    return list(files)


def _subid_lines(path: Path) -> Iterator[bytes]:
    try:
        try:
            source = path.open("rb")
        except FileNotFoundError:
            return
        with source:
            yield from source
    except OSError:
        raise AccountError(f"cannot read {path}. Give the gate read access") from None


def _check_subids(name: str, uid: int) -> None:
    config = ETC / "nsswitch.conf"
    for line in _subid_lines(config):
        key, sep, value = line.partition(b"#")[0].partition(b":")
        if sep and key.strip() == b"subid" and value.split() != [b"files"]:
            raise AccountError(
                f"cannot check the subordinate IDs in {config}. Set the subid source to files"
            )
    account = os.fsencode(name)
    number = str(uid).encode("ascii")
    for path in (ETC / "subuid", ETC / "subgid"):
        for rule in _subid_lines(path):
            owner, sep, _ = rule.partition(b":")
            if sep and (owner == account or owner.lstrip(b"0") == number):
                raise AccountError(
                    f"the entry account has a range in {path}. "
                    "Remove the range with usermod or use a system account with no range"
                )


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


class _CollectPipe(io.FileIO):
    def __init__(self, fd: int, selector: selectors.BaseSelector, deadline: float) -> None:
        super().__init__(fd, "rb", closefd=False)
        self.selector = selector
        self.deadline = deadline

    def readinto(self, buffer: WriteableBuffer, /) -> int:
        while True:
            left = self.deadline - time.monotonic()
            if left <= 0 or not self.selector.select(left):
                raise AccountError("the entry file copy timed out. Check the scratch files")
            count = super().readinto(buffer)
            if count is not None:
                return count


def _make_copy_folders(folder: Path, name: str) -> None:
    for part in reversed(Path(name).parents):
        path = folder / part
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            continue
        path.chmod(0o700)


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
            _make_copy_folders(folder, name)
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
    "sudo-unknown": (
        "cannot check the sudo rights of the entry account. With sudo from sudo.ws, ask the "
        "administrator to add Defaults:{account} listpw=never to sudoers. "
        "This lets sudo list the rights without a password"
    ),
    "docker-rights": "the entry account can write the Docker socket. Remove its access",
    "docker-unknown": "cannot check access to the Docker socket. Check the socket path",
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
        self._lock_dir: int = -1
        self._record: Path
        self._stopped = False
        self._scratch: Path | None = None
        self._used_scratch = False
        self._pending: list[subprocess.Popen[bytes]] = []

    def __enter__(self) -> AccountRunner:
        if self._lock is not None:
            raise AccountError("this runner already holds the entry account lock")
        fd = None
        parent = None
        try:
            home = Path(pwd.getpwuid(os.getuid()).pw_dir)
            folder = home / ".nookku"
            folder.mkdir(mode=0o700, exist_ok=True)
            parent = os.open(folder, probe.DIR_FLAGS)
            info = os.fstat(parent)
            if info.st_uid != os.getuid() or info.st_mode & 0o022:
                raise PermissionError
            name = f"entry-{self.uid}.lock"
            fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=parent)
            if not self._gate_file(os.fstat(fd)):
                raise PermissionError
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (KeyError, OSError) as error:
            if fd is not None:
                os.close(fd)
            if parent is not None:
                os.close(parent)
            if isinstance(error, BlockingIOError):
                raise AccountError("another run holds the entry account lock") from None
            raise AccountError(
                "cannot lock the entry account. Check the gate home folder"
            ) from None
        self._lock = fd
        self._lock_dir = parent
        self._record = folder / f"entry-{self.uid}.scratch"
        return self

    @staticmethod
    def _gate_file(info: os.stat_result) -> bool:
        return stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        assert self._lock is not None
        try:
            if not self._stopped and (self._used_scratch or self._pending):
                try:
                    self.stop_all()
                except (AccountError, OSError) as cause:
                    failure = cause if isinstance(cause, NotStopped) else NotStopped([])
                    if error is None:
                        if failure is cause:
                            raise
                        raise failure from cause
                    note = str(failure) if failure is cause else f"{failure}. {cause}"
                    add_note = getattr(error, "add_note", None)
                    if add_note is not None:
                        add_note(note)
                    else:
                        error.__dict__.setdefault("__notes__", []).append(note)
        finally:
            self._stopped = False
            self._used_scratch = False
            self._scratch = None
            os.close(self._lock_dir)
            os.close(self._lock)
            self._lock = None
            self._lock_dir = -1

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

    def stop(self, proc: subprocess.Popen[bytes], grace: float) -> None:
        """Close stdin, give the entry time to exit, then prove the stop."""
        self._require_lock()
        try:
            if proc.stdin is not None and not proc.stdin.closed:
                os.set_blocking(proc.stdin.fileno(), False)
                with suppress(BrokenPipeError, BlockingIOError):
                    proc.stdin.close()
            with suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=max(0, grace))
        finally:
            try:
                self.stop_all()
            finally:
                try:
                    proc.wait(timeout=HELPER_WAIT)
                except subprocess.TimeoutExpired:
                    if self._stopped:
                        raise AccountError(
                            "cannot reap the entry after the stop. Check sudo"
                        ) from None

    def _probe(self, *args: str) -> bytes:
        self._require_stop()
        proc = self._spawn(PROBE, *args, stdout=subprocess.PIPE)
        try:
            out, _ = proc.communicate(timeout=PATH_WAIT if args[0] == "paths" else HELPER_WAIT)
        except subprocess.TimeoutExpired:
            self._abandon(proc)
            raise AccountError("the entry probe timed out. Check the entry account") from None
        if proc.returncode:
            raise AccountError("the entry probe failed. Check sudo, Python and the probe paths")
        return out

    def _check_jobs(self) -> None:
        reason = self._probe("jobs", self.account).strip().decode("ascii", errors="replace")
        if reason != "clear":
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
        _check_subids(self.account, self.uid)
        pids = self._scan()
        if pids:
            raise AccountError(f"the entry account has live process IDs {pids}. Stop them first")
        self.stop_all()
        try:
            self._check_jobs()
            rights = self._probe("rights", self.account).strip().decode("ascii", errors="replace")
            if rights != "clear":
                message = _RIGHTS_ERRORS.get(rights, "the entry rights check gave no clear answer")
                raise AccountError(message.format(account=self.account))
            if self._scratch is None:
                old = self._read_scratch_record()
                if old is not None:
                    self._remove_recorded_scratch(old)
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
        checks = dict.fromkeys(
            (mode, str(path.absolute()))
            for mode, paths in (
                ("read", readable),
                ("write", protected),
                ("private", private),
                ("tree", probe.tree_roots(trees)),
            )
            for path in paths
        )
        out = self._probe("paths", json.dumps(list(checks)))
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

    def _scratch_error(self) -> AccountError:
        return AccountError(
            f"cannot clear scratch record {str(self._record)!r}. Check it as the gate account"
        )

    def _read_scratch_record(self) -> Path | None:
        self._require_stop()
        try:
            try:
                info = os.stat(self._record.name, dir_fd=self._lock_dir, follow_symlinks=False)
            except FileNotFoundError:
                return None
            if not self._gate_file(info) or stat.S_IMODE(info.st_mode) != 0o600:
                raise ValueError
            fd = os.open(self._record.name, probe.READ_FLAGS, dir_fd=self._lock_dir)
            with os.fdopen(fd, "rb") as record:
                opened = os.fstat(record.fileno())
                if not os.path.samestat(info, opened) or not self._gate_file(opened):
                    raise ValueError
                limit = len(os.fsencode(SCRATCH / "nookku-entry-")) + 32
                raw = os.fsdecode(record.read(limit + 1))
            folder = Path(raw)
            if (
                str(folder) != raw
                or folder.parent != SCRATCH
                or not SCRATCH_NAME.fullmatch(folder.name)
            ):
                raise ValueError
        except (OSError, ValueError):
            raise self._scratch_error() from None
        return folder

    def _write_scratch_record(self, folder: Path) -> None:
        self._require_stop()
        temp = f".{self._record.name}.{secrets.token_hex(16)}"
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
            fd = os.open(temp, flags, 0o600, dir_fd=self._lock_dir)
            try:
                with os.fdopen(fd, "wb") as record:
                    os.fchmod(record.fileno(), 0o600)
                    record.write(os.fsencode(folder))
                    record.flush()
                    os.fsync(record.fileno())
                os.replace(
                    temp, self._record.name, src_dir_fd=self._lock_dir, dst_dir_fd=self._lock_dir
                )
            finally:
                with suppress(FileNotFoundError):
                    os.unlink(temp, dir_fd=self._lock_dir)
            os.fsync(self._lock_dir)
        except OSError:
            raise AccountError(
                f"cannot write scratch record {str(self._record)!r}. Check the gate home folder"
            ) from None

    def _remove_recorded_scratch(self, folder: Path) -> None:
        try:
            self._probe("remove", str(folder))
            os.unlink(self._record.name, dir_fd=self._lock_dir)
            os.fsync(self._lock_dir)
        except (OSError, AccountError):
            raise self._scratch_error() from None

    def scratch(self) -> Path:
        """Check the account and make a private, empty scratch folder."""
        self._require_lock()
        if self._scratch is not None:
            raise AccountError("finish the current entry scratch folder before the next test")
        self.check_idle()
        folder = SCRATCH / f"nookku-entry-{secrets.token_hex(16)}"
        self._write_scratch_record(folder)
        self._probe("scratch", str(folder))
        self._scratch = folder
        self._used_scratch = False
        return folder

    def _require_scratch(self, scratch: Path) -> None:
        self._require_stop()
        if self._scratch is None or scratch != self._scratch:
            raise AccountError("use the scratch folder of this runner")
        if self._read_scratch_record() != scratch:
            raise self._scratch_error()

    def private_paths(self) -> tuple[Path, Path]:
        """The account lock and its scratch record."""
        self._require_lock()
        return self._record.with_suffix(".lock"), self._record

    def runtime_paths(self, cwd: Path) -> list[tuple[str, Path]]:
        """The gate and runner paths and their access checks."""
        helper_python = Path(PYTHON)
        mapped = _mapped_files()
        try:
            stdlib = json.loads(self._probe("stdlib"))
            if not isinstance(stdlib, str) or not Path(stdlib).is_absolute() or "\0" in stdlib:
                raise ValueError
        except (ValueError, RecursionError):
            raise AccountError("the entry Python gave no clear stdlib path") from None
        runtime = sysconfig.get_paths()
        return [
            ("read", cwd),
            ("read", helper_python),
            *(("write", p) for p in (helper_python, Path(sys.executable), *mapped)),
            *(
                ("tree", p)
                for p in (
                    cwd,
                    Path(__file__).parent,
                    Path(runtime["stdlib"]),
                    Path(runtime["purelib"]),
                    Path(runtime["platlib"]),
                    Path(stdlib),
                    *(Path(path) for path in sys.path),
                )
            ),
        ]

    def check_runtime(self, cwd: Path, *, paths: Sequence[tuple[str, Path]] = ()) -> None:
        """Check the protected runtime and any other trusted paths supplied by the gate."""
        if not paths:
            paths = self.runtime_paths(cwd)
        self.check_paths(
            readable=[path for mode, path in paths if mode == "read"],
            protected=[path for mode, path in paths if mode == "write"],
            private=[path for mode, path in paths if mode == "private"],
            trees=[path for mode, path in paths if mode == "tree"],
        )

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
        self.check_runtime(cwd)
        self._stopped = False
        proc = self._spawn(
            BOOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
        )
        self._used_scratch = True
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
        self._remove_recorded_scratch(scratch)
        self._scratch = None

    def collect(self, scratch: Path, to: Path, *, keep_on_discard_error: bool = True) -> list[str]:
        """Copy the entry files into a protected test folder, then remove scratch."""
        self._require_scratch(scratch)
        self._check_jobs()
        self.check_paths(protected=(to,))
        moved: list[Path] = []
        try:
            with TemporaryDirectory(dir=to) as tmp:
                stage = Path(tmp)
                deadline = time.monotonic() + COLLECT_LIMIT
                proc = self._spawn(PROBE, "collect", str(scratch), stdout=subprocess.PIPE)
                assert proc.stdout is not None
                try:
                    with proc.stdout, selectors.DefaultSelector() as selector:
                        fd = proc.stdout.fileno()
                        os.set_blocking(fd, False)
                        selector.register(fd, selectors.EVENT_READ)
                        with io.BufferedReader(_CollectPipe(fd, selector, deadline)) as source:
                            names = _read_files(source, stage)
                    left = deadline - time.monotonic()
                    if left <= 0:
                        raise subprocess.TimeoutExpired("entry file copy", COLLECT_LIMIT)
                    status = proc.wait(left)
                    if time.monotonic() >= deadline:
                        raise subprocess.TimeoutExpired("entry file copy", COLLECT_LIMIT)
                    if status:
                        raise AccountError("the entry file copy failed. Check the scratch files")
                except subprocess.TimeoutExpired:
                    raise AccountError(
                        "the entry file copy timed out. Check the scratch files"
                    ) from None
                finally:
                    if proc.poll() is None:
                        self._abandon(proc)
                roots = sorted(stage.iterdir())
                if any(os.path.lexists(to / path.name) for path in roots):
                    raise AccountError("the test folder already has entry files")
                if not keep_on_discard_error:
                    self.discard(scratch)
                for path in roots:
                    target = to / path.name
                    path.rename(target)
                    moved.append(target)
        except (OSError, AccountError) as error:
            for path in moved:
                # The gate made these folders and the entry account cannot change them.
                shutil.rmtree(path)
            if isinstance(error, AccountError):
                raise
            raise AccountError("cannot finish the entry file copy. Check the test folder") from None
        if keep_on_discard_error:
            try:
                self.discard(scratch)
            except AccountError as error:
                raise AccountError(f"entry file copies were kept. {error}") from None
        return names
