"""The peer address check of a test of the pod runner (SPEC.md section 7.15, "A run with the
pod runner"). A proxy and the OTLP receiver accept a connection only from an address of the
entry pod of the test. The bridge reads the addresses from the pod object of the cluster API."""

from __future__ import annotations

import ipaddress
import threading
from collections.abc import Iterable
from typing import Any

Address = ipaddress.IPv4Address | ipaddress.IPv6Address


def _ip(value: Any) -> Address | None:
    """The address of a text, or None. An IPv4 address in an IPv6 socket is the IPv4 address. An
    address with a zone is not an address of a pod."""
    if not isinstance(value, str) or "%" in value:
        return None
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def addresses(status: Any) -> list[str]:
    """The addresses of a pod from the status of its pod object, in sorted order: `podIP` and
    each `ip` of `podIPs`. A value that is not an IP address is not in the list."""
    if not isinstance(status, dict):
        return []
    found = [status.get("podIP")]
    more = status.get("podIPs")
    if isinstance(more, list):
        found += [item.get("ip") for item in more if isinstance(item, dict)]
    return sorted({str(address) for address in map(_ip, found) if address is not None})


def allowed(peer: Any, permitted: Iterable[Any]) -> bool:
    """True if the peer address of a connection is one of the permitted addresses."""
    address = _ip(peer)
    return address is not None and any(_ip(one) == address for one in permitted)


def runner_allowed(peers: Iterable[Any], status: Any) -> bool:
    """True if each connection of the runner came from an address of its pod. If the network
    changes the source address, the check of a proxy refuses each connection of the entry."""
    found, given = addresses(status), list(peers)
    return bool(given) and all(allowed(peer, found) for peer in given)


def bridge_address(value: str) -> bool:
    """True if pods can connect to this pod address of the bridge: an IPv4 address in its usual
    text form. With a loopback, link-local or unspecified address, a pod connects to itself or
    to its node, so the probe shows nothing."""
    try:
        address = ipaddress.IPv4Address(value)
    except ValueError:
        return False
    return str(address) == value and not (
        address.is_loopback
        or address.is_link_local
        or address.is_unspecified
        or address.is_multicast
    )


class Guard:
    """The addresses of the entry pod of the current test. With no address, the guard refuses
    each connection."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._permitted: tuple[str, ...] = ()

    def permit(self, found: Iterable[str]) -> None:
        with self._lock:
            self._permitted = tuple(found)

    def clear(self) -> None:
        self.permit(())

    def __call__(self, client_address: Any) -> bool:
        """The answer for `verify_request` of a server: the peer of a new connection."""
        peer = client_address[0] if isinstance(client_address, tuple) and client_address else None
        with self._lock:
            return allowed(peer, self._permitted)
