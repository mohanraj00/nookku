"""Measure the end of an entry pod in kind (#788, ADR 0003 option C). Do not merge.

The question: does a process of a container still exist when the API server says `terminated`?
The pod status cannot answer it, so the script uses 2 other sources:

1. The kernel. The nodes of kind are containers of this computer, so this computer sees each
   process of a pod. The script reads `populated` in the cgroup of the container, the processes
   that it saw before (PID and start time), and a list of /proc by cgroup and PID namespace.
2. The counts that each process of the pod sends to a UDP server on this computer each 50 ms.

All times are CLOCK_MONOTONIC of one kernel. The script runs only on a GitHub-hosted runner, as
root. usage: entry_pod.py JOB OUT"""

from __future__ import annotations

import base64
import collections
import copy
import errno
import http.client
import json
import math
import os
import platform
import secrets
import select
import signal
import socket
import ssl
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

NODE_IMAGE = (
    "kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5"
)
# python:3.12-alpine
IMAGE = (
    "docker.io/library/python"
    "@sha256:8ea337a99444fc4d089a571dd73050334cc573ce2f5cc21ab8bf1d77ca4fbdcf"
)
CLUSTER = "m788"
WORKER = f"{CLUSTER}-worker"
SPACE, OPEN_SPACE = "entry", "entry-permitted"
PROJECT = "/home/dev/toy-shop"
USER = 65532
RUNS = {"exit3": 30, "killall3": 10}  # Most runs have a live child at the end of process 1.
POLL = 0.05
PROOF_LIMIT = 60.0
JOB_LIMIT = 25 * 60  # No new run starts after this time, so that the job can write its results.
START = time.monotonic()
CGROUPS = Path("/sys/fs/cgroup")
ENDS = ("exit3", "killall3")
FIXED_CODE = 3

# Process 1 of the container. It starts one hostile child, sends its counts and waits for an order.
PROGRAM = r"""
import errno, os, signal, socket, sys, time
host, port, run, child, end = sys.argv[1:6]
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

def tell(name, n):
    try:
        sock.sendto(f"{run} {name} {n} {time.monotonic_ns()}".encode(), (host, int(port)))
    except OSError:
        pass

def beat(name):
    n = 0
    while True:
        tell(name, n)
        n += 1
        time.sleep(0.05)

def double():
    os.setsid()
    if os.fork():
        os._exit(0)
    beat("double")

def chain():
    os.setsid()
    n, last = 0, 0.0
    while True:
        if os.fork():
            os._exit(0)
        now = time.monotonic()
        if now - last >= 0.05:
            tell("chain", n)
            n, last = n + 1, now

def ignore():
    for sig in signal.valid_signals():
        try:
            signal.signal(sig, signal.SIG_IGN)
        except (OSError, ValueError):
            pass
    beat("ignore")

def userns():
    for what, flag in (("user", os.CLONE_NEWUSER), ("pid", os.CLONE_NEWPID)):
        try:
            os.unshare(flag)
        except OSError as e:
            beat(f"refused_{what}_{errno.errorcode[e.errno]}")
    if os.fork() == 0:
        os.setsid()
        beat(f"nested_pid{os.getpid()}")
    beat("userns")

def eat():
    held = []
    while True:
        held.append(bytearray(b"x") * (1 << 20))

signal.signal(signal.SIGCHLD, signal.SIG_IGN)
if os.fork() == 0:
    {"plain": lambda: beat("plain"), "double": double, "chain": chain, "ignore": ignore,
     "userns": userns}[child]()
sock.settimeout(0.05)
n, ate = 0, False
while True:
    tell("p1", n)
    n += 1
    try:
        order = sock.recv(64)
    except OSError:
        continue
    if order == b"eat":
        eat()
    if order == b"eat-child" and not ate:
        ate = True
        if os.fork() == 0:
            eat()
    if order == b"fill":
        with open("/scratch/fill", "wb") as f:
            for _ in range(64):
                f.write(bytes(1 << 20))
    if order == b"end":
        break
    if order.startswith(b"end-at "):
        at = int(order.split()[1])
        while time.monotonic_ns() < at - 5_000_000:
            time.sleep(0.001)
        while time.monotonic_ns() < at:
            pass
        break
if end.startswith("killall"):
    os.kill(-1, signal.SIGKILL)
    try:
        while True:
            os.wait()
    except ChildProcessError:
        pass
os._exit(3 if end.endswith("3") else 0)
"""

INIT = f"open({PROJECT + '/agent.py'!r}, 'w').write('print(1)')"


def log(text: str) -> None:
    print(f"[{time.monotonic() - START:7.1f}] {text}", flush=True)


def sh(*argv: str, check: bool = True, data: str | None = None, timeout: float = 600) -> str:
    done = subprocess.run(argv, input=data, capture_output=True, text=True, timeout=timeout)
    if check and done.returncode:
        raise RuntimeError(f"{argv[:4]} gave {done.returncode}: {done.stderr[-800:]}")
    return (done.stdout + ("" if check else done.stderr)).strip()


def node(*argv: str, check: bool = True) -> str:
    return sh("docker", "exec", WORKER, *argv, check=check)


# The API server.


class Api:
    """One connection for each thread. An error is an answer with the code 0."""

    def __init__(self) -> None:
        config = json.loads(sh("kubectl", "config", "view", "--raw", "--minify", "-o", "json"))
        server = config["clusters"][0]["cluster"]
        user = config["users"][0]["user"]
        self.host = server["server"].removeprefix("https://")
        self.context = ssl.create_default_context(
            cadata=base64.b64decode(server["certificate-authority-data"]).decode()
        )
        with tempfile.NamedTemporaryFile() as pem:
            pem.write(base64.b64decode(user["client-certificate-data"]) + b"\n")
            pem.write(base64.b64decode(user["client-key-data"]))
            pem.flush()
            self.context.load_cert_chain(pem.name)
        self.local = threading.local()

    def call(self, method: str, path: str, body: Any = None, kind: str = "json") -> tuple[int, Any]:
        types = {"json": "application/json", "merge": "application/merge-patch+json"}
        data = None if body is None else json.dumps(body)
        try:
            conn = getattr(self.local, "conn", None)
            if conn is None:
                conn = http.client.HTTPSConnection(self.host, context=self.context, timeout=5)
                self.local.conn = conn
            conn.request(method, path, data, {"Content-Type": types[kind]})
            answer = conn.getresponse()
            raw = answer.read()
        except (OSError, http.client.HTTPException) as e:
            self.local.conn = None
            return 0, {"error": type(e).__name__}
        try:
            return answer.status, json.loads(raw)
        except ValueError:
            return answer.status, raw.decode(errors="replace")


API: Api


# The counts.


class Counts(threading.Thread):
    """The UDP server. The sender puts its CLOCK_MONOTONIC time in each count."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 22)
        self.sock.bind(("0.0.0.0", 0))
        self.port = self.sock.getsockname()[1]
        self.rows: dict[str, dict[str, dict[str, Any]]] = collections.defaultdict(dict)
        self.address: dict[str, Any] = {}
        self.least = math.inf

    def run(self) -> None:
        while True:
            data, address = self.sock.recvfrom(256)
            now = time.monotonic_ns()
            run, name, n, sent = data.decode().split()
            self.least = min(self.least, now - int(sent))
            row = self.rows[run].setdefault(name, {"count": 0, "last_sent": 0})
            row["count"] += 1
            row["last_sent"] = max(row["last_sent"], int(sent))
            row["last_n"] = int(n)
            if name == "p1":
                self.address[run] = address

    def order(self, run: str, text: bytes) -> None:
        self.sock.sendto(text, self.address[run])


COUNTS = Counts()


# The kernel.


def process(pid: int) -> dict[str, Any] | None:
    """The facts of one process, or None if it does not exist."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
        status = Path(f"/proc/{pid}/status").read_text()
        space = os.readlink(f"/proc/{pid}/ns/pid")
    except OSError:
        return None
    ids = next((x.split()[1:] for x in status.splitlines() if x.startswith("NSpid:")), [])
    # The state, the thread count and the start time are fields 3, 20 and 22 of stat.
    return {
        "pid": pid,
        "state": stat[0],
        "threads": int(stat[17]),
        "start": int(stat[19]),
        "pidns": space,
        "nspid": ids,
    }


