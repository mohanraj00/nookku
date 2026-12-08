"""The entry side of the untrusted stdio recorder. The bridge passes this source to Python -I."""

from __future__ import annotations

import contextlib
import os
import select
import signal
import socket
import struct
import subprocess
import sys
import time

HEADER = struct.Struct("!BI")
CHUNK = 64 * 1024
ACK = b"\x01"
ANSWER_WAIT = 2.0
STOP_WAIT = 0.25
POLL = 0.05
DIRECTIONS = ("to_server", "from_server")
ERROR = "nookku mcp-stdio: recording failed."


class Pipe:
    """One direction. Hold at most one chunk until the bridge answers and the pipe takes it."""

    def __init__(self, src: int, dst: int, channel: socket.socket, direction: int) -> None:
        self.src = src
        self.dst: int | None = dst
        self.channel = channel
        self.direction = direction
        self.data: memoryview | None = None
        self.frame = memoryview(b"")
        self.deadline: float | None = None
        self.done = False
        os.set_blocking(src, False)
        os.set_blocking(dst, False)

    def queue(self, data: bytes) -> None:
        self.data = memoryview(data)
        self.frame = memoryview(HEADER.pack(self.direction, len(data)) + data)
        self.deadline = time.monotonic() + ANSWER_WAIT

    def read(self) -> None:
        with contextlib.suppress(BlockingIOError):
            self.queue(os.read(self.src, CHUNK))

    def answer(self) -> None:
        try:
            answer = self.channel.recv(1)
        except BlockingIOError:
            return
        if self.frame or self.deadline is None or answer != ACK:
            raise OSError
        self.deadline = None
        if not self.data:
            self.data = None
            self.done = True

    def send(self) -> None:
        with contextlib.suppress(BlockingIOError):
            sent = self.channel.send(self.frame)
            if not sent:
                raise OSError
            self.frame = self.frame[sent:]

    def write(self) -> None:
        assert self.data
        try:
            if self.dst is not None:
                self.data = self.data[os.write(self.dst, self.data) :]
                if self.data:
                    return
        except BlockingIOError:
            return
        except BrokenPipeError:
            # Like the normal wrapper, keep the record if the pipe's reader went away.
            self.dst = None
        self.data = None


def copy(
    proc: subprocess.Popen[bytes], up_socket: socket.socket, down_socket: socket.socket
) -> int:
    assert proc.stdin is not None and proc.stdout is not None
    up = Pipe(sys.stdin.fileno(), proc.stdin.fileno(), up_socket, 0)
    down = Pipe(proc.stdout.fileno(), sys.stdout.fileno(), down_socket, 1)
    poller = select.poll()
    while True:
        code = proc.poll()
        if up.done:
            proc.stdin.close()
        if code is not None:
            if down.done and up.done:
                return code
            # The server exited. Finish any chunk in flight, then end its input record.
            up.dst = None
            if not up.done and up.data is None:
                up.queue(b"")
        wait = POLL
        reads = {}
        writes = {}
        for pipe in (up, down):
            # Also watch an idle socket, so a lost bridge stops an idle server.
            reads[pipe.channel.fileno()] = pipe.answer
            if pipe.deadline is not None:
                left = pipe.deadline - time.monotonic()
                if left <= 0:
                    raise OSError
                wait = min(wait, left)
                if pipe.frame:
                    writes[pipe.channel.fileno()] = pipe.send
            elif pipe.data is not None:
                if pipe.dst is None:
                    pipe.data = None
                    wait = 0
                else:
                    writes[pipe.dst] = pipe.write
            elif not pipe.done:
                reads[pipe.src] = pipe.read
        for fd in reads.keys() | writes.keys():
            events = (select.POLLIN if fd in reads else 0) | (select.POLLOUT if fd in writes else 0)
            poller.register(fd, events)
        ready = dict(poller.poll(max(0, int(wait * 1000))))
        for fd in reads.keys() | writes.keys():
            poller.unregister(fd)
        # Check the bridge before we copy more bytes to either destination.
        for pipe in (up, down):
            fd = pipe.channel.fileno()
            events = ready.get(fd, 0)
            if events & (select.POLLHUP | select.POLLERR | select.POLLNVAL):
                raise OSError
            if events & select.POLLIN:
                pipe.answer()
        for fd, action in reads.items():
            if fd in ready and fd not in (up_socket.fileno(), down_socket.fileno()):
                action()
        for fd, action in writes.items():
            if fd in ready:
                action()


def stop(proc: subprocess.Popen[bytes]) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=STOP_WAIT)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def connect(family: int, address: str) -> socket.socket:
    channel = socket.socket(family, socket.SOCK_STREAM)
    try:
        channel.settimeout(ANSWER_WAIT)
        channel.connect(address)
        channel.setblocking(False)
    except OSError:
        channel.close()
        raise
    return channel


def main(family: int, address: str, command: list[str]) -> int:
    try:
        with connect(family, address) as up, connect(family, address) as down:
            try:
                proc = subprocess.Popen(
                    command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
                )
            except (OSError, ValueError):
                print("nookku mcp-stdio: cannot start the MCP server.", file=sys.stderr)
                return 127
            with proc:
                for sig in (signal.SIGTERM, signal.SIGINT):
                    signal.signal(sig, lambda signum, _: proc.send_signal(signum))
                try:
                    return copy(proc, up, down)
                except OSError:
                    stop(proc)
                    raise
    except OSError:
        print(ERROR, file=sys.stderr)
        return 1


if __name__ == "__main__":
    address = sys.argv[2]
    if address.startswith("@"):
        address = "\0" + address[1:]
    sys.exit(main(int(sys.argv[1]), address, sys.argv[3:]))
