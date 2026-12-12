"""The runner of an entry pod (SPEC.md section 7.15, "A run with the pod runner").

Process 1 of each container of an entry pod runs this text: `python3 -I -S -c TEXT ROLE`. The
text uses the standard library only, because the image has no Nookku install. The pod starter
gives the address of the bridge and the token of the test in the variables below.

With the role `project`, the program gets the project copy and writes it to the project folder.
With the role `entry`, it starts the entry and carries its 3 streams. It exits with the code 3
when the bridge sends the stop, when the connection closes and when a frame is not valid. The
kernel then stops each process of the container.

The program is in the untrusted domain: it has the user ID of the entry. The bridge trusts no
byte that it sends, and the stop proof does not use it.
"""

from __future__ import annotations

import json
import os
import queue
import signal
import socket
import struct
import subprocess
import sys
import tarfile
import threading
import time
import types
from pathlib import Path
from typing import Any

HOST = "NOOKKU_RUNNER_HOST"
PORT = "NOOKKU_RUNNER_PORT"
TOKEN = "NOOKKU_RUNNER_TOKEN"
# The 2 folders of the pod. The pod starter sets a variable only if its template has other paths.
PROJECT = ("NOOKKU_RUNNER_PROJECT", "/nookku/project")
SCRATCH = ("NOOKKU_RUNNER_SCRATCH", "/nookku/scratch")
# The scratch folder of the entry, in the scratch mount. The runner makes it, so its owner is the
# user ID of the runner. The file copy refuses a folder with another owner.
FOLDER = "entry"
STOP = 3
DATA = 1024**2
BLOCK = 64 * 1024
CONNECT = 30.0
# The address of the cluster API, for a probe.
API_HOST = "NOOKKU_PROBE_API_HOST"
API_PORT = "NOOKKU_PROBE_API_PORT"
# The seconds in which a probe tries to connect, the wait between 2 tries, the exit code if no try
# connects, and the exit code if the probe connects only to the cluster API. An entry pod has the
# same time for its connect.
PROBE_CONNECT = 30.0
PROBE_WAIT = 0.5
BLOCKED = 4
REACHED = 5
# The most seconds for the end of each other process before the file copy. A chosen value.
QUIET = 10.0
# The most bytes of input that wait for an entry that does not read. This is a chosen value.
INPUT = 16 * 1024**2
# The bridge puts the text of entry_probe.py here. That text sends the files of the entry.
PROBE_SOURCE = ""


def stop(*_: object) -> None:
    """End process 1. The kernel then stops each process of the container."""
    os._exit(STOP)


class Link:
    """The connection to the bridge. A frame is 1 byte for the kind, 4 bytes for the length of
    the payload, and the payload."""

    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock
        self.lock = threading.Lock()

    def send(self, kind: bytes, payload: bytes = b"") -> None:
        with self.lock:
            self.sock.sendall(kind + struct.pack("!I", len(payload)) + payload)

    def _exact(self, size: int) -> bytes:
        data = bytearray()
        while len(data) < size:
            block = self.sock.recv(min(BLOCK, size - len(data)))
            if not block:
                raise EOFError
            data.extend(block)
        return bytes(data)

    def read(self) -> tuple[bytes, bytes]:
        head = self._exact(5)
        (size,) = struct.unpack("!I", head[1:])
        if size > DATA:
            raise ValueError
        return head[:1], self._exact(size)

    def write(self, data: bytes) -> int:
        """Send bytes of the file stream. The file sender of PROBE_SOURCE calls it."""
        for start in range(0, len(data), DATA):
            self.send(b"F", data[start : start + DATA])
        return len(data)


def connect(role: str, limit: float = CONNECT) -> Link:
    sock = socket.create_connection((os.environ[HOST], int(os.environ[PORT])), timeout=limit)
    sock.settimeout(None)
    link = Link(sock)
    hello = {"v": 1, "role": role, "token": os.environ[TOKEN]}
    link.send(b"H", json.dumps(hello).encode("ascii"))
    return link


class Tar:
    """The tar stream of the project copy, as a file that tarfile can read."""

    def __init__(self, link: Link) -> None:
        self.link = link
        self.data = b""
        self.at = 0
        self.done = False

    def read(self, size: int) -> bytes:
        while not self.done and self.at == len(self.data):
            kind, payload = self.link.read()
            if kind == b"t":
                self.done = True
            elif kind == b"T":
                self.data, self.at = payload, 0
            else:
                raise ValueError
        out = self.data[self.at : self.at + size]
        self.at += len(out)
        return out


def project(link: Link, folder: str) -> None:
    """Write the project copy to the project folder. The bytes come from the bridge."""
    source = Tar(link)
    with tarfile.open(fileobj=source, mode="r|") as tar:  # type: ignore[call-overload]
        try:
            tar.extractall(folder, filter="tar")
        except TypeError:  # A Python with no extraction filter.
            tar.extractall(folder)
    while not source.done:
        source.read(BLOCK)
    link.send(b"P")


def carry(link: Link, source: Any, kind: bytes, end: bytes) -> None:
    """Send the bytes of an output stream of the entry, then its end."""
    try:
        while True:
            data = os.read(source.fileno(), BLOCK)
            if not data:
                break
            link.send(kind, data)
        link.send(end)
    except OSError:
        stop()


def wait(link: Link, proc: subprocess.Popen[bytes]) -> None:
    code = proc.wait()
    try:
        link.send(b"X", json.dumps({"code": max(-255, min(255, code))}).encode("ascii"))
    except OSError:
        stop()


