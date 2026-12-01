"""The seal of a test folder (SPEC.md section 7.4).

At the end of a test, the bridge writes the SHA-256 of each sealed file to seal.json and a copy
to ~/.nookku/seals/<test-id>.json. The seal refuses symbolic links and special files.
`verify` finds changes after the end. A model that changes a record must also change both seals.
"""

from __future__ import annotations

import errno
import json
import os
import stat
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO

from nookku.record import loads

SEAL = "seal.json"
DENIED = "denied.jsonl"
# Files that change after the end: the evaluation, the bridge log, the seal and the denies.
UNSEALED = {"report.md", "bridge.log", SEAL, DENIED}
VERSION = 1
_READ_FLAGS = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)


class _UnsafeTree(OSError):
    """The seal cannot use a member of the test folder."""


def home() -> Path:
    return Path(os.environ.get("NOOKKU_HOME") or Path.home() / ".nookku")


def old_home() -> Path:
    """The home folder of verbatim-relay 0.3.x and earlier. It holds old seal copies."""
    return Path(os.environ.get("VERBATIM_RELAY_HOME") or Path.home() / ".verbatim-relay")


def copy_path(test: str, base: Path | None = None) -> Path:
    """The seal copy of a test. If no copy is in home() but one is in old_home(), use that one,
    so that `verify` still finds the copy of a test that verbatim-relay sealed."""
    if base is not None:
        return base / "seals" / f"{test}.json"
    new = home() / "seals" / f"{test}.json"
    old = old_home() / "seals" / f"{test}.json"
    return old if not new.exists() and old.exists() else new


def sha256_of(data: bytes) -> str:
    import hashlib  # here, so that a hook event stays fast (#214)

    return hashlib.sha256(data).hexdigest()


@contextmanager
def _open_checked(
    path: Path | str, info: os.stat_result, *, directory: bool = False, parent: int | None = None
) -> Iterator[int]:
    flags = _READ_FLAGS | (os.O_DIRECTORY if directory else 0)
    try:
        fd = os.open(path, flags, dir_fd=parent)
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.ENOTDIR, errno.ENOENT, errno.ENXIO):
            raise _UnsafeTree(f"{path!s} changed during the seal check") from e
        raise
    try:
        opened = os.fstat(fd)
        if not directory and not stat.S_ISREG(opened.st_mode):
            raise _UnsafeTree(f"{path!s} is not a regular file")
        if not os.path.samestat(info, opened):
            raise _UnsafeTree(f"{path!s} changed during the seal check")
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _regular_file(
    path: Path | str, info: os.stat_result | None = None, parent: int | None = None
) -> Iterator[BinaryIO]:
    if info is None:
        info = os.stat(path, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode):
        raise _UnsafeTree(f"{path!s} is not a regular file")
    with _open_checked(path, info, parent=parent) as fd, os.fdopen(fd, "rb", closefd=False) as f:
        yield f


def _sha256(path: Path | str, info: os.stat_result, parent: int | None = None) -> str:
    import hashlib  # here, so that a hook event stays fast (#214)

    h = hashlib.sha256()
    with _regular_file(path, info, parent) as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def _scan(fd: int, prefix: str, out: dict[str, str] | None) -> None:
    # Open children relative to the open folder so a rename cannot redirect a read.
    for name in sorted(os.listdir(fd)):
        rel = prefix + name
        try:
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError as e:
            raise _UnsafeTree(f"{rel} changed during the seal check") from e
        if stat.S_ISDIR(info.st_mode):
            with _open_checked(name, info, directory=True, parent=fd) as child:
                _scan(child, rel + "/", out)
        elif stat.S_ISLNK(info.st_mode):
            raise _UnsafeTree(f"{rel} is a symbolic link. Use a regular file or folder")
        elif not stat.S_ISREG(info.st_mode):
            raise _UnsafeTree(f"{rel} is not a regular file or folder. Remove it")
        elif out is not None and rel not in UNSEALED:
            out[rel] = _sha256(name, info, fd)


def _scan_folder(folder: Path, out: dict[str, str] | None) -> None:
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise _UnsafeTree(f"{folder} is not a regular folder. Use a regular folder")
    with _open_checked(folder, info, directory=True) as fd:
        _scan(fd, "", out)


def hashes(folder: Path) -> dict[str, str]:
    """The SHA-256 of each sealed file by its path. Raise OSError if the folder cannot be sealed."""
    out: dict[str, str] = {}
    _scan_folder(folder, out)
    return out


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    replace_file(path, (json.dumps(data, indent=1, sort_keys=True) + "\n").encode("utf-8"))


def write(folder: Path, base: Path | None = None) -> str | None:
    """Seal the folder. Return the error of the copy, or None if the copy was written."""
    data: dict[str, Any] = {
        "v": VERSION,
        "test": folder.name,
        "sealed": time.time(),
        "files": hashes(folder),
    }
    error = None
    try:
        _write(copy_path(folder.name, base), {**data, "copy": True})
    except OSError as e:
        error = f"{type(e).__name__}: {e}"
    _write(folder / SEAL, {**data, "copy": error is None})
    return error


