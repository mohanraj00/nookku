"""The network part of the proof of the entry pod (scripts/proof_entry_pod.py).

The program runs in the pods of the proof. It uses the standard library only. Each command
prints 1 JSON line.

usage: python3 net.py reach TARGETS [NAME]   TARGETS is a JSON object: name -> [host, port].
                                             With NAME, wait first until NAME does not connect.
       python3 net.py delay HOST PORT SECONDS
       python3 net.py ports ADDRESS
       python3 net.py visit HOST PORT
       python3 net.py look
       python3 net.py serve PORT
"""

from __future__ import annotations

import errno
import json
import os
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

CONNECTED = "connected"
TIMEOUT = "timeout"
# The seconds for 1 connect, the seconds for 1 connect of `delay`, and the most seconds of the
# wait for a policy. Chosen values.
CONNECT = 3.0
SHORT = 0.2
SETTLE = 30.0
LISTEN = "0A"
STOCK = b'{"mug": 3}'


def reach(host: str, port: int, limit: float = CONNECT) -> str:
    """`connected`, `timeout` or the name of the error of 1 connect."""
    try:
        with socket.create_connection((host, port), timeout=limit):
            return CONNECTED
    except TimeoutError:
        return TIMEOUT
    except OSError as error:
        return errno.errorcode.get(error.errno or 0, type(error).__name__)


def reach_all(targets: dict[str, Any], after: str | None = None) -> dict[str, str]:
    """The result of 1 connect to each target. With `after`, first wait until that target does
    not connect, so that a late policy does not change the result. If it connects for the full
    wait, its result is still `connected`."""
    end = time.monotonic() + SETTLE
    while after is not None and reach(*targets[after]) == CONNECTED and time.monotonic() < end:
        time.sleep(SHORT)
    with ThreadPoolExecutor(16) as pool:
        found = pool.map(lambda target: reach(target[0], target[1]), targets.values())
        return dict(zip(targets, found, strict=True))


def delay(host: str, port: int, seconds: float) -> dict[str, Any]:
    """Connect again and again from the start of this program. `last` is the time of the last
    good connect: before that time, no policy stopped the pod. Times are in seconds."""
    start = time.monotonic()
    good: list[float] = []
    tries = 0
    while time.monotonic() - start < seconds:
        tries += 1
        if reach(host, port, SHORT) == CONNECTED:
            good.append(round(time.monotonic() - start, 3))
        time.sleep(0.02)
    return {
        "tries": tries,
        "connected": len(good),
        "first": good[0] if good else None,
        "last": good[-1] if good else None,
        "seconds": seconds,
    }


def listening(text: str, address: str) -> list[int]:
    """The ports of the sockets that listen on the address, from the text of /proc/net/tcp."""
    wanted = f"{int.from_bytes(socket.inet_aton(address), 'little'):08X}"
    ports = []
    for line in text.splitlines()[1:]:
        _, local, _, state = line.split()[:4]
        host, port = local.split(":")
        if state == LISTEN and host == wanted:
            ports.append(int(port, 16))
    return sorted(ports)


def visit(host: str, port: int) -> dict[str, Any]:
    """Connect as a pod that is not the entry, send a request and count the bytes that come."""
    try:
        with socket.create_connection((host, port), timeout=CONNECT) as sock:
            try:
                sock.sendall(b"GET / HTTP/1.0\r\n\r\n")
                return {"connect": CONNECTED, "bytes": len(sock.recv(1024))}
            except OSError:  # Also a timeout: the other side sent no byte.
                return {"connect": CONNECTED, "bytes": 0}
    except OSError as error:
        return {"connect": errno.errorcode.get(error.errno or 0, TIMEOUT), "bytes": 0}


def _folder(path: str) -> dict[str, Any]:
    found = os.stat(path)
    return {"uid": found.st_uid, "gid": found.st_gid, "mode": f"{found.st_mode & 0o7777:04o}"}


def project_files(path: str = "/nookku/project") -> dict[str, Any]:
    """The owner of each item of the project copy, and the items that this process cannot read or
    can write."""
    owners, unreadable, writable, count = set(), [], [], 0
    for folder, folders, files in os.walk(path, onerror=lambda e: unreadable.append(e.filename)):
        for name in (*folders, *files):
            item = os.path.join(folder, name)
            found = os.lstat(item)
            owners.add((found.st_uid, found.st_gid))
            if os.access(item, os.W_OK):
                writable.append(item)
        for name in files:
            count += 1
            try:
                with open(os.path.join(folder, name), "rb") as source:
                    source.read()
            except OSError:
                unreadable.append(os.path.join(folder, name))
    return {
        "files": count,
        "owners": [list(owner) for owner in sorted(owners)],
        "unreadable": sorted(unreadable),
        "writable": sorted(writable),
    }


def look() -> dict[str, Any]:
    """The facts of an entry container that SPEC.md section 7.15 needs."""
    try:
        import ctypes

        loads = ctypes.CDLL(None) is not None
    except (ImportError, OSError):
        loads = False
    scratch = os.environ["NOOKKU_TEST_DIR"]
    variables = dict(
        item.split("=", 1) for item in _text("/proc/1/environ").split("\0") if "=" in item
    )
    return {
        "user": os.getuid(),
        "groups": sorted(os.getgroups()),
        "project": _folder("/nookku/project"),
        "scratch_mount": _folder(os.path.dirname(scratch)),
        "scratch_folder": _folder(scratch),
        "image_path": variables.get("PATH"),
        "entry_path": os.environ.get("PATH"),
        "ctypes": loads,
    }


def _text(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as source:
        return source.read()


class _Stock(BaseHTTPRequestHandler):
    """The stock service of the toy shop."""

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(STOCK)))
        self.end_headers()
        self.wfile.write(STOCK)

    def log_message(self, format: str, *args: Any) -> None:
        pass


def main(argv: list[str]) -> None:
    command, rest = argv[1], argv[2:]
    if command == "serve":
        ThreadingHTTPServer(("0.0.0.0", int(rest[0])), _Stock).serve_forever()
    result: Any
    if command == "reach":
        result = reach_all(json.loads(rest[0]), rest[1] if len(rest) > 1 else None)
    elif command == "delay":
        result = delay(rest[0], int(rest[1]), float(rest[2]))
    elif command == "ports":
        result = listening(_text("/proc/net/tcp"), rest[0])
    elif command == "visit":
        result = visit(rest[0], int(rest[1]))
    elif command == "look":
        # The first byte of the entry comes before the work of this command.
        print("first", flush=True)
        result = look()
    else:
        raise SystemExit(f"unknown command {command}")
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main(sys.argv)
