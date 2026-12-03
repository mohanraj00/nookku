"""Write the files of a gate folder after the tests ran.

A tested entry runs with the permissions of the account, so it can put a symlink in the gate
folder. Each write here is relative to an open descriptor of the folder and follows no symlink.
A new file gets exclusive creation, and a file that the run writes again gets atomic replacement.
"""

from __future__ import annotations

import contextlib
import os
import stat
from pathlib import Path

_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_NEW = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW


def open_folder(path: Path | str, folder: int | None = None) -> int:
    """Open a folder, relative to the open folder if one is given. Raise OSError if it is a
    symlink or not a folder."""
    return os.open(path, _DIR, dir_fd=folder)


def write_new(folder: int, name: str, data: bytes) -> None:
    """Make a new file in the open folder. Raise OSError if the name exists."""
    fd = os.open(name, _NEW, 0o644, dir_fd=folder)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def remove(folder: int, name: str) -> None:
    """Remove a file, a symlink or a folder tree from the open folder. Follow no symlink."""
    try:
        info = os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(info.st_mode):
        os.unlink(name, dir_fd=folder)
        return
    sub = open_folder(name, folder)
    try:
        for child in os.listdir(sub):
            remove(sub, child)
    finally:
        os.close(sub)
    os.rmdir(name, dir_fd=folder)


def replace(path: Path, data: bytes) -> None:
    """Write a file of a folder again with new bytes: make a new file, then move it to the name.
    A symlink at the name is replaced, not followed. Raise OSError."""
    folder = open_folder(path.parent)
    try:
        temp = path.name + ".tmp"
        remove(folder, temp)
        write_new(folder, temp, data)
        info = None
        with contextlib.suppress(FileNotFoundError):
            info = os.stat(path.name, dir_fd=folder, follow_symlinks=False)
        # A rename does not replace a folder, so a folder at the name goes first.
        if info is not None and stat.S_ISDIR(info.st_mode):
            remove(folder, path.name)
        os.replace(temp, path.name, src_dir_fd=folder, dst_dir_fd=folder)
    finally:
        os.close(folder)
