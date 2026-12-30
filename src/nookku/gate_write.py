"""Write the files of a gate folder after the tests ran.

A tested entry runs with the permissions of the account, so it can put a symlink in the gate
folder. Each write here is relative to an open descriptor of the folder and follows no symlink.
A new file gets exclusive creation, and a file that the run writes again gets atomic replacement.
"""

from __future__ import annotations

import contextlib
import os
import stat
import threading
from pathlib import Path
from typing import Any

# Set from the first write of a result until the next run. A stop signal then does not stop the
# run (SPEC.md section 7.15, "A stop of the gate").
SEALING = threading.Event()
GATE_FILE = "gate.json"
INPUTS = "inputs"
# The proof copies use numbers from 1 (SPEC.md section 7.15).
PROOFS = "proofs"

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


def restore(
    folder: Path,
    data: bytes,
    held: dict[str, dict[str, bytes]],
    names: list[str],
    proofs: dict[int, bytes],
) -> None:
    """Write the gate file, each snapshot and each proof copy again from the bytes that the
    gate read, so that the seal covers only those bytes. A tested entry can put a symlink in
    the folder, so each write is relative to the open folder and follows no symlink."""
    fd = open_folder(folder)
    try:
        remove(fd, GATE_FILE)
        write_new(fd, GATE_FILE, data)
        remove(fd, INPUTS)
        if names:
            os.mkdir(INPUTS, dir_fd=fd)
            _restore_tree(fd, INPUTS, {n: held.get(n, {}) for n in names})
        remove(fd, PROOFS)
        if proofs:
            os.mkdir(PROOFS, dir_fd=fd)
            _restore_tree(fd, PROOFS, {str(n): body for n, body in proofs.items()})
    finally:
        os.close(fd)


def _restore_tree(fd: int, name: str, files: dict[str, Any]) -> None:
    """Write the files of a new folder in the open folder. A value is the bytes of a file, or
    the files of a new folder."""
    sub = open_folder(name, fd)
    try:
        for child, body in files.items():
            if isinstance(body, dict):
                os.mkdir(child, dir_fd=sub)
                _restore_tree(sub, child, body)
            else:
                write_new(sub, child, body)
    finally:
        os.close(sub)
