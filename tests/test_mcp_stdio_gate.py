"""The untrusted stdio recorder, with a local socket in place of the Linux address and UID."""

import contextlib
import hashlib
import json
import os
import shlex
import signal
import socket
import subprocess
import sys
import threading
from queue import SimpleQueue

import pytest
from test_mcp_proxy import CALL, rows, stdio_part, wrap

from nookku import mcp_proxy, mcp_stdio_client, mcp_stdio_gate, runner_account, trace

STOCK = "STOCK_MCP_COMMAND"
REQUEST = b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n'
ERROR = b"nookku mcp-stdio: recording failed.\n"
PATH = {"PATH": os.defpath}


class PairListener(socket.socket):
    """Make connections with socketpair so the tests need no bind permission."""

    def __init__(self):
        reader, self.ready = socket.socketpair()
        super().__init__(reader.family, reader.type, reader.proto, fileno=reader.detach())
        self.peers = SimpleQueue()

    def connect(self):
        client, peer = socket.socketpair()
        client.settimeout(5)
        self.peers.put(peer)
        self.ready.sendall(b"1")
        return client

    def accept(self):
        assert self.recv(1) == b"1"
        return self.peers.get_nowait(), ""

    def close(self):
        self.ready.close()
        while not self.peers.empty():
            self.peers.get_nowait().close()
        super().close()


@pytest.fixture
def local(tmp_path, monkeypatch):
    with PairListener() as listener:
        monkeypatch.setattr(
            mcp_stdio_gate, "local_socket", lambda: (listener, "unused", lambda _: os.getuid())
        )
        monkeypatch.setattr(runner_account, "PYTHON", sys.executable)
        instance = mcp_stdio_gate.StdioRecorders(tmp_path, os.getuid())
        try:
            yield instance, listener
        finally:
            instance.stop(proven=False)


def start(instance, command=None):
    server = stdio_part()
    if command is not None:
        server["command"] = [sys.executable, "-I", "-c", command]
    return shlex.split(instance.start([server])[STOCK])


def spawn_with_channels(argv, up, down):
    with up, down:
        fds = (up.fileno(), down.fileno())
        source, cli = argv[4].rsplit('if __name__ == "__main__":', 1)
        source += (
            f"""
channels = iter({fds!r})

def connect(family, address):
    channel = socket.socket(fileno=next(channels))
    channel.setblocking(False)
    return channel

if __name__ == "__main__":"""
            + cli
        )
        return subprocess.Popen(
            [*argv[:4], source, *argv[5:]],
            pass_fds=fds,
            env=PATH,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )


def spawn(argv, listener):
    return spawn_with_channels(argv, listener.connect(), listener.connect())


def run(argv, listener, data):
    with spawn(argv, listener) as proc:
        out, err = proc.communicate(data, timeout=10)
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def frame(data, direction=0):
    return mcp_stdio_client.HEADER.pack(direction, len(data)) + data


def refused(sock):
    with contextlib.suppress(ConnectionResetError):
        assert sock.recv(1) == b""


def accepted(sock, data, direction=0):
    sock.sendall(frame(data, direction))
    assert sock.recv(1) == mcp_stdio_client.ACK


def test_rows_and_bytes_match_the_normal_wrapper(local, tmp_path):
    instance, listener = local
    argv = start(instance)
    data = REQUEST + json.dumps(CALL).encode()
    got = run(argv, listener, data)
    assert instance.stop(proven=True) is None
    normal = tmp_path / "normal"
    normal.mkdir()
    want = wrap(normal, data)
    assert (got.returncode, got.stdout, got.stderr) == (want.returncode, want.stdout, want.stderr)
    assert got.returncode == 0 and got.stdout.count(b"\n") == 2
    found = rows(tmp_path)
    assert [row["direction"] for row in found].count("to_server") == 2
    sent = [row for row in found if row["direction"] == "to_server"]
    back = [row for row in found if row["direction"] == "from_server"]
    assert [r["ts"] <= s["ts"] for r, s in zip(sent, back, strict=True)] == [True, True]
    for direction in ("to_server", "from_server"):
        assert [row for row in without_time(found) if row["direction"] == direction] == [
            row for row in without_time(rows(normal)) if row["direction"] == direction
        ]


def without_time(found):
    return [{key: value for key, value in row.items() if key != "ts"} for row in found]


