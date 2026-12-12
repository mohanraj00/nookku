"""Keep the error output of an entry account or an entry pod separate from test evidence."""

import os
import selectors
import threading
from pathlib import Path
from typing import IO

from nookku.runner_account import AccountError

LIMIT = 1024**2
CUT = b"\nThe entry log was cut.\n"
POLL = 0.05
DRAIN_WAIT = 2.0


class EntryLog:
    def __init__(self, source: IO[bytes], output: IO[bytes], runner: str = "account") -> None:
        # The runner of the entry, for the text of an error: "account" or "pod".
        self.runner = runner
        self.cancel = threading.Event()
        self.drained = False
        self.error = False
        self.thread = threading.Thread(target=self._drain, args=(source, output), daemon=True)
        self.thread.start()

    def _drain(self, source: IO[bytes], output: IO[bytes]) -> None:
        left = LIMIT
        try:
            with source, output, selectors.DefaultSelector() as ready:
                ready.register(source, selectors.EVENT_READ)
                while not self.cancel.is_set():
                    if not ready.select(POLL):
                        continue
                    data = os.read(source.fileno(), 65536)
                    if not data:
                        self.drained = True
                        return
                    if left < 0 or self.error:
                        continue
                    try:
                        output.write(data[:left])
                        if len(data) > left:
                            output.write(CUT)
                        left -= len(data)
                    except OSError:
                        self.error = True  # Keep reading, even with a disk error.
        except OSError:
            self.error = True

    def finish(self, *, proven: bool) -> None:
        if not proven:
            self.cancel.set()
            return
        self.thread.join(DRAIN_WAIT)
        if self.thread.is_alive() or not self.drained or self.error:
            self.cancel.set()
            raise AccountError(f"cannot finish app.log after the entry {self.runner} stop")


def tail(path: Path, lines: int) -> str:
    """Show bounded lines with each nonprinting character visible."""
    from nookku.record import visible_text

    try:
        data = path.read_bytes().decode("utf-8", errors="replace").removesuffix("\n")
    except OSError:
        return ""
    visible = [visible_text(line[:513]) for line in data.split("\n")[-lines:]]
    return "\n".join(line if len(line) <= 512 else line[:509] + "..." for line in visible)
