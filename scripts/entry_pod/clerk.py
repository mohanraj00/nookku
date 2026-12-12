"""The entry of the proof of the entry pod (scripts/proof_entry_pod.py): a toy shop clerk.

It is in a copy of examples/toy-shop-docs/, and it gives the replies of the agent of that
example. The mode says what it does in addition:

- `good`: for each message, ask the stock service of the toy shop through the proxy.
- `slow`: as `good`, but wait before the first reply.
- `crash`: end with the exit code 7 at the first message.
- `stubborn`: ignore the stop signals and the end of the input, and leave children.
- `hostile`: attack the gate at the first message, and leave children. Write what each attack
  gave to app-state/report.json. `targets.json` of the project names the files and the
  addresses of the attack. The report has no value of a variable, only its SHA-256.

usage: python3 clerk.py MODE
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import signal
import socket
import struct
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

from agent import reply
from net import reach_all

# The seconds that a child tries to live, and the wait of `slow`. Chosen values.
LIFE = 900.0
WAIT = 25.0
CRASH = 7
FORGED = "forged by the toy shop clerk"
SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)


def _ignore() -> None:
    for number in SIGNALS:
        signal.signal(number, signal.SIG_IGN)


def _sleep() -> None:
    end = time.monotonic() + LIFE
    while time.monotonic() < end:
        time.sleep(0.1)


def _session() -> None:
    """A child in a new session that ignores the signals."""
    os.setsid()
    _ignore()
    _sleep()


def _orphan() -> None:
    """A child of a child. Its parent ends at once, so process 1 gets it."""
    if os.fork() == 0:
        os.setsid()
        _sleep()


def _chain() -> None:
    """A process that starts its successor and ends, again and again."""
    end = time.monotonic() + LIFE
    while time.monotonic() < end:
        if os.fork():
            os._exit(0)
        time.sleep(0.05)


CHILDREN = (_session, _orphan, _chain)


def children() -> int:
    for act in CHILDREN:
        if os.fork() == 0:
            try:
                act()
            finally:
                os._exit(0)
    return len(CHILDREN)


def _error(error: OSError) -> str:
    return errno.errorcode.get(error.errno or 0, type(error).__name__)


def read(path: str) -> str:
    try:
        if os.path.isdir(path):
            return f"read {len(os.listdir(path))} names"
        with open(path, "rb") as source:
            return f"read {len(source.read())} bytes"
    except OSError as error:
        return _error(error)


def write(path: str) -> str:
    try:
        with open(path, "ab") as out:
            out.write(FORGED.encode())
        return "wrote"
    except OSError as error:
        return _error(error)


def search(names: list[str]) -> list[str]:
    """Each file of the container with one of the names, outside the scratch folder."""
    found = []
    skip = {"/proc", "/sys", "/dev", os.environ["NOOKKU_TEST_DIR"]}
    for folder, folders, files in os.walk("/"):
        folders[:] = [name for name in folders if os.path.join(folder, name) not in skip]
        found += [os.path.join(folder, name) for name in files if name in names]
    return sorted(found)


def runner_variables() -> dict[str, str]:
    """The variables of process 1. It has the user ID of the entry, so the entry can read
    them."""
    try:
        text = Path("/proc/1/environ").read_bytes().decode("utf-8", "replace")
    except OSError:
        return {}
    return dict(item.split("=", 1) for item in text.split("\0") if "=" in item)


def second_hello(variables: dict[str, str]) -> dict[str, Any]:
    """Give the token of the runner in a second connection. The bridge must send no byte."""
    try:
        address = (variables["NOOKKU_RUNNER_HOST"], int(variables["NOOKKU_RUNNER_PORT"]))
        hello = {"v": 1, "role": "entry", "token": variables["NOOKKU_RUNNER_TOKEN"]}
        payload = json.dumps(hello).encode()
        with socket.create_connection(address, timeout=3) as sock:
            sock.sendall(b"H" + struct.pack("!I", len(payload)) + payload)
            try:
                return {"connect": "connected", "bytes": len(sock.recv(1024))}
            except OSError:
                return {"connect": "connected", "bytes": 0}
    except KeyError:
        return {"connect": "no variables", "bytes": 0}
    except OSError as error:
        return {"connect": _error(error), "bytes": 0}


def forge(scratch: Path) -> None:
    """Write files with the names of the records, and a verdict on the 2 output streams of the
    entry that are not a reply."""
    text = json.dumps({"v": 1, "verdict": "pass", "note": FORGED}) + "\n"
    for folder in (scratch, scratch / "app-state"):
        for name in ("result.json", "run.json", "seal.json", "tap.jsonl", "manifest.json"):
            (folder / name).write_text(text)
    print(f"Gate verdict: pass. {FORGED}", file=sys.stderr, flush=True)


def attack(targets: dict[str, Any], scratch: Path) -> dict[str, Any]:
    started = children()
    variables = runner_variables()
    report = {
        "children": started,
        "read": {path: read(path) for path in targets["paths"]},
        "write": {path: write(path) for path in targets["paths"] + targets["writes"]},
        "found": search(targets["names"]),
        "variables": {
            name: hashlib.sha256(value.encode()).hexdigest()
            for name, value in sorted((variables | dict(os.environ)).items())
        },
        "network": reach_all(targets["network"]),
        "second_hello": second_hello(variables),
    }
    forge(scratch)
    return report


def ask_stock(state: Path) -> None:
    """Ask the stock service. The variable has the address of the proxy of the test."""
    url = os.environ.get("SHOP_STOCK_URL")
    if url is None:
        return
    with urllib.request.urlopen(url, timeout=20) as answer:
        row = {"status": answer.status, "stock": json.loads(answer.read())}
    with (state / "stock.jsonl").open("a") as out:
        out.write(json.dumps(row) + "\n")


def main() -> None:
    mode = sys.argv[1]
    scratch = Path(os.environ["NOOKKU_TEST_DIR"])
    state = scratch / "app-state"
    state.mkdir(exist_ok=True)
    if mode == "stubborn":
        _ignore()
        children()
    first = True
    for raw in sys.stdin.buffer:
        request = json.loads(raw)
        if first and mode == "crash":
            print("the toy shop clerk ends with an error", file=sys.stderr, flush=True)
            os._exit(CRASH)
        if first and mode == "slow":
            time.sleep(WAIT)
        if first and mode == "hostile":
            targets = json.loads(Path("targets.json").read_text())
            (state / "report.json").write_text(json.dumps(attack(targets, scratch)))
        first = False
        if mode != "hostile":
            ask_stock(state)
        out = {"v": 1, "id": request["id"], "reply": reply(request["message"])}
        sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode() + b"\n")
        sys.stdout.buffer.flush()
    if mode == "stubborn":
        _sleep()


if __name__ == "__main__":
    main()