def test_write_failure_holds_the_line_and_normal_mode_continues(local, tmp_path):
    seen = tmp_path / "received"
    program = (
        "import pathlib, sys; line = sys.stdin.buffer.readline(); "
        f"pathlib.Path({str(seen)!r}).write_bytes(line) if line else None; "
        "sys.stdout.buffer.write(line)"
    )
    instance, listener = local
    (tmp_path / mcp_proxy.FILE).mkdir()
    argv = start(instance, program)
    got = run(argv, listener, REQUEST)
    assert got.returncode != 0 and got.stdout == b"" and got.stderr == ERROR
    assert not seen.exists()
    assert instance.stop(proven=True) == "MCP server stock: cannot write mcp.jsonl."

    normal = shlex.split(
        mcp_proxy.stdio_environment(
            [{**stdio_part(), "command": [sys.executable, "-I", "-c", program]}], tmp_path
        )[STOCK]
    )
    control = subprocess.run(normal, input=REQUEST, capture_output=True, timeout=10)
    assert (control.returncode, control.stdout, control.stderr) == (0, REQUEST, b"")
    assert seen.read_bytes() == REQUEST


def test_a_short_row_write_gets_no_answer_and_keeps_the_record_readable(
    local, tmp_path, monkeypatch
):
    instance, listener = local
    start(instance)
    path = tmp_path / mcp_proxy.FILE
    with listener.connect() as peer:
        accepted(peer, REQUEST)
        original = os.write
        inode = path.stat().st_ino

        def short(fd, data):
            if os.fstat(fd).st_ino == inode:
                prefix = b'"text": "th'
                return original(fd, data[: data.index(prefix) + len(prefix) + 1])
            return original(fd, data)

        monkeypatch.setattr(os, "write", short)
        peer.sendall(frame("théière\n".encode()))
        refused(peer)
    assert instance.stop(proven=True) == "MCP server stock: cannot write mcp.jsonl."
    first = path.read_text(encoding="utf-8").splitlines()[0]
    assert json.loads(first)["body"]["text"] == REQUEST.decode()
    assert trace.read_mcp(path)[1]["ignored"] == {"invalid_json": 1}


@pytest.mark.parametrize(
    "fault,reason",
    [
        ("direction", "invalid frame"),
        ("partial", "invalid frame"),
        ("chunk", "chunk limit"),
        ("rows", "row limit"),
        ("input", "input byte limit"),
        ("record", "record byte limit"),
        ("connections", "connection limit"),
    ],
)
def test_frame_and_test_limits(local, tmp_path, monkeypatch, fault, reason):
    instance, listener = local
    if fault == "connections":
        monkeypatch.setattr(mcp_stdio_gate, "MAX_CONNECTIONS", 1)
    if fault == "rows":
        monkeypatch.setattr(mcp_stdio_gate, "MAX_ROWS", 1)
    if fault in ("input", "record"):
        monkeypatch.setattr(mcp_stdio_gate, "MAX_BYTES", 512)
    start(instance)
    with listener.connect() as peer:
        accepted(peer, REQUEST)
        if fault == "connections":
            with listener.connect() as extra:
                refused(extra)
        elif fault == "partial":
            peer.sendall(frame(b"mug\n")[:-1])
            peer.shutdown(socket.SHUT_WR)
            refused(peer)
        else:
            bad = {
                "direction": frame(b"mug\n", 2),
                "chunk": mcp_stdio_client.HEADER.pack(0, mcp_stdio_client.CHUNK + 1),
                "rows": frame(b"mug\n"),
                "input": frame(b"x" * 512 + b"\n"),
                "record": frame(b"x" * 350 + b"\n"),
            }[fault]
            peer.sendall(bad)
            refused(peer)
    assert reason in instance.stop(proven=True)
    assert [r["body"]["text"] for r in rows(tmp_path)] == [REQUEST.decode()]


def test_uid_check_precedes_frame_and_connection_checks(local, tmp_path):
    instance, listener = local
    instance.uid += 1
    start(instance)
    with listener.connect() as peer:
        refused(peer)
    assert not (tmp_path / mcp_proxy.FILE).exists()
    instance.uid = os.getuid()
    with listener.connect() as peer:
        accepted(peer, REQUEST)
    assert instance.stop(proven=True) is None
    assert len(rows(tmp_path)) == 1


