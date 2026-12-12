"""A pod starter in the test process, for the tests of the pod runner.

It starts the runner program of a request as a local child process and gives pod objects as the
cluster API does. It is not a pod: the entry has the account and the file system of the test.
The tests of the boundary of a real pod are in the proof of a kind cluster.
"""

from __future__ import annotations

import copy
import os
import signal
import subprocess
import sys
import threading
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

IMAGE = "registry.example/toy-shop@sha256:" + "9f2b6c1d" * 8
NAMESPACE = "toy-shop-entries"
TIME = "2026-12-11T10:15:00Z"
DEFAULTS = {
    "dnsPolicy": "ClusterFirst",
    "schedulerName": "default-scheduler",
    "serviceAccountName": "default",
    "terminationGracePeriodSeconds": 30,
}


class Pod:
    def __init__(self, name: str, folder: Path) -> None:
        self.name, self.folder = name, folder
        self.created: dict[str, Any] = {}
        self.init: subprocess.Popen[bytes] | None = None
        self.entry: subprocess.Popen[bytes] | None = None
        self.deleted = False


class FakeStarter:
    """Create, read and delete an entry pod that is a local process. A test changes the
    attributes: `admit` changes the create answer as an admission step does, `change` changes
    each read answer, `text` changes the runner program, `before` runs with the address of the
    bridge before the runner starts, and `fail` has the operations that raise OSError."""

    host = "127.0.0.1"

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.pods: dict[str, Pod] = {}
        self.requests: list[dict[str, Any]] = []
        self.admit: Callable[[dict[str, Any]], Any] = lambda pod: pod
        self.change: Callable[[dict[str, Any]], Any] = lambda pod: pod
        self.text: Callable[[str], str] = lambda text: text
        self.before: Callable[[dict[str, Any]], None] = lambda address: None
        self.fail: set[str] = set()

    def _container(self, role: str, request: dict[str, Any], pod: Pod) -> dict[str, Any]:
        address = request["address"]
        variables = {
            "NOOKKU_RUNNER_HOST": address["host"],
            "NOOKKU_RUNNER_PORT": str(address["port"]),
            "NOOKKU_RUNNER_TOKEN": address["token"],
            "NOOKKU_RUNNER_PROJECT": str(pod.folder / "project"),
            "NOOKKU_RUNNER_SCRATCH": str(pod.folder / "scratch"),
        }
        return {
            "name": role,
            "image": IMAGE,
            "command": [sys.executable, "-I", "-S", "-c", self.text(request["runner"]), role],
            "env": [{"name": name, "value": value} for name, value in variables.items()],
            "securityContext": {"allowPrivilegeEscalation": False},
        }

    def create(self, request: dict[str, Any]) -> Any:
        if "create" in self.fail:
            raise OSError("the toy cluster refused the pod")
        self.requests.append(request)
        name = f"nookku-entry-{len(self.pods) + 1:08x}"
        pod = self.pods[name] = Pod(name, self.folder / name)
        for part in ("project", "scratch"):
            (pod.folder / part).mkdir(parents=True)
        sent = {
            "apiVersion": "v1",
            "kind": "Pod",
            "metadata": {
                "name": name,
                "namespace": NAMESPACE,
                "labels": {"app.kubernetes.io/component": "entry"},
            },
            "spec": {
                "restartPolicy": "Never",
                "automountServiceAccountToken": False,
                "enableServiceLinks": False,
                "activeDeadlineSeconds": request["limits"]["deadline"],
                "initContainers": [self._container("project", request, pod)],
                "containers": [self._container("entry", request, pod)],
            },
        }
        created = copy.deepcopy(sent)
        created["metadata"]["uid"] = f"5b0e2f0c-6d1a-4a57-9c3e-{len(self.pods):012x}"
        created["spec"].update(DEFAULTS)
        created["status"] = {"phase": "Pending"}
        pod.created = self.admit(created) or created
        self.before(request["address"])
        threading.Thread(target=self._run, args=(pod, sent), daemon=True).start()
        return {"request": sent, "pod": copy.deepcopy(pod.created)}

    def _run(self, pod: Pod, sent: dict[str, Any]) -> None:
        """Run the init container, then the container `entry`, as the kubelet does."""
        for role in ("initContainers", "containers"):
            container = sent["spec"][role][0]
            env = {item["name"]: item["value"] for item in container["env"]}
            proc = subprocess.Popen(
                container["command"],
                env=env,
                cwd=pod.folder,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
            if role == "initContainers":
                pod.init = proc
                if proc.wait() != 0:
                    return
            else:
                pod.entry = proc

    @staticmethod
    def _stop_group(proc: subprocess.Popen[bytes]) -> None:
        # The kernel stops each process of a container after the end of its process 1.
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)

    def _status(self, name: str, proc: subprocess.Popen[bytes] | None) -> dict[str, Any]:
        container = f"containerd://{name.encode().hex():0<64}"[:77]
        status: dict[str, Any] = {"name": name, "restartCount": 0, "image": IMAGE}
        if proc is None:
            return {**status, "state": {"waiting": {"reason": "PodInitializing"}}}
        status.update(containerID=container, imageID=IMAGE)
        code = proc.poll()
        if code is None:
            return {**status, "state": {"running": {"startedAt": TIME}}}
        self._stop_group(proc)
        ended = {
            "exitCode": code if code >= 0 else 128 - code,
            "reason": "Completed" if code == 0 else "Error",
            "startedAt": TIME,
            "finishedAt": TIME,
            "containerID": container,
        }
        return {**status, "state": {"terminated": ended}}

    def read(self, name: str) -> Any:
        if "read" in self.fail:
            raise OSError("the toy cluster gave no answer")
        pod = self.pods.get(name)
        if pod is None or pod.deleted:
            return {"apiVersion": "v1", "kind": "Status", "status": "Failure", "code": 404}
        read = copy.deepcopy(pod.created)
        read["spec"]["nodeName"] = "toy-node"
        read["status"] = {
            "phase": "Running",
            "initContainerStatuses": [self._status("project", pod.init)],
            "containerStatuses": [self._status("entry", pod.entry)],
        }
        return self.change(read) or read

    def delete(self, name: str) -> None:
        if "delete" in self.fail:
            raise OSError("the toy cluster gave no answer")
        pod = self.pods[name]
        pod.deleted = True
        for proc in (pod.init, pod.entry):
            if proc is not None:
                self._stop_group(proc)
                proc.wait()

    def close(self) -> None:
        for name, pod in self.pods.items():
            if not pod.deleted:
                self.delete(name)
