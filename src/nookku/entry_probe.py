"""Read paths and copy files with the rights of the entry account."""

from __future__ import annotations

import ctypes
import errno
import json
import os
import re
import stat
import subprocess
import sys
import sysconfig
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

SUDO = "/usr/bin/sudo"
SYSTEMD_STATE = Path("/var/lib/systemd")
TOOL_ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C"}
FILE_BYTES = 64 * 1024**2
TOTAL_BYTES = 512 * 1024**2
FILE_COUNT = 10_000
DEPTH = 32
HEADER_BYTES = 32 * 1024
BLOCK = 64 * 1024
# These are the session folders that the bridge reads.
ROOTS = (("app-state",), (".claude", "projects"), (".claude", "sessions"), (".codex", "sessions"))
READ_FLAGS = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
DIR_FLAGS = READ_FLAGS | getattr(os, "O_DIRECTORY", 0)

if os.name == "posix":
    _libc_access = ctypes.CDLL(None, use_errno=True).access
    _libc_access.argtypes = (ctypes.c_char_p, ctypes.c_int)
    _libc_access.restype = ctypes.c_int


def _access_errno(path: str | Path, mode: int) -> int:
    name = os.fsencode(path)
    if b"\0" in name:
        raise ValueError
    return 0 if _libc_access(name, mode) == 0 else ctypes.get_errno()


def _access(path: str | Path, mode: int) -> bool:
    # os.access gives the same result for denied access and for other errors.
    error = _access_errno(path, mode)
    if error in (errno.EACCES, errno.EPERM, errno.ENOENT, errno.ENOTDIR, errno.EROFS):
        return False
    if error:
        raise OSError(error, os.strerror(error), path)
    return True


def _tool(*args: str) -> tuple[int, str]:
    result = subprocess.run(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=TOOL_ENV,
        timeout=2,
    )
    return result.returncode, result.stdout.decode("ascii", errors="replace")


def job_state(tool: str, account: str, code: int, output: str) -> str:
    """Return clear, jobs or unknown for the output of cron or at."""
    if code == 0:
        return "jobs" if output else "clear"
    cron_denied = (
        f"You ({account}) are not allowed to use this program (crontab)\n"
        "See crontab(1) for more information"
    )
    clear = (
        (f"no crontab for {account}", cron_denied)
        if tool == "cron"
        else ("You do not have permission to use atq.",)
    )
    return "clear" if code == 1 and output.removesuffix("\n") in clear else "unknown"


def linger_state(uid: int, code: int, output: str) -> str:
    """Return clear, jobs or unknown for the answer from the login manager."""
    output = output.removesuffix("\n")
    if code == 0 and output in ("Linger=yes", "Linger=no"):
        return "jobs" if output == "Linger=yes" else "clear"
    absent = f"Failed to get user: User ID {uid} is not logged in or lingering"
    return "clear" if code == 1 and output == absent else "unknown"


def _linger_file_state(account: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9._-]+", account):
        return "unknown"
    try:
        if not stat.S_ISDIR(SYSTEMD_STATE.lstat().st_mode):
            return "unknown"
    except OSError:
        return "unknown"
    folder = SYSTEMD_STATE / "linger"
    try:
        if not stat.S_ISDIR(folder.lstat().st_mode):
            return "unknown"
        (folder / account).lstat()
    except FileNotFoundError:
        return "clear"
    except OSError:
        return "unknown"
    return "jobs"


def _jobs(account: str) -> str:
    for kind, argv in (("cron", ("/usr/bin/crontab", "-l")), ("at", ("/usr/bin/atq",))):
        try:
            state = job_state(kind, account, *_tool(*argv))
        except (OSError, subprocess.TimeoutExpired):
            state = "unknown"
        if state != "clear":
            return f"{kind}-{state}"
    try:
        state = linger_state(
            os.getuid(), *_tool("/usr/bin/loginctl", "show-user", "-p", "Linger", str(os.getuid()))
        )
    except (OSError, subprocess.TimeoutExpired):
        state = "unknown"
    # Logind can forget the user. Check the linger file after loginctl.
    file_state = _linger_file_state(account)
    if file_state != "clear":
        state = file_state
    return "" if state == "clear" else f"linger-{state}"


def _rights(account: str) -> str:
    try:
        code, output = _tool(SUDO, "-n", "-l")
    except (OSError, subprocess.TimeoutExpired):
        return "sudo-unknown"
    if code == 0:
        return "sudo-rights"
    denied = re.fullmatch(
        rf"(?:Sorry, user {re.escape(account)} (?:may not|is not allowed to) run sudo on \S+\."
        rf"|{re.escape(account)} is not in the sudoers file\.)",
        output.removesuffix("\n").removeprefix("sudo: "),
    )
    if code != 1 or not denied:
        return "sudo-unknown"
    try:
        return "docker-rights" if _access("/var/run/docker.sock", os.W_OK) else ""
    except OSError:
        return "docker-unknown"


