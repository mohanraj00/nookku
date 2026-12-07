"""The runner: it starts and stops the processes that run the code of the app under test.

The entry of a test and the entry of a verifier start here, and each signal to their process group
goes out here. `TrustedRunner` runs them as the account of Nookku (ADR 0003, the trusted mode). This
module is internal. It is not a public contract."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
from collections.abc import Sequence
from pathlib import Path


class TrustedRunner:
    """Run a process as the account of Nookku, in its own session and process group."""

    def start(
        self, argv: Sequence[str], cwd: Path, stderr: int, env: dict[str, str] | None = None
    ) -> subprocess.Popen[bytes]:
        """Start a process with stdin and stdout pipes. It gets the environment of Nookku and the
        variables of `env`."""
        return subprocess.Popen(
            argv,
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
            start_new_session=True,
            env={**os.environ, **env} if env else None,
        )

    def signal_group(self, pid: int, sig: int) -> None:
        """Send a signal to the process group of a process that `start` started. The process can
        be gone while a child of it is still in the group."""
        os.killpg(pid, sig)

    def kill(self, proc: subprocess.Popen[bytes], sig: int = signal.SIGKILL) -> None:
        """Send a signal to the process group, only if the process still runs."""
        if proc.poll() is None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                self.signal_group(proc.pid, sig)

    def stop(self, proc: subprocess.Popen[bytes], grace: float) -> None:
        """Close stdin, then SIGTERM the process group, then SIGKILL it. Wait `grace` seconds
        after each step."""
        if proc.stdin is not None:
            with contextlib.suppress(OSError):
                proc.stdin.close()
        for sig in (None, signal.SIGTERM, signal.SIGKILL):
            if sig is not None:
                self.kill(proc, sig)
            try:
                proc.wait(timeout=grace)
                break
            except subprocess.TimeoutExpired:
                continue
        # The children of the process are in its group. Stop the ones that are still alive.
        self.kill(proc, signal.SIGKILL)


TRUSTED = TrustedRunner()
