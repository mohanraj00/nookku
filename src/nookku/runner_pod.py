"""Run an entry in its own pod (SPEC.md section 7.15, "A run with the pod runner").

The pod runner has the methods of the account runner that the bridge and the gate use. The
bridge side is in the trusted domain. The runner program of the pod (pod_entry.py) is in the
untrusted domain, so each byte of the connection is data from the entry. The stop proof reads
only the pod objects of the pod starter (pod_stop.py).
"""

from __future__ import annotations

import inspect
import io
import os
import queue
import secrets
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from types import TracebackType
from typing import IO, TYPE_CHECKING, Any, Protocol, TypeAlias, cast

from nookku import gate_trust, pod_copy, pod_entry, pod_frames, pod_spec, pod_stop
from nookku.pod_frames import FrameError
from nookku.runner_account import PROBE, AccountError, AccountRunner, _read_files

if TYPE_CHECKING:
    from _typeshed import WriteableBuffer

# The text of the runner program, with the file sender of the account runner.
TEXT = inspect.getsource(pod_entry).replace('PROBE_SOURCE = ""', f"PROBE_SOURCE = {PROBE!r}", 1)
SCRATCH = Path(pod_entry.SCRATCH[1])
# The time limits, in seconds. Each limit is a chosen value, not a measurement.
START_LIMIT = 120.0
HELLO_WAIT = 10.0
SEEN_LIMIT = 30.0
COLLECT_LIMIT = 60.0
STOP_LIMIT = 60.0
SEND_LIMIT = 60
POLL = 0.5
# The most seconds of an entry pod, for the pod starter.
DEADLINE = 3600
TOKEN_BYTES = 32
# The most file stream frames that wait for the bridge.
FILE_FRAMES = 16


class PodError(AccountError):
    """The entry pod cannot run or its data cannot be used. It is an AccountError, so the gate
    and the bridge stop a run of the pod runner as they stop a run of the account runner."""