def test_the_listener_selects_the_server_name_and_transport(local, tmp_path, monkeypatch):
    instance, stock = local
    with PairListener() as returns:
        listeners = iter((stock, returns))
        monkeypatch.setattr(
            mcp_stdio_gate,
            "local_socket",
            lambda: (next(listeners), "unused", lambda _: os.getuid()),
        )
        parts = [stdio_part(), {**stdio_part("RETURNS_COMMAND"), "name": "returns"}]
        assert set(instance.start(parts)) == {STOCK, "RETURNS_COMMAND"}
        with stock.connect() as one, returns.connect() as two:
            accepted(one, b'{"server":"returns","transport":"http"}\n')
            accepted(two, REQUEST)
        assert instance.stop(proven=True) is None
    assert [(row["server"], row["transport"]) for row in rows(tmp_path)] == [
        ("stock", "stdio"),
        ("returns", "stdio"),
    ]


def test_cut_line_keeps_its_size_and_hash_and_the_copy_keeps_every_byte(local, tmp_path):
    instance, listener = local
    argv = start(
        instance, "import shutil, sys; shutil.copyfileobj(sys.stdin.buffer, sys.stdout.buffer)"
    )
    data = b"x" * (1024**2) + b"mug\n"
    got = run(argv, listener, data)
    assert (got.returncode, got.stdout, got.stderr) == (0, data, b"")
    assert instance.stop(proven=True) is None
    assert [r["body"] for r in rows(tmp_path)] == [
        {
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "cut": True,
            "text": "x" * (1024**2),
        }
    ] * 2


def test_a_client_that_does_not_read_cannot_block_another_client(local, tmp_path, monkeypatch):
    instance, listener = local
    accept = mcp_stdio_gate.Connection
    monkeypatch.setattr(mcp_stdio_gate, "ANSWER_WAIT", 0.25)

    def small_socket(sock, name):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1024)
        return accept(sock, name)

    monkeypatch.setattr(mcp_stdio_gate, "Connection", small_socket)
    start(instance)
    with listener.connect() as blocked, listener.connect() as good:

        def flood():
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                blocked.sendall(frame(b"x") * 10000)

        # Put enough frames in the socket to fill the answer buffer.
        accepted(blocked, b"mug\n")
        sender = threading.Thread(target=flood)
        sender.start()
        try:
            accepted(good, REQUEST)
            assert [row["body"]["text"] for row in rows(tmp_path)] == ["mug\n", REQUEST.decode()]
            assert instance.stop(proven=True) == "MCP server stock: answer wait limit."
        finally:
            sender.join(timeout=5)


def test_end_drains_a_last_line_and_refuses_a_connection_that_stays_open(
    local, tmp_path, monkeypatch
):
    instance, listener = local
    monkeypatch.setattr(mcp_stdio_gate, "DRAIN", 0.1)
    start(instance)
    with listener.connect() as ended, listener.connect() as stuck:
        accepted(ended, b"mug")
        ended.shutdown(socket.SHUT_WR)
        accepted(stuck, REQUEST)
        assert instance.stop(proven=True) == "MCP server stock: drain limit."
        refused(stuck)
    assert {row["body"]["text"] for row in rows(tmp_path)} == {"mug", REQUEST.decode()}


def test_the_stop_of_the_entry_can_cut_a_frame_or_an_answer(local, tmp_path):
    instance, listener = local
    start(instance)
    with listener.connect() as cut, listener.connect() as gone:
        accepted(cut, REQUEST + b"mug")
        accepted(gone, REQUEST)
        # test_frame_and_test_limits has the same cut frame before the end: it fails.
        instance.begin_end()
        cut.sendall(frame(b" and cup\n")[:-1])
        gone.sendall(frame(b"teapot\n"))
    assert instance.stop(proven=True) is None
    assert sorted(row["body"]["text"] for row in rows(tmp_path)) == sorted(
        [REQUEST.decode(), REQUEST.decode(), "mug", "teapot\n"]
    )


def test_a_lost_answer_before_the_end_fails(local, monkeypatch):
    instance, listener = local
    written = threading.Event()
    release = threading.Event()
    append = mcp_stdio_gate._append

    def hold(path, data):
        append(path, data)
        written.set()
        assert release.wait(5)

    monkeypatch.setattr(mcp_stdio_gate, "_append", hold)
    start(instance)
    with listener.connect() as peer:
        peer.sendall(frame(REQUEST))
        assert written.wait(5)
    release.set()
    # A second connection shows that the recorder handled the lost answer.
    with listener.connect() as peer:
        accepted(peer, REQUEST)
    assert instance.stop(proven=True) == "MCP server stock: connection lost."


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
@pytest.mark.parametrize("error", [OSError, RuntimeError])
def test_a_recorder_that_stops_before_the_end_fails(local, monkeypatch, error):
    instance, _ = local

    def broken(_):
        raise error("toy fault")

    monkeypatch.setattr(instance.poller, "select", broken)
    start(instance)
    instance.worker.join(5)
    assert instance.stop(proven=True) == "MCP server stock: the recorder stopped."


