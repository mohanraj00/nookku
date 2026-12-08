"""The bridge side of the untrusted stdio recorder (SPEC.md section 7.12)."""

from __future__ import annotations

import json
import os
import secrets
import selectors
import shlex
import socket
import stat
import struct
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from nookku import mcp_proxy, mcp_stdio_client, runner_account

MAX_CONNECTIONS = 32
MAX_ROWS = 10_000
MAX_BYTES = 64 * 1024**2
ANSWER_WAIT = 1.0
DRAIN = 1.0
POLL = 0.02


def local_socket() -> tuple[socket.socket, str, Callable[[socket.socket], int]]:
    """Use the Linux abstract namespace and the UID that the kernel gives the accepted peer."""
    if sys.platform != "linux":
        raise OSError("the stdio recorder needs Linux")

    def uid(peer: socket.socket) -> int:
        credentials = struct.Struct("=iII")
        _, entry, _ = credentials.unpack(
            peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, credentials.size)
        )
        return int(entry)

    address = "\0nookku-" + secrets.token_hex(16)
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        listener.setblocking(False)
        listener.bind(address)
        listener.listen()
    except OSError:
        listener.close()
        raise
    return listener, "@" + address[1:], uid


class Limit(Exception):
    """A fixed failure reason. Never include bytes of a client."""


def _append(path: Path, data: bytes) -> None:
    """Write one whole row without following a link or waiting on a pipe."""
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(path, flags, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode) or os.write(fd, data) != len(data):
            raise OSError
    finally:
        os.close(fd)


class Connection:
    def __init__(self, sock: socket.socket, name: str) -> None:
        self.sock = sock
        self.name = name
        self.pending = bytearray()
        self.size: int | None = None
        self.direction: int | None = None
        self.line: mcp_proxy.LineRecorder | None = None
        self.ended = False
        self.answer_by: float | None = None
        self.rows: Iterator[None] | None = None

    def read(self, recorders: StdioRecorders) -> bool:
        """Read up to one frame. Return False at the end of the connection."""
        header = mcp_stdio_client.HEADER
        need = header.size if self.size is None else self.size
        try:
            data = self.sock.recv(need - len(self.pending))
        except ConnectionResetError:
            if not recorders.ending:
                raise
            data = b""
        if not data:
            # The stop of the entry can cut a frame. The wrapper did not copy its bytes.
            if not recorders.ending and (self.size is not None or self.pending):
                raise Limit("invalid frame")
            if self.line is not None:
                self.line.finish()
            return False
        self.pending += data
        if len(self.pending) < need:
            return True
        if self.size is None:
            direction, size = header.unpack(self.pending)
            self.pending.clear()
            if (
                direction >= len(mcp_stdio_client.DIRECTIONS)
                or self.direction not in (None, direction)
                or self.ended
            ):
                raise Limit("invalid frame")
            if size > mcp_stdio_client.CHUNK:
                raise Limit("chunk limit")
            self.direction = direction
            if self.line is None:
                self.line = mcp_proxy.LineRecorder(
                    self.name,
                    mcp_stdio_client.DIRECTIONS[direction],
                    recorders.write,
                )
            if size:
                self.size = size
                return True
            self.line.finish()
            self.ended = True
        else:
            if recorders.received + len(self.pending) > MAX_BYTES:
                raise Limit("input byte limit")
            recorders.received += len(self.pending)
            assert self.line is not None
            self.rows = self.line.add_rows(bytes(self.pending))
            self.pending.clear()
            self.size = None
            return True
        self.ack()
        return True

    def ack(self) -> None:
        self.answer_by = time.monotonic() + ANSWER_WAIT


