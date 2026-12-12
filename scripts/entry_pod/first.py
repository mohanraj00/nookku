"""An entry of the proof of the entry pod that connects at its start (scripts/proof_entry_pod.py).

The program starts tries to connect before its other work: a new try to each address each 50
milliseconds, for 5 seconds. A try stays open after a later try starts, because a policy can
drop a packet, and then the try gets no result. It records each try with its time after the start
of this process.

As an entry, the program gets the addresses from `targets.json` of the project. A second process
connects to the bridge and sends a hello with a wrong token. After the tries, the program writes
app-state/first.json and then does the work of the good clerk (clerk.py). With an argument, the
program is the control: it makes the same tries with no bridge, and prints its report.

usage: python3 first.py [TARGETS]   TARGETS is a JSON object: name -> [host, port]
"""

from __future__ import annotations

import errno
import json
import os
import selectors
import socket
import struct
import sys
import time
from contextlib import suppress
from pathlib import Path
from typing import Any

# The seconds between the starts of 2 tries, and the seconds with new tries. Chosen values.
PAUSE = 0.05
SECONDS = 5.0
BRIDGE = "bridge"
CONNECTED = "connected"
NO_ANSWER = "no answer"
HELLO = {"v": 1, "role": "entry", "token": "toy-shop-wrong-token-" + "0" * 22}


def age() -> float:
    """The seconds from the start of this process to now. The kernel gives the start in steps
    of 0.01 seconds. A system with no /proc gives 0."""
    try:
        with open("/proc/self/stat", encoding="ascii", errors="replace") as source:
            ticks = int(source.read().rpartition(")")[2].split()[19])
        return time.clock_gettime(time.CLOCK_BOOTTIME) - ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, AttributeError):
        return 0.0


def tries(targets: dict[str, Any], start: float, payload: bytes = b"") -> dict[str, Any]:
    """Start the tries. Give, for each target, the start times of the tries with each result, the
    time of the first and of the last connection, and the bytes that came. Send `payload` on each
    connection."""
    rows: dict[str, list[list[Any]]] = {name: [] for name in targets}
    times: dict[str, list[float]] = {name: [] for name in targets}
    count = dict.fromkeys(targets, 0)
    open_tries = []
    begin = time.monotonic()
    number = 0
    with selectors.DefaultSelector() as ready:

        def result(sock: socket.socket, name: str, row: list[Any]) -> None:
            ready.unregister(sock)
            failed = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
            row[1] = errno.errorcode.get(failed, str(failed)) if failed else CONNECTED
            if failed:
                return
            times[name].append(round(time.monotonic() - start, 3))
            with suppress(OSError):
                sock.send(payload)

        while (due := begin + number * PAUSE) < begin + SECONDS:
            for name, (host, port) in targets.items():
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.setblocking(False)
                row: list[Any] = [round(time.monotonic() - start, 3), NO_ANSWER]
                rows[name].append(row)
                open_tries.append((sock, name))
                code = sock.connect_ex((host, port))
                if code in (0, errno.EINPROGRESS):
                    ready.register(sock, selectors.EVENT_WRITE, (name, row))
                else:
                    row[1] = errno.errorcode.get(code, str(code))
            number += 1
            due += PAUSE
            while (left := due - time.monotonic()) > 0:
                for key, _ in ready.select(left):
                    result(key.fileobj, *key.data)
        # The last tries also get time for a result.
        for key, _ in ready.select(PAUSE):
            result(key.fileobj, *key.data)
    for sock, name in open_tries:
        with sock, suppress(OSError):
            count[name] += len(sock.recv(1024))
    return {
        name: {
            "tries": _grouped(found),
            "first_connect": min(times[name], default=None),
            "last_connect": max(times[name], default=None),
            "bytes": count[name],
        }
        for name, found in rows.items()
    }


def _grouped(rows: list[list[Any]]) -> dict[str, str]:
    """Each result with the start times of its tries, in 1 string."""
    out: dict[str, list[str]] = {}
    for at, text in rows:
        out.setdefault(text, []).append(f"{at:.3f}")
    return {text: " ".join(found) for text, found in out.items()}


def bridge_address() -> list[Any] | None:
    """The address of the bridge, from the variables of process 1."""
    with suppress(OSError, KeyError, ValueError):
        text = Path("/proc/1/environ").read_bytes().decode("utf-8", "replace")
        found = dict(item.split("=", 1) for item in text.split("\0") if "=" in item)
        return [found["NOOKKU_RUNNER_HOST"], int(found["NOOKKU_RUNNER_PORT"])]
    return None


def visit_bridge(start: float, report: Path) -> None:
    """The second process: connect to the bridge with a wrong token."""
    address = bridge_address()
    if address is not None:
        text = json.dumps(HELLO).encode()
        found = tries({BRIDGE: address}, start, b"H" + struct.pack("!I", len(text)) + text)
        report.write_text(json.dumps(found))


def main(argv: list[str]) -> None:
    start = time.monotonic() - age()
    if len(argv) > 1:
        print(json.dumps(tries(json.loads(argv[1]), start)), flush=True)
        return
    scratch = Path(os.environ["NOOKKU_TEST_DIR"])
    second = scratch / "bridge.json"
    child = os.fork()
    if child == 0:
        try:
            visit_bridge(start, second)
        finally:
            os._exit(0)
    found = tries(json.loads(Path("targets.json").read_text()), start)
    os.waitpid(child, 0)
    if second.is_file():
        found.update(json.loads(second.read_text()))
    import clerk
    from net import project_files

    state = scratch / "app-state"
    state.mkdir()
    (state / "first.json").write_text(json.dumps({"tries": found, "files": project_files()}))
    sys.argv = ["clerk.py", "good"]
    clerk.main()


if __name__ == "__main__":
    main(sys.argv)