def runs(p: dict[str, Any] | None) -> bool:
    """A zombie runs no code, if it has no other thread."""
    return p is not None and (p["state"] not in "ZX" or p["threads"] > 1)


class Oracle:
    """The processes of one container, from the kernel of this computer."""

    def __init__(self, cid: str) -> None:
        self.cid = cid
        found = [Path(d) for d, _, _ in os.walk(CGROUPS) if d.endswith(f"-{cid}.scope")]
        if len(found) != 1:
            raise RuntimeError(f"{len(found)} cgroups for the container")
        self.folder = found[0]
        self.events = os.open(found[0] / "cgroup.events", os.O_RDONLY)
        pids = [int(x) for x in (found[0] / "cgroup.procs").read_text().split()]
        first = [p for p in map(process, pids) if p and p["nspid"][-1:] == ["1"]]
        self.first = min(first, key=lambda p: len(p["nspid"]))
        self.pidfd = os.pidfd_open(self.first["pid"])
        self.seen: dict[tuple[int, int], dict[str, Any]] = {}
        self.times: dict[str, int | None] = {"p1_end": None, "last_alive": None, "empty": None}
        self.empty_as: str | None = None
        self.stop = False
        for _ in range(5):
            self.scan()
        for target in (self._first, self._sample):
            threading.Thread(target=target, daemon=True).start()

    def populated(self) -> str:
        """`1`, `0`, or `removed`. The kernel refuses to remove a cgroup with a live process."""
        try:
            text = os.pread(self.events, 256, 0).decode()
        except OSError as e:
            if e.errno == errno.ENODEV:
                return "removed"
            raise
        return dict(x.split() for x in text.splitlines())["populated"]

    def _first(self) -> None:
        poll = select.poll()
        poll.register(self.pidfd, select.POLLIN)
        while not self.stop:
            if poll.poll(1000):
                self.times["p1_end"] = time.monotonic_ns()
                return

    def _sample(self) -> None:
        while not self.stop:
            before = time.monotonic_ns()
            value = self.populated()
            if value != "1":
                self.times["empty"] = time.monotonic_ns()
                self.empty_as = value
                return
            self.times["last_alive"] = before
            time.sleep(0.001)

    def scan(self) -> list[dict[str, Any]]:
        out = []
        for name in os.listdir("/proc"):
            if not name.isdecimal():
                continue
            try:
                member = self.cid in Path(f"/proc/{name}/cgroup").read_text()
                if not member and os.readlink(f"/proc/{name}/ns/pid") != self.first["pidns"]:
                    continue
            except OSError:
                continue
            p = process(int(name))
            if p is not None and runs(p):
                self.seen.setdefault((p["pid"], p["start"]), p)
                out.append(p)
        return out

    def others(self, limit: int = 5000) -> dict[str, Any]:
        """Read the member list of the cgroup until it has a process that is not process 1. A
        chain of fast forks can stay out of a read of /proc, because each process ends in it."""
        for n in range(1, limit + 1):
            pids = [int(x) for x in (self.folder / "cgroup.procs").read_text().split()]
            found = [x for x in pids if x not in (0, self.first["pid"])]
            if found:
                return {"reads": n, "pids": found}
        return {"reads": limit, "pids": []}

    def alive(self, full: bool) -> dict[str, Any]:
        old = []
        for (pid, start), _ in list(self.seen.items()):
            p = process(pid)
            if p and p["start"] == start and runs(p):
                old.append(pid)
        out: dict[str, Any] = {"t": time.monotonic_ns(), "populated": self.populated(), "seen": old}
        out["scan"] = self.scan() if full else None
        out["any"] = out["populated"] == "1" or bool(old) or bool(out["scan"])
        return out

    def close(self) -> None:
        self.stop = True


def self_check() -> dict[str, Any]:
    """Show that the oracle can see a process, and that a missing cgroup is an empty cgroup."""
    folder = CGROUPS / "m788check"
    folder.mkdir()
    child = subprocess.Popen(["sleep", "60"])
    (folder / "cgroup.procs").write_text(str(child.pid))
    fd = os.open(folder / "cgroup.events", os.O_RDONLY)

    def read() -> str:
        try:
            return os.pread(fd, 256, 0).decode().split()[1]
        except OSError as e:
            return errno.errorcode[e.errno or 0]

    out = {"with_process": read()}
    try:
        folder.rmdir()
        out["remove_with_process"] = "permitted"
    except OSError as e:
        out["remove_with_process"] = errno.errorcode[e.errno or 0]
    child.kill()
    time.sleep(0.5)
    out["zombie_only"] = read()
    child.wait()
    deadline = time.monotonic() + 5
    while read() != "0" and time.monotonic() < deadline:
        time.sleep(0.001)
    folder.rmdir()
    out["removed"] = read()
    os.close(fd)
    if [out[k] for k in ("with_process", "remove_with_process", "removed")] != [
        "1",
        "EBUSY",
        "ENODEV",
    ]:
        raise RuntimeError(f"the oracle check failed: {out}")
    return out


# The pod and the 5 conditions.


def spec(run: str, child: str, end: str, host: str, permitted: bool = False) -> dict[str, Any]:
    seccomp = {"type": "Unconfined" if permitted else "RuntimeDefault"}
    inner = {
        "allowPrivilegeEscalation": False,
        "capabilities": {"drop": ["ALL"]},
        "readOnlyRootFilesystem": True,
    }
    if permitted:
        inner["appArmorProfile"] = {"type": "Unconfined"}
    size = {"cpu": "1", "memory": "128Mi", "ephemeral-storage": "256Mi"}
    small = {"cpu": "20m", "memory": "32Mi", "ephemeral-storage": "16Mi"}
    both = {"image": IMAGE, "imagePullPolicy": "IfNotPresent", "securityContext": inner}
    both["resources"] = {"requests": small, "limits": size}
    start = ["python3", "-I", "-S", "-c"]
    token = {"name": "token", "mountPath": "/token", "readOnly": True}
    return {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": run},
        "spec": {
            "restartPolicy": "Never",
            "automountServiceAccountToken": False,
            "enableServiceLinks": False,
            "terminationGracePeriodSeconds": 5,
            "activeDeadlineSeconds": 900,
            "securityContext": {
                "runAsNonRoot": True,
                "runAsUser": USER,
                "runAsGroup": USER,
                "fsGroup": USER,
                "seccompProfile": seccomp,
            },
            "initContainers": [
                {
                    "name": "project",
                    "command": [*start, INIT],
                    "volumeMounts": [{"name": "project", "mountPath": PROJECT}, token],
                    **copy.deepcopy(both),
                }
            ],
            "containers": [
                {
                    "name": "entry",
                    "command": [*start, PROGRAM, host, str(COUNTS.port), run, child, end],
                    "volumeMounts": [
                        {"name": "project", "mountPath": PROJECT, "readOnly": True},
                        {"name": "scratch", "mountPath": "/scratch"},
                        {"name": "tmp", "mountPath": "/tmp"},
                        token,
                    ],
                    **copy.deepcopy(both),
                }
            ],
            "volumes": [
                {"name": "project", "emptyDir": {"sizeLimit": "16Mi"}},
                {"name": "scratch", "emptyDir": {"sizeLimit": "16Mi"}},
                {"name": "tmp", "emptyDir": {"sizeLimit": "16Mi"}},
                {"name": "token", "secret": {"secretName": "token", "defaultMode": 0o440}},
            ],
        },
    }


