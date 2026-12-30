"""The runner: it starts and stops the processes that run the code of the app under test.

The entry of a test and the entry of a verifier start here, and each signal to their process group
goes out here. `TrustedRunner` runs them as the account of Nookku (ADR 0003, the trusted mode). This
module is internal. It is not a public contract."""

from __future__ import annotations

import contextlib
import os
import select
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from pathlib import Path

# The seconds between 2 looks at a process that must end. This is a chosen value.
POLL = 0.02
# The most seconds that a stop waits for the children after their SIGKILL. A stopped child stays in
# the group until process 1 reaps it, and in some containers process 1 does not do this. This is a
# chosen value.
GROUP_WAIT = 2.0
# The time that `stop` waits for the close of the stdin of the entry before it goes on.
CLOSE_WAIT = 0.5


class TrustedRunner:
    """Run a process as the account of Nookku, in its own session and process group."""

    def __init__(self) -> None:
        # One step at a time: no thread reaps a process between the check and the signal of
        # another thread.
        self._lock = threading.Lock()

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

    def kill(self, proc: subprocess.Popen[bytes], sig: int = signal.SIGKILL) -> bool:
        """Send a signal to the process group, only if the process is not reaped. Until then, the
        system does not give its pid to a new process, so the group id is the id of this group.
        Return True if the process itself still ran, so the signal can be the cause of its end."""
        with self._lock:
            ran = proc.returncode is None and not _exited(proc.pid)
            self._kill(proc, sig)
            return ran

    def _kill(self, proc: subprocess.Popen[bytes], sig: int) -> None:
        if proc.returncode is None:
            # On macOS, a group with only stopped processes gives a PermissionError.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                self.signal_group(proc.pid, sig)

    def poll(self, proc: subprocess.Popen[bytes]) -> int | None:
        """The exit code of the process, or None if it runs. If the process exited, its children
        can still be in its group: send SIGKILL to the group, and then reap the process. Use this
        function and `wait`, not the functions of Popen, which reap the process first."""
        with self._lock:
            if proc.returncode is None and _exited(proc.pid):
                self._kill(proc, signal.SIGKILL)
                proc.wait()
            return proc.returncode

    def wait(self, proc: subprocess.Popen[bytes], timeout: float | None = None) -> int:
        """Wait for the end of the process, with the rule of `poll`. Return its exit code. With no
        timeout, the wait has no limit."""
        start = time.monotonic()
        while (code := self.poll(proc)) is None:
            if timeout is not None and time.monotonic() - start >= timeout:
                raise subprocess.TimeoutExpired(proc.args, timeout)
            time.sleep(POLL)
        return code

    def stop(self, proc: subprocess.Popen[bytes], grace: float) -> int | None:
        """Close stdin, then SIGTERM the process group, then SIGKILL it. Wait `grace` seconds
        after each step. At the end, wait until no process is in the group, GROUP_WAIT seconds at
        most. Return the last signal that the process got while it ran, or None."""
        sent = None
        closing = threading.Thread(target=_close_stdin, args=(proc,), daemon=True)
        closing.start()
        # If the entry does not read, a write of the tap can hold the pipe. Then the close waits
        # until the signals below end the entry.
        closing.join(CLOSE_WAIT)
        for sig in (None, signal.SIGTERM, signal.SIGKILL):
            if sig is not None and self.kill(proc, sig):
                sent = sig
            try:
                self.wait(proc, grace)
                break
            except subprocess.TimeoutExpired:
                continue
        # The children got SIGKILL before the reap. The caller writes the seal after this.
        deadline = time.monotonic() + GROUP_WAIT
        while group_exists(proc.pid) and time.monotonic() < deadline:
            time.sleep(POLL)
        return sent


def _close_stdin(proc: subprocess.Popen[bytes]) -> None:
    if proc.stdin is not None:
        with contextlib.suppress(OSError):
            proc.stdin.close()


def _exited(pid: int) -> bool:
    """True if a child process exited. The function does not reap it."""
    if sys.platform == "linux":
        flags = os.WEXITED | os.WNOHANG | os.WNOWAIT
        return os.waitid(os.P_PID, pid, flags) is not None
    # Python has os.waitid on macOS only from 3.13.
    event = select.kevent(
        pid, select.KQ_FILTER_PROC, select.KQ_EV_ADD | select.KQ_EV_ONESHOT, select.KQ_NOTE_EXIT
    )
    with contextlib.closing(select.kqueue()) as queue:
        try:
            return bool(queue.control([event], 1, 0))
        except ProcessLookupError:
            # The process exited before the call. It is a child that nobody reaped.
            return True


def group_exists(pid: int) -> bool:
    """True if a process group with the id `pid` has a process in it."""
    try:
        os.killpg(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


TRUSTED = TrustedRunner()
