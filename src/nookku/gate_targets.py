"""TCP target observations for an untrusted gate (SPEC.md section 7.15)."""

from __future__ import annotations

import errno
import ipaddress
import queue
import socket
import sys
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from nookku.gate_file import no_duplicates
from nookku.record import loads

FILE = "entry-targets.json"
WAIT = 1.0
Address = ipaddress.IPv4Address | ipaddress.IPv6Address
Endpoint = tuple[str, int]
Resolved = Sequence[tuple[int, int, int, str, Any]]


def _tcp_tables() -> tuple[str, str]:
    """Read the kernel's TCP listener tables. Tests can supply the two texts."""
    net = Path("/proc/net")
    return (net / "tcp").read_text(), (net / "tcp6").read_text()


def _ip(value: str) -> Address:
    address = ipaddress.ip_address(value)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def _socket_address(encoded: str) -> Address:
    data = bytes.fromhex(encoded)
    words = (data[i : i + 4] for i in range(0, len(data), 4))
    packed = b"".join(int.from_bytes(word, sys.byteorder).to_bytes(4, "big") for word in words)
    return _ip(str(ipaddress.ip_address(packed)))


def _listener(address: Address, port: int, tables: tuple[str, str]) -> dict[str, int] | None:
    matches = []
    for table in tables:
        header, *lines = table.splitlines()
        if "local_address" not in header or "inode" not in header:
            raise ValueError("invalid TCP table")
        for line in lines:
            fields = line.split()
            if fields[3] != "0A":  # TCP_LISTEN
                continue
            host, number = fields[1].split(":")
            if int(number, 16) != port:
                continue
            bound = _socket_address(host)
            # A wildcard IPv6 listener can also accept an IPv4 connection.
            if bound == address or (
                bound.is_unspecified and (bound.version == 6 or address.version == 4)
            ):
                matches.append({"uid": int(fields[7]), "inode": int(fields[9])})
    return matches[0] if len(matches) == 1 and matches[0]["inode"] > 0 else None


def _local(family: int, sockaddr: tuple[Any, ...], address: Address) -> bool:
    if address.is_loopback:
        return True
    # Binding to an address of this computer needs no traffic or credential.
    with socket.socket(family, socket.SOCK_DGRAM) as sock:
        try:
            sock.bind((sockaddr[0], 0, *sockaddr[2:]))
        except OSError as e:
            if e.errno == errno.EADDRNOTAVAIL:
                return False
            raise
    return True


def _address(family: int, sockaddr: tuple[Any, ...]) -> tuple[str, Address]:
    value = _ip(str(sockaddr[0]))
    name = str(value)
    if family == socket.AF_INET6 and value.version == 6 and sockaddr[3] and "%" not in name:
        name += f"%{sockaddr[3]}"
    return name, value


def _observe(addresses: Resolved, port: int, deadline: float) -> list[dict[str, Any]] | None:
    observations: dict[str, dict[str, Any]] = {}
    tables = None
    for family, kind, proto, _, sockaddr in addresses:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        name, address = _address(family, sockaddr)
        if address.is_unspecified or address.is_multicast:
            return None
        with socket.socket(family, kind, proto) as sock:
            sock.settimeout(remaining)
            sock.connect(sockaddr)
            _, source = _address(family, sock.getsockname())
        listener = None
        if source == address or _local(family, sockaddr, address):
            if tables is None:
                tables = _tcp_tables()
            listener = _listener(_ip(name.split("%", 1)[0]), port, tables)
            if listener is None:
                return None
        row = {"address": name, "listener": listener}
        if observations.setdefault(name, row) != row:
            return None
    if not observations or time.monotonic() > deadline:
        return None
    return [observations[name] for name in sorted(observations)]


def observe(targets: dict[str, Endpoint]) -> dict[str, list[dict[str, Any]] | None]:
    """Check each target with one deadline, also when name resolution blocks."""
    if not targets:
        return {}
    deadline = time.monotonic() + WAIT
    resolved: queue.Queue[tuple[str, Resolved]] = queue.Queue()
    out: dict[str, list[dict[str, Any]] | None] = dict.fromkeys(targets)

    def resolve() -> None:
        for name, (host, port) in targets.items():
            if time.monotonic() >= deadline:
                break
            try:
                addresses = socket.getaddrinfo(
                    host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
                )
            except (OSError, ValueError, OverflowError):
                addresses = []
            resolved.put((name, addresses))

    # Only DNS can outlive the deadline. The TCP checks finish before the caller continues.
    try:
        threading.Thread(target=resolve, daemon=True).start()
    except RuntimeError:
        return out
    for _ in targets:
        try:
            name, addresses = resolved.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            break
        try:
            out[name] = _observe(addresses, targets[name][1], deadline)
        except (OSError, ValueError, IndexError, OverflowError):
            continue
    return out


def addresses(rows: list[dict[str, Any]] | None) -> tuple[str, ...]:
    """The addresses of one observation, for the connections of the proxy during the test."""
    return tuple(row["address"] for row in rows or ())


def record(
    uid: int,
    before: dict[str, list[dict[str, Any]] | None],
    after: dict[str, list[dict[str, Any]] | None],
) -> dict[str, Any]:
    return {
        "v": 1,
        "entry_uid": uid,
        "targets": {
            name: {"before": rows, "after": after.get(name)} for name, rows in before.items()
        },
    }


def _round(rows: Any, entry_uid: int) -> dict[str, tuple[int, int] | None]:
    if not isinstance(rows, list) or not rows:
        raise ValueError("no target observations")
    seen: dict[str, tuple[int, int] | None] = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"address", "listener"}:
            raise ValueError("invalid target observation")
        name, listener = row["address"], row["listener"]
        if not isinstance(name, str):
            raise ValueError("invalid target address")
        address = _ip(name)
        if str(address) != name or name in seen or address.is_unspecified or address.is_multicast:
            raise ValueError("invalid target address")
        if listener is None and not address.is_loopback:
            seen[name] = None
        elif (
            isinstance(listener, dict)
            and set(listener) == {"uid", "inode"}
            and type(listener["uid"]) is int
            and listener["uid"] >= 0
            and listener["uid"] != entry_uid
            and type(listener["inode"]) is int
            and listener["inode"] > 0
        ):
            seen[name] = (listener["uid"], listener["inode"])
        else:
            raise ValueError("invalid target listener")
    if len({listener is None for listener in seen.values()}) != 1:
        raise ValueError("mixed local and remote target addresses")
    return seen


def outside(data: bytes | None) -> set[str]:
    """The targets whose two observations prove the same outside server."""
    try:
        top = loads(data, object_pairs_hook=no_duplicates) if data is not None else None
    except ValueError:
        return set()
    if (
        not isinstance(top, dict)
        or set(top) != {"v", "entry_uid", "targets"}
        or type(top["v"]) is not int
        or top["v"] != 1
        or type(top["entry_uid"]) is not int
        or top["entry_uid"] <= 0
        or not isinstance(top["targets"], dict)
    ):
        return set()
    trusted = set()
    for name, row in top["targets"].items():
        if not isinstance(row, dict) or set(row) != {"before", "after"}:
            continue
        try:
            if _round(row["before"], top["entry_uid"]) == _round(row["after"], top["entry_uid"]):
                trusted.add(name)
        except ValueError:
            continue
    return trusted