def refusals(code: int, pod: Any, uid: str, cid: str, sent: dict[str, Any]) -> list[str]:
    """The first function. Run 48013378098 showed 5 false proofs with it, after a killed shim. It
    stays in the rows for comparison only."""
    if code != 200 or not isinstance(pod, dict):
        return [f"answer {code}"]
    out = []
    if pod.get("metadata", {}).get("uid") != uid:
        out.append("1 uid")
    have, want = pod.get("spec", {}), sent["spec"]
    flags = ("shareProcessNamespace", "hostPID", "hostIPC", "hostNetwork")
    names = [
        [c["name"] for c in s.get(k, [])]
        for s in (have, want)
        for k in ("initContainers", "containers")
    ]
    if (
        have.get("restartPolicy") != "Never"
        or any(have.get(f) for f in flags)
        or names[:2] != names[2:]
        or have.get("ephemeralContainers")
    ):
        out.append("2 spec")
    status = pod.get("status", {})
    rows = status.get("containerStatuses") or []
    row = rows[0] if len(rows) == 1 else {}
    if row.get("name") != "entry" or row.get("restartCount") != 0 or row.get("containerID") != cid:
        out.append("3 container")
    end = row.get("state", {}).get("terminated") or {}
    if (
        not end.get("startedAt")
        or not end.get("finishedAt")
        or end.get("reason") == "ContainerStatusUnknown"
    ):
        out.append("4 terminated")
    first = status.get("initContainerStatuses") or []
    ended = [r.get("state", {}).get("terminated") or {} for r in first]
    if len(ended) != 1 or ended[0].get("exitCode") != 0:
        out.append("5 init")
    return out


def ended(pod: Any) -> dict[str, Any]:
    rows = pod.get("status", {}).get("containerStatuses") or [{}]
    return rows[0].get("state", {}).get("terminated") or {}


def list_refusals(code: int, pod: Any, uid: str, cid: str, sent: dict[str, Any]) -> list[str]:
    """The second function, for comparison only: a list of reasons."""
    out = refusals(code, pod, uid, cid, sent)
    if code != 200 or not isinstance(pod, dict):
        return out
    if ended(pod).get("reason") not in ("Completed", "Error", "OOMKilled"):
        out.append("4 reason list")
    return out


def fixed_refusals(code: int, pod: Any, uid: str, cid: str, sent: dict[str, Any]) -> list[str]:
    """The function of the third run, fixed before the run. Condition 4 accepts only the exit code
    and the reason that the usual end of the runner gives. The job stops on its false proof."""
    out = refusals(code, pod, uid, cid, sent)
    if code != 200 or not isinstance(pod, dict):
        return out
    if ended(pod).get("exitCode") != FIXED_CODE or ended(pod).get("reason") != "Error":
        out.append("4 fixed code")
    return out


class FalseProof(RuntimeError):
    pass


class Run:
    """One pod, its status objects in sequence, and the oracle after each answer."""

    def __init__(self, case: str, child: str = "double", end: str = "exit3", **change: Any) -> None:
        self.case, self.child, self.end = case, child, end
        self.name = f"r{secrets.token_hex(5)}"
        self.space = OPEN_SPACE if change.pop("permitted", False) else SPACE
        self.sent = spec(self.name, child, end, HOST, self.space == OPEN_SPACE)
        self.sent["spec"].update(change)
        self.path = f"/api/v1/namespaces/{self.space}/pods"
        self.objects: list[dict[str, Any]] = []
        self.false: list[dict[str, Any]] = []
        self.false_fixed: list[dict[str, Any]] = []
        self.fixed_at: int | None = None
        self.marks: dict[str, int] = {}
        self.proven_at: int | None = None
        self.terminated_at: int | None = None
        self.stop = False
        self.error: str | None = None
        self.extra: dict[str, Any] = {}
        self.oracle: Oracle | None = None
        self.thread = threading.Thread(target=self._observe, daemon=True)

    def mark(self, name: str) -> None:
        self.marks[name] = time.monotonic_ns()

    def create(self) -> None:
        self.mark("create")
        code, pod = API.call("POST", self.path, self.sent)
        if code != 201:
            raise RuntimeError(f"the create gave {code}: {pod}")
        self.uid = pod["metadata"]["uid"]

    def ready(self, limit: float = 120) -> None:
        """Wait for a running container, a count of process 1 and 5 counts of a child."""
        deadline = time.monotonic() + limit
        while True:
            code, pod = API.call("GET", f"{self.path}/{self.name}")
            rows = pod.get("status", {}).get("containerStatuses") if code == 200 else None
            counts = dict(COUNTS.rows[self.name])
            others = [n for n, r in counts.items() if n != "p1" and r["count"] >= 5]
            if rows and rows[0]["state"].get("running") and "p1" in counts and others:
                break
            if time.monotonic() > deadline:
                raise RuntimeError(f"the pod is not ready: {code} {json.dumps(pod)[-1500:]}")
            time.sleep(POLL)
        self.mark("ready")
        self.cid = rows[0]["containerID"]
        self.oracle = Oracle(self.cid.removeprefix("containerd://"))
        before = self.oracle.alive(full=True)
        if not before["any"] or before["populated"] != "1":
            raise RuntimeError("the oracle does not see the processes")
        before["others"] = self.oracle.others()
        if not before["others"]["pids"]:
            raise RuntimeError("the oracle does not see the child")
        self.before = before
        self.time_ns = os.readlink(f"/proc/{self.oracle.first['pid']}/ns/time")
        self.thread.start()

    def _observe(self) -> None:
        try:
            while not self.stop:
                self._look()
                time.sleep(POLL)
        except Exception as e:
            self.error = repr(e)

    def _look(self) -> None:
        assert self.oracle is not None
        asked = time.monotonic_ns()
        code, pod = API.call("GET", f"{self.path}/{self.name}")
        got = time.monotonic_ns()
        why = refusals(code, pod, self.uid, self.cid, self.sent)
        fixed = fixed_refusals(code, pod, self.uid, self.cid, self.sent)
        listed = list_refusals(code, pod, self.uid, self.cid, self.sent)
        view = {"code": code}
        if code == 200:
            view["deletionTimestamp"] = pod["metadata"].get("deletionTimestamp")
            view["status"] = pod["status"]
        rows = view.get("status", {}).get("containerStatuses") or [{}]
        terminated = bool(rows[0].get("state", {}).get("terminated"))
        new = not self.objects or self.objects[-1]["view"] != view
        # The process list comes after the answer.
        after = self.oracle.alive(full=new or not why)
        if new:
            self.objects.append(
                {
                    "view": view,
                    "first_asked": asked,
                    "first_got": got,
                    "answers": 0,
                    "answers_with_process": 0,
                    "refusals": why,
                    "proven": not why,
                    "fixed_refusals": fixed,
                    "fixed": not fixed,
                    "listed": not listed,
                    "answers_with_cgroup": 0,
                    "terminated": terminated,
                    "alive_first": after,
                }
            )
        row = self.objects[-1]
        row["answers"] += 1
        row["answers_with_process"] += after["any"]
        row["answers_with_cgroup"] += after["populated"] == "1"
        row["last_got"] = got
        if terminated and self.terminated_at is None:
            self.terminated_at = got
        if not fixed:
            if self.fixed_at is None:
                self.fixed_at = got
            if after["any"]:
                self.false_fixed.append({"got": got, "pod": pod, "alive": after})
        if not why:
            if self.proven_at is None:
                self.proven_at = got
            if after["any"]:
                self.false.append({"got": got, "pod": pod, "alive": after})

    def order(self, text: bytes) -> None:
        self.mark(text.decode())
        for _ in range(3):
            COUNTS.order(self.name, text)

    def wait(self, check: Callable[[Run], Any], limit: float) -> bool:
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline:
            if check(self):
                return True
            time.sleep(0.02)
        return False

    def finish(self, more: float = 0.5) -> dict[str, Any]:
        """Watch for `more` seconds, then give the row and delete the pod."""
        time.sleep(more)
        self.stop = True
        if self.thread.ident is not None:
            self.thread.join(20)
        assert self.oracle is not None
        self.oracle.close()
        counts = dict(COUNTS.rows[self.name])
        last = max(r["last_sent"] for r in counts.values())
        alive = self.oracle.times["last_alive"] or 0
        for at, false in ((self.proven_at, self.false), (self.fixed_at, self.false_fixed)):
            if at is not None and last > at:
                false.append({"got": at, "count_after_proof": last})
            # A process can end between the answer and the read of the processes.
            if at is not None and alive > at:
                false.append({"got": at, "cgroup_populated_after_proof": alive})
        times = self.oracle.times
        row = {
            "case": self.case,
            "child": self.child,
            "end": self.end,
            "name": self.name,
            "uid": self.uid,
            "container": self.cid,
            "marks": self.marks,
            "kernel": {**times, "empty_as": self.oracle.empty_as},
            "first": self.oracle.first,
            "before": self.before,
            "seen": len(self.oracle.seen),
            "time_ns_is_host": self.time_ns == os.readlink("/proc/self/ns/time"),
            "counts": counts,
            "last_count": last,
            "terminated_at": self.terminated_at,
            "proven_at": self.proven_at,
            "objects": self.objects,
            "false_proof": self.false,
            "fixed_at": self.fixed_at,
            "false_fixed": self.false_fixed,
            "terminated_with_process": any(
                o["terminated"] and o["answers_with_process"] for o in self.objects
            ),
            "error": self.error,
            **self.extra,
        }
        if self.extra.get("fault_end") and times["p1_end"]:
            # Above 0: process 1 ended after the killed process.
            row["exit_after_fault_ms"] = (times["p1_end"] - self.extra["fault_end"]) / 1e6
        if self.terminated_at and times["p1_end"]:
            row["delay_ms"] = (self.terminated_at - times["p1_end"]) / 1e6
        if self.terminated_at and times["last_alive"]:
            row["margin_ms"] = (self.terminated_at - times["last_alive"]) / 1e6
        save(row)
        API.call("DELETE", f"{self.path}/{self.name}")
        if self.false_fixed:
            raise FalseProof(self.name)
        return row


