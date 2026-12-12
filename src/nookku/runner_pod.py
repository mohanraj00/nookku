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
import select
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from types import TracebackType
from typing import IO, TYPE_CHECKING, Any, Protocol, TypeAlias, cast

from nookku import (
    gate_trust,
    pod_copy,
    pod_entry,
    pod_frames,
    pod_init,
    pod_peers,
    pod_probe,
    pod_spec,
    pod_stop,
    pod_template,
)
from nookku.pod_frames import FrameError
from nookku.proxy_socket import Listen
from nookku.runner_account import PROBE, AccountError, AccountRunner, _read_files

if TYPE_CHECKING:
    from _typeshed import WriteableBuffer

# The text of the runner program, with the file sender of the account runner.
TEXT = inspect.getsource(pod_entry).replace('PROBE_SOURCE = ""', f"PROBE_SOURCE = {PROBE!r}", 1)
SCRATCH = Path(pod_entry.SCRATCH[1])
# The time limits, in seconds. Each limit is a chosen value, not a measurement.
START_LIMIT = 120.0
# The most seconds for the end of the probe pod: the deadline of that pod.
PROBE_LIMIT = float(pod_template.PROBE_DEADLINE)
HELLO_WAIT = 10.0
SEEN_LIMIT = 30.0
COLLECT_LIMIT = 60.0
STOP_LIMIT = 60.0
SEND_LIMIT = 60.0
# The limit of a frame at the stop, so that the stop proof does not wait for a runner that does
# not read.
STOP_SEND = 1.0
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
    """The 4 operations of the pod starter, the only part with rights on the cluster API. An
    operation raises OSError or ValueError if it fails. `host` is the pod address of the bridge:
    the address that a pod of the cluster connects to."""

    host: str

    def create(self, request: dict[str, Any]) -> Any:
        """Create the entry pod. Give an object with `request`, the pod object that the pod
        starter sent, and `pod`, the pod object of the create answer."""

    def probe(self, request: dict[str, Any]) -> Any:
        """Create a probe pod, with no entry label. Give an object as `create` does."""

    def read(self, name: str) -> Any:
        """The pod object of a read answer, with no change."""

    def delete(self, name: str) -> None:
        """Delete the pod."""


class _Link:
    """The connection of a runner. The bridge refuses a frame that breaks a rule. The socket
    does not block: each wait has a time limit, so a runner that reads or sends 1 byte at a time
    gets no more time."""

    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock
        # The source address of the connection, for the check of the addresses of the pod.
        self.peer = ""
        # If the socket cannot have this mode, no limit applies: the caller gets the OSError.
        sock.setblocking(False)
        self._lock = threading.Lock()
        # The time of the end of a start step, or None.
        self.deadline: float | None = None

    def _ready(self, write: bool, end: float | None) -> None:
        """Wait until the socket can take bytes (`write`) or has bytes. Raise TimeoutError at
        the time `end`, and OSError for a closed socket."""
        try:
            poller = select.poll()
            poller.register(self.sock.fileno(), select.POLLOUT if write else select.POLLIN)
            while True:
                left = POLL if end is None else min(POLL, end - time.monotonic())
                if left <= 0:
                    raise TimeoutError
                if self.sock.fileno() < 0:
                    raise OSError("the connection is closed")
                if poller.poll(left * 1000):
                    return
        except ValueError:
            raise OSError("the connection is closed") from None

    def _put(self, data: bytes, end: float) -> None:
        view = memoryview(data)
        while view:
            self._ready(True, end)
            with suppress(BlockingIOError, InterruptedError):
                view = view[self.sock.send(view) :]

    def send(self, kind: bytes, payload: bytes = b"", limit: float | None = None) -> None:
        """Send a frame. The frame has one time limit, from this call to its last byte, also
        while it waits for an earlier frame. Close the connection and raise OSError if the
        runner does not take the frame in the limit."""
        end = time.monotonic() + (SEND_LIMIT if limit is None else limit)
        if self.deadline is not None:
            end = min(end, self.deadline)
        if not self._lock.acquire(timeout=max(0.0, end - time.monotonic())):
            self.close()
            raise TimeoutError
        try:
            self._put(pod_frames.frame(kind, payload), end)
        except OSError:
            # A part of a frame can be on the connection, so no later frame is valid.
            self.close()
            raise
        finally:
            self._lock.release()

    def quit(self) -> None:
        """Tell the runner to stop, then close the connection. If a frame is in a send, do not
        wait for it: the runner also stops when the connection closes."""
        if self._lock.acquire(blocking=False):
            try:
                self._put(pod_frames.frame(b"Q"), time.monotonic() + STOP_SEND)
            except OSError:
                pass
            finally:
                self._lock.release()
        self.close()

    def write(self, data: bytes) -> int:
        """Send bytes of the project copy."""
        for start in range(0, len(data), pod_frames.DATA):
            self.send(b"T", data[start : start + pod_frames.DATA])
        return len(data)

    def _exact(self, size: int) -> bytes:
        data = bytearray()
        while len(data) < size:
            self._ready(False, self.deadline)
            try:
                block = self.sock.recv(min(65536, size - len(data)))
            except (BlockingIOError, InterruptedError):
                continue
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
        """Send the end of the input. The stop calls it, so the frame has the limit of a frame
        at the stop."""
        if not self.closed:
            self.closed = True
            with suppress(OSError):
                self._link.send(b"i", limit=STOP_SEND)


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
        self._order = pod_frames.Order()
        # True while the bridge reads the file stream.
        self._reading = False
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
        while self._reading:
            with suppress(queue.Full):
                self._frames.put(data, timeout=POLL)
                return
        raise FrameError("the runner sent a file frame after the end of the file copy")

    def _read(self) -> None:
        try:
            while True:
                kind, payload = self._link.read()
                reason = self._order.problem(kind)
                if reason is not None:
                    raise FrameError(reason)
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
                else:
                    self.returncode = pod_frames.exit_code(payload)
                    self._exited.set()
        except (OSError, EOFError, FrameError):
            pass
        finally:
            self._link.close()
            for name in ("_out", "_err"):
                if getattr(self, name) is not None:
                    with suppress(OSError):
                        self._pipe(name, None)
            self._closed.set()
            if self._reading:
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
        self._order.asked()
        self._reading = True
        try:
            self._link.send(b"G", limit=STOP_SEND)
            if self._closed.is_set():
                raise PodError("the connection of the runner closed before the file copy")
            with io.BufferedReader(_FileStream(self._frames, time.monotonic() + limit)) as source:
                return _read_files(source, folder)
        except OSError:
            raise PodError("cannot ask the runner for the files of the entry") from None
        finally:
            self._reading = False

    def close(self) -> None:
        self._link.close()


