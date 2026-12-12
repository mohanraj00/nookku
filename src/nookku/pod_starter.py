"""The pod starter of the pod runner (SPEC.md section 7.15, "A run with the pod runner").

`nookku pod-starter` runs this service in its own pod. It is the only part with rights on the
cluster API: create, read and delete of a pod in 1 namespace. The bridge of a Workspace sends
4 operations with HTTP. Each request needs the token of the Workspace. The service makes each
pod from its own template, and it reads and deletes only a pod that it made.
"""

from __future__ import annotations

import argparse
import hmac
import http.client
import ipaddress
import json
import os
import secrets
import signal
import socket
import ssl
import sys
import threading
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from nookku import pod_http, pod_template, stdio
from nookku.proxy_socket import LimitedServer, send_refusal

# The limits of the service. Each one is a chosen value.
TOKEN_CHARACTERS = 32
REQUEST_BYTES = 256 * 1024
CONNECTIONS = 16
# The most seconds for the read of a request, and for each write of its answer.
REQUEST_LIMIT = 30.0
# The most seconds of a call of the cluster API, and the most bytes of its answer.
API_LIMIT = 30.0
API_BYTES = 4 * 1024**2
# The most pods of the service at one time.
PODS = 256
NAME_BYTES = 8
LISTEN = "0.0.0.0:8080"
ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")

NOT_MADE = "the pod starter did not make this pod"


class ConfigError(ValueError):
    """The pod starter cannot start with its config."""


class ApiError(OSError):
    """A call of the cluster API failed. The text has no data of the answer body."""


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    with suppress(ValueError):
        return ipaddress.ip_address(host).is_loopback
    return False


class Cluster:
    """The 3 calls of the cluster API that the pod starter makes, each in 1 namespace."""

    def __init__(self, url: str, namespace: str, token_file: Path, ca_file: Path | None) -> None:
        try:
            parts = urlsplit(url)
            host, port = parts.hostname, parts.port
        except ValueError:
            raise ConfigError("the URL of the cluster API is not valid") from None
        plain = parts.scheme == "http"
        if (
            parts.scheme not in ("http", "https")
            or not host
            or parts.path not in ("", "/")
            or parts.query
            or parts.username is not None
        ):
            raise ConfigError("the URL of the cluster API is not valid")
        if plain and not _loopback(host):
            raise ConfigError("the URL of the cluster API must use https")
        self._host, self._port = host, port or (80 if plain else 443)
        self._context: ssl.SSLContext | None = None
        if not plain:
            try:
                self._context = ssl.create_default_context(
                    cafile=None if ca_file is None else str(ca_file)
                )
            except (OSError, ssl.SSLError):
                raise ConfigError("cannot read the CA file of the cluster API") from None
        self._token_file = token_file
        self._pods = f"/api/v1/namespaces/{namespace}/pods"

    def _call(self, method: str, path: str, body: bytes | None = None) -> tuple[int, bytes]:
        """The status and the body of the answer."""
        try:
            # The service account token can change, so each call reads the file.
            token = self._token_file.read_text(encoding="ascii").strip()
        except (OSError, ValueError):
            raise ApiError("cannot read the token of the service account") from None
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        connection = (
            http.client.HTTPConnection(self._host, self._port)
            if self._context is None
            else http.client.HTTPSConnection(self._host, self._port, context=self._context)
        )
        try:
            return pod_http.call(connection, method, path, headers, body, API_LIMIT, API_BYTES)
        except pod_http.TooLarge:
            raise ApiError("the answer of the cluster API is above a limit") from None
        except OSError:
            raise ApiError("the cluster API did not answer") from None

    def create(self, pod: dict[str, Any]) -> bytes:
        status, data = self._call("POST", self._pods, json.dumps(pod).encode("utf-8"))
        if status != 201:
            raise ApiError(f"the cluster API gave the status {status}")
        return data

    def read(self, name: str) -> bytes:
        status, data = self._call("GET", f"{self._pods}/{name}")
        if status != 200:
            raise ApiError(f"the cluster API gave the status {status}")
        return data

    def delete(self, name: str) -> None:
        status, _ = self._call("DELETE", f"{self._pods}/{name}")
        # With 404 the cluster API does not have the pod, which is the goal of a delete.
        if status not in (200, 202, 404):
            raise ApiError(f"the cluster API gave the status {status}")