def test_end_without_stop_proof_does_not_drain(local, tmp_path):
    instance, listener = local
    start(instance)
    with listener.connect() as peer:
        accepted(peer, b"mug")
        assert instance.stop(proven=False) is None
        refused(peer)
    assert not (tmp_path / mcp_proxy.FILE).exists()


@pytest.mark.parametrize("fault", ["missing", "no_answer", "disconnect"])
def test_wrapper_faults_stop_the_server_and_do_not_copy_more(local, tmp_path, fault):
    instance, listener = local
    stopped = tmp_path / "stopped"
    received = tmp_path / "received"
    program = rf"""
import signal, sys
def stop(*_):
    with open({str(stopped)!r}, "wb") as out:
        out.write(b"stopped")
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
sys.stdout.buffer.write(b"ready\n")
sys.stdout.buffer.flush()
line = sys.stdin.buffer.readline()
if line:
    with open({str(received)!r}, "wb") as out:
        out.write(line)
signal.pause()
"""
    if fault == "missing":
        argv = start(instance, program)
        instance.stop(proven=False)
        got = subprocess.run(argv, input=REQUEST, env=PATH, capture_output=True, timeout=10)
        assert got.returncode != 0 and got.stdout == b"" and got.stderr == ERROR
        assert not stopped.exists()
        return

    argv = start(instance, program)
    if fault == "no_answer":
        instance.stop(proven=False)
        up, first = socket.socketpair()
        down, second = socket.socketpair()
        with (
            first,
            second,
            first.makefile("rb") as requests,
            spawn_with_channels(argv, up, down) as proc,
        ):
            first.settimeout(5)
            second.settimeout(5)
            assert second.recv(1024)
            # Leave the response without an answer. The request can still go to the server.
            proc.stdin.write(REQUEST)
            proc.stdin.flush()
            assert requests.read(len(frame(REQUEST))) == frame(REQUEST)
            first.sendall(mcp_stdio_client.ACK)
            out, err = proc.communicate(timeout=10)
        assert proc.returncode != 0 and out == b"" and err == ERROR
        assert received.read_bytes() == REQUEST
    else:
        with spawn(argv, listener) as proc:
            assert proc.stdout.readline() == b"ready\n"
            instance.stop(proven=False)
            out, err = proc.communicate(REQUEST, timeout=10)
            assert proc.returncode != 0 and out == b"" and err == ERROR
        assert not received.exists()
    assert stopped.read_bytes() == b"stopped"


def test_large_data_in_two_directions_copies_without_blocking(local):
    instance, listener = local
    argv = start(
        instance,
        r"""
import sys
part = b"mug " * (128 * 1024) + b"\n"
sys.stdout.buffer.write(part)
sys.stdout.buffer.flush()
data = sys.stdin.buffer.read()
assert data == b"teapot " * (128 * 1024) + b"\n"
""",
    )
    data = b"teapot " * (128 * 1024) + b"\n"
    got = run(argv, listener, data)
    assert (got.returncode, got.stdout, got.stderr) == (0, b"mug " * (128 * 1024) + b"\n", b"")
    assert instance.stop(proven=True) is None


@pytest.mark.parametrize("mode,code", [("exit", 7), ("missing", 127), ("signal", 9)])
def test_server_exit_codes_and_signal(local, tmp_path, mode, code):
    instance, listener = local
    command = {
        "exit": "import sys; sys.exit(7)",
        "signal": (
            "import signal, sys; signal.signal(signal.SIGTERM, lambda *_: sys.exit(9)); "
            "print('ready', flush=True); signal.pause()"
        ),
    }
    if mode == "missing":
        server = {**stdio_part(), "command": [str(tmp_path / "no-stock-server")]}
        argv = shlex.split(instance.start([server])[STOCK])
    else:
        argv = start(instance, command[mode])
    with spawn(argv, listener) as proc:
        if mode == "signal":
            assert proc.stdout.readline() == b"ready\n"
            proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=10)
        assert proc.returncode == code
    assert instance.stop(proven=True) is None