def _name(pod: Any) -> str | None:
    """The name of a pod object, or None."""
    meta = pod.get("metadata") if isinstance(pod, dict) else None
    name = meta.get("name") if isinstance(meta, dict) else None
    return name if isinstance(name, str) and name else None


def _entry_status(pod: Any) -> dict[str, Any]:
    """The status of the container `entry` of a pod object, or an empty object."""
    status = pod.get("status") if isinstance(pod, dict) else None
    found = status.get("containerStatuses") if isinstance(status, dict) else None
    if isinstance(found, list) and len(found) == 1 and isinstance(found[0], dict):
        one: dict[str, Any] = found[0]
        if one.get("name") == pod_stop.ENTRY:
            return one
    return {}


def _kind_problem(sent: Any, kind: str) -> str | None:
    """The reason that the pod of a request does not have the label of its kind, or None. The
    network policy permits a connection to the bridge only for the label of an entry pod."""
    labels = pod_spec._object(pod_spec._object(sent, "metadata"), "labels")
    if labels.get(pod_template.COMPONENT) == kind:
        return None
    return f"the pod does not have the label {pod_template.COMPONENT} with the value {kind}"


class PodRunner:
    """Run the entry of each test in its own pod. Make scratch and start one entry. Then stop
    the pod, prove the stop and collect the files."""

    trust = gate_trust.POD
    uid = None

    def __init__(self, starter: PodStarter, deadline: int = DEADLINE) -> None:
        self.starter = starter
        self.deadline = deadline
        self.record: dict[str, Any] | None = None
        # The reason of a failed delete of the pod of the current test, for bridge.log.
        self.delete_error: str | None = None
        # The addresses of the entry pod of the current test, for the proxies and the receiver.
        self.peers = pod_peers.Guard()
        self._kind = pod_template.ENTRY
        self._root: Path | None = None
        self._private: list[str] = []
        self._keys: list[str] = []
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

    @property
    def listen(self) -> Listen:
        """Where the proxies and the receiver of a test listen, and the check of their peers."""
        return Listen(self.starter.host, self.peers)

    def project(self, root: Path, private: Sequence[str], keys: Sequence[str]) -> None:
        """Give the project folder for the project copy, with the paths that the copy does not
        have. `keys` has the paths of `private` that are answer keys. Raise PodError if the
        project is above a limit of the copy, so that the run refuses it before a pod."""
        root = root.resolve()
        try:
            pod_copy.members(root, private, keys)
        except pod_copy.CopyError as e:
            raise PodError(str(e)) from None
        self._root, self._private, self._keys = root, list(private), list(keys)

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
        self.delete_error = None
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
        except Exception as e:
            # Each error of a pod starter is a failed operation, so that the stop still runs.
            verb = "create" if what == "probe" else what
            raise PodError(f"the pod starter cannot {verb} the {self._kind} pod: {e}") from None

    @staticmethod
    def _greet(sock: socket.socket, role: str, token: str, end: float) -> _Link | None:
        """The link of a new connection that gives a valid hello for the role before `end`. The
        bridge closes each other connection and sends nothing."""
        try:
            link = _Link(sock)
        except OSError:
            # A connection that cannot have a time limit gets no byte.
            sock.close()
            return None
        link.deadline = end
        with suppress(OSError, EOFError, FrameError):
            _, payload = link.read(only=b"H")
            if pod_frames.hello_problem(payload, role, token) is None:
                return link
        link.close()
        return None

    def _accept(self, role: str, token: str, deadline: float) -> _Link:
        """The first connection with a valid hello for the role. The bridge closes each other
        connection and sends nothing. While no connection comes, read the pod: an init container
        that failed gives the reason."""
        assert self._listener is not None
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise PodError(f"the runner did not connect with the role {role}")
            self._listener.settimeout(min(left, POLL))
            try:
                sock, address = self._listener.accept()
            except TimeoutError:
                self._read_start()
                continue
            except OSError:
                time.sleep(POLL)
                continue
            link = self._greet(sock, role, token, min(deadline, time.monotonic() + HELLO_WAIT))
            if link is not None:
                link.deadline, link.peer = deadline, str(address[0])
                return link

    def _send_project(self, link: _Link) -> None:
        assert self._root is not None
        try:
            pod_copy.write(self._root, self._private, cast("IO[bytes]", link), self._keys)
            link.send(b"t")
            link.read(only=b"P")
        except (pod_copy.CopyError, FrameError) as e:
            raise PodError(str(e)) from None
        except (OSError, EOFError):
            raise PodError("the runner did not take the project copy") from None
        finally:
            link.close()

    def _read_start(self) -> Any:
        """The pod object of a read before the start of the entry. Raise PodError if the init
        container shows that no entry can start."""
        pod = self._call("read", self._name)
        reason = pod_init.problem(self._created, pod)
        if reason is not None:
            raise PodError(reason)
        return pod

    def _container_id(self, deadline: float, peers: Sequence[str]) -> str:
        """The container ID of the container `entry`, from a read of the pod while it runs. The
        same read gives the addresses of the pod: from then, the proxies and the receiver accept
        a connection from these addresses. `peers` has the source address of each connection of
        the runner, and each one must be an address of the pod."""
        while True:
            pod = self._read_start()
            status = _entry_status(pod)
            state, seen = status.get("state"), status.get("containerID")
            running = isinstance(state, dict) and set(state) == {"running"}
            found = pod_peers.addresses(pod.get("status")) if running else []
            if found and isinstance(seen, str) and seen:
                if not pod_peers.runner_allowed(peers, pod.get("status")):
                    raise PodError(
                        "the connection of the runner did not come from an address of the entry "
                        "pod, so the peer address check of the proxies cannot work"
                    )
                self.peers.permit(found)
                return seen
            if time.monotonic() >= deadline:
                raise PodError("the pod did not show a running entry container with an address")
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
        sent, created = (
            (answer.get("request"), answer.get("pod")) if isinstance(answer, dict) else (None, None)
        )
        name = _name(created)
        reason = pod_spec.problem(sent, created) or _kind_problem(sent, pod_template.ENTRY)
        if reason is not None:
            # A create answer with no name can still be a pod: it has the name of the request.
            named = name or _name(sent)
            if named is not None:
                with suppress(AccountError):
                    self._call("delete", named)
            raise PodError(f"the entry pod is not the pod of the request: {reason}")
        self._created, self._name, self._seen, self._link = created, name, None, None
        self._unproven = False
        try:
            deadline = time.monotonic() + START_LIMIT
            project = self._accept("project", token, deadline)
            self._send_project(project)
            link = self._link = self._accept("entry", token, deadline)
            peers = (project.peer, link.peer)
            self._seen = self._container_id(time.monotonic() + SEEN_LIMIT, peers)
            link.deadline = time.monotonic() + SEND_LIMIT
            link.send(b"S", payload)
            link.deadline = None
        except (AccountError, OSError) as error:
            why = error if isinstance(error, AccountError) else "the runner closed the connection"
            try:
                self.stop_all()
            except AccountError as stop_error:
                raise PodError(f"cannot start the entry pod: {why}. {stop_error}") from None
            raise PodError(f"cannot start the entry pod: {why}") from None
        self._process = PodProcess(link)
        return cast("subprocess.Popen[bytes]", self._process)

    def _drain(self, done: threading.Event, failed: list[str]) -> None:
        """Close each connection of the listener until the end of the probe. A full queue of the
        listener stops a connection as a network policy does."""
        assert self._listener is not None
        self._listener.settimeout(POLL)
        while not done.is_set():
            try:
                self._listener.accept()[0].close()
            except TimeoutError:
                continue
            except OSError:
                failed.append("the bridge cannot accept a connection")
                return

    def _probe_result(self, created: Any) -> str | None:
        """Wait for the end of the probe pod. Give the reason that the probe does not pass."""
        name = _name(created)
        deadline = time.monotonic() + PROBE_LIMIT
        while True:
            reason = pod_probe.problem(created, self._call("read", name))
            if reason != pod_probe.NOT_ENDED or time.monotonic() >= deadline:
                return reason
            time.sleep(POLL)

    def probe(self) -> None:
        """Start a pod with no entry label that tries to connect to the bridge and to the cluster
        API. Raise PodError if this does not show that the cluster stops the connections (SPEC.md
        section 7.15, "The probe")."""
        self.check_idle()
        assert self._listener is not None
        host, port = self._listener.getsockname()[:2]
        request = {
            "runner": TEXT,
            # Each request has a token. The probe pod does not get it, because it sends no hello.
            "address": {"host": host, "port": port, "token": secrets.token_urlsafe(TOKEN_BYTES)},
            # The deadline of an entry pod: a pod starter that refuses it refuses the run here.
            "limits": {"deadline": self.deadline},
        }
        self._kind = pod_template.PROBE
        named = reason = None
        done, failed = threading.Event(), list[str]()
        drain = threading.Thread(target=self._drain, args=(done, failed), daemon=True)
        drain.start()
        try:
            answer = self._call("probe", request)
            sent, created = (
                (answer.get("request"), answer.get("pod"))
                if isinstance(answer, dict)
                else (None, None)
            )
            named = _name(created) or _name(sent)
            reason = pod_spec.problem(sent, created) or _kind_problem(sent, pod_template.PROBE)
            if reason is not None:
                reason = f"the probe pod is not the pod of the request: {reason}"
            else:
                reason = self._probe_result(created)
        except AccountError as error:
            reason = str(error)
        finally:
            done.set()
            drain.join()
            reason = reason or next(iter(failed), None)
            try:
                if named is not None:
                    self._call("delete", named)
            except AccountError as error:
                # The result of the probe comes first: it says what the person must correct.
                reason = str(error) if reason is None else f"{reason}. Also, {error}"
            finally:
                self._kind = pod_template.ENTRY
        if reason is not None:
            raise PodError(f"the probe of the network policy did not pass: {reason}")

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

    def _proof(self, name: str) -> tuple[str | None, dict[str, Any] | None]:
        """Read the pod. Give the reason that the stop is not proven, or the record of the
        proven stop."""
        try:
            read = self._call("read", name)
            reason = pod_stop.problem(self._created, self._seen, read)
            if reason is not None:
                return reason, None
            record = {
                "uid": self._created["metadata"]["uid"],
                "image": _entry_status(read).get("imageID"),
                "container_id": self._seen,
            }
        except AccountError as error:
            return str(error), None
        except (KeyError, TypeError, ValueError):
            return pod_stop.NOT_READ, None
        if not gate_trust.pod_record(record):
            return "the pod status has no image ID of the entry container", None
        return None, record

    def stop_all(self) -> None:
        """Stop the entry pod and prove the stop from the pod objects of the pod starter. Then
        delete the pod. With no pod, do nothing: only `record` shows a proven stop."""
        self.peers.clear()
        if self._name is None:
            return
        name = self._name
        if self._link is not None:
            self._link.quit()
        reason: str | None = "the read of the pod did not end"
        record = None
        try:
            deadline = time.monotonic() + STOP_LIMIT
            while True:
                reason, record = self._proof(name)
                # With no container ID from before the start object, no read can prove the stop.
                if reason is None or self._seen is None or time.monotonic() >= deadline:
                    break
                time.sleep(POLL)
        finally:
            # The delete also runs after an error of the proof. A failed delete does not change
            # the proof: the container of a pod with a proven stop cannot start again.
            try:
                self._call("delete", name)
            except AccountError as error:
                self.delete_error = str(error)
            self._name = self._link = None
            self._unproven = reason is not None
        if reason is not None:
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
                # A move to another file system is a copy, and a failed copy leaves a part.
                moved.append(to / path.name)
                shutil.move(str(path), str(to / path.name))
        except OSError:
            for path in moved:
                shutil.rmtree(path, ignore_errors=True)
                with suppress(OSError):
                    path.unlink()
            raise PodError("cannot finish the entry file copy. Check the test folder") from None
        finally:
            self._drop_stage()
        return self._names


EntryRunner: TypeAlias = AccountRunner | PodRunner


def trust_of(runner: EntryRunner) -> dict[str, str]:
    """The `entry_trust` object that a run with this runner records."""
    return gate_trust.POD if isinstance(runner, PodRunner) else gate_trust.ACCOUNT