class Handler(BaseHTTPRequestHandler):
    server: Service
    # One request for each connection.
    protocol_version = "HTTP/1.0"
    # The limit of each read and each write of the connection.
    timeout = REQUEST_LIMIT
    # An answer names no version of the program.
    server_version, sys_version = "nookku", ""

    def setup(self) -> None:
        super().setup()
        # A client that sends 1 byte at a time gets no more time for its request.
        self._cut = threading.Timer(REQUEST_LIMIT, self._shut)
        self._cut.daemon = True
        self._cut.start()

    def finish(self) -> None:
        self._cut.cancel()
        with suppress(OSError):
            super().finish()

    def _shut(self) -> None:
        with suppress(OSError):
            self.connection.shutdown(socket.SHUT_RDWR)

    def log_message(self, format: str, *args: Any) -> None:
        # A log line of the default handler can hold data of a request.
        pass

    def _answer(self, status: int, body: bytes) -> None:
        self._cut.cancel()
        self.server.log(f"{self.command} {status}")
        # A client that closed the connection gets no answer.
        with suppress(OSError):
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def _refuse(self, status: int, reason: str) -> None:
        self._answer(status, json.dumps({"error": reason}).encode("utf-8"))

    def _authorized(self) -> bool:
        """True if the request has the token of the Workspace. The compare is constant-time."""
        given = self.headers.get_all("Authorization") or []
        value = given[0] if len(given) == 1 else ""
        token = value[len("Bearer ") :] if value.startswith("Bearer ") else ""
        same = hmac.compare_digest(
            token.encode("utf-8", "replace"), self.server.token.encode("utf-8")
        )
        if not same:
            self._answer(401, b"{}")
        elif self.command != "POST":
            # A read and a delete have no body: the read of the request is complete.
            self._cut.cancel()
        return same

    def _body(self) -> Any:
        """The JSON value of the request body. Answer and give None if it breaks a rule."""
        size = self.headers.get("Content-Length", "")
        if not (size.isascii() and size.isdigit()):
            self._refuse(411, "the request needs Content-Length")
            return None
        # Python refuses to read a number with thousands of digits.
        if len(size) > 10 or int(size) > REQUEST_BYTES:
            self._refuse(413, f"the request body has more than {REQUEST_BYTES} bytes")
            return None
        data = self.rfile.read(int(size))
        self._cut.cancel()
        try:
            if len(data) != int(size):
                raise ValueError
            value = pod_http.value(data)
        except ValueError:
            self._refuse(400, "the request body is not JSON")
            return None
        if value is None:
            self._refuse(400, pod_template.NOT_OBJECT)
        return value

    def _name(self) -> str | None:
        """The pod name of a read or a delete. Answer and give None for another path, and for a
        pod that this service did not make."""
        prefix = "/v1/pods/"
        name = self.path[len(prefix) :] if self.path.startswith(prefix) else ""
        if not pod_template.is_name(name) or not self.server.made(name):
            self._refuse(404, NOT_MADE)
            return None
        return name

    def do_POST(self) -> None:
        if not self._authorized():
            return
        kind = {"/v1/pods": pod_template.ENTRY, "/v1/probes": pod_template.PROBE}.get(self.path)
        if kind is None:
            self._refuse(404, "the pod starter has no such operation")
            return
        request = self._body()
        if request is None:
            return
        config = self.server.config
        reason = pod_template.request_problem(request, config["deadline"])
        if reason is not None:
            self._refuse(400, reason)
            return
        name = self.server.new_name(kind)
        if name is None:
            self._refuse(503, f"the pod starter has {PODS} pods")
            return
        pod = pod_template.pod(config, kind, name, request)
        try:
            created = self.server.cluster.create(pod)
            if not isinstance(pod_http.value(created), dict):
                raise ValueError
        except (ApiError, ValueError) as error:
            # The cluster can have the pod after a call that failed, and the bridge does not
            # know its name.
            with suppress(ApiError):
                self.server.cluster.delete(name)
            self.server.forget(name)
            text = str(error) if isinstance(error, ApiError) else "the create answer is not JSON"
            self._refuse(502, text)
            return
        # The bytes of the cluster API go to the bridge with no change.
        sent = json.dumps(pod).encode("utf-8")
        self._answer(200, b'{"request": ' + sent + b', "pod": ' + created + b"}")

    def do_GET(self) -> None:
        if not self._authorized():
            return
        name = self._name()
        if name is None:
            return
        try:
            self._answer(200, self.server.cluster.read(name))
        except ApiError as error:
            self._refuse(502, str(error))

    def do_DELETE(self) -> None:
        if not self._authorized():
            return
        name = self._name()
        if name is None:
            return
        try:
            self.server.cluster.delete(name)
        except ApiError as error:
            self._refuse(502, str(error))
            return
        self.server.forget(name)
        self._answer(200, b"{}")