class StdioRecorders:
    """One nonblocking socket loop for the stdio servers of a test."""

    def __init__(self, folder: Path, uid: int) -> None:
        self.folder = folder
        self.uid = uid
        self.problem: str | None = None
        self.received = self.written = self.rows = 0
        self.poller = selectors.DefaultSelector()
        self.listeners: dict[socket.socket, tuple[str, Callable[[socket.socket], int]]] = {}
        self.connections: dict[socket.socket, Connection] = {}
        self.ending = False
        self.deadline: float | None = None
        self.worker: threading.Thread | None = None

    def start(self, parts: list[dict[str, Any]]) -> dict[str, str]:
        """Open the listeners and give the entry its wrapper commands."""
        servers = mcp_proxy.stdio_servers(parts)
        if not servers:
            return {}
        env = {}
        try:
            source = Path(mcp_stdio_client.__file__).read_text(encoding="utf-8")
            for part in servers:
                listener, address, uid = local_socket()
                self.listeners[listener] = (part["name"], uid)
                self.poller.register(listener, selectors.EVENT_READ)
                argv = [
                    runner_account.PYTHON,
                    "-I",
                    "-S",
                    "-c",
                    source,
                    str(listener.family.value),
                    address,
                    *part["command"],
                ]
                env[part["env"]] = shlex.join(argv)
            self.worker = threading.Thread(target=self.run, args=(servers[0]["name"],), daemon=True)
            self.worker.start()
        except OSError:
            self.stop(proven=False)
            raise
        return env

    def write(self, row: dict[str, Any]) -> None:
        if self.rows >= MAX_ROWS:
            raise Limit("row limit")
        # If the write is short, its prefix must still be UTF-8 so the trace can read earlier rows.
        data = (json.dumps(row, ensure_ascii=True) + "\n").encode("ascii")
        if self.written + len(data) > MAX_BYTES:
            raise Limit("record byte limit")
        try:
            _append(self.folder / mcp_proxy.FILE, data)
        except OSError:
            raise Limit("cannot write mcp.jsonl") from None
        self.rows += 1
        self.written += len(data)

    def fail(self, name: str, reason: str) -> None:
        if self.problem is None:
            self.problem = f"MCP server {name}: {reason}."

    def close(self, sock: socket.socket) -> None:
        if sock in self.poller.get_map():
            self.poller.unregister(sock)
        sock.close()
        self.connections.pop(sock, None)
        self.listeners.pop(sock, None)

    def accept(self, listener: socket.socket) -> None:
        name, uid = self.listeners[listener]
        peer, _ = listener.accept()
        try:
            allowed = uid(peer) == self.uid
        except (OSError, struct.error):
            self.fail(name, "cannot read the peer UID")
            allowed = False
        if not allowed:
            peer.close()
        elif len(self.connections) >= MAX_CONNECTIONS:
            self.fail(name, "connection limit")
            peer.close()
        else:
            peer.setblocking(False)
            self.connections[peer] = Connection(peer, name)
            self.poller.register(peer, selectors.EVENT_READ)

    def step(self, peer: Connection) -> None:
        try:
            if peer.rows is not None:
                # A chunk can have many rows. Give each connection time between writes.
                try:
                    next(peer.rows)
                except StopIteration:
                    peer.rows = None
                    peer.ack()
                    self.poller.modify(peer.sock, selectors.EVENT_WRITE)
            elif peer.answer_by is None:
                if not peer.read(self):
                    self.close(peer.sock)
                elif peer.answer_by is not None:
                    self.poller.modify(peer.sock, selectors.EVENT_WRITE)
            else:
                # At the end of the test, the process may be gone before it reads the answer.
                try:
                    if not peer.sock.send(mcp_stdio_client.ACK):
                        raise OSError
                except (BrokenPipeError, ConnectionResetError):
                    if not self.ending:
                        raise
                peer.answer_by = None
                self.poller.modify(peer.sock, selectors.EVENT_READ)
        except BlockingIOError:
            pass
        except (Limit, OSError) as error:
            self.fail(peer.name, str(error) if isinstance(error, Limit) else "connection lost")
            self.close(peer.sock)

    def run(self, first_server: str) -> None:
        ended = False
        try:
            while True:
                now = time.monotonic()
                if self.deadline is not None:
                    for listener in list(self.listeners):
                        self.close(listener)
                    if not self.connections or now >= self.deadline:
                        if self.deadline > 0:
                            for peer in self.connections.values():
                                self.fail(peer.name, "drain limit")
                        ended = True
                        return
                wait = POLL
                for peer in list(self.connections.values()):
                    if peer.answer_by is not None and now >= peer.answer_by:
                        self.fail(peer.name, "answer wait limit")
                        self.close(peer.sock)
                    elif peer.rows is not None and self.deadline != 0:
                        self.step(peer)
                        wait = 0
                for key, _ in self.poller.select(wait):
                    sock = key.fileobj
                    assert isinstance(sock, socket.socket)
                    if sock in self.listeners:
                        if self.deadline is None:
                            try:
                                self.accept(sock)
                            except BlockingIOError:
                                pass
                            except OSError:
                                self.fail(self.listeners[sock][0], "cannot accept a connection")
                                self.close(sock)
                    elif self.deadline != 0 and self.connections[sock].rows is None:
                        self.step(self.connections[sock])
        except OSError:
            pass  # The next part reports it.
        finally:
            # Also an error that this loop does not expect must fail the test.
            if not ended:
                self.fail(first_server, "the recorder stopped")
            for sock in [*self.listeners, *self.connections]:
                self.close(sock)

    def begin_end(self) -> None:
        """Call this before the stop of the entry. The stop can cut a frame or an answer."""
        self.ending = True

    def stop(self, *, proven: bool) -> str | None:
        """Close listeners and, after a proven stop, finish the rows from connected clients."""
        self.begin_end()
        if self.deadline is None:
            self.deadline = time.monotonic() + DRAIN if proven else 0
            if self.worker is not None:
                self.worker.join()
            for sock in list(self.listeners):
                self.close(sock)
            self.poller.close()
        return self.problem