def _read(path: Path) -> dict[str, Any] | None:
    try:
        with _regular_file(path) as f:
            data = loads(f.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    ok = isinstance(data, dict) and isinstance(data.get("files"), dict)
    return data if ok else None


def copy_files(test: str, base: Path | None = None) -> dict[str, Any] | None:
    """The files of the seal copy of a test, outside the test folder, or None if no valid copy
    exists."""
    copy = _read(copy_path(test, base))
    return None if copy is None else dict(copy["files"])


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return all(a.get(k) == b.get(k) for k in ("v", "test", "sealed", "files"))


def verify(folder: Path, base: Path | None = None) -> dict[str, Any]:
    """Compare the folder with its seal and the seal with its copy.

    `copy` is "same", "different", "missing" (the seal names a copy that does not exist) or
    "none" (no copy exists, and the seal says that the bridge could not write one). An existing copy
    is always compared, because a changed seal.json can also say `copy: false`. Without seal.json,
    the copy is the seal.
    """
    seal = _read(folder / SEAL)
    copy = _read(copy_path(folder.name, base))
    ref = seal or copy
    out: dict[str, Any] = {
        "test": folder.name,
        "sealed": seal is not None,
        "intact": False,
        "changed": [],
        "missing": [],
        "added": [],
        "copy": "none",
    }
    if copy is not None:
        assert ref is not None
        out["copy"] = "same" if _same(ref, copy) else "different"
    elif seal is not None and seal.get("copy"):
        out["copy"] = "missing"
    try:
        if ref is None:
            _scan_folder(folder, None)
            return out
        now = hashes(folder)
    except _UnsafeTree as e:
        out["error"] = str(e)
        return out
    except FileNotFoundError:
        if ref is not None:
            out["error"] = "The test folder is missing"
        return out
    files: dict[str, Any] = ref["files"]
    out["changed"] = sorted(k for k in files if k in now and now[k] != files[k])
    out["missing"] = sorted(k for k in files if k not in now)
    out["added"] = sorted(k for k in now if k not in files)
    broken = out["changed"] or out["missing"] or out["added"]
    out["intact"] = seal is not None and not broken and out["copy"] in ("same", "none")
    return out


def can_rebuild(check: dict[str, Any], rebuilt: tuple[str, ...]) -> bool:
    """A trace rebuild needs an intact seal of its sources, or no seal at all."""
    if check.get("error"):
        return False
    if not check["sealed"]:
        return bool(check["copy"] == "none")
    return check["copy"] in ("same", "none") and all(
        name in rebuilt for key in ("changed", "missing", "added") for name in check[key]
    )


def trusted(folder: Path, base: Path | None = None) -> dict[str, Any] | None:
    """The seal that a command starts a change of sealed files from: the copy outside the
    folder, or seal.json if no copy exists. Another user can write the tests folder, so a command
    does not start from seal.json if a copy exists. None if no valid seal exists."""
    return _read(copy_path(folder.name, base)) or _read(folder / SEAL)


def sealed_bytes(folder: Path, files: dict[str, Any], name: str) -> bytes:
    """The bytes of a file of the folder, from 1 read, if their SHA-256 is the SHA-256 in the
    files of a seal. Raise ValueError with the reason."""
    try:
        with _regular_file(folder / name) as f:
            data = f.read()
    except OSError:
        raise ValueError(f"{name} cannot be read.") from None
    if sha256_of(data) != files.get(name):
        raise ValueError(f"{name} is not the file of the seal.")
    return data


def replace_file(path: Path, data: bytes) -> None:
    """Write a file again with new bytes. The write follows no symlink: it makes a new file and
    moves it to the path. Raise OSError."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    tmp.replace(path)


def change(
    folder: Path, before: dict[str, Any], new: dict[str, str], base: Path | None = None
) -> bool:
    """Put the SHA-256 of files that a command wrote into both seals. `before` is the seal that
    the command read before the change (see `trusted`), and `new` has the SHA-256 of the bytes
    that the command wrote, by file name. The seals get no hash that the command reads from the
    folder after the change. Return False, and write no seal, if a sealed file of the folder is
    not the file of `before` or of `new`: the folder changed during the command."""
    files = {**before["files"], **new}
    if hashes(folder) != files:
        return False
    data = {**before, "files": files}
    path = copy_path(folder.name, base)
    copy = bool(before.get("copy")) or path.exists()
    if copy:
        _write(path, {**data, "copy": True})
    _write(folder / SEAL, {**data, "copy": copy})
    return True


def update(folder: Path, names: list[str], base: Path | None = None) -> None:
    """Put the new hashes of the named files into both seals, after a rebuild of the trace."""
    seal = _read(folder / SEAL)
    if seal is None:
        return
    files = {**seal["files"]}
    for name in names:
        path = folder / name
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(info.st_mode):
            files[name] = _sha256(path, info)
    data = {**seal, "files": files}
    if seal.get("copy") or copy_path(folder.name, base).exists():
        _write(copy_path(folder.name, base), {**data, "copy": True})
    _write(folder / SEAL, data)


def summary(result: dict[str, Any]) -> str:
    """One line for the transcript and the CLI."""
    problem = result.get("error")
    if not result["sealed"] and result["copy"] == "none" and not problem:
        return "Seal: none. The records of this test have no seal."
    if result["intact"]:
        extra = " (no copy outside the project)" if result["copy"] == "none" else ""
        return f"Seal: intact{extra}. No record changed after the end of the test."
    parts = [] if result["sealed"] else ["seal.json is missing"]
    if problem:
        parts.append(problem)
    for key, word in (("changed", "changed"), ("missing", "missing"), ("added", "new")):
        if result[key]:
            parts.append(f"{word}: {', '.join(result[key])}")
    if result["copy"] in ("different", "missing"):
        parts.append(f"the copy of the seal is {result['copy']}")
    return f"Seal: BROKEN. {'; '.join(parts)}. Do not trust these records."
