"""The client of the pod starter in the bridge (SPEC.md section 7.15, "A run with the pod
runner"). The connection is HTTP with the token of the Workspace, and it has no encryption."""

from __future__ import annotations

import http.client
import ipaddress
import json
import socket
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from nookku import pod_http, pod_template

# The variables of the client.
URL = "NOOKKU_POD_STARTER"
TOKEN_FILE = "NOOKKU_POD_STARTER_TOKEN_FILE"
ADDRESS = "NOOKKU_POD_ADDRESS"
# The most seconds of an operation and the most bytes of its answer. Chosen values.
LIMIT = 60.0
ANSWER_BYTES = 8 * 1024**2
TOKEN_CHARACTERS = 32
REASON_CHARACTERS = 200


class ClientError(ValueError):
    """The bridge cannot use the pod starter of its configuration."""


def _pod_address(value: str) -> bool:
    """True for an IPv4 address in its usual text form. With 0.0.0.0, the bridge listens on each
    address and a pod connects to itself, so the probe shows nothing."""
    try:
        address = ipaddress.IPv4Address(value)
    except ValueError:
        return False
    return str(address) == value and not address.is_unspecified and not address.is_multicast


class HttpStarter:
    """The 4 operations of the pod starter. A failed operation raises OSError."""

    def __init__(self, host: str, port: int, token: str, address: str) -> None:
        self._host, self._port, self._token = host, port, token
        # The pod address of the bridge: the runner of an entry pod connects to it.
        self.host = address

    def _call(self, method: str, path: str, body: Any = None) -> Any:
        headers = {"Authorization": f"Bearer {self._token}"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        connection = http.client.HTTPConnection(self._host, self._port)
        try:
            status, found = pod_http.call(
                connection, method, path, headers, data, LIMIT, ANSWER_BYTES
            )
        except pod_http.TooLarge:
            raise OSError("the answer of the pod starter is above a limit") from None
        except OSError as error:
            raise OSError(f"the pod starter did not answer: {error}") from None
        value = None
        try:
            value = pod_http.value(found)
        except ValueError:
            # The status of a refusal says more than the form of its body.
            if status == 200:
                raise OSError("the answer of the pod starter is not JSON") from None
        if status != 200:
            reason = value.get("error") if isinstance(value, dict) else None
            text = f"the pod starter gave the status {status}"
            if isinstance(reason, str) and reason.isprintable():
                text += f": {reason[:REASON_CHARACTERS]}"
            raise OSError(text)
        return value

    def create(self, request: dict[str, Any]) -> Any:
        return self._call("POST", "/v1/pods", request)

    def probe(self, request: dict[str, Any]) -> Any:
        return self._call("POST", "/v1/probes", request)

    def _pod(self, name: str) -> str:
        if not pod_template.is_name(name):
            raise OSError("the pod does not have a name of the pod starter")
        return f"/v1/pods/{name}"

    def read(self, name: str) -> Any:
        return self._call("GET", self._pod(name))

    def delete(self, name: str) -> None:
        self._call("DELETE", self._pod(name))


def _local_address(host: str, port: int) -> str:
    try:
        with socket.create_connection((host, port), timeout=10) as sock:
            return str(sock.getsockname()[0])
    except OSError:
        raise ClientError(f"cannot connect to the pod starter of {URL}") from None


def from_environment(environ: Any) -> HttpStarter:
    """The client of the variables of the bridge. Raise ClientError with the reason."""
    url = environ.get(URL)
    if not url:
        raise ClientError(f"the pod runner needs a pod starter. Set {URL} to its URL")
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
        usual = parts.scheme == "http" and parts.path in ("", "/") and "@" not in parts.netloc
        usual = usual and not parts.query and not parts.fragment
    except ValueError:
        usual = False
    if not usual or host is None or port is None:
        raise ClientError(f"the value of {URL} must have the form http://HOST:PORT")
    file = environ.get(TOKEN_FILE)
    if not file:
        raise ClientError(f"the pod runner needs the token of the pod starter. Set {TOKEN_FILE}")
    try:
        token = Path(file).read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        raise ClientError(f"cannot read the file of {TOKEN_FILE}") from None
    if len(token) < TOKEN_CHARACTERS or not token.isascii() or not token.isprintable():
        raise ClientError(
            f"the token of {TOKEN_FILE} must have {TOKEN_CHARACTERS} printable ASCII "
            "characters or more"
        )
    address = environ.get(ADDRESS) or _local_address(host, port)
    if not _pod_address(address):
        raise ClientError(
            f"the pod runner needs an IPv4 address of the Workspace pod. Set {ADDRESS}"
        )
    return HttpStarter(host, port, token, address)