def _can_change(path: Path, info: os.stat_result, child: Path | None) -> bool:
    if info.st_uid == os.getuid():
        return True
    if not _access(path, os.W_OK):
        return False
    if child is None or not info.st_mode & stat.S_ISVTX:
        return True
    # A sticky folder lets a user replace only an item that the user owns.
    try:
        return child.lstat().st_uid == os.getuid()
    except FileNotFoundError:
        return True


def _writable(path: Path) -> Path | None:
    if not path.is_absolute():
        raise ValueError
    links = 0
    parts = list(path.parts[1:])
    part = Path("/")
    while True:
        child = part / parts[0] if parts else None
        try:
            info = part.lstat()
        except (FileNotFoundError, PermissionError):
            # A missing item has the rights of its parent. A private folder blocks access.
            return None
        if stat.S_ISLNK(info.st_mode):
            if info.st_uid == os.getuid():
                return part
            target = Path(os.readlink(part))
            links += 1
            if links > 40:
                raise ValueError
            if target.is_absolute():
                part, parts = Path("/"), [*target.parts[1:], *parts]
            else:
                part, parts = part.parent, [*target.parts, *parts]
            continue
        if _can_change(part, info, child):
            return part
        if not parts:
            return None
        name = parts.pop(0)
        part = part.parent if name == ".." else part / name


def tree_roots(paths: Sequence[Path]) -> list[Path]:
    """Keep one check per tree. Keep paths that can pass through a link."""
    trees = dict.fromkeys(path.absolute() for path in paths)
    roots = []
    for path in trees:
        if ".." not in path.parts and any(parent in trees for parent in path.parents):
            try:
                parts = (*reversed(path.parents), path)
                if not any(stat.S_ISLNK(part.lstat().st_mode) for part in parts):
                    continue
            except OSError:
                pass  # Keep the tree if a path part cannot be checked.
        roots.append(path)
    return roots


def _tree_writable(path: Path, parents: frozenset[tuple[int, int]] = frozenset()) -> Path | None:
    change = _writable(path)
    if change is not None:
        return change
    try:
        info = path.stat()
    except (FileNotFoundError, PermissionError):
        return None
    identity = (info.st_dev, info.st_ino)
    if not stat.S_ISDIR(info.st_mode) or identity in parents:
        return None
    if not _access(path, os.X_OK):
        return None
    for child in path.iterdir():
        change = _tree_writable(child, parents | {identity})
        if change is not None:
            return change
    return None


def _path_error(mode: str, path: Path) -> tuple[str, str] | None:
    if mode in ("read", "private"):
        try:
            info = path.stat()
        except (FileNotFoundError, PermissionError):
            if mode == "read":
                return "read", str(path)
        else:
            search = stat.S_ISDIR(info.st_mode)
            if mode == "read":
                access = os.R_OK | (os.X_OK if search else 0)
                return None if _access(path, access) else ("read", str(path))
            if _access(path, os.R_OK) or (search and _access(path, os.X_OK)):
                return "private", str(path)
    change = _tree_writable(path) if mode == "tree" else _writable(path)
    return ("write", str(change)) if change is not None else None


def valid_name(name: str) -> bool:
    """True if a file name is in a copy folder and has safe path parts."""
    parts = tuple(name.split("/"))
    if len(parts) > DEPTH or "\0" in name or any(p in ("", ".", "..") for p in parts):
        return False
    # Linux file names are bytes. Do not accept a name that cannot become a file name.
    try:
        os.fsencode(name)
    except UnicodeError:
        return False
    return _copy_file(parts)


def _copy_file(parts: tuple[str, ...]) -> bool:
    if len(parts) >= 2 and parts[0] == "app-state":
        return True
    if parts[:2] == (".claude", "projects"):
        return len(parts) == 4 and parts[-1].endswith(".jsonl")
    if parts[:2] == (".claude", "sessions"):
        return len(parts) == 3 and parts[-1].endswith(".json")
    if parts[:2] == (".codex", "sessions"):
        return (
            len(parts) == 6
            and re.fullmatch(r"[0-9]{4}/[0-9]{2}/[0-9]{2}", "/".join(parts[2:5])) is not None
            and parts[-1].startswith("rollout-")
            and parts[-1].endswith(".jsonl")
        )
    return False


@contextmanager
def _open_item(name: str, parent: int, *, directory: bool = False) -> Iterator[int]:
    # Check the type before and after open. Open relative to the parent that we checked.
    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    correct_type = stat.S_ISDIR if directory else stat.S_ISREG
    if not correct_type(info.st_mode) or info.st_uid != os.getuid():
        raise ValueError
    if not directory and info.st_nlink != 1:
        raise ValueError
    fd = os.open(name, DIR_FLAGS if directory else READ_FLAGS, dir_fd=parent)
    try:
        opened = os.fstat(fd)
        if not os.path.samestat(info, opened) or info.st_mode != opened.st_mode:
            raise ValueError
        if opened.st_uid != os.getuid() or (not directory and opened.st_nlink != 1):
            raise ValueError
        yield fd
    finally:
        os.close(fd)