class Input:
    """The input that waits for the entry. The reader of the connection must not wait for an
    entry that does not read, so a thread writes the input."""

    def __init__(self) -> None:
        self.items: queue.Queue[bytes | None] = queue.Queue()
        self.lock = threading.Lock()
        self.waiting = 0

    def put(self, data: bytes | None) -> None:
        with self.lock:
            self.waiting += len(data or b"")
            if self.waiting > INPUT:
                stop()
        self.items.put(data)

    def feed(self, proc: subprocess.Popen[bytes]) -> None:
        """Write the input to the entry. An entry that closed its input gets no more bytes."""
        assert proc.stdin is not None
        while True:
            data = self.items.get()
            try:
                if data is None:
                    proc.stdin.close()
                    return
                proc.stdin.write(data)
                proc.stdin.flush()
            except (OSError, ValueError):
                pass
            with self.lock:
                self.waiting -= len(data or b"")


def quiet(
    proc: subprocess.Popen[bytes] | None, first: bool, kill: Any = os.kill, reap: Any = os.waitpid
) -> None:
    """Stop each other process of the container before the file copy, so that no process can
    change a file during the copy. `first` is true for process 1 of a container: it sends
    SIGKILL to each process and waits for the end of each one. A runner that is not process 1
    is not in a pod of the pod starter: it stops only the entry. An error means that a process
    can still run: the caller then sends no file."""
    end = time.monotonic() + QUIET
    if not first:
        if proc is not None:
            proc.kill()
            proc.wait(timeout=QUIET)
        return
    if kill is os.kill and os.getpid() != 1:
        raise RuntimeError("only process 1 sends a signal to each process")
    while True:
        try:
            kill(-1, signal.SIGKILL)
        except ProcessLookupError:
            return  # No other process is left.
        if proc is not None:
            # The exit of the entry goes to the bridge, so subprocess must read it.
            proc.wait(timeout=max(0.1, end - time.monotonic()))
        try:
            while reap(-1, os.WNOHANG)[0]:
                pass
        except ChildProcessError:
            pass
        if time.monotonic() >= end:
            raise TimeoutError
        time.sleep(0.05)


def files(link: Link, scratch: str) -> None:
    """Send the files of the entry as the file stream, then its end. If the files break a rule,
    the stream has no last line, and the bridge refuses it."""
    probe = types.ModuleType("nookku_entry_probe")
    try:
        exec(PROBE_SOURCE, probe.__dict__)
        probe.send_files(Path(scratch), link)
    except (OSError, ValueError, RecursionError):
        pass
    link.send(b"f")


def entry(link: Link, folder: str, scratch: str) -> None:
    """Start the entry and carry its streams until the stop."""
    kind, payload = link.read()
    if kind != b"S":
        raise ValueError
    what = json.loads(payload.decode("utf-8"))
    env = {**what["env"], "HOME": scratch, "TMPDIR": scratch, "NOOKKU_TEST_DIR": scratch}
    cwd = folder if what["cwd"] == "." else os.path.join(folder, what["cwd"])
    given = Input()
    proc = None
    try:
        proc = subprocess.Popen(
            what["argv"],
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError as error:
        # Only the text of the system: another message can hold a value of the start object.
        text = f"cannot start the command: {error.strerror or 'error'}\n"
        for kind, payload in ((b"E", text.encode("utf-8")), (b"e", b""), (b"o", b"")):
            link.send(kind, payload)
        link.send(b"X", b'{"code": 1}')
    else:
        for target, args in (
            (carry, (link, proc.stdout, b"O", b"o")),
            (carry, (link, proc.stderr, b"E", b"e")),
            (wait, (link, proc)),
            (given.feed, (proc,)),
        ):
            threading.Thread(target=target, args=args, daemon=True).start()
    while True:
        kind, payload = link.read()
        if kind == b"I":
            given.put(payload)
        elif kind == b"i":
            given.put(None)
        elif kind == b"G":
            quiet(proc, os.getpid() == 1)
            files(link, scratch)
        else:
            stop()


def reach(address: tuple[str, int]) -> socket.socket | None:
    """A connection to the address, or None if no try connects in the time. The network of a new
    pod can be late, so a failed connect is a result only at the end of the time."""
    end = time.monotonic() + PROBE_CONNECT
    while True:
        try:
            return socket.create_connection(address, max(end - time.monotonic(), PROBE_WAIT))
        except OSError:
            if time.monotonic() >= end:
                return None
            time.sleep(PROBE_WAIT)


def probe() -> None:
    """Try to connect to the bridge and to the cluster API from a pod with no entry label. A
    network policy must stop the 2 connections. The exit code gives the result."""
    bridge = (os.environ[HOST], int(os.environ[PORT]))
    api = (os.environ[API_HOST], int(os.environ[API_PORT]))
    found: list[socket.socket | None] = []
    other = threading.Thread(target=lambda: found.append(reach(api)), daemon=True)
    other.start()
    sock = reach(bridge)
    if sock is not None:
        try:
            sock.settimeout(PROBE_WAIT)
            hello = {"v": 1, "role": "probe", "token": os.environ[TOKEN]}
            Link(sock).send(b"H", json.dumps(hello).encode("ascii"))
        finally:
            os._exit(0)
    other.join()
    if not found:
        os._exit(1)
    os._exit(BLOCKED if found[0] is None else REACHED)


def main(argv: list[str]) -> None:
    signal.signal(signal.SIGTERM, stop)
    if argv[1:] == ["probe"]:
        probe()
    folder = os.environ.get(*PROJECT)
    if argv[1:] == ["project"]:
        try:
            project(connect("project"), folder)
        except BaseException:
            os._exit(1)
        os._exit(0)
    try:
        scratch = os.path.join(os.environ.get(*SCRATCH), FOLDER)
        os.mkdir(scratch, 0o700)
        entry(connect("entry"), folder, scratch)
    finally:
        stop()


if __name__ == "__main__":
    main(sys.argv)
