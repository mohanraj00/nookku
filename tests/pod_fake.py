"""A toy cluster in the test process, for the tests of the pod runner and of the pod starter.

`Pods` runs the containers of a pod object as local child processes and gives pod objects as
the cluster API does. `FakeStarter` is a pod starter with no HTTP. `FakeCluster` is a cluster
API server for the pod starter of Nookku. A pod is not a real pod: the entry has the account
and the file system of the test. The tests of the boundary of a real pod are in the proof of a
kind cluster.
"""

from __future__ import annotations

import copy
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from contextlib import closing, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

IMAGE = "registry.example/toy-shop@sha256:" + "9f2b6c1d" * 8
TRUSTED_IMAGE = "registry.example/nookku@sha256:" + "2c4e6a80" * 8
NAMESPACE = "toy-shop-entries"
TIME = "2026-12-11T10:15:00Z"
ADDRESS = "127.0.0.1"
COMPONENT = "app.kubernetes.io/component"
DEFAULTS = {
    "dnsPolicy": "ClusterFirst",
    "schedulerName": "default-scheduler",
    "serviceAccountName": "default",
    "terminationGracePeriodSeconds": 30,
}
MOUNTS = {"NOOKKU_RUNNER_PROJECT": "project", "NOOKKU_RUNNER_SCRATCH": "scratch"}


class Reserved:
    """A port of the loopback address with no listener. A connected socket has the port, so the
    kernel refuses each connection to it, and it gives the port to no other program until
    close(). A socket that is only bound is not sufficient: macOS does not answer a connection
    to its port."""

    def __init__(self, port: int = 0) -> None:
        self._peer = socket.create_server((ADDRESS, 0))
        self._sock = socket.socket()
        try:
            if port:
                # A connection that ended a moment ago can still have the port.
                self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._sock.bind((ADDRESS, port))
            self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
            self._sock.connect(self._peer.getsockname())
        except OSError:
            self.close()
            raise
        self.port = int(self._sock.getsockname()[1])

    def close(self) -> None:
        self._sock.close()
        self._peer.close()


# The last ports of closed_port(), so that no other listener gets one of them.
_RESERVED: deque[Reserved] = deque(maxlen=16)


def closed_port() -> int:
    """A port of the loopback address with no listener."""
    if len(_RESERVED) == _RESERVED.maxlen:
        _RESERVED.popleft().close()
    _RESERVED.append(Reserved())
    return _RESERVED[-1].port


class Address:
    """An address that a pod connects to until the network policy is active for the pod. Then
    the listener closes, so the kernel refuses each connection. With the delay 0, there is no
    listener. The port stays reserved until close(). `seen` counts the connections."""

    def __init__(self, delay: float | None) -> None:
        self.seen = 0
        self._end = None if delay is None else time.monotonic() + delay
        self._closed = threading.Event()
        self._reserved = Reserved() if delay == 0 else None
        if self._reserved is not None:
            self.port = self._reserved.port
            return
        self._sock = socket.create_server((ADDRESS, 0))
        self._sock.settimeout(0.02)
        self.port = int(self._sock.getsockname()[1])
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        with self._sock:
            while not self._closed.is_set() and (self._end is None or time.monotonic() < self._end):
                with suppress(OSError):
                    self._sock.accept()[0].close()
                    self.seen += 1
        if not self._closed.is_set():
            with suppress(OSError), closing(Reserved(self.port)):
                self._closed.wait()

    def close(self) -> None:
        self._closed.set()
        if self._reserved is not None:
            self._reserved.close()


class Pod:
    def __init__(self, name: str, folder: Path) -> None:
        self.name, self.folder = name, folder
        self.sent: dict[str, Any] = {}
        self.created: dict[str, Any] = {}
        self.init: subprocess.Popen[bytes] | None = None
        self.entry: subprocess.Popen[bytes] | None = None
        self.deleted = False
        # The cluster API as this pod sees it.
        self.api: Address | None = None
        # The address that a probe pod connects to in place of the bridge.
        self.bridge: Address | None = None