class Service(LimitedServer, HTTPServer):
    """The HTTP server of the pod starter."""

    connection_limit = CONNECTIONS

    def __init__(
        self, listen: tuple[str, int], config: dict[str, Any], token: str, cluster: Cluster
    ) -> None:
        reason = pod_template.config_problem(config)
        if reason is not None:
            raise ConfigError(reason)
        if len(token) < TOKEN_CHARACTERS or not token.isascii() or not token.isprintable():
            raise ConfigError(
                f"the token of the Workspace must have {TOKEN_CHARACTERS} printable ASCII "
                "characters or more"
            )
        self.config, self.token, self.cluster = dict(config), token, cluster
        self._names: set[str] = set()
        self._lock = threading.Lock()
        self.quiet = True
        super().__init__(listen, Handler)

    def server_bind(self) -> None:
        stdio.bind(self)

    def handle_error(self, request: Any, client_address: Any) -> None:
        # The default handler prints a traceback, which can hold data of a request.
        self.log("a request failed with an error")

    def refuse_connection(self, request: socket.socket, reason: str) -> None:
        send_refusal(request, b"HTTP/1.0 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n")

    def log(self, line: str) -> None:
        """One line for each answer, with no data of the request."""
        if not self.quiet:
            print(f"nookku pod-starter: {line}", file=sys.stderr, flush=True)

    def new_name(self, kind: str) -> str | None:
        """A new pod name that this service made, or None at the limit of pods."""
        with self._lock:
            if len(self._names) >= PODS:
                return None
            while True:
                name = f"nookku-{kind}-{secrets.token_hex(NAME_BYTES)}"
                if name not in self._names:
                    self._names.add(name)
                    return name

    def made(self, name: str) -> bool:
        with self._lock:
            return name in self._names

    def forget(self, name: str) -> None:
        with self._lock:
            self._names.discard(name)


def _listen(value: str) -> tuple[str, int]:
    host, _, port = value.rpartition(":")
    if not host or not port.isdigit() or int(port) > 65535:
        raise argparse.ArgumentTypeError("give HOST:PORT")
    return host, int(port)


def _api_url(environ: Any) -> str | None:
    host, port = environ.get("KUBERNETES_SERVICE_HOST"), environ.get("KUBERNETES_SERVICE_PORT")
    if not host or not port:
        return None
    return f"https://[{host}]:{port}" if ":" in host else f"https://{host}:{port}"


def add_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    cmd = sub.add_parser(
        "pod-starter", help="run the service that starts the entry pods of a gate run"
    )
    cmd.add_argument("--namespace", required=True, metavar="NAME", help="the entry namespace")
    cmd.add_argument("--image", required=True, help="the image of an entry pod, with a digest")
    cmd.add_argument(
        "--token-file", required=True, type=Path, metavar="FILE", help="the Workspace token"
    )
    cmd.add_argument("--listen", type=_listen, default=_listen(LISTEN), metavar="HOST:PORT")
    cmd.add_argument("--cpu", default="1", metavar="QUANTITY", help="the CPU of a container")
    cmd.add_argument("--memory", default="1Gi", metavar="QUANTITY", help="the memory limit")
    cmd.add_argument("--storage", default="1Gi", metavar="QUANTITY", help="the storage limit")
    cmd.add_argument("--user", type=int, default=pod_template.USER, metavar="ID")
    cmd.add_argument("--deadline", type=int, default=3600, metavar="SECONDS")
    cmd.add_argument("--api", metavar="URL", help="the cluster API (default: of this pod)")
    cmd.add_argument("--api-token-file", type=Path, default=ACCOUNT / "token", metavar="FILE")
    cmd.add_argument("--api-ca-file", type=Path, default=ACCOUNT / "ca.crt", metavar="FILE")


def service(args: argparse.Namespace, environ: Any) -> Service:
    """The service of the command line. Raise ConfigError."""
    config = {key: getattr(args, key) for key in pod_template.CONFIG}
    url = args.api or _api_url(environ)
    if url is None:
        raise ConfigError("give --api, or run the pod starter in a pod of the cluster")
    try:
        token = args.token_file.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        raise ConfigError("cannot read the file of --token-file") from None
    reason = pod_template.config_problem(config)
    if reason is not None:
        raise ConfigError(reason)
    cluster = Cluster(url, args.namespace, args.api_token_file, args.api_ca_file)
    try:
        return Service(args.listen, config, token, cluster)
    except OSError as error:
        raise ConfigError(f"cannot listen on the address: {error.strerror}") from None


def _stop(*_: object) -> None:
    raise SystemExit(0)


def command(args: argparse.Namespace) -> int:
    """nookku pod-starter. Exit with 0 after a stop, and with 2 if the config is not valid."""
    try:
        server = service(args, os.environ)
    except ConfigError as error:
        print(f"nookku: {error}", file=sys.stderr)
        return 2
    server.quiet = False
    host, port = server.server_address[:2]
    server.log(f"listening on {host!s}:{port} for the namespace {args.namespace}")
    signal.signal(signal.SIGTERM, _stop)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