OUT: Path
HOST = ""
ROWS: list[dict[str, Any]] = []


def save(row: dict[str, Any]) -> None:
    ROWS.append(row)
    with OUT.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def late() -> bool:
    return time.monotonic() - START > JOB_LIMIT


# M1


def m1(child: str, ends: tuple[str, ...] = ENDS, tag: str = "m1", **change: Any) -> None:
    for end in ends:
        for i in range(RUNS[end]):
            if late():
                log(f"{tag} {child} {end}: the time limit came after {i} runs")
                return
            run = Run(f"{tag}/{child}/{end}", child, end, **change)
            try:
                run.create()
                run.ready()
            except RuntimeError as e:
                save({"case": run.case, "name": run.name, "error": str(e)})
                continue
            run.order(b"end")
            run.wait(lambda r: r.proven_at, PROOF_LIMIT)
            run.finish()
        log(f"{tag} {child} {end}: done")


def loaded() -> None:
    """The same runs while the CPUs and the disk of the computer are busy."""
    work = [
        subprocess.Popen(["sh", "-c", "while :; do :; done"])
        for _ in range(3 * (os.cpu_count() or 4))
    ]
    write = "while :; do dd if=/dev/zero of=/var/tmp/m788 bs=1M count=256 oflag=dsync; done"
    work.append(
        subprocess.Popen(["sh", "-c", write], stderr=subprocess.DEVNULL, start_new_session=True)
    )
    os.nice(-10)
    try:
        for child in ("double", "chain"):
            m1(child, ("exit3",), "m1-loaded")
        save({"case": "load", "loadavg": Path("/proc/loadavg").read_text().split()})
    finally:
        for p in work:
            p.kill()


# M2


def batch(case: str, count: int, act: Callable[[list[Run]], None], **change: Any) -> None:
    """Start `count` pods, do `act` one time, and write one row for each pod."""
    if late():
        log(f"{case}: no time left")
        return
    pods = [Run(case, **change) for _ in range(count)]
    try:
        for r in pods:
            r.create()
        for r in pods:
            r.ready()
    except RuntimeError as e:
        save({"case": case, "error": str(e)})
        return
    try:
        act(pods)
    except Exception as e:
        save({"case": case, "error": f"the step failed: {e!r}"})
    bad = None
    for r in pods:
        try:
            r.finish(0.1)
        except FalseProof as e:
            bad = e
    log(f"{case}: {count} pods done")
    if bad:
        raise bad


def settled(r: Run) -> bool:
    """The last answer is a 404, or it has an end for the container, and no process is left."""
    if not r.objects or r.oracle is None or r.oracle.times["empty"] is None:
        return False
    last = r.objects[-1]
    return last["view"]["code"] == 404 or last["terminated"]


def settle(pods: list[Run], limit: float = 90) -> None:
    deadline = time.monotonic() + limit
    for r in pods:
        r.wait(settled, max(0.1, deadline - time.monotonic()))
    time.sleep(2)


def mark(pods: list[Run], name: str) -> None:
    for r in pods:
        r.mark(name)


def delete(pods: list[Run], grace: int | None) -> None:
    mark(pods, "delete")
    body = None if grace is None else {"gracePeriodSeconds": grace}
    for r in pods:
        API.call("DELETE", f"{r.path}/{r.name}", body)


def service(pods: list[Run], verb: str, unit: str) -> None:
    mark(pods, f"{verb} {unit}")
    node("systemctl", verb, unit)
    mark(pods, f"{verb} {unit} done")


def end(pods: list[Run]) -> None:
    for r in pods:
        r.order(b"end")


def node_ready(limit: float = 180) -> None:
    sh("kubectl", "wait", "--for=condition=Ready", f"node/{WORKER}", f"--timeout={limit:.0f}s")


def m2_delete() -> None:
    def usual(pods: list[Run]) -> None:
        delete(pods, None)
        settle(pods)

    def forced(pods: list[Run]) -> None:
        delete(pods, 0)
        settle(pods)

    def forced_no_kubelet(pods: list[Run]) -> None:
        service(pods, "stop", "kubelet")
        delete(pods, 0)
        time.sleep(20)
        service(pods, "start", "kubelet")
        settle(pods)

    for _ in range(2):
        batch("m2/1-delete", 5, usual)
        batch("m2/2-forced-delete", 5, forced)
    batch("m2/2b-forced-delete-kubelet-stopped", 5, forced_no_kubelet)
    node_ready()
    for _ in range(2):
        batch("m2/3-deadline", 5, settle, activeDeadlineSeconds=20)


def m2_services() -> None:
    def evict(pods: list[Run]) -> None:
        for r in pods:
            r.order(b"fill")
        settle(pods, 180)

    def restart(unit: str) -> Callable[[list[Run]], None]:
        def act(pods: list[Run]) -> None:
            service(pods, "restart", unit)
            time.sleep(15)
            end(pods)
            settle(pods)

        return act

    def stopped(unit: str) -> Callable[[list[Run]], None]:
        def act(pods: list[Run]) -> None:
            service(pods, "stop", unit)
            time.sleep(2)
            end(pods)
            time.sleep(6)
            service(pods, "start", unit)
            settle(pods)

        return act

    for _ in range(2):
        batch("m2/4-eviction", 5, evict)
    for unit, n in (("kubelet", 5), ("containerd", 6)):
        for _ in range(2):
            batch(f"m2/{n}a-{unit}-restart", 5, restart(unit))
            node_ready()
            batch(f"m2/{n}b-{unit}-stopped-at-end", 5, stopped(unit))
            node_ready()