class Pods:
    """The pods of the toy cluster: `pods` has the pods with the entry label, and `others` has
    each other pod. A test changes the attributes: `admit` changes the create answer of an entry
    pod as an admission step does, and `change` changes each read answer of an entry pod.
    `other_admit` and `other_change` do the same for each other pod. `policy` says if the
    cluster enforces the network policy. The policy is active for a new pod after `delay`
    seconds. Until then, and for always with no policy, the pod connects to the cluster API, and
    the file `api` of its folder has the port. `entry_late` and `api_open` say that the policy
    never stops the connections of an entry pod or of a probe pod to the cluster API. A probe
    pod connects to the bridge only with no policy. With a policy and a delay, it connects to
    another address of the toy cluster in place of the bridge. `times` gives the values for the
    constants of the runner, and `python` gives the program `python3` of an image. The 2 limits
    `GAP` and `SETTLE_LIMIT` are long, so a pause of a slow computer does not change a result.
    A test that reaches `SETTLE_LIMIT` gives a short value."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.pods: dict[str, Pod] = {}
        self.others: dict[str, Pod] = {}
        self.admit: Callable[[dict[str, Any]], Any] = lambda pod: pod
        self.change: Callable[[dict[str, Any]], Any] = lambda pod: pod
        self.other_admit: Callable[[dict[str, Any]], Any] = lambda pod: pod
        self.other_change: Callable[[dict[str, Any]], Any] = lambda pod: pod
        self.policy = True
        self.delay = 0.0
        self.entry_late = False
        self.api_open = False
        self.times = {
            "TRY": 0.02,
            "GAP": 60.0,
            "SETTLE": 0.1,
            "SETTLE_LIMIT": 60.0,
            "PROBE_CONNECT": 0.3,
            "PROBE_RESULT": 0.2,
        }
        self.python: dict[str, str] = {}

    @staticmethod
    def _entry(sent: dict[str, Any]) -> bool:
        return bool(sent["metadata"].get("labels", {}).get(COMPONENT) == "entry")

    def add(self, sent: dict[str, Any]) -> dict[str, Any]:
        """Store the pod and start its containers. Give the pod object of the create answer."""
        name = sent["metadata"]["name"]
        entry = self._entry(sent)
        pod = Pod(name, self.folder / name)
        (self.pods if entry else self.others)[name] = pod
        for part in MOUNTS.values():
            (pod.folder / part).mkdir(parents=True)
        created = copy.deepcopy(sent)
        count = len(self.pods) + len(self.others)
        created["metadata"]["uid"] = f"5b0e2f0c-6d1a-4a57-9c3e-{count:012x}"
        created["spec"] = {**DEFAULTS, **created["spec"]}
        created["status"] = {"phase": "Pending"}
        admit = self.admit if entry else self.other_admit
        pod.sent, pod.created = sent, admit(created) or created
        threading.Thread(target=self._run, args=(pod,), daemon=True).start()
        return copy.deepcopy(pod.created)

    def _short(self, text: str) -> str:
        for name, value in self.times.items():
            text = re.sub(rf"(?m)^{name} = [0-9.]+$", f"{name} = {value}", text)
        return text

    def _run(self, pod: Pod) -> None:
        """Run the init container, if any, then the other container, as the kubelet does."""
        spec = pod.sent["spec"]
        entry = self._entry(pod.sent)
        open_api = not self.policy or (self.entry_late if entry else self.api_open)
        pod.api = Address(None if open_api else self.delay)
        (pod.folder / "api").write_text(str(pod.api.port))
        for role in ("initContainers", "containers"):
            if role not in spec:
                continue
            container = spec[role][0]
            env = {item["name"]: item["value"] for item in container["env"]}
            # The 2 volumes of the pod are folders of the test.
            env.update({name: str(pod.folder / part) for name, part in MOUNTS.items()})
            if "NOOKKU_RUNNER_API_PORT" in env:
                env.update(NOOKKU_RUNNER_API_HOST=ADDRESS, NOOKKU_RUNNER_API_PORT=str(pod.api.port))
            if self.policy and not entry:
                pod.bridge = Address(self.delay)
                env["NOOKKU_RUNNER_PORT"] = str(pod.bridge.port)
            command = [self._short(part) for part in container["command"]]
            if command[0] == "python3":
                command[0] = self.python.get(container["image"], sys.executable)
            proc = subprocess.Popen(
                command, env=env, cwd=pod.folder, stdin=subprocess.DEVNULL, start_new_session=True
            )
            if role == "initContainers":
                pod.init = proc
                if proc.wait() != 0 or pod.deleted:
                    return
            else:
                pod.entry = proc

    @staticmethod
    def _stop_group(proc: subprocess.Popen[bytes]) -> None:
        # The kernel stops each process of a container after the end of its process 1.
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)

    def _status(
        self, container: dict[str, Any], proc: subprocess.Popen[bytes] | None
    ) -> dict[str, Any]:
        name, image = container["name"], container["image"]
        number = f"containerd://{name.encode().hex():0<64}"[:77]
        status: dict[str, Any] = {"name": name, "restartCount": 0, "image": image}
        if proc is None:
            return {**status, "state": {"waiting": {"reason": "PodInitializing"}}}
        status.update(containerID=number, imageID=image)
        code = proc.poll()
        if code is None:
            return {**status, "state": {"running": {"startedAt": TIME}}}
        self._stop_group(proc)
        ended = {
            "exitCode": code if code >= 0 else 128 - code,
            "reason": "Completed" if code == 0 else "Error",
            "startedAt": TIME,
            "finishedAt": TIME,
            "containerID": number,
        }
        return {**status, "state": {"terminated": ended}}

    def get(self, name: str) -> dict[str, Any]:
        """The pod object of a read, or a Status object if the cluster does not have the pod."""
        pod = self.pods.get(name) or self.others.get(name)
        if pod is None or pod.deleted:
            return {"apiVersion": "v1", "kind": "Status", "status": "Failure", "code": 404}
        read = copy.deepcopy(pod.created)
        read["spec"]["nodeName"] = "toy-node"
        read["status"] = {
            "phase": "Running",
            "podIP": ADDRESS,
            "podIPs": [{"ip": ADDRESS}],
            "containerStatuses": [self._status(pod.sent["spec"]["containers"][0], pod.entry)],
        }
        if "initContainers" in pod.sent["spec"]:
            first = pod.sent["spec"]["initContainers"][0]
            read["status"]["initContainerStatuses"] = [self._status(first, pod.init)]
        change = self.change if self._entry(pod.sent) else self.other_change
        return change(read) or read

    def remove(self, name: str) -> None:
        pod = self.pods.get(name) or self.others[name]
        pod.deleted = True
        for address in (pod.api, pod.bridge):
            if address is not None:
                address.close()
        for proc in (pod.init, pod.entry):
            if proc is not None:
                self._stop_group(proc)
                proc.wait()

    def close(self) -> None:
        for name, pod in (self.pods | self.others).items():
            if not pod.deleted:
                self.remove(name)


class FakeStarter(Pods):
    """A pod starter with no HTTP: the 4 operations make, read and delete a pod of the toy
    cluster. A test changes the attributes: `text` changes the runner program of an entry pod,
    `before` runs with the address of the bridge before the runner of an entry pod starts, and
    `fail` has the operations that raise OSError: `create`, `read` and `delete` for an entry
    pod, and `probe`, `probe_read` and `probe_delete` for a probe pod. `label` gives the label
    of each kind of pod."""

    host = ADDRESS

    def __init__(self, folder: Path) -> None:
        super().__init__(folder)
        self.requests: list[dict[str, Any]] = []
        self.probe_requests: list[dict[str, Any]] = []
        self.text: Callable[[str], str] = lambda text: text
        self.before: Callable[[dict[str, Any]], None] = lambda address: None
        self.fail: set[str] = set()
        self.label = {"entry": "entry", "probe": "probe"}

    def _container(self, role: str, request: dict[str, Any]) -> dict[str, Any]:
        address = request["address"]
        variables = {
            "NOOKKU_RUNNER_HOST": address["host"],
            "NOOKKU_RUNNER_PORT": str(address["port"]),
        }
        if role != "probe":
            variables["NOOKKU_RUNNER_TOKEN"] = address["token"]
        if role != "entry":
            variables.update(NOOKKU_RUNNER_API_HOST="192.0.2.1", NOOKKU_RUNNER_API_PORT="443")
        text = request["runner"] if role == "probe" else self.text(request["runner"])
        return {
            "name": role,
            "image": IMAGE if role == "entry" else TRUSTED_IMAGE,
            "command": [sys.executable, "-I", "-S", "-c", text, role],
            "env": [{"name": name, "value": value} for name, value in variables.items()],
            "securityContext": {"allowPrivilegeEscalation": False},
        }

    def _make(self, kind: str, request: dict[str, Any]) -> Any:
        if {"entry": "create", "probe": "probe"}[kind] in self.fail:
            raise OSError("the toy cluster refused the pod")
        spec: dict[str, Any] = {
            "restartPolicy": "Never",
            "automountServiceAccountToken": False,
            "enableServiceLinks": False,
            "activeDeadlineSeconds": request["limits"]["deadline"],
        }
        if kind == "entry":
            spec["initContainers"] = [self._container("project", request)]
        spec["containers"] = [self._container(kind, request)]
        count = len(self.pods if kind == "entry" else self.others)
        sent = {
            "apiVersion": "v1",
            "kind": "Pod",
            "metadata": {
                "name": f"nookku-{kind}-{count + 1:08x}",
                "namespace": NAMESPACE,
                "labels": {COMPONENT: self.label[kind]},
            },
            "spec": spec,
        }
        if kind == "entry":
            self.before(request["address"])
        return {"request": sent, "pod": self.add(sent)}

    def create(self, request: dict[str, Any]) -> Any:
        if "create" not in self.fail:
            self.requests.append(request)
        return self._make("entry", request)

    def probe(self, request: dict[str, Any]) -> Any:
        self.probe_requests.append(request)
        return self._make("probe", request)

    def _fails(self, operation: str, name: str) -> None:
        if ("probe_" if name in self.others else "") + operation in self.fail:
            raise OSError("the toy cluster gave no answer")

    def read(self, name: str) -> Any:
        self._fails("read", name)
        return self.get(name)

    def delete(self, name: str) -> None:
        self._fails("delete", name)
        self.remove(name)


class _Api(BaseHTTPRequestHandler):
    server: FakeCluster

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _send(self, status: int, value: Any) -> None:
        # A JSON text with spaces that json.dumps does not write by default: a program that
        # parses the answer and writes it again changes the bytes.
        body = json.dumps(value, indent=3).encode() + b" " * self.server.pad
        time.sleep(self.server.hold)
        self.server.answers.append(body)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _call(self) -> None:
        cluster = self.server
        cluster.calls.append((self.command, self.path))
        size = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(size)
        failure = {"apiVersion": "v1", "kind": "Status", "status": "Failure"}
        if self.headers.get("Authorization") != f"Bearer {cluster.token}":
            self._send(401, {**failure, "message": "Unauthorized", "code": 401})
            return
        if self.command in cluster.fail:
            code = cluster.fail[self.command]
            self._send(code, {**failure, "message": "a detail of the toy cluster", "code": code})
            return
        prefix = f"/api/v1/namespaces/{cluster.namespace}/pods"
        if not (self.path == prefix or self.path.startswith(prefix + "/")):
            # The role of the service account has rights in 1 namespace.
            self._send(403, {**failure, "message": "Forbidden", "code": 403})
            return
        name = self.path[len(prefix) + 1 :]
        if self.command == "POST" and not name:
            pod = json.loads(body)
            if pod["metadata"]["namespace"] != cluster.namespace:
                self._send(400, {**failure, "message": "other namespace", "code": 400})
                return
            self._send(201, cluster.pods.add(pod))
        elif self.command == "GET" and name:
            found = cluster.pods.get(name)
            self._send(found.get("code", 200), found)
        elif self.command == "DELETE" and name:
            found = cluster.pods.get(name)
            if found.get("kind") == "Pod":
                cluster.pods.remove(name)
            self._send(found.get("code", 200), found)
        else:
            self._send(405, {**failure, "code": 405})

    do_GET = do_POST = do_DELETE = _call


class FakeCluster(ThreadingHTTPServer):
    """The cluster API of the toy cluster, with HTTP on the loopback address. A test changes the
    attributes: `fail` gives a status for each call with a method, `hold` is a wait before each
    answer, and `pad` adds bytes to each answer. `calls` has the method and the path of each
    call, and `answers` has the bytes of each answer body."""

    daemon_threads = True

    def __init__(self, folder: Path, token_file: Path) -> None:
        super().__init__((ADDRESS, 0), _Api)
        self.pods = Pods(folder)
        self.namespace = NAMESPACE
        self.token = "toy-service-account-token"
        token_file.write_text(self.token + "\n")
        self.token_file = token_file
        self.calls: list[tuple[str, str]] = []
        self.answers: list[bytes] = []
        self.fail: dict[str, int] = {}
        self.hold = 0.0
        self.pad = 0
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://{ADDRESS}:{self.server_address[1]}"

    def close(self) -> None:
        self.shutdown()
        self.server_close()
        self.pods.close()