def _files(
    folder: int,
    prefix: tuple[str, ...],
) -> Iterator[tuple[str, int]]:
    if len(prefix) >= DEPTH:
        raise ValueError
    for name in sorted(os.listdir(folder)):
        mode = os.stat(name, dir_fd=folder, follow_symlinks=False).st_mode
        with _open_item(name, folder, directory=stat.S_ISDIR(mode)) as fd:
            parts = (*prefix, name)
            if stat.S_ISDIR(mode):
                yield from _files(fd, parts)
            elif _copy_file(parts):
                yield "/".join(parts), fd


def _root_files(
    folder: int, prefix: tuple[str, ...], rest: tuple[str, ...]
) -> Iterator[tuple[str, int]]:
    if not rest:
        yield from _files(folder, prefix)
        return
    name, *tail = rest
    try:
        os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return
    with _open_item(name, folder, directory=True) as fd:
        yield from _root_files(fd, (*prefix, name), tuple(tail))


def _header(out: BinaryIO, frame: dict[str, object]) -> None:
    header = json.dumps(frame, ensure_ascii=True).encode("ascii") + b"\n"
    if len(header) > HEADER_BYTES:
        raise ValueError
    out.write(header)


def _stamp(info: os.stat_result) -> tuple[int, ...]:
    return (
        info.st_mode,
        info.st_uid,
        info.st_nlink,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def send_files(scratch: Path, out: BinaryIO) -> None:
    """Send regular files, then one end frame."""
    count = total = 0
    fd = os.open(scratch, DIR_FLAGS)
    try:
        if os.fstat(fd).st_uid != os.getuid():
            raise ValueError
        for root in ROOTS:
            for name, item in _root_files(fd, (), root):
                info = os.fstat(item)
                left = info.st_size
                count += 1
                total += left
                if count > FILE_COUNT or left > FILE_BYTES or total > TOTAL_BYTES:
                    raise ValueError
                if not valid_name(name):
                    raise ValueError
                _header(out, {"type": "file", "name": name, "size": left})
                while left:
                    block = os.read(item, min(BLOCK, left))
                    if not block:
                        raise ValueError
                    out.write(block)
                    left -= len(block)
                if os.read(item, 1) or _stamp(info) != _stamp(os.fstat(item)):
                    raise ValueError
    finally:
        os.close(fd)
    _header(out, {"end": True})


def _remove_folder(parent: int, name: str) -> None:
    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise ValueError
    flags = getattr(os, "O_PATH", os.O_RDONLY) | os.O_NOFOLLOW | os.O_DIRECTORY
    fd = os.open(name, flags, dir_fd=parent)
    try:
        if not os.path.samestat(info, os.fstat(fd)):
            raise ValueError
        if info.st_mode & 0o700 != 0o700:
            mode = stat.S_IMODE(info.st_mode) | 0o700
            if hasattr(os, "O_PATH"):
                # Use the kernel link to the open folder. The folder can have mode 000.
                os.chmod(f"/proc/self/fd/{fd}", mode)
            else:
                os.fchmod(fd, mode)
        folder = os.open(".", DIR_FLAGS, dir_fd=fd)
        try:
            for child in os.listdir(folder):
                mode = os.stat(child, dir_fd=folder, follow_symlinks=False).st_mode
                if stat.S_ISDIR(mode):
                    _remove_folder(folder, child)
                else:
                    os.unlink(child, dir_fd=folder)
        finally:
            os.close(folder)
        if not os.path.samestat(info, os.stat(name, dir_fd=parent, follow_symlinks=False)):
            raise ValueError
        os.rmdir(name, dir_fd=parent)
    finally:
        os.close(fd)


def _remove_scratch(scratch: Path) -> None:
    parent = os.open(scratch.parent, DIR_FLAGS)
    try:
        try:
            os.stat(scratch.name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return
        _remove_folder(parent, scratch.name)
    finally:
        os.close(parent)


def _main(args: list[str]) -> None:
    action, *params = args
    if action == "jobs":
        print(_jobs(params[0]) or "clear")
    elif action == "rights":
        print(_rights(params[0]) or "clear")
    elif action == "stdlib":
        print(json.dumps(sysconfig.get_path("stdlib")))
    elif action == "paths":
        checks = json.loads(params[0])
        for mode, text in checks:
            error = _path_error(mode, Path(text))
            if error:
                print(json.dumps(error))
                return
        print("null")
    elif action == "scratch":
        Path(params[0]).mkdir(mode=0o700)
    elif action == "collect":
        send_files(Path(params[0]), sys.stdout.buffer)
    elif action == "remove":
        _remove_scratch(Path(params[0]))
    else:
        raise ValueError


if __name__ == "__main__":
    try:
        _main(sys.argv[1:])
    except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired):
        # The entry can choose file names. Do not send them in an error.
        sys.exit(1)