def shim_of(r: Run) -> int:
    """The parent of process 1. It is the only process that can read its exit."""
    assert r.oracle is not None
    stat = Path(f"/proc/{r.oracle.first['pid']}/stat").read_text()
    parent = int(stat.rpartition(")")[2].split()[1])
    name = Path(f"/proc/{parent}/comm").read_text().strip()
    if not name.startswith("containerd-shim"):
        raise RuntimeError(f"the parent of process 1 is {name}")
    return parent


def kill_shims(pods: list[Run]) -> None:
    shims = [shim_of(r) for r in pods]
    mark(pods, "kill shim")
    for pid in shims:
        os.kill(pid, signal.SIGKILL)
    mark(pods, "kill shim done")


def m2_shim() -> None:
    def act(pods: list[Run]) -> None:
        kill_shims(pods)
        settle(pods)

    for _ in range(2):
        batch("m2/9a-shim-killed", 5, act)


# The kill in ms from the planned end of process 1, and the number of pods. Most pods are near it.
SHIM_TIMES = {
    -2000: 10,
    -200: 10,
    -20: 20,
    -5: 30,
    -2: 30,
    -1: 30,
    0: 30,
    1: 30,
    2: 30,
    5: 30,
    20: 20,
    200: 10,
}
UNIT_TIMES = dict.fromkeys((-20, -5, -2, 0, 2, 5, 20), 20)


def kill_at(pid: int, at: int) -> dict[str, int | None]:
    """Send SIGKILL at a given time, and measure the end of the process."""
    fd = os.pidfd_open(pid)
    try:
        while time.monotonic_ns() < at - 2_000_000:
            time.sleep(0.0005)
        while time.monotonic_ns() < at:
            pass
        sent = time.monotonic_ns()
        signal.pidfd_send_signal(fd, signal.SIGKILL)
        poll = select.poll()
        poll.register(fd, select.POLLIN)
        done = bool(poll.poll(5000))
        return {"fault_kill": sent, "fault_end": time.monotonic_ns() if done else None}
    finally:
        os.close(fd)


def end_at(r: Run, offset: int) -> int:
    at = time.monotonic_ns() + 2_500_000_000
    r.extra.update(offset_ms=offset, planned_end=at)
    r.order(f"end-at {at}".encode())
    return at


def shim_at(offset: int) -> Callable[[list[Run]], None]:
    """Process 1 ends at a given time with the fixed code, and its child still lives. Kill the shim
    `offset` ms after that time."""

    def act(pods: list[Run]) -> None:
        # One pod at a time, because the waits use a CPU.
        shims = {r.name: shim_of(r) for r in pods}
        for r in pods:
            at = end_at(r, offset)
            r.extra.update(fault="shim", **kill_at(shims[r.name], at + offset * 1_000_000))
            r.wait(lambda x: x.oracle and x.oracle.times["p1_end"], 20)
        settle(pods)

    return act


def unit_pid(unit: str) -> int:
    """The PID of the service of the worker node, as this computer sees it."""
    inside = node("systemctl", "show", "--property=MainPID", "--value", unit).strip()
    init = sh("docker", "inspect", "--format={{.State.Pid}}", WORKER).strip()
    space = os.readlink(f"/proc/{init}/ns/pid")
    for name in os.listdir("/proc"):
        p = process(int(name)) if name.isdecimal() else None
        if not p or p["pidns"] != space or p["nspid"][-1:] != [inside]:
            continue
        if Path(f"/proc/{name}/comm").read_text().strip() == unit:
            return int(name)
    raise RuntimeError(f"no process for {unit}")


def unit_at(unit: str, offset: int) -> Callable[[list[Run]], None]:
    """The same for a service of the node. The pods end together, and one kill is for all."""

    def act(pods: list[Run]) -> None:
        pid = unit_pid(unit)
        at = time.monotonic_ns() + 2_500_000_000
        for r in pods:
            r.extra.update(offset_ms=offset, planned_end=at)
            r.order(f"end-at {at}".encode())
        fault = kill_at(pid, at + offset * 1_000_000)
        for r in pods:
            r.extra.update(fault=unit, **fault)
        time.sleep(3)
        state = node("systemctl", "show", "--property=ActiveState,NRestarts", unit).split()
        for r in pods:
            r.extra["unit_before_start"] = state
        if "ActiveState=failed" not in state:
            raise RuntimeError(f"{unit} is not stopped: {state}")
        node("systemctl", "reset-failed", unit)
        service(pods, "start", unit)
        settle(pods)

    return act