class PodNotStopped(PodError):
    """The stop of the entry pod was not proved in its time limit."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"the stop of the entry pod is not proven: {reason}")


class PodStarter(Protocol):
    """The 3 operations of the pod starter, the only part with rights on the cluster API. An
    operation raises OSError or ValueError if it fails."""

    host: str

    def create(self, request: dict[str, Any]) -> Any:
        """Create the entry pod. Give an object with `request`, the pod object that the pod
        starter sent, and `pod`, the pod object of the create answer."""

    def read(self, name: str) -> Any:
        """The pod object of a read answer, with no change."""

    def delete(self, name: str) -> None:
        """Delete the pod."""


class _Link:
    """The connection of a runner. The bridge refuses a frame that breaks a rule."""

    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock
        self._lock = threading.Lock()
        # The time of the end of a start step, or None. A runner that sends or reads 1 byte at
        # a time must not make the step longer than its limit.
        self.deadline: float | None = None
        # A send must not wait without end for a runner that does not read.
        with suppress(OSError):
            limit = struct.pack("ll", SEND_LIMIT, 0)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, limit)

    def _limit(self) -> None:
        if self.deadline is not None:
            left = self.deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError
            self.sock.settimeout(left)

    def send(self, kind: bytes, payload: bytes = b"") -> None:
        with self._lock:
            try:
                self._limit()
                self.sock.sendall(pod_frames.frame(kind, payload))
            except OSError:
                # A part of a frame can be on the connection, so no later frame is valid.
                self.close()
                raise

    def write(self, data: bytes) -> int:
        """Send bytes of the project copy."""
        for start in range(0, len(data), pod_frames.DATA):
            self.send(b"T", data[start : start + pod_frames.DATA])
        return len(data)

    def _exact(self, size: int) -> bytes:
        data = bytearray()
        while len(data) < size:
            self._limit()
            block = self.sock.recv(min(65536, size - len(data)))
            if not block:
                raise EOFError
            data.extend(block)
        return bytes(data)

    def read(self, only: bytes | None = None) -> tuple[bytes, bytes]:
        """The kind and the payload of the next frame. With `only`, refuse each other kind
        before the read of its payload. Raise OSError, EOFError or FrameError."""
        kind, size = pod_frames.header(self._exact(pod_frames.HEADER), pod_frames.RUNNER)
        if only is not None and kind != only:
            raise FrameError(pod_frames.UNKNOWN)
        return kind, self._exact(size)

    def close(self) -> None:
        with suppress(OSError):
            self.sock.shutdown(socket.SHUT_RDWR)
        with suppress(OSError):
            self.sock.close()


class _Input:
    """The standard input of the entry of a pod."""

    def __init__(self, link: _Link) -> None:
        self._link = link
        self.closed = False

    def write(self, data: bytes) -> int:
        if self.closed:
            raise ValueError("the input of the entry is closed")
        for start in range(0, len(data), pod_frames.DATA):
            self._link.send(b"I", data[start : start + pod_frames.DATA])
        return len(data)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            with suppress(OSError):
                self._link.send(b"i")


class _FileStream(io.RawIOBase):
    """The bytes of the F frames of a connection, as a file with a time limit."""

    def __init__(self, frames: queue.Queue[bytes | None], deadline: float) -> None:
        super().__init__()
        self._frames = frames
        self._deadline = deadline
        self._rest = b""
        self._end = False

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: WriteableBuffer, /) -> int:
        while not self._rest and not self._end:
            try:
                frame = self._frames.get(timeout=max(0.0, self._deadline - time.monotonic()))
            except queue.Empty:
                raise PodError("the entry file copy timed out") from None
            if frame is None:
                self._end = True
            else:
                self._rest = frame
        view = memoryview(buffer).cast("B")
        count = min(len(view), len(self._rest))
        view[:count] = self._rest[:count]
        self._rest = self._rest[count:]
        return count


class PodProcess:
    """The entry of a pod, with the parts of subprocess.Popen that the bridge uses. A thread
    reads the frames of the runner and writes the 2 output streams to pipes."""

    pid = None

    def __init__(self, link: _Link) -> None:
        self._link = link
        self.returncode: int | None = None
        self.stdin = _Input(link)
        out, self._out = os.pipe()
        err, self._err = os.pipe()
        self.stdout = os.fdopen(out, "rb")
        self.stderr = os.fdopen(err, "rb")
        self._exited = threading.Event()
        self._closed = threading.Event()
        self._frames: queue.Queue[bytes | None] = queue.Queue(FILE_FRAMES)
        # "no": the bridge did not ask for the files. "yes": it reads them. "done": it stopped.
        self._files = "no"
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def _pipe(self, name: str, data: bytes | None) -> None:
        """Write to a pipe of an output stream, or close it with None."""
        fd = getattr(self, name)
        if fd is None:
            raise FrameError("the output stream of the entry is closed")
        if data is None:
            os.close(fd)
            setattr(self, name, None)
            return
        view = memoryview(data)
        with suppress(BrokenPipeError):  # The bridge closed its end of the pipe.
            while view:
                view = view[os.write(fd, view) :]

    def _file_frame(self, data: bytes | None) -> None:
        if self._files == "no":
            raise FrameError("the runner sent a file frame before the bridge asked")
        while self._files == "yes":
            with suppress(queue.Full):
                self._frames.put(data, timeout=POLL)
                return
        raise FrameError("the runner sent a file frame after the end of the file copy")

    def _read(self) -> None:
        try:
            while True:
                kind, payload = self._link.read()
                if kind == b"O":
                    self._pipe("_out", payload)
                elif kind == b"E":
                    self._pipe("_err", payload)
                elif kind == b"o":
                    self._pipe("_out", None)
                elif kind == b"e":
                    self._pipe("_err", None)
                elif kind == b"F":
                    self._file_frame(payload)
                elif kind == b"f":
                    self._file_frame(None)
                elif kind == b"X" and self.returncode is None:
                    self.returncode = pod_frames.exit_code(payload)
                    self._exited.set()
                else:
                    raise FrameError(pod_frames.UNKNOWN)
        except (OSError, EOFError, FrameError):
            pass
        finally:
            self._link.close()
            for name in ("_out", "_err"):
                if getattr(self, name) is not None:
                    with suppress(OSError):
                        self._pipe(name, None)
            self._closed.set()
            if self._files == "yes":
                with suppress(queue.Full):
                    self._frames.put(None, timeout=COLLECT_LIMIT)

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        """The exit code of the entry. Raise TimeoutExpired if the runner sent no exit in the
        time, also after the end of the connection."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while not self._exited.wait(
            POLL if deadline is None else max(0.0, min(POLL, deadline - time.monotonic()))
        ):
            late = deadline is not None and time.monotonic() >= deadline
            if (self._closed.is_set() or late) and not self._exited.is_set():
                raise subprocess.TimeoutExpired("entry pod", timeout or 0)
        assert self.returncode is not None
        return self.returncode

    def files(self, folder: Path, limit: float) -> list[str]:
        """Ask for the files of the entry and write them into `folder`, an empty folder of the
        gate. Raise AccountError if the stream breaks a rule or does not end in the limit."""
        self._files = "yes"
        try:
            self._link.send(b"G")
            if self._closed.is_set():
                raise PodError("the connection of the runner closed before the file copy")
            with io.BufferedReader(_FileStream(self._frames, time.monotonic() + limit)) as source:
                return _read_files(source, folder)
        except OSError:
            raise PodError("cannot ask the runner for the files of the entry") from None
        finally:
            self._files = "done"

    def close(self) -> None:
        self._link.close()


