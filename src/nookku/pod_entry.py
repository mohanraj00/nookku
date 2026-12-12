"""The runner of an entry pod (SPEC.md section 7.15, "A run with the pod runner").

Process 1 of each container of an entry pod runs this text: `python3 -I -S -c TEXT ROLE`. The
text uses the standard library only, because the image has no Nookku install. The pod starter
gives the address of the bridge and the token of the test in the variables below.

With the role `project`, the program gets the project copy and writes it to the project folder.
It then waits until the network policy is active for the pod. With the role `probe`, it tries to
connect to the bridge and to the cluster API. The image of these 2 roles is the trusted image.

With the role `entry`, it starts the entry and carries its 3 streams. It exits with the code 3
when the bridge sends the stop, when the connection closes and when a frame is not valid. The
kernel then stops each process of the container.

With the role `entry`, the program is in the untrusted domain: it has the image and the user ID
of the entry. The bridge trusts no
byte that it sends, and the stop proof does not use it.
"""

from __future__ import annotations

import errno
import json
import os
import queue
import select
import signal
import socket
import struct
import subprocess
import sys
import tarfile
import threading
import time
import types
from collections.abc import Iterator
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
# The address of the cluster API, for the init container and for a probe. A network policy must
# stop each connection to it.
API_HOST = "NOOKKU_RUNNER_API_HOST"
API_PORT = "NOOKKU_RUNNER_API_PORT"
# Each value below is a chosen value. The seconds between the starts of 2 tries to connect to an
# address, the most open tries for an address, and the most seconds with no new try. After a
# longer time, a result with no connection shows nothing.
TRY = 0.1
TRIES = 64
GAP = 1.0
# The seconds with no connection after which the policy is active for an entry pod, the most
# seconds of this wait, and the exit code of the init container at that limit.
SETTLE = 3.0
SETTLE_LIMIT = 30.0
NOT_ACTIVE = 6
# The seconds in which a probe tries to connect, and the last seconds, which give its result. The
# exit code if no try connects, and the exit code if only a try to the cluster API connects.
PROBE_CONNECT = 30.0
PROBE_RESULT = 10.0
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


def connect(role: str) -> Link:
    sock = socket.create_connection(address(HOST, PORT), timeout=CONNECT)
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


def tries(addresses: list[tuple[str, int]], limit: float) -> Iterator[tuple[int | None, float]]:
    """Start a new try to connect to each address each TRY seconds, until the limit. Give the
    number of the address for each try that connects, -1 at the start and if no try started for
    more than GAP seconds, and None at the end of each step. Each one has its time. A caller uses
    this time and not its own clock, because the program can stop between the 2. A try stays
    open after a later try starts, because a policy can drop a packet, and then the try gets no
    result."""
    waiting: list[list[socket.socket]] = [[] for _ in addresses]
    now = time.monotonic()
    end = now + limit
    yield -1, now
    while now < end:
        before = now
        for number, target in enumerate(addresses):
            if len(waiting[number]) >= TRIES:
                waiting[number].pop(0).close()
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setblocking(False)
            # Each other number is an error, so the try did not connect.
            if sock.connect_ex(target) in (0, errno.EINPROGRESS):
                waiting[number].append(sock)
            else:
                sock.close()
        # Read the results for TRY seconds after the start of the tries, and 1 time after that.
        # Thus a slow program also reads the result of each try.
        begun = time.monotonic()
        left = TRY
        while left > 0:
            left = max(0.0, begun + TRY - time.monotonic())
            ready = select.select([], [sock for some in waiting for sock in some], [], left)[1]
            for number, some in enumerate(waiting):
                for sock in [sock for sock in some if sock in ready]:
                    some.remove(sock)
                    failed = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                    sock.close()
                    if not failed:
                        yield number, time.monotonic()
        now = time.monotonic()
        yield (-1 if now - before > GAP else None), now


def address(host: str, port: str) -> tuple[str, int]:
    return os.environ[host], int(os.environ[port])


def settle() -> bool:
    """Wait until the network policy is active for this pod. A cluster can enforce it late for a
    new pod. True if no try connected to the cluster API for SETTLE seconds. This time starts at
    the end of a step with no connection, so a step of any length cannot be all of it. The caller
    has connected to the bridge, so the network of the pod is ready."""
    since = None
    for found, now in tries([address(API_HOST, API_PORT)], SETTLE_LIMIT):
        if found is not None:
            since = None
        elif since is None:
            since = now
        elif now - since >= SETTLE:
            return True
    return False


def probe() -> int:
    """Try to connect to the bridge and to the cluster API from a pod with no entry label. A
    network policy must stop the 2 connections. The exit code gives the result of the last
    PROBE_RESULT seconds, because the cluster can enforce the policy late for a new pod."""
    since = time.monotonic() + PROBE_CONNECT - PROBE_RESULT
    found = set()
    for number, now in tries([address(HOST, PORT), address(API_HOST, API_PORT)], PROBE_CONNECT):
        if number is not None and now >= since:
            found.add(number)
    for number, code in ((-1, 1), (0, 0), (1, REACHED)):
        if number in found:
            return code
    return BLOCKED


def main(argv: list[str]) -> None:
    signal.signal(signal.SIGTERM, stop)
    if argv[1:] == ["probe"]:
        try:
            code = probe()
        except BaseException:
            code = 1
        os._exit(code)
    folder = os.environ.get(*PROJECT)
    if argv[1:] == ["project"]:
        try:
            project(connect("project"), folder)
            code = 0 if settle() else NOT_ACTIVE
        except BaseException:
            code = 1
        os._exit(code)
    try:
        scratch = os.path.join(os.environ.get(*SCRATCH), FOLDER)
        os.mkdir(scratch, 0o700)
        entry(connect("entry"), folder, scratch)
    finally:
        stop()


if __name__ == "__main__":
    main(sys.argv)
