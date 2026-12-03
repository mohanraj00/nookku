"""Write the Node helper of the agent contract into a project (`nookku setup --node-helper`).

The setup guide (setup.md) tells the harness model to put `helpers/contract.mjs` of the installed
package at `.nookku/contract.mjs`. This command does the copy, so the model needs no access to a
file outside the project and no Python command.
"""

from __future__ import annotations

import contextlib
import os
import time
from importlib import resources
from pathlib import Path

NAME = "contract.mjs"
FOLDER = ".nookku"


class HelperError(Exception):
    """The command cannot write the helper."""


def body() -> bytes:
    """The bytes of the helper in the installed package."""
    return resources.files("nookku").joinpath("helpers").joinpath(NAME).read_bytes()


def write(root: Path) -> Path:
    """Write the helper to `.nookku/contract.mjs` in `root`, and return the path. An old file
    with this name gets the new bytes. A symlink at `.nookku`, or an entry at the name that is
    not a regular file, stops the write."""
    folder = root / FOLDER
    if folder.is_symlink():
        raise HelperError(f"{folder} is a symlink. Make it a folder.")
    try:
        folder.mkdir(exist_ok=True)
    except OSError as e:
        raise HelperError(f"cannot make the folder {folder}: {e.strerror}") from e
    if not folder.is_dir():
        raise HelperError(f"{folder} is not a folder.")
    target = folder / NAME
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise HelperError(f"{target} exists and is not a regular file. Remove it.")
    # A new file, then a rename: the rename replaces the entry, so a link that a process puts at
    # the name after the check cannot send the bytes to another file.
    temp = folder / f".{NAME}.{os.getpid()}.{time.time_ns()}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(temp, flags, 0o644)
    except OSError as e:
        raise HelperError(f"cannot write in {folder}: {e.strerror}") from e
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(body())
        os.replace(temp, target)
    except OSError as e:
        with contextlib.suppress(OSError):
            temp.unlink()
        raise HelperError(f"cannot write {target}: {e.strerror}") from e
    return target