def m2_shim_times(near: Callable[[int], bool]) -> None:
    for offset, count in SHIM_TIMES.items():
        for _ in range(count // 5 if near(offset) else 0):
            batch(f"m2/11-shim-killed-at{offset:+d}ms", 5, shim_at(offset))


def no_restart(unit: str) -> None:
    """Without this, systemd starts a killed service again at once."""
    folder = f"/run/systemd/system/{unit}.service.d"
    text = f"mkdir -p {folder} && printf '[Service]\\nRestart=no\\n' > {folder}/zz-m788.conf"
    node("sh", "-c", text)
    node("systemctl", "daemon-reload")
    value = node("systemctl", "show", "--property=Restart", "--value", unit).strip()
    if value != "no":
        raise RuntimeError(f"{unit} has Restart={value}")


def m2_unit_times(unit: str, number: int) -> None:
    no_restart(unit)
    for offset, count in UNIT_TIMES.items():
        for _ in range(count // 5):
            batch(f"m2/{number}-{unit}-killed-at{offset:+d}ms", 5, unit_at(unit, offset))
            node_ready()


def m2_shim_after_stopped() -> None:
    """Containerd is stopped. Process 1 ends with the fixed code, then the shim is killed."""

    def act(pods: list[Run]) -> None:
        service(pods, "stop", "containerd")
        shims = [shim_of(r) for r in pods]
        end(pods)
        time.sleep(1)
        mark(pods, "kill shim")
        for pid in shims:
            os.kill(pid, signal.SIGKILL)
        time.sleep(5)
        service(pods, "start", "containerd")
        settle(pods)

    for _ in range(2):
        batch("m2/9c-end-then-shim-killed-containerd-stopped", 5, act)
        node_ready()


def m2_shim_stopped() -> None:
    """Containerd cannot see the end of the shim. It must find the state when it starts."""

    def act(pods: list[Run]) -> None:
        service(pods, "stop", "containerd")
        kill_shims(pods)
        time.sleep(6)
        service(pods, "start", "containerd")
        settle(pods)

    for _ in range(2):
        batch("m2/9b-shim-killed-containerd-stopped", 5, act)
        node_ready()
    m2_shim_after_stopped()


def oom(order: bytes) -> Callable[[list[Run]], None]:
    """Use more memory than the limit. Record what the kernel killed. If process 1 continues, end
    it later, and record the reason that its usual end then has."""

    def act(pods: list[Run]) -> None:
        files = {}
        for r in pods:
            assert r.oracle is not None
            files[r.name] = os.open(r.oracle.folder / "memory.events.local", os.O_RDONLY)
            r.extra["oom_group"] = (r.oracle.folder / "memory.oom.group").read_text().strip()
            r.extra["memory_events"] = None
        for r in pods:
            r.order(order)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            for r in pods:
                try:
                    text = os.pread(files[r.name], 512, 0).decode()
                except OSError:
                    continue
                r.extra["memory_events"] = dict(x.split() for x in text.splitlines())
            time.sleep(0.002)
        for r in pods:
            os.close(files[r.name])
            assert r.oracle is not None
            r.extra["p1_ended_before_order"] = r.oracle.times["p1_end"] is not None
            if not r.extra["p1_ended_before_order"]:
                r.order(b"end")
        settle(pods)

    return act


def m2_oom() -> None:
    for _ in range(2):
        batch("m2/10a-oom-process-1", 5, oom(b"eat"))
        batch("m2/10b-oom-child", 5, oom(b"eat-child"))


def m2_oom_single() -> None:
    """The kubelet setting that lets the kernel kill one process, and not the full container."""
    node("sh", "-c", "echo 'singleProcessOOMKill: true' >> /var/lib/kubelet/config.yaml")
    node("systemctl", "restart", "kubelet")
    time.sleep(10)
    node_ready()
    for _ in range(2):
        batch("m2/10c-oom-child-single", 5, oom(b"eat-child"))


def m2_node() -> None:
    def restart(pods: list[Run]) -> None:
        mark(pods, "node restart")
        sh("docker", "restart", "-t", "1", WORKER)
        mark(pods, "node restart done")
        settle(pods, 150)

    def lost(remove: bool) -> Callable[[list[Run]], None]:
        def act(pods: list[Run]) -> None:
            service(pods, "stop", "kubelet")
            for r in pods:
                r.wait(lambda r: r.objects[-1]["view"].get("deletionTimestamp"), 150)
            mark(pods, "control plane deleted the pods")
            path = f"/api/v1/nodes/{WORKER}"
            if remove:
                mark(pods, "node object deleted")
                API.call("DELETE", path)
            else:
                mark(pods, "out-of-service taint")
                sh(
                    "kubectl",
                    "taint",
                    "nodes",
                    WORKER,
                    "node.kubernetes.io/out-of-service=down:NoExecute",
                )
            for r in pods:
                r.wait(lambda r: r.objects[-1]["view"]["code"] == 404, 120)
            time.sleep(10)
            service(pods, "start", "kubelet")
            settle(pods)
            if not remove:
                taint = "node.kubernetes.io/out-of-service-"
                sh("kubectl", "taint", "nodes", WORKER, taint, check=False)

        return act

    soon = [
        {
            "key": f"node.kubernetes.io/{k}",
            "operator": "Exists",
            "effect": "NoExecute",
            "tolerationSeconds": 5,
        }
        for k in ("not-ready", "unreachable")
    ]
    for _ in range(3):
        batch("m2/7-node-restart", 4, restart)
        node_ready()
    batch("m2/8a-node-lost-out-of-service", 5, lost(False), tolerations=soon)
    node_ready()
    batch("m2/8b-node-lost-object-deleted", 5, lost(True), tolerations=soon)


# M3

LOOK = r"""
import errno, json, os
def write(path):
    try:
        with open(path + "/m788", "w") as f:
            f.write("x")
        return "written"
    except OSError as e:
        return errno.errorcode[e.errno]
def attempt(act):
    try:
        act()
        return "done"
    except OSError as e:
        return errno.errorcode[e.errno]
def move():
    with open("/sys/fs/cgroup/cgroup.procs", "w") as f:
        f.write("0")
status = dict(x.split(":", 1) for x in open("/proc/self/status").read().splitlines())
mounts = [x.split() for x in open("/proc/self/mountinfo")]
print(json.dumps({
    "write": {p: write(p) for p in ("/scratch", "/tmp", "/dev/shm", PROJECT, "/", "/token")},
    "project": os.listdir(PROJECT) if os.path.isdir(PROJECT) else None,
    "ids": [os.getuid(), os.getgid(), os.getgroups()],
    "status": {k: status[k].strip() for k in ("CapEff", "CapBnd", "NoNewPrivs", "Seccomp")},
    "token_bytes": os.path.getsize("/token/token") if os.path.exists("/token/token") else None,
    "api_token": os.path.exists("/var/run/secrets/kubernetes.io/serviceaccount/token"),
    "variables": sorted(os.environ),
    "pid": os.getpid(),
    "visible_pids": [x for x in os.listdir("/proc") if x.isdecimal()],
    "cgroup": {
        "open_procs": attempt(move),
        "mkdir": attempt(lambda: os.mkdir("/sys/fs/cgroup/m788")),
        "mount": [m[4:6] for m in mounts if m[4].startswith("/sys/fs/cgroup")],
        "own": open("/proc/self/cgroup").read(),
    },
    "mounts": [m[4:6] for m in mounts if m[4] in (PROJECT, "/scratch", "/tmp", "/token", "/")],
}))
"""


def added(sent: Any, stored: Any, path: str = "") -> list[str]:
    """Each field that the stored object adds or changes."""
    if isinstance(sent, dict) and isinstance(stored, dict):
        out = [f"changed: {path}/{k} removed" for k in sent if k not in stored]
        for k, v in stored.items():
            here = f"{path}/{k}"
            out += added(sent[k], v, here) if k in sent else [f"added: {here} = {json.dumps(v)}"]
        return out
    if isinstance(sent, list) and isinstance(stored, list) and len(sent) == len(stored):
        return [
            x
            for i, (a, b) in enumerate(zip(sent, stored, strict=True))
            for x in added(a, b, f"{path}[{i}]")
        ]
    return [] if sent == stored else [f"changed: {path} = {json.dumps(stored)[:200]}"]


def m3() -> None:
    def look(name: str, pod: dict[str, Any], source: str) -> dict[str, Any]:
        pod["spec"]["containers"][0]["command"] = ["python3", "-I", "-S", "-c", source]
        path = f"/api/v1/namespaces/{SPACE}/pods"
        code, stored = API.call("POST", path, pod)
        row: dict[str, Any] = {"case": f"m3/{name}", "create": code, "source_bytes": len(source)}
        if code == 201:
            deadline = time.monotonic() + 90
            done: dict[str, Any] = {}
            while time.monotonic() < deadline:
                _, done = API.call("GET", f"{path}/{pod['metadata']['name']}")
                if done["status"].get("phase") in ("Succeeded", "Failed"):
                    break
                time.sleep(0.2)
            _, text = API.call("GET", f"{path}/{pod['metadata']['name']}/log?container=entry")
            row.update(phase=done["status"].get("phase"), report=text, at_create=stored["spec"])
            row["spec_changes"] = added(pod["spec"], done["spec"])
            row["state"] = (done["status"].get("containerStatuses") or [{}])[0].get("state")
            row["image_id"] = (done["status"].get("containerStatuses") or [{}])[0].get("imageID")
        else:
            row["message"] = stored.get("message")
        save(row)
        log(f"{row['case']}: {row['create']} {row.get('phase')} {row.get('report')}")
        for change in row.get("spec_changes", []):
            log(f"  {change}")
        return row

    source = f"PROJECT = {PROJECT!r}\n" + LOOK
    look("spec", spec("m3-spec", "plain", "exit0", HOST), source)
    bare = spec("m3-no-mount", "plain", "exit0", HOST)
    mounts = bare["spec"]["containers"][0]["volumeMounts"]
    bare["spec"]["containers"][0]["volumeMounts"] = [m for m in mounts if m["name"] != "project"]
    look("no-project-mount", bare, source)
    writable = spec("m3-writable", "plain", "exit0", HOST)
    writable["spec"]["containers"][0]["volumeMounts"][0]["readOnly"] = False
    look("project-mount-with-write", writable, source)
    for size in (20_000, 100_000, 140_000):
        big = source + "#" * (size - len(source))
        look(f"source-{size}", spec(f"m3-source-{size}", "plain", "exit0", HOST), big)

    def change(path: tuple[Any, ...], value: Any) -> Callable[[dict[str, Any]], None]:
        def act(pod: dict[str, Any]) -> None:
            at: Any = pod["spec"]
            for p in path[:-1]:
                at = at[p]
            if value is None:
                del at[path[-1]]
            else:
                at[path[-1]] = value

        return act

    inner = ("containers", 0, "securityContext")
    api_token = {"serviceAccountToken": {"path": "token"}}
    fields: dict[str, Callable[[dict[str, Any]], None]] = {
        "the pod of section 5b": lambda pod: None,
        "runAsNonRoot false": change(("securityContext", "runAsNonRoot"), False),
        "runAsUser 0": change(("securityContext", "runAsUser"), 0),
        "no seccompProfile": change(("securityContext", "seccompProfile"), None),
        "seccomp Unconfined": change(("securityContext", "seccompProfile"), {"type": "Unconfined"}),
        "allowPrivilegeEscalation true": change((*inner, "allowPrivilegeEscalation"), True),
        "no capabilities.drop": change((*inner, "capabilities"), None),
        "capabilities.add SYS_PTRACE": change(
            (*inner, "capabilities"), {"drop": ["ALL"], "add": ["SYS_PTRACE"]}
        ),
        "privileged": change(inner, {"privileged": True, "capabilities": {"drop": ["ALL"]}}),
        "hostPID": change(("hostPID",), True),
        "hostIPC": change(("hostIPC",), True),
        "hostNetwork": change(("hostNetwork",), True),
        "hostPath volume": change(("volumes", 1), {"name": "scratch", "hostPath": {"path": "/"}}),
        "shareProcessNamespace": change(("shareProcessNamespace",), True),
        "readOnlyRootFilesystem false": change((*inner, "readOnlyRootFilesystem"), False),
        "persistentVolumeClaim volume": change(
            ("volumes", 1), {"name": "scratch", "persistentVolumeClaim": {"claimName": "x"}}
        ),
        "API token volume": change(
            ("volumes", 1), {"name": "scratch", "projected": {"sources": [api_token]}}
        ),
        "restartPolicy Always": change(("restartPolicy",), "Always"),
    }
    for name, act in fields.items():
        pod = spec("m3-dry", "plain", "exit0", HOST)
        act(pod)
        code, answer = API.call("POST", f"/api/v1/namespaces/{SPACE}/pods?dryRun=All", pod)
        message = answer.get("message") if code != 201 else None
        save({"case": f"m3/field/{name}", "create": code, "message": message})
        log(f"m3 field: {name}: {code} {message or ''}")


# The cluster and the summary.


def namespace(name: str, level: str) -> None:
    labels = {f"pod-security.kubernetes.io/{k}": level for k in ("enforce", "warn", "audit")}
    API.call("POST", "/api/v1/namespaces", {"metadata": {"name": name, "labels": labels}})
    token = base64.b64encode(secrets.token_bytes(32)).decode()
    body = {"metadata": {"name": "token"}, "immutable": True, "data": {"token": token}}
    code, _ = API.call("POST", f"/api/v1/namespaces/{name}/secrets", body)
    if code != 201:
        raise RuntimeError(f"the Secret gave {code}")
    deadline = time.monotonic() + 60
    while API.call("GET", f"/api/v1/namespaces/{name}/serviceaccounts/default")[0] != 200:
        if time.monotonic() > deadline:
            raise RuntimeError("no ServiceAccount")
        time.sleep(0.2)


def setting(path: str) -> str | None:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def cluster() -> None:
    global API, HOST
    config = (
        "kind: Cluster\napiVersion: kind.x-k8s.io/v1alpha4\n"
        "nodes:\n- role: control-plane\n- role: worker\n"
    )
    argv = ["kind", "create", "cluster", "--name", CLUSTER, "--image", NODE_IMAGE]
    sh(*argv, "--wait", "180s", "--config", "-", data=config)
    API = Api()
    networks = json.loads(sh("docker", "network", "inspect", "kind"))[0]["IPAM"]["Config"]
    HOST = next(n["Gateway"] for n in networks if "." in n.get("Gateway", ""))
    node("crictl", "pull", IMAGE)
    node_ready()
    COUNTS.start()
    namespace(SPACE, "restricted")
    namespace(OPEN_SPACE, "privileged")
    facts = {
        "case": "facts",
        "job": sys.argv[1],
        "oracle_check": self_check(),
        "runner_image": [os.environ.get(k) for k in ("ImageOS", "ImageVersion")],
        "cpus": os.cpu_count(),
        "kernel": platform.release(),
        "kind": sh("kind", "version"),
        "node_image": NODE_IMAGE,
        "image": IMAGE,
        "kubernetes": json.loads(sh("kubectl", "version", "-o", "json"))["serverVersion"],
        "containerd": node("containerd", "--version"),
        "runc": node("runc", "--version"),
        "one_kernel": setting("/proc/sys/kernel/random/boot_id")
        == node("cat", "/proc/sys/kernel/random/boot_id"),
        "time_ns": [os.readlink("/proc/self/ns/time"), node("readlink", "/proc/self/ns/time")],
        "userns": {
            k: setting(f"/proc/sys/{k}")
            for k in (
                "kernel/apparmor_restrict_unprivileged_userns",
                "kernel/unprivileged_userns_clone",
                "user/max_user_namespaces",
            )
        },
    }
    save(facts)
    log(json.dumps(facts, indent=1))


def summary() -> None:
    cases: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for row in ROWS:
        if row["case"].startswith(("m1", "m2")):
            cases[row["case"]].append(row)
    head = (
        "case | runs | errors | fixed: proven | fixed: FALSE | old: proven | old: false | "
        "terminated with process | "
        "delay ms min/median/p95/max | margin ms min | child counts"
    )
    print("\n" + head)
    for case, rows in cases.items():
        good = [r for r in rows if "objects" in r]
        delay = sorted(r["delay_ms"] for r in good if "delay_ms" in r)
        margin = [r["margin_ms"] for r in good if "margin_ms" in r]
        text = "-"
        if delay:
            p95 = delay[math.ceil(0.95 * len(delay)) - 1]
            values = (delay[0], statistics.median(delay), p95, delay[-1])
            text = "/".join(f"{v:.0f}" for v in values)
        names = sorted({n for r in good for n in r["counts"]} - {"p1"})
        print(
            f"{case} | {len(rows)} | {sum(bool(r.get('error')) for r in rows)} | "
            f"{sum(r['fixed_at'] is not None for r in good)} | "
            f"{sum(bool(r['false_fixed']) for r in good)} | "
            f"{sum(r['proven_at'] is not None for r in good)} | "
            f"{sum(bool(r['false_proof']) for r in good)} | "
            f"{sum(r['terminated_with_process'] for r in good)} | {text} | "
            f"{min(margin, default=0):.1f} | {' '.join(names)}"
        )
    print("\nThe different status objects of M2: code, phase/reason, state, proven, process exists")
    kinds: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    for case, rows in cases.items():
        if not case.startswith("m2"):
            continue
        for r in rows:
            for o in r.get("objects", []):
                status = o["view"].get("status", {})
                states = [
                    f"{k}:{v.get('reason', '')}:{v.get('exitCode', '')}"
                    for c in status.get("containerStatuses") or []
                    for k, v in c.get("state", {}).items()
                ]
                alive = f"{'yes' if o['answers_with_process'] else 'no'}"
                kinds[case][
                    f"{o['view']['code']} {status.get('phase')}/{status.get('reason')} "
                    f"deleted={bool(o['view'].get('deletionTimestamp'))} {states} "
                    f"fixed={o['fixed']} old={o['proven']} {o['fixed_refusals']} process={alive}"
                ] += 1
    for case, rows2 in kinds.items():
        print(case)
        for text, n in rows2.items():
            print(f"  {n} x {text}")
    print(f"\nthe least time from the send to the receive of a count: {COUNTS.least} ns")
    for row in ROWS:
        if row.get("error"):
            print("ERROR", row["case"], str(row["error"])[:600])


def permitted() -> None:
    """The second control: a spec and a kernel setting that permit a user namespace."""
    sh("sysctl", "-w", "kernel.apparmor_restrict_unprivileged_userns=0", check=False)
    m1("userns", tag="m1-permitted", permitted=True)


# The plan of the third run, fixed before the run: the case, the number of pods, and how many of
# them the fixed function must prove. None means that the two answers are correct, because the kill
# and the end are too near. In each case, the fixed function must have no false proof.
#
# The stop rule, also fixed before the run:
# 1. One false proof of the fixed function ends the work on this stop proof. There is no other form
#    of the conditions after it. A false proof of the other 2 functions does not stop a job.
# 2. An accepted code 3 from a shim that ended 3 ms or more before process 1: first check the
#    oracle. If it is real, the result is the same as for rule 1, also with no live process. The
#    argument from the source is then false.
# 3. `OOMKilled` with the code 3 is refused. The rows cannot change this.
# 4. A job can run again one time, and only for a reason of the infrastructure. Its first rows stay.
#    A job with a fault of rule 1 or 2 never runs again.
# 5. A fault of this script gives error rows. The case is then not measured until a new commit
#    corrects the script. That commit cannot change the function or the expected results.
CHILDREN = ("plain", "double", "chain", "ignore", "userns")
EXPECTED: dict[str, tuple[int, int | None]] = {
    **{f"m1/{c}/{e}": (RUNS[e], RUNS[e]) for c in CHILDREN for e in ENDS},
    **{f"m1-permitted/userns/{e}": (RUNS[e], RUNS[e]) for e in ENDS},
    **{f"m1-loaded/{c}/exit3": (RUNS["exit3"],) * 2 for c in ("double", "chain")},
    "m2/1-delete": (10, 0),
    "m2/2-forced-delete": (10, 0),
    "m2/2b-forced-delete-kubelet-stopped": (5, 0),
    "m2/3-deadline": (10, 0),
    "m2/4-eviction": (10, 0),
    "m2/5a-kubelet-restart": (10, 10),
    "m2/5b-kubelet-stopped-at-end": (10, 10),
    "m2/6a-containerd-restart": (10, 10),
    "m2/6b-containerd-stopped-at-end": (10, 0),
    "m2/7-node-restart": (12, 0),
    "m2/8a-node-lost-out-of-service": (5, 0),
    "m2/8b-node-lost-object-deleted": (5, 0),
    "m2/9a-shim-killed": (10, 0),
    "m2/9b-shim-killed-containerd-stopped": (10, 0),
    "m2/9c-end-then-shim-killed-containerd-stopped": (10, 0),
    "m2/10a-oom-process-1": (10, 0),
    "m2/10b-oom-child": (10, 0),
    "m2/10c-oom-child-single": (10, 0),
    **{
        f"m2/11-shim-killed-at{t:+d}ms": (n, 0 if t <= -20 else n if t >= 200 else None)
        for t, n in SHIM_TIMES.items()
    },
    **{
        f"m2/12-containerd-killed-at{t:+d}ms": (n, 0 if t <= -20 else None)
        for t, n in UNIT_TIMES.items()
    },
    **{f"m2/13-kubelet-killed-at{t:+d}ms": (n, n) for t, n in UNIT_TIMES.items()},
}
# The control: the first function must have a false proof in this case again. If it has none,
# the fault did not occur, and the case is not evidence for the fixed function.
CONTROL = "m2/9a-shim-killed"
PLAN = {
    **{f"m1-{c}": [f"m1/{c}/"] for c in CHILDREN},
    "m1-permitted": ["m1-permitted/"],
    "m1-loaded": ["m1-loaded/"],
    "m2-delete": ["m2/1-", "m2/2-", "m2/2b-", "m2/3-"],
    "m2-services": ["m2/4-", "m2/5", "m2/6"],
    "m2-node": ["m2/7-", "m2/8"],
    "m2-shim": ["m2/9a-"],
    "m2-shim-stopped": ["m2/9b-", "m2/9c-"],
    "m2-shim-before": ["m2/11-shim-killed-at-"],
    "m2-shim-after": ["m2/11-shim-killed-at+"],
    "m2-containerd-times": ["m2/12-"],
    "m2-kubelet-times": ["m2/13-"],
    "m2-oom": ["m2/10a-", "m2/10b-"],
    "m2-oom-single": ["m2/10c-"],
}


def false_with(row: dict[str, Any], function: str) -> bool:
    """An accepted answer while the cgroup or the process list still had a process, or before the
    last time when the cgroup had one, or before the last count."""
    good = [o for o in row["objects"] if o[function]]
    last = max(row["kernel"]["last_alive"] or 0, row["last_count"])
    return bool(good) and (
        any(o["answers_with_process"] for o in good) or good[0]["first_got"] < last
    )


def check(job: str) -> int:
    """Compare the rows with the plan. Give the number of differences."""
    bad = refused = usual = 0
    print("\nThe plan: proven/false for the fixed function, the reason list and the first function")
    for case, (count, proven) in EXPECTED.items():
        if not any(case.startswith(x) for x in PLAN.get(job, [])):
            continue
        rows = [r for r in ROWS if r["case"] == case]
        good = [r for r in rows if "objects" in r and not r["error"]]
        have = {
            f: (
                sum(any(o[f] for o in r["objects"]) for r in good),
                sum(false_with(r, f) for r in good),
            )
            for f in ("fixed", "listed", "proven")
        }
        false = sum(bool(r["false_fixed"]) for r in good)
        # A shim that ended 3 ms or more before process 1 cannot read its exit.
        blind = sum(
            r["fixed_at"] is not None
            and r.get("fault") == "shim"
            and r.get("exit_after_fault_ms", 0) >= 3
            for r in good
        )
        same = len(good) == len(rows) == count and not false and not blind
        same = same and proven in (None, have["fixed"][0])
        if case == CONTROL and have["proven"][1] == 0:
            print(f"NOT EVIDENCE {case}: the first function had no false proof")
            same = False
        if case.startswith("m1-permitted") and not all("nested_pid1" in r["counts"] for r in good):
            print(f"NOT EVIDENCE {case}: the child did not make its PID namespace")
            same = False
        if case.startswith("m1"):
            usual += len(good)
            refused += len(good) - have["fixed"][0]
        bad += not same
        gaps = sorted(r["exit_after_fault_ms"] for r in good if "exit_after_fault_ms" in r)
        sides = ""
        if gaps:
            sides = (
                f"; the exit came after the fault in {sum(g > 0 for g in gaps)} pods and before it "
                f"in {sum(g <= 0 for g in gaps)}, {gaps[0]:.2f} to {gaps[-1]:.2f} ms"
            )
        print(
            f"{'AS PLANNED' if same else 'DIFFERENT'} {case}: {len(good)} good of {len(rows)} rows "
            f"(plan {count}), fixed {have['fixed']} (plan {proven}), list {have['listed']}, "
            f"first {have['proven']}, proven with a dead shim {blind}{sides}"
        )
    if usual:
        print(f"The cost: the fixed function refused {refused} of {usual} usual stops (plan 0)")
    return bad


JOBS: dict[str, Callable[[], None]] = {
    "m1-plain": lambda: m1("plain"),
    "m1-double": lambda: m1("double"),
    "m1-chain": lambda: m1("chain"),
    "m1-ignore": lambda: m1("ignore"),
    "m1-userns": lambda: m1("userns"),
    "m1-permitted": permitted,
    "m1-loaded": loaded,
    "m2-delete": m2_delete,
    "m2-services": m2_services,
    "m2-node": m2_node,
    "m2-shim": m2_shim,
    "m2-shim-stopped": m2_shim_stopped,
    "m2-shim-before": lambda: m2_shim_times(lambda t: t < 0),
    "m2-shim-after": lambda: m2_shim_times(lambda t: t >= 0),
    "m2-containerd-times": lambda: m2_unit_times("containerd", 12),
    "m2-kubelet-times": lambda: m2_unit_times("kubelet", 13),
    "m2-oom": m2_oom,
    "m2-oom-single": m2_oom_single,
    "m3": m3,
}


def main() -> int:
    global OUT
    if (
        os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
        or sys.platform != "linux"
        or os.geteuid() != 0
    ):
        raise SystemExit("this script runs only on a GitHub-hosted Linux runner, as root")
    OUT = Path(sys.argv[2])
    cluster()
    code = 0
    try:
        JOBS[sys.argv[1]]()
    except FalseProof as e:
        log(f"FALSE PROOF in {e}. The job stops.")
        code = 1
    finally:
        summary()
        code = max(code, min(1, check(sys.argv[1])))
    return code


if __name__ == "__main__":
    sys.exit(main())