def _entry_status(pod: Any) -> dict[str, Any]:
    """The status of the container `entry` of a pod object, or an empty object."""
    status = pod.get("status") if isinstance(pod, dict) else None
    found = status.get("containerStatuses") if isinstance(status, dict) else None
    if isinstance(found, list) and len(found) == 1 and isinstance(found[0], dict):
        one: dict[str, Any] = found[0]
        if one.get("name") == pod_stop.ENTRY:
            return one
    return {}


class PodRunner:
    """Run the entry of each test in its own pod. Make scratch and start one entry. Then stop
    the pod, prove the stop and collect the files."""

    trust = gate_trust.POD
    uid = None

    def __init__(self, starter: PodStarter, deadline: int = DEADLINE) -> None:
        self.starter = starter
        self.deadline = deadline
        self.record: dict[str, Any] | None = None
        self._root: Path | None = None
        self._private: list[str] = []
        self._listener: socket.socket | None = None
        self._stage: Path | None = None
        self._names: list[str] = []
        self._files_error: AccountError | None = None
        self._created: Any = None
        self._name: str | None = None
        self._seen: str | None = None
        self._link: _Link | None = None
        self._process: PodProcess | None = None
        self._unproven = False

    def __enter__(self) -> PodRunner:
        if self._listener is not None:
            raise PodError("this pod runner is already in use")
        try:
            listener = socket.create_server((self.starter.host, 0))
        except OSError as e:
            raise PodError(
                f"cannot listen for the runner of an entry pod on {self.starter.host}: {e.strerror}"
            ) from None
        self._listener = listener
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        assert self._listener is not None
        try:
            if self._name is not None:
                try:
                    self.stop_all()
                except AccountError:
                    # With an earlier error, that error gives the reason of the failed run.
                    if error is None:
                        raise
        finally:
            self._drop_stage()
            self._listener.close()
            self._listener = None

    def project(self, root: Path, private: Sequence[str]) -> None:
        """Give the project folder and its answer key paths, for the project copy."""
        self._root, self._private = root.resolve(), list(private)

    def check_idle(self) -> None:
        """Refuse a test if the runner is not in use or a pod of this run did not stop."""
        if self._listener is None:
            raise PodError("start the pod runner before use")
        if self._unproven or self._name is not None:
            raise PodError("the entry pod of an earlier test has no proven stop")

    def scratch(self) -> Path:
        """Check the runner and make a new folder of the gate for the files of the entry. Give
        the scratch folder of the pod."""
        self.check_idle()
        if self._stage is not None:
            raise PodError("finish the files of the current entry before the next test")
        self._stage = Path(tempfile.mkdtemp(prefix="nookku-pod-"))
        self._names, self._files_error, self.record = [], None, None
        return SCRATCH

    def _require_scratch(self, scratch: Path) -> Path:
        if self._stage is None or scratch != SCRATCH:
            raise PodError("use the scratch folder of this runner")
        return self._stage

    def _drop_stage(self) -> None:
        if self._stage is not None:
            shutil.rmtree(self._stage, ignore_errors=True)
            self._stage = None

    def _call(self, what: str, *args: Any) -> Any:
        try:
            return getattr(self.starter, what)(*args)
        except (OSError, ValueError) as e:
            raise PodError(f"the pod starter cannot {what} the entry pod: {e}") from None

    def _accept(self, role: str, token: str, deadline: float) -> _Link:
        """The first connection with a valid hello for the role. The bridge closes each other
        connection and sends nothing."""
        assert self._listener is not None
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise PodError(f"the runner did not connect with the role {role}")
            self._listener.settimeout(left)
            try:
                sock, _ = self._listener.accept()
            except TimeoutError:
                continue
            except OSError:
                time.sleep(POLL)
                continue
            link = _Link(sock)
            link.deadline = min(deadline, time.monotonic() + HELLO_WAIT)
            try:
                _, payload = link.read(only=b"H")
                if pod_frames.hello_problem(payload, role, token) is None:
                    link.deadline = deadline
                    return link
            except (OSError, EOFError, FrameError):
                pass
            link.close()

    def _send_project(self, link: _Link) -> None:
        assert self._root is not None
        try:
            pod_copy.write(self._root, self._private, cast("IO[bytes]", link))
            link.send(b"t")
            link.read(only=b"P")
        except (pod_copy.CopyError, FrameError) as e:
            raise PodError(str(e)) from None
        except (OSError, EOFError):
            raise PodError("the runner did not take the project copy") from None
        finally:
            link.close()

    def _container_id(self, deadline: float) -> str:
        """The container ID of the container `entry`, from a read of the pod while it runs."""
        assert self._name is not None
        while True:
            status = _entry_status(self._call("read", self._name))
            state, seen = status.get("state"), status.get("containerID")
            running = isinstance(state, dict) and set(state) == {"running"}
            if running and isinstance(seen, str) and seen:
                return seen
            if time.monotonic() >= deadline:
                raise PodError("the pod did not show a running entry container")
            time.sleep(POLL)

    def start(
        self,
        argv: Sequence[str],
        cwd: Path,
        scratch: Path,
        env: dict[str, str],
        stderr: int = subprocess.PIPE,
    ) -> subprocess.Popen[bytes]:
        """Start the entry of a test in a new pod, with the given variables."""
        self._require_scratch(scratch)
        self.check_idle()
        if self._root is None:
            raise PodError("give the project folder before the first test")
        try:
            folder = cwd.resolve().relative_to(self._root).as_posix()
            payload = pod_frames.start(list(argv), folder, env)
        except (FrameError, ValueError):
            raise PodError(
                "invalid entry start object. Check the command and environment"
            ) from None
        assert self._listener is not None
        host, port = self._listener.getsockname()[:2]
        token = secrets.token_urlsafe(TOKEN_BYTES)
        request = {
            "runner": TEXT,
            "address": {"host": host, "port": port, "token": token},
            "limits": {"deadline": self.deadline},
        }
        # A create that fails can leave a pod that the bridge cannot name. No later test starts.
        self._unproven = True
        answer = self._call("create", request)
        created = answer.get("pod") if isinstance(answer, dict) else None
        meta = created.get("metadata") if isinstance(created, dict) else None
        name = meta.get("name") if isinstance(meta, dict) else None
        reason = pod_spec.problem(
            answer.get("request") if isinstance(answer, dict) else None, created
        )
        if reason is not None:
            if isinstance(name, str) and name:
                with suppress(AccountError):
                    self._call("delete", name)
            raise PodError(f"the entry pod is not the pod of the request: {reason}")
        self._created, self._name, self._seen, self._link = created, name, None, None
        self._unproven = False
        try:
            deadline = time.monotonic() + START_LIMIT
            self._send_project(self._accept("project", token, deadline))
            link = self._link = self._accept("entry", token, deadline)
            self._seen = self._container_id(time.monotonic() + SEEN_LIMIT)
            link.deadline = time.monotonic() + SEND_LIMIT
            link.send(b"S", payload)
            link.deadline = None
            link.sock.settimeout(None)
        except (AccountError, OSError) as error:
            why = error if isinstance(error, AccountError) else "the runner closed the connection"
            try:
                self.stop_all()
            except AccountError as stop_error:
                raise PodError(f"cannot start the entry pod: {why}. {stop_error}") from None
            raise PodError(f"cannot start the entry pod: {why}") from None
        self._process = PodProcess(link)
        return cast("subprocess.Popen[bytes]", self._process)

    def stop(self, proc: subprocess.Popen[bytes], grace: float) -> None:
        """Close the input, give the entry time to exit and get its files. Then prove the stop."""
        process, self._process = self._process, None
        try:
            if process is not None and self._stage is not None:
                process.stdin.close()
                with suppress(subprocess.TimeoutExpired):
                    process.wait(timeout=max(0.0, grace))
                try:
                    self._names = process.files(self._stage, COLLECT_LIMIT)
                except AccountError as error:
                    self._files_error = error
        finally:
            self.stop_all()
        if self.record is None:
            # Also for a second call after a stop with no proof.
            raise PodNotStopped("the entry pod of this test has no stop proof")

    def stop_all(self) -> None:
        """Stop the entry pod and prove the stop from the pod objects of the pod starter. Then
        delete the pod. With no pod, do nothing: only `record` shows a proven stop."""
        if self._name is None:
            return
        name = self._name
        if self._link is not None:
            with suppress(OSError):
                self._link.send(b"Q")
            self._link.close()
        deadline = time.monotonic() + STOP_LIMIT
        while True:
            record: dict[str, Any] | None = None
            try:
                read = self._call("read", name)
                reason = pod_stop.problem(self._created, self._seen, read)
                if reason is None:
                    record = {
                        "uid": self._created["metadata"]["uid"],
                        "image": _entry_status(read).get("imageID"),
                        "container_id": cast(str, self._seen),
                    }
                    if not gate_trust.pod_record(record):
                        reason = "the pod status has no image ID of the entry container"
            except AccountError as error:
                reason = str(error)
            if reason is None or time.monotonic() >= deadline:
                break
            time.sleep(POLL)
        with suppress(AccountError):
            self._call("delete", name)
        self._name = self._link = None
        if reason is not None:
            self._unproven = True
            raise PodNotStopped(reason)
        self.record = record

    def discard(self, scratch: Path) -> None:
        """Remove the files of the entry that the gate holds."""
        self._require_scratch(scratch)
        self._drop_stage()

    def collect(self, scratch: Path, to: Path, *, keep_on_discard_error: bool = True) -> list[str]:
        """Move the files of the entry into the test folder. The bridge got and checked them
        before the stop."""
        stage = self._require_scratch(scratch)
        if self.record is None:
            raise PodError("the entry pod needs a proven stop first")
        moved: list[Path] = []
        try:
            if self._files_error is not None:
                raise self._files_error
            roots = sorted(stage.iterdir())
            if any(os.path.lexists(to / path.name) for path in roots):
                raise PodError("the test folder already has entry files")
            for path in roots:
                shutil.move(str(path), str(to / path.name))
                moved.append(to / path.name)
        except OSError:
            for path in moved:
                shutil.rmtree(path, ignore_errors=True)
            raise PodError("cannot finish the entry file copy. Check the test folder") from None
        finally:
            self._drop_stage()
        return self._names


EntryRunner: TypeAlias = AccountRunner | PodRunner


def trust_of(runner: EntryRunner) -> dict[str, str]:
    """The `entry_trust` object that a run with this runner records."""
    return gate_trust.POD if isinstance(runner, PodRunner) else gate_trust.ACCOUNT
