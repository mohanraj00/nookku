"""The project copy of an entry pod (SPEC.md section 7.15, "A run with the pod runner").

The init container of an entry pod gets a copy of the project folder as a tar stream. The copy
does not have the state folder, a Git folder or an answer key.
"""

from __future__ import annotations

import os
import stat
import tarfile
import unicodedata
from collections.abc import Sequence
from pathlib import Path
from typing import IO

from nookku.config import OLD_STATE_DIR, STATE_DIR

# The most bytes of file data and the most paths of a copy. These are chosen values.
BYTES = 1024**3
PATHS = 100_000
GIT = ".git"
BLOCK = 512 * 1024
READ_FLAGS = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)


class CopyError(ValueError):
    """The project cannot be copied."""


def _fold(part: str) -> str:
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", part).casefold())


def _parts(path: str) -> tuple[str, ...]:
    return tuple(
        _fold(part) for part in path.replace("\\", "/").split("/") if part not in ("", ".")
    )


def in_copy(path: str, private: Sequence[str]) -> bool:
    """True if a path of the project is in the copy. `path` and each path of `private` are
    paths from the project folder, with `/` between the parts. `private` has the answer keys
    and the folders of answer keys. Each compare ignores case and uses the Unicode form NFC."""
    parts = _parts(path)
    if not parts:
        return True
    if parts[0] in (_fold(STATE_DIR), _fold(OLD_STATE_DIR)) or _fold(GIT) in parts:
        return False
    return not any(top and parts[: len(top)] == top for top in map(_parts, private))


def _key_files(root: Path, private: Sequence[str]) -> set[tuple[int, int]]:
    """The device and the file number of each answer key file, so that a second name of such a
    file is not in the copy."""
    found: set[tuple[int, int]] = set()
    for key in private:
        top = root / key
        try:
            info = top.stat()
            if stat.S_ISREG(info.st_mode):
                found.add((info.st_dev, info.st_ino))
            elif stat.S_ISDIR(info.st_mode):
                for folder, _, names in os.walk(top):
                    for name in names:
                        item = os.lstat(os.path.join(folder, name))
                        if stat.S_ISREG(item.st_mode):
                            found.add((item.st_dev, item.st_ino))
        except FileNotFoundError:
            continue
        except OSError as e:
            raise CopyError(f"cannot read the answer key path {key}: {e.strerror}") from None
    return found


def members(root: Path, private: Sequence[str]) -> list[tuple[str, os.stat_result]]:
    """The paths of the copy in sorted order, each with its file status. The list has regular
    files, folders and symbolic links. Raise CopyError if the project is above a limit or a read
    fails."""
    keys = _key_files(root, private)
    out: list[tuple[str, os.stat_result]] = []
    total = 0
    pending = [(root, "")]
    try:
        while pending:
            folder, above = pending.pop()
            with os.scandir(folder) as found:
                entries = sorted(found, key=lambda entry: entry.name)
            below = []
            for entry in entries:
                name = f"{above}/{entry.name}" if above else entry.name
                if not in_copy(name, private):
                    continue
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISREG(info.st_mode):
                    if (info.st_dev, info.st_ino) in keys:
                        continue
                    total += info.st_size
                elif stat.S_ISDIR(info.st_mode):
                    below.append((Path(entry.path), name))
                elif not stat.S_ISLNK(info.st_mode):
                    continue  # A special file is not in the copy.
                out.append((name, info))
                if len(out) > PATHS or total > BYTES:
                    raise CopyError(
                        f"the project is above the limit of the project copy: {PATHS} paths "
                        f"and {BYTES} bytes"
                    )
            pending.extend(reversed(below))
    except OSError as e:
        raise CopyError(f"cannot read the project folder: {e.strerror}") from None
    return sorted(out, key=lambda item: item[0].split("/"))


def write(root: Path, private: Sequence[str], out: IO[bytes]) -> None:
    """Write the project copy to `out` as a tar stream. A symbolic link stays a link: the copy
    does not read its target. Raise CopyError."""
    files = members(root, private)
    try:
        with tarfile.open(fileobj=out, mode="w|", format=tarfile.PAX_FORMAT, bufsize=BLOCK) as tar:
            for name, info in files:
                item = tarfile.TarInfo(name)
                item.mode = stat.S_IMODE(info.st_mode)
                item.mtime = int(info.st_mtime)
                path = root / name
                if stat.S_ISDIR(info.st_mode):
                    item.type = tarfile.DIRTYPE
                    tar.addfile(item)
                elif stat.S_ISLNK(info.st_mode):
                    item.type = tarfile.SYMTYPE
                    item.linkname = os.readlink(path)
                    tar.addfile(item)
                else:
                    with os.fdopen(os.open(path, READ_FLAGS), "rb") as source:
                        now = os.fstat(source.fileno())
                        if not stat.S_ISREG(now.st_mode) or now.st_ino != info.st_ino:
                            raise CopyError(f"the project file {name} changed during the copy")
                        item.size = now.st_size
                        tar.addfile(item, source)
    except (OSError, tarfile.TarError) as e:
        raise CopyError(f"cannot copy the project folder: {e}") from None
