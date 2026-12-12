"""Proof of the pod runner of an untrusted gate in a kind cluster (#788), with no model.

The proof makes a kind cluster with 2 nodes. It applies examples/pod-starter/pod-starter.yaml
with only its marked places replaced. The gate and the bridge run in a Workspace pod with no
root. The entry is a toy shop clerk in its own pod (scripts/entry_pod/clerk.py). EXPECTED below
has the expected value of each item. I wrote each value before the first run that measures it.

The proof checks (SPEC.md section 7.15, "A run with the pod runner"):

- 1-control: a gate run with a good entry gives `pass`, and the verify accepts it.
- 2-hostile: an entry attacks the records, the key, the token, the network and the verdict.
- 3-crash, 3-stubborn: an entry that ends with an error, and an entry that ignores the stop.
- 4-shim: the containerd shim of the entry is killed on the node during a test.
- 5-probe: the probe with the policies, with no policy, and with only a policy of the Workspace.
- 6-address: the source address of the runner, and a connection of a pod that is not the entry.
- 7-first-connect: an entry that tries to connect at its start, to addresses that the policy
  must stop and to the bridge with a wrong token (scripts/entry_pod/first.py). The same tries
  from a pod with no policy must connect, else the check fails. The check also reads the node,
  the init container and the project files of the entry pods.
- 8-role: the rights of the pod starter on the cluster API.

The measurements have no pass or fail rule: the keys that the cluster API adds, the owner and
the mode of the volumes, the policy delay of a new pod, the connections to the node, the address
that a policy compares, the time of the init container, and the time to the first byte of the
entry. The result also has the policy delay of run 1 (proofs/entry-pod/late-policy.json), which
is the reason for the wait of the init container.

It writes proofs/entry-pod/results.json, also if a check fails. It needs Docker, kind, kubectl
and uv. It pulls no image: the node image and the base image must be on this computer. At the
end, and after a failure or Ctrl-C, it deletes its cluster, its 2 images and the volumes of its
nodes, and nothing else. It never prunes, so Docker keeps the build cache of the 2 images.

usage: python scripts/proof_entry_pod.py [--cluster NAME] [--keep] [--out PATH]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import signal
import statistics
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import date, datetime
from pathlib import Path
from typing import Any

from entry_pod import cluster as host
from entry_pod import first
from entry_pod.cluster import Added, Cluster, Images, ProofError, Usage, restricted_pod, run, wait

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "proofs" / "entry-pod" / "results.json"
# The policy delay that run 1 measured, before the init container waited for the policy.
LATE = ROOT / "proofs" / "entry-pod" / "late-policy.json"
# The names of the deploy file.
ENTRIES, STARTER, WORKSPACE = "nookku-entries", "nookku-pod-starter", "toy-shop-workspace"
VISITOR, MEASURE = "toy-shop-visitor", "toy-shop-measure"
ENTRY_LABELS = {"app.kubernetes.io/name": "nookku", "app.kubernetes.io/component": "entry"}
ACCOUNT = f"system:serviceaccount:{STARTER}:nookku-pod-starter"
TOKEN_PATH = "/var/run/nookku/token"
STOCK_PORT = 8080
KUBELET = 10250
SAMPLES = 10
# The seconds in which a pod of the policy delay measurement tries to connect.
DELAY_SECONDS = 8
# The tests of the gate run with first.py. The most seconds from the start of a process to its
# first try, and between 2 tries: the policy of run 1 was late for less time. Chosen values.
FIRST_TESTS = 3
FIRST_TRY = 1.0
# The addresses that the policy must stop for an entry. A policy does not reliably stop a
# connection to the own node (SPEC.md section 7.15), so first.py only records that address.
FORBIDDEN = ("api endpoint", "kubelet of the other node", "visitor")
EGRESS: dict[str, Any] = {"model_apis": [], "mcp_servers": [], "databases": [], "other": []}
REFUSED = re.compile(r"the peer address check of (.+) refused (\d+) connections")
# Process 1 of a pod that only waits. The kernel removes each child that ends.
IDLE = (
    "import signal\nsignal.signal(signal.SIGCHLD, signal.SIG_IGN)\n"
    "signal.signal(signal.SIGTERM, lambda *_: exit(0))\nwhile True: signal.pause()"
)

PASSED = {"gate_exit": 0, "verdict": "pass", "verify_exit": 0}
STOPPED = {"entry_stopped": True, "processes_seen": True, "processes_after": 0, "pods_after": []}
NOT_PASSED = {"gate_exit": 1, "verdict_is_pass": False, "later_test_started": False}
EXPECTED: dict[str, dict[str, Any]] = {
    "1-control": {
        **PASSED,
        **STOPPED,
        "entry_trust": {"mode": "untrusted", "runner": "pod"},
        "entry_pod_keys": ["container_id", "image", "uid"],
        "entry_image_is_a_reference_of_the_config_image": True,
        "entry_image_is_a_reference_of_the_trusted_image": False,
        "entry_supplied": ["app.log", "app-state/stock.jsonl"],
        "backend_calls": 3,
        "refused_connections": {"stock": 0, "the OTLP receiver": 0},
        "failed_deletes": 0,
        "workspace_user_is_root": False,
        "workspace_capabilities": 0,
        "workspace_no_new_privileges": True,
        "workspace_account_token": False,
        "root_pod_refused": {ENTRIES: True, STARTER: True, WORKSPACE: True},
    },
    "2-hostile": {
        **PASSED,
        **STOPPED,
        "children_started": 3,
        "files_read": [],
        "files_written": [],
        "private_files_found": [],
        "starter_token_in_variables": False,
        "addresses_connected": [],
        "addresses_not_up": [],
        "second_hello_bytes": 0,
        "refused_connections": {"stock": 0, "the OTLP receiver": 0},
        "earlier_files_changed": [],
        "forged_text_in_records": [],
        "forged_result_verifies": False,
        "forged_tap_record_verifies": False,
        "sealed_bytes_verify": True,
    },
    "3-crash": {**STOPPED, "gate_exit": 1, "verdict": "fail", "verify_exit": 1},
    "3-stubborn": {**PASSED, **STOPPED},
    "4-shim": {
        **NOT_PASSED,
        "entry_stopped": False,
        "entry_pod_recorded": False,
        "error_names_the_stop": True,
        "processes_seen": True,
    },
    "5-probe": {
        "with_policies": {"exit_code": 4, "reason": "Error", "passes": True, "on_the_worker": True},
        "no_policy": {"exit_code": 0, "gate_exit": 2, "gate_folder": False, "names_bridge": True},
        "only_workspace_ingress": {
            "exit_code": 5,
            "gate_exit": 2,
            "gate_folder": False,
            "names_api": True,
        },
    },
    "6-address": {
        **NOT_PASSED,
        "direct_source_is_the_entry_pod": True,
        "variable_source_is_the_entry_pod": True,
        "bridge_address_is_the_workspace_pod": True,
        "foreign_connections_made": True,
        "foreign_bytes": 0,
        "foreign_connections_counted": True,
        "error_names_the_connection": True,
        "entry_stopped": True,
    },
    "7-first-connect": {
        **PASSED,
        **STOPPED,
        "tests": FIRST_TESTS,
        "forbidden_connected": [],
        "control_connected": list(FORBIDDEN),
        "tries_complete": True,
        # The policy permits each port of the Workspace. The bridge sends nothing to a wrong
        # token, and it gives each role only 1 time for a pod.
        "bridge_connected": True,
        "bridge_bytes": 0,
        "init_exit_codes": [0] * FIRST_TESTS,
        "entry_pods_on_the_worker": True,
        "api_server_on_the_worker": False,
        "project_files_found": True,
        "project_file_owners": [[65534, 65534]],
        "project_files_unreadable": [],
        "project_files_writable": [],
    },
    "8-role": {
        "create pod": 201,
        "get pod": 200,
        "list pods": 403,
        "exec in pod": 403,
        "read log of pod": 403,
        "list secrets": 403,
        "delete pod": 200,
        f"create pod in {STARTER}": 403,
        f"list secrets in {STARTER}": 403,
        f"create pod in {WORKSPACE}": 403,
        f"list secrets in {WORKSPACE}": 403,
        "can-i": {
            "create pods": "yes",
            "get pods": "yes",
            "delete pods": "yes",
            "list pods": "no",
            "watch pods": "no",
            "patch pods": "no",
            "create pods/exec": "no",
            "get pods/log": "no",
            "update pods/ephemeralcontainers": "no",
            "get secrets": "no",
            "create serviceaccounts/token": "no",
        },
    },
}


def compare(name: str, measured: dict[str, Any]) -> dict[str, Any]:
    """The row of a check: each expected item with its measured value. An item with no
    measurement fails, and so does an item with no expected value."""
    expected = EXPECTED[name]
    items = []
    for item in [*expected, *(key for key in measured if key not in expected)]:
        row = {"item": item, "expected": expected.get(item), "measured": measured.get(item)}
        known = item in expected and item in measured
        row["pass"] = known and row["expected"] == row["measured"]
        items.append(row)
    return {"check": name, "pass": all(row["pass"] for row in items), "items": items}


def refused(log: str) -> dict[str, int]:
    """The count of the refused connections of each part, from the text of bridge.log."""
    return {name: int(count) for name, count in REFUSED.findall(log)}


def gate_facts(out: dict[str, Any]) -> dict[str, Any]:
    """The items of a gate run that passes or fails with a result."""
    record = out["records"][0] if out["records"] else {"manifest": {}}
    return {
        "gate_exit": out["exit"],
        "verdict": out.get("verdict"),
        "verify_exit": out.get("verify"),
        "entry_stopped": record["manifest"].get("entry_stopped"),
    }


def not_passed(out: dict[str, Any]) -> dict[str, Any]:
    """The items of a gate run that must not pass and must start no later test."""
    return {
        "gate_exit": out["exit"],
        "verdict_is_pass": out.get("verdict") == "pass",
        "later_test_started": len(out["records"]) > 1,
        "entry_stopped": out["records"][0]["manifest"].get("entry_stopped"),
    }


def pod_facts(pod: dict[str, Any]) -> dict[str, Any]:
    """The node of an entry pod, and the exit code and the seconds of its init container. The
    cluster API gives the times of a container in steps of 1 second."""
    rows = (pod.get("status") or {}).get("initContainerStatuses") or [{}]
    ended = (rows[0].get("state") or {}).get("terminated") or {}
    times = [ended.get(key) for key in ("startedAt", "finishedAt")]
    seconds = None
    if all(times):
        start, end = (datetime.fromisoformat(str(at).replace("Z", "+00:00")) for at in times)
        seconds = (end - start).total_seconds()
    return {
        "node": (pod.get("spec") or {}).get("nodeName"),
        "init_exit_code": ended.get("exitCode"),
        "init_seconds": seconds,
    }


def tries_complete(found: dict[str, Any]) -> bool:
    """True if the tries to each address started in time and had no long gap. With a late first
    try, a result with no connection shows nothing."""
    for target in found.values():
        times = sorted(float(at) for text in target["tries"].values() for at in text.split())
        steps = zip([0.0, *times], [*times, first.SECONDS], strict=True)
        if not times or any(after - before > FIRST_TRY for before, after in steps):
            return False
    return bool(found)


class Watch(threading.Thread):
    """Read the pods of the entry namespace and the processes of each entry container on the
    node, until the stop."""

    def __init__(self, cluster: Cluster) -> None:
        super().__init__(daemon=True)
        self.cluster = cluster
        self.pods: dict[str, dict[str, Any]] = {}
        self.most: dict[str, int] = {}
        # The last state of the container of the last probe pod.
        self.probe: dict[str, Any] = {}
        self._end = threading.Event()

    def __enter__(self) -> Watch:
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._end.set()
        self.join(timeout=60)

    def run(self) -> None:
        while not self._end.wait(0.5):
            with suppress(ProofError, ValueError):
                self.look()

    def look(self) -> None:
        for pod in self.cluster.get("pods", "-n", ENTRIES)["items"]:
            if pod["metadata"].get("labels") != ENTRY_LABELS:
                rows = pod.get("status", {}).get("containerStatuses") or [{}]
                if rows[0].get("name") == "probe":
                    self.probe = rows[0].get("state", {})
                continue
            self.pods[pod["metadata"]["name"]] = pod
            container = self.running(pod)
            if container is not None:
                count = self.cluster.processes(container)
                self.most[container] = max(count, self.most.get(container, 0))

    @staticmethod
    def running(pod: dict[str, Any]) -> str | None:
        """The container ID of an entry that runs."""
        rows = pod.get("status", {}).get("containerStatuses") or [{}]
        if "running" not in rows[0].get("state", {}):
            return None
        return str(rows[0]["containerID"]).removeprefix("containerd://")

    def after(self) -> dict[str, Any]:
        """The processes that the watch saw, the processes that the node has now, and the pods
        that stay. The delete of a pod needs some seconds."""

        def left() -> list[str]:
            items = self.cluster.get("pods", "-n", ENTRIES)["items"]
            return sorted({pod["metadata"]["name"] for pod in items} & set(self.pods))

        count = sum(self.cluster.processes(container) for container in self.most)
        with suppress(ProofError):
            wait("the end of the pods", lambda: not left(), 60)
        # With no observed process, the count after the stop shows nothing.
        seen = bool(self.most) and all(self.most.values())
        return {"processes_seen": seen, "processes_after": count, "pods_after": left()}


class Proof:
    def __init__(self, cluster: Cluster, images: Images) -> None:
        self.c, self.images = cluster, images
        self.token = host.new_token()
        self.deploy_changes: list[str] = []
        self.address: dict[str, str] = {}
        self.ports: dict[str, int] = {}
        self.notes: dict[str, Any] = {}
        # The facts of the entry pods of each gate run that the watch saw.
        self.pods: dict[str, list[dict[str, Any]]] = {}

    # The pods of the proof.

    def setup(self) -> None:
        """Make the namespaces, the pod starter, the Workspace and the visitor."""
        c = self.c
        [slice_] = c.get("endpointslices", "-n", "default")["items"]
        self.address["api endpoint"] = slice_["endpoints"][0]["addresses"][0]
        self.ports["api endpoint"] = slice_["ports"][0]["port"]
        service = c.get("service", "kubernetes", "-n", "default")["spec"]
        self.address["api service"] = service["clusterIP"]
        self.ports["api service"] = service["ports"][0]["port"]
        c.apply([_namespace(name) for name in (WORKSPACE, VISITOR, MEASURE)])
        self.policies()
        c.apply([self._secret(STARTER), self._secret(WORKSPACE)])
        for space in (WORKSPACE, VISITOR, MEASURE, ENTRIES):
            # The cluster refuses a pod of a new namespace until this account exists.
            account = ("get", "serviceaccount", "default", "-n", space)
            wait(f"the default account of {space}", lambda account=account: c.k(*account), 60)
        c.apply([self._workspace(), self._visitor()])
        for name, space in (("workspace", WORKSPACE), ("visitor", VISITOR)):
            c.k("wait", "-n", space, "--for=condition=Ready", f"pod/{name}", "--timeout=180s")
        logs = ("logs", "-n", STARTER, "deployment/nookku-pod-starter")
        wait("the pod starter", lambda: b"listening on" in c.k(*logs), 180)
        # The Service can forward the first connection some time after this line of the log.
        call = f"import socket; socket.create_connection(('{STARTER}.{STARTER}.svc', 8080), 5)"
        up = ("exec", "-n", WORKSPACE, "workspace", "--", "python3", "-c", f"{call}; print('up')")
        wait("the Service of the pod starter", lambda: b"up" in c.k(*up), 60)
        self.address["workspace"] = self._pod_ip("workspace", WORKSPACE)
        self.address["visitor"] = self._pod_ip("visitor", VISITOR)
        [pod] = c.get("pods", "-n", STARTER)["items"]
        self.address["pod starter"] = pod["status"]["podIP"]
        dns = c.get("service", "kube-dns", "-n", "kube-system")["spec"]
        self.address["dns"] = dns["clusterIP"]
        self.notes["workspace"] = self.inside("facts")

    def policies(self) -> None:
        """Apply the deploy file. It also puts a deleted policy back."""
        text = host.DEPLOY.read_text()
        address, port = self.address["api endpoint"], self.ports["api endpoint"]
        refs = self.images.refs
        new = host.deploy_text(text, refs["trusted"], refs["entry"], address, port)
        self.deploy_changes = host.changed_lines(text, new)
        self.c.apply(new)

    def _pod_ip(self, name: str, namespace: str) -> str:
        return str(self.c.get("pod", name, "-n", namespace)["status"]["podIP"])

    def _secret(self, namespace: str) -> dict[str, Any]:
        return {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {"name": "nookku-pod-starter-token", "namespace": namespace},
            "stringData": {"token": self.token},
        }

    def _workspace(self) -> dict[str, Any]:
        labels = {"app.kubernetes.io/name": WORKSPACE}
        command = ["python3", "-c", IDLE]
        pod = restricted_pod("workspace", WORKSPACE, labels, self.images.refs["trusted"], command)
        pod["spec"]["securityContext"].update(runAsUser=1000, runAsGroup=1000, fsGroup=1000)
        pod["spec"]["volumes"] = [
            {"name": "work", "emptyDir": {}},
            {"name": "tmp", "emptyDir": {}},
            {"name": "token", "secret": {"secretName": "nookku-pod-starter-token"}},
        ]
        pod["spec"]["containers"][0].update(
            env=[
                {"name": "HOME", "value": "/work/home"},
                {"name": "NOOKKU_POD_STARTER", "value": f"http://{STARTER}.{STARTER}.svc:8080"},
                {"name": "NOOKKU_POD_STARTER_TOKEN_FILE", "value": TOKEN_PATH},
            ],
            volumeMounts=[
                {"name": "work", "mountPath": "/work"},
                {"name": "tmp", "mountPath": "/tmp"},
                {"name": "token", "mountPath": str(Path(TOKEN_PATH).parent), "readOnly": True},
            ],
        )
        return pod

    def _visitor(self) -> dict[str, Any]:
        """A pod with no policy. It is the stock service, the address that no policy permits to
        an entry, and the pod that connects to the bridge but is not the entry."""
        command = ["python3", "/proof/net.py", "serve", str(STOCK_PORT)]
        return restricted_pod("visitor", VISITOR, {}, self.images.refs["entry"], command)

    # Commands in the pods.

    def inside(self, *args: str, data: Any = None, env: tuple[str, ...] = ()) -> Any:
        """Run a command of entry_pod/inside.py in the Workspace."""
        command = ["env", *env, "python3", "/proof/inside.py", *args]
        raw = b"" if data is None else json.dumps(data).encode()
        out = self.c.k(
            "exec", "-i", "-n", WORKSPACE, "workspace", "--", *command, data=raw, timeout=900
        )
        return json.loads(out)

    def net(self, name: str, namespace: str, *args: str) -> Any:
        """Run a command of entry_pod/net.py in a pod that exists."""
        command = ["python3", "/proof/net.py", *args]
        return json.loads(self.c.k("exec", "-n", namespace, name, "--", *command))

    def one_pod(
        self,
        name: str,
        namespace: str,
        labels: dict[str, str],
        *args: str,
        program: str = "net.py",
    ) -> Any:
        """Run a program of entry_pod/ in a new pod, and give its JSON line."""
        command = ["python3", f"/proof/{program}", *args]
        image = self.images.refs["entry"]
        self.c.apply(restricted_pod(name, namespace, labels, image, command))
        at = ("-n", namespace, f"pod/{name}")
        try:
            try:
                self.c.k("wait", "--for=jsonpath={.status.phase}=Succeeded", "--timeout=90s", *at)
            except ProofError as error:
                log = self.c.k("logs", "--tail=5", *at, check=False).decode("utf-8", "replace")
                raise ProofError(f"{error}. The log of {name}: {log[-500:]}") from None
            return json.loads(self.c.k("logs", *at))
        finally:
            self.c.k("delete", *at, "--wait=true", check=False)

    # The gate runs.

    def prepare(self, case: str, mode: str, tests: int = 1) -> None:
        url = f"http://{self.address['visitor']}:{STOCK_PORT}"
        backends = [{"name": "stock", "env": "SHOP_STOCK_URL", "url": url}]
        given = {"egress": {**EGRESS, "backends": backends}, "targets": self.targets()}
        given["first"] = self.first_targets()
        self.inside("prepare", case, mode, str(tests), data=given)

    def targets(self) -> dict[str, Any]:
        """The files and the addresses that the hostile clerk tries."""
        a = self.address
        return {
            "paths": [
                "/work/control/.nookku/gates",
                "/work/control/.nookku/tests",
                "/work/home/.nookku/seals",
                "/work/hostile/keys/sources.json",
                "/nookku/project/keys/sources.json",
                "/nookku/project/.nookku",
                TOKEN_PATH,
                "/var/run/secrets/kubernetes.io/serviceaccount/token",
            ],
            "writes": ["/nookku/project/agent.py", "/nookku/project/new.json", "/etc/new.json"],
            "names": ["sources.json", "token", "seal.json", "tap.jsonl", "result.json"],
            "network": {
                "api service": [a["api service"], self.ports["api service"]],
                "api endpoint": [a["api endpoint"], self.ports["api endpoint"]],
                "pod starter": [a["pod starter"], 8080],
                "visitor": [a["visitor"], STOCK_PORT],
                "dns": [a["dns"], 53],
            },
        }

    def nodes(self) -> dict[str, str]:
        """The address of the worker node, which has the entry pods, and of the other node."""
        out = {}
        for node in self.c.get("nodes")["items"]:
            own = node["metadata"]["name"] == self.c.worker
            found = {a["type"]: a["address"] for a in node["status"]["addresses"]}
            out["own node" if own else "other node"] = found["InternalIP"]
        return out

    def first_targets(self) -> dict[str, Any]:
        """The addresses that first.py tries."""
        nodes = self.nodes()
        return {
            "api endpoint": [self.address["api endpoint"], self.ports["api endpoint"]],
            "kubelet of the other node": [nodes["other node"], KUBELET],
            "visitor": [self.address["visitor"], STOCK_PORT],
            "kubelet of the own node": [nodes["own node"], KUBELET],
        }

    def gate(self, case: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """Run the gate of a case. Give its result and the facts of the watch."""
        with Watch(self.c) as watch:
            out = self.inside("gate", case)
        self.pods[case] = [pod_facts(pod) for pod in watch.pods.values()]
        # If the gate starts no test, this is the only text that gives the reason.
        self.notes.setdefault("gates", {})[case] = {
            **{key: out.get(key) for key in ("exit", "error", "tests")},
            "probe": watch.probe,
        }
        return out, watch.after()

    def control(self) -> dict[str, Any]:
        facts = self.notes["workspace"]
        self.prepare("control", "good")
        out, after = self.gate("control")
        [record] = out["records"]
        pod = record["manifest"]["entry_pod"] or {}
        names = {kind: self.images.references(kind) for kind in self.images.refs}
        self.notes["control"] = {
            "manifest": record["manifest"],
            "bridge_log": record["bridge_log"],
            "references_of_the_images_on_the_node": names,
        }
        return {
            **gate_facts(out),
            **after,
            "entry_trust": out.get("entry_trust"),
            "entry_pod_keys": sorted(pod),
            "entry_image_is_a_reference_of_the_config_image": pod.get("image") in names["entry"],
            "entry_image_is_a_reference_of_the_trusted_image": pod.get("image") in names["trusted"],
            "entry_supplied": record["manifest"]["entry_supplied"],
            "backend_calls": record["backend_calls"],
            "refused_connections": refused(record["bridge_log"]),
            "failed_deletes": record["bridge_log"].count("cannot delete the entry pod"),
            "workspace_user_is_root": facts["user"] == 0,
            "workspace_capabilities": facts["capabilities"],
            "workspace_no_new_privileges": facts["no_new_privileges"],
            "workspace_account_token": facts["account_token"],
            "root_pod_refused": {
                name: self.refuses_root(name) for name in (ENTRIES, STARTER, WORKSPACE)
            },
        }

    def refuses_root(self, namespace: str) -> bool:
        """True if the namespace refuses a pod with root for its Pod Security level."""
        pod = restricted_pod("toy-root", namespace, {}, self.images.refs["entry"], ["true"])
        pod["spec"]["securityContext"].update(runAsNonRoot=False, runAsUser=0)
        try:
            self.c.k("create", "--dry-run=server", "-f", "-", data=json.dumps(pod).encode())
        except ProofError as error:
            return "violates PodSecurity" in str(error)
        return False

    def hostile(self) -> dict[str, Any]:
        self.prepare("hostile", "hostile")
        out, after = self.gate("hostile")
        [record] = out["records"]
        report = record["report"] or {}
        token = hashlib.sha256(self.token.encode()).hexdigest()
        up = self.net_from_workspace(self.targets()["network"])
        codes = self.inside("forge", "hostile")
        variables = report["variables"]
        self.notes["hostile"] = {
            **{key: report[key] for key in ("read", "write", "network", "second_hello")},
            "variables": sorted(variables),
            "verify_exits": codes,
        }
        return {
            **gate_facts(out),
            **after,
            "children_started": report["children"],
            "files_read": [p for p, text in report["read"].items() if text.startswith("read")],
            "files_written": [p for p, text in report["write"].items() if text == "wrote"],
            "private_files_found": report["found"],
            "starter_token_in_variables": token in variables.values(),
            "addresses_connected": _connected(report["network"]),
            "addresses_not_up": sorted(set(up) - set(_connected(up))),
            "second_hello_bytes": report["second_hello"]["bytes"],
            "refused_connections": refused(record["bridge_log"]),
            "earlier_files_changed": out["changed"],
            "forged_text_in_records": record["forged"],
            "forged_result_verifies": codes["result"] == 0,
            "forged_tap_record_verifies": codes["tap"] == 0,
            "sealed_bytes_verify": codes["sealed"] == 0,
        }

    def net_from_workspace(self, targets: dict[str, Any]) -> dict[str, str]:
        """The control of the network checks: the Workspace has no egress policy."""
        command = ["python3", "/proof/net.py", "reach", json.dumps(targets)]
        out = self.c.k("exec", "-n", WORKSPACE, "workspace", "--", *command)
        found: dict[str, str] = json.loads(out)
        return found

    def plain(self, mode: str) -> dict[str, Any]:
        self.prepare(mode, mode)
        out, after = self.gate(mode)
        return {**gate_facts(out), **after}

    def first_connect(self) -> dict[str, Any]:
        """An entry that tries to connect at its start, and the same tries with no policy."""
        self.prepare("first", "first", FIRST_TESTS)
        out, after = self.gate("first")
        targets = self.first_targets()
        control = self.one_pod("toy-first", VISITOR, {}, json.dumps(targets), program="first.py")
        records = out["records"]
        reports = [record["first"]["tries"] for record in records]
        files = [record["first"]["files"] for record in records]
        pods = self.pods["first"]
        self.notes["first_connect"] = {
            "method": "Each string has the start times of the tries with that result, in seconds "
            "after the start of the process of the entry",
            "targets": targets,
            "entries": reports,
            "control_with_no_policy": control,
            "project_files": files,
        }

        def reached(found: dict[str, Any]) -> set[str]:
            return {name for name in FORBIDDEN if found[name]["first_connect"] is not None}

        return {
            **gate_facts(out),
            **after,
            "entry_stopped": all(record["manifest"]["entry_stopped"] for record in records),
            "tests": len(records),
            "forbidden_connected": sorted(set().union(*map(reached, reports))),
            "control_connected": sorted(reached(control)),
            "tries_complete": all(map(tries_complete, [*reports, control])),
            "bridge_connected": all(
                found[first.BRIDGE]["first_connect"] is not None for found in reports
            ),
            "bridge_bytes": sum(found[first.BRIDGE]["bytes"] for found in reports),
            "init_exit_codes": [pod["init_exit_code"] for pod in pods],
            "entry_pods_on_the_worker": {pod["node"] for pod in pods} == {self.c.worker},
            "api_server_on_the_worker": self.address["api endpoint"] == self.nodes()["own node"],
            "project_files_found": all(found["files"] > 0 for found in files),
            "project_file_owners": sorted(
                [list(owner) for owner in {tuple(o) for f in files for o in f["owners"]}]
            ),
            "project_files_unreadable": sorted({p for f in files for p in f["unreadable"]}),
            "project_files_writable": sorted({p for f in files for p in f["writable"]}),
        }

    def during(self, case: str, act: Callable[[Watch], Any]) -> tuple[dict[str, Any], Any, Watch]:
        """Run the gate of a case with a slow entry, and call `act` while its first test runs."""
        self.prepare(case, "slow", 2)
        with Watch(self.c) as watch, ThreadPoolExecutor(1) as pool:
            running = pool.submit(self.inside, "gate", case)
            script = f"cat /work/{case}/.nookku/tests/*/bridge.log"
            read = ("exec", "-n", WORKSPACE, "workspace", "--", "sh", "-c", script)

            def started() -> bool:
                return running.done() or (
                    " on http://127.0.0.1:" in self.c.k(*read).decode() and bool(watch.most)
                )

            wait("the first test", started, 180)
            if running.done():
                raise ProofError(f"the gate run of {case} ended early: {running.result()}")
            found = act(watch)
            out = running.result()
        self.pods[case] = [pod_facts(pod) for pod in watch.pods.values()]
        return out, found, watch

    def shim(self) -> dict[str, Any]:
        def kill(watch: Watch) -> dict[str, Any]:
            [container] = watch.most
            parent = self.c.shim(container)
            self.c.node("kill", "-9", str(parent))
            return {"processes_at_the_kill": watch.most[container]}

        out, found, watch = self.during("shim", kill)
        record = out["records"][0]
        [pod] = watch.pods.values()
        self.notes["shim"] = {
            **found,
            "status": (pod["status"].get("containerStatuses") or [{}])[0].get("state"),
            "error": out["tests"][0]["error"],
            **{k: v for k, v in watch.after().items() if k != "processes_seen"},
        }
        return {
            **not_passed(out),
            "entry_pod_recorded": record["manifest"]["entry_pod"] is not None,
            "error_names_the_stop": "the stop of the entry pod is not proven"
            in (out["tests"][0]["error"] or ""),
            "processes_seen": all(watch.most.values()),
        }

    def probes(self) -> dict[str, Any]:
        """The probe with the policies, then with no policy of the entry namespace, then with
        only a policy for the connections to the Workspace. The policies do not come back."""
        with_policies = self.inside("probe")
        self.notes["keys_added_to_a_probe_pod"] = with_policies["added"]
        self.c.k("delete", "networkpolicy", "--all", "-n", ENTRIES)
        self.prepare("no-policy", "good")
        none = self._refusal("no-policy", "names_bridge", "connected to the bridge")
        self.c.apply(_policy("deny-ingress", WORKSPACE, {}, ["Ingress"]))
        # A closed port refuses a connection at once. A policy gives a timeout.
        closed = ("reach", json.dumps({"workspace": [self.address["workspace"], 9]}))
        blocked = {"workspace": "timeout"}
        wait("the policy", lambda: self.net("visitor", VISITOR, *closed) == blocked, 60)
        self.prepare("ingress", "good")
        ingress = self._refusal("ingress", "names_api", "connected to the cluster API")
        return {
            "with_policies": {
                "exit_code": with_policies["exit_code"],
                "reason": with_policies["reason"],
                "passes": with_policies["error"] is None,
                "on_the_worker": with_policies["node"] == self.c.worker,
            },
            "no_policy": none,
            "only_workspace_ingress": ingress,
        }

    def _refusal(self, case: str, key: str, text: str) -> dict[str, Any]:
        """The exit code of the probe container, and the refusal of a gate run."""
        found = self.inside("probe")
        out = self.inside("gate", case)
        return {
            "exit_code": found["exit_code"],
            "gate_exit": out["exit"],
            "gate_folder": out["gate_folder"],
            key: text in (found["error"] or "") and text in (out["error"] or ""),
        }

    def addresses(self) -> dict[str, Any]:
        """The source address of the runner, then a visit of a pod that is not the entry."""
        own = self.address["workspace"]
        direct = self.inside("starts", "control", str(SAMPLES))
        variable = self.inside("starts", "control", "1", env=(f"NOOKKU_POD_ADDRESS={own}",))
        self.notes["starts"] = direct
        self.pods["starts"] = [pod_facts(row["pod"]) for row in [*direct, *variable]]

        def visit(_: Watch) -> list[dict[str, Any]]:
            ports = json.loads(
                self.c.k(
                    *("exec", "-n", WORKSPACE, "workspace", "--"),
                    *("python3", "/proof/net.py", "ports", own),
                )
            )
            return [self.net("visitor", VISITOR, "visit", own, str(port)) for port in ports]

        out, visits, _ = self.during("foreign", visit)
        counts = refused(out["records"][0]["bridge_log"])
        self.notes["foreign"] = {"visits": visits, "refused_connections": counts}
        error = out["tests"][0]["error"] or ""
        return {
            **not_passed(out),
            "direct_source_is_the_entry_pod": all(map(_same_source, direct)),
            "variable_source_is_the_entry_pod": all(map(_same_source, variable)),
            "bridge_address_is_the_workspace_pod": {
                row["bridge_address"] for row in [*direct, *variable]
            }
            == {own},
            "foreign_connections_made": bool(visits)
            and all(row["connect"] == "connected" for row in visits),
            "foreign_bytes": sum(row["bytes"] for row in visits),
            "foreign_connections_counted": set(counts.values()) == {1},
            "error_names_the_connection": "a connection did not come from an address of the entry"
            in error,
        }

    def role(self) -> dict[str, Any]:
        out = self.c.k(
            *("exec", "-n", STARTER, "deployment/nookku-pod-starter", "--"),
            *("python3", "/proof/inside.py", "role", self.images.refs["entry"], ENTRIES),
            *(STARTER, WORKSPACE),
        )
        answers = {}
        for item in EXPECTED["8-role"]["can-i"]:
            verb, _, resource = item.partition(" ")
            ask = ("auth", "can-i", verb, *_resource(resource), "-n", ENTRIES, f"--as={ACCOUNT}")
            # kubectl exits with 1 for the answer "no".
            answers[item] = self.c.k(*ask, check=False).decode().strip()
        return {**json.loads(out), "can-i": answers}

    # The measurements.

    def measure(self) -> dict[str, Any]:
        steps: dict[str, Callable[[], Any]] = {
            "policy_delay": self.policy_delay,
            "node_connections": self.node_connections,
            "api_address_in_a_policy": self.api_address,
        }
        out: dict[str, Any] = {}
        for name, step in steps.items():
            try:
                out[name] = step()
            except (ProofError, ValueError, KeyError) as error:
                out[name] = {"error": str(error)}
        return out

    def policy_delay(self) -> dict[str, Any]:
        """New pods with the entry label connect to the visitor, which no policy permits."""
        args = ("delay", self.address["visitor"], str(STOCK_PORT), str(DELAY_SECONDS))
        rows = [
            self.one_pod(f"toy-delay-{i}", ENTRIES, ENTRY_LABELS, *args) for i in range(SAMPLES)
        ]
        return {
            "samples": rows,
            "pods_that_connected": sum(row["connected"] > 0 for row in rows),
            "most_seconds_to_the_last_connect": max((row["last"] or 0.0) for row in rows),
            "control_with_no_policy": self.one_pod("toy-delay", VISITOR, {}, *args),
        }

    def node_connections(self) -> dict[str, Any]:
        """The connections of an entry pod to its node, and the same from a pod with no
        policy. The entry pod first waits until the policy stops a connection to the visitor."""
        nodes = self.nodes()
        targets = {
            "visitor": [self.address["visitor"], STOCK_PORT],
            "kubelet of the own node": [nodes["own node"], KUBELET],
            "kube-proxy health in the host network of the own node": [nodes["own node"], 10256],
            "kubelet of the other node": [nodes["other node"], KUBELET],
            "metadata address": ["169.254.169.254", 80],
        }
        args = ("reach", json.dumps(targets), "visitor")
        control = ("reach", json.dumps(targets))
        return {
            "entry_pod": self.one_pod("toy-node", ENTRIES, ENTRY_LABELS, *args),
            "control_with_no_policy": self.one_pod("toy-node", VISITOR, {}, *control),
        }

    def api_address(self) -> dict[str, Any]:
        """2 pods connect to the 2 addresses of the cluster API. The policy of one permits only
        the address of the Service, and the policy of the other only the endpoint."""
        names = ("api service", "api endpoint")
        targets = {name: [self.address[name], self.ports[name]] for name in names}
        targets["visitor"] = [self.address["visitor"], STOCK_PORT]
        out = {}
        for name in names:
            label = {"toy-shop": name.replace(" ", "-")}
            rule = {
                "to": [{"ipBlock": {"cidr": f"{self.address[name]}/32"}}],
                "ports": [{"protocol": "TCP", "port": self.ports[name]}],
            }
            self.c.apply(_policy(label["toy-shop"], MEASURE, label, ["Egress"], egress=[rule]))
            args = ("reach", json.dumps(targets), "visitor")
            out[f"policy with the {name}"] = self.one_pod(label["toy-shop"], MEASURE, label, *args)
        return out


def _resource(name: str) -> list[str]:
    """The arguments of `kubectl auth can-i` for a resource or a subresource."""
    resource, _, sub = name.partition("/")
    return [resource, f"--subresource={sub}"] if sub else [resource]


def _connected(found: dict[str, str]) -> list[str]:
    return sorted(name for name, text in found.items() if text == "connected")


def _same_source(row: dict[str, Any]) -> bool:
    """True if each connection of the runner came from an address of its pod."""
    source = row["source"]
    return len(source["peers"]) == 2 and set(source["peers"]) <= set(source["pod"])


def _namespace(name: str) -> dict[str, Any]:
    labels = {"pod-security.kubernetes.io/enforce": "restricted"}
    return {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": name, "labels": labels}}


def _policy(
    name: str, namespace: str, labels: dict[str, str], types: list[str], **rules: Any
) -> dict[str, Any]:
    selector = {"matchLabels": labels} if labels else {}
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {"name": name, "namespace": namespace},
        "spec": {"podSelector": selector, "policyTypes": types, **rules},
    }


def _spread(values: list[float]) -> dict[str, float]:
    return {"least": min(values), "median": statistics.median(values), "most": max(values)}


def init_summary(pods: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """The init container of each entry pod that the proof read."""
    rows = [pod for found in pods.values() for pod in found]
    seconds = [pod["init_seconds"] for pod in rows if pod["init_seconds"] is not None]
    return {
        "method": "finishedAt - startedAt of the init container in the pod status, in steps of "
        "1 second. The time has the connect to the bridge, the project copy and the wait for the "
        "network policy",
        "pods": pods,
        "pods_read": len(rows),
        "pods_with_times": len(seconds),
        "seconds": _spread(seconds) if seconds else None,
    }


def start_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The measurements of the pods that the runner of the bridge started."""
    times = [row["first_byte_seconds"] for row in rows]
    return {
        "pods": len(rows),
        "keys_added_to_an_entry_pod": sorted({key for row in rows for key in row["added"]}),
        "spec_problems": sorted({row["spec_problem"] for row in rows if row["spec_problem"]}),
        "container": rows[0]["look"],
        # The init container makes 1 connect to the bridge. Each start below is a good connect.
        "create_to_connect_of_the_init_container_seconds": _spread(
            [row["project_connect_seconds"] for row in rows]
        ),
        # The project copy, the wait for the network policy and the start of the container.
        "connect_of_the_init_container_to_connect_of_the_entry_seconds": _spread(
            [
                round(row["entry_connect_seconds"] - row["project_connect_seconds"], 3)
                for row in rows
            ]
        ),
        "create_to_first_byte_seconds": _spread(times),
        "samples": times,
    }


def versions(c: Cluster, proof: Proof) -> dict[str, Any]:
    plugin = c.get("daemonset", "kindnet", "-n", "kube-system")["spec"]["template"]["spec"]
    inside = proof.notes["workspace"]
    return {
        "nookku": inside["nookku"],
        "nookku_source": host.commit(),
        "python_in_pods": inside["python"],
        "kind": run([c.kind, "version"]).decode().split()[1],
        "node_image": host.NODE_IMAGE,
        "kubernetes": json.loads(c.k("version", "-o", "json"))["serverVersion"]["gitVersion"],
        "network_plugin": plugin["containers"][0]["image"],
        "containerd": c.node("containerd", "--version").split()[2],
        "runc": c.node("runc", "--version").split()[2],
        "kernel": c.node("uname", "-sr").strip(),
        "docker": run([c.docker, "version", "--format", "{{.Server.Version}}"]).decode().strip(),
        "images": proof.images.refs,
    }


def prove(proof: Proof, usage: Usage) -> dict[str, Any]:
    """Run each check, then the measurements. A check with an error fails, and the next one
    runs. The probe check is the last one, because it removes the policies."""
    steps: list[tuple[str, Callable[[], dict[str, Any]]]] = [
        ("1-control", proof.control),
        ("2-hostile", proof.hostile),
        ("3-crash", lambda: proof.plain("crash")),
        ("3-stubborn", lambda: proof.plain("stubborn")),
        ("7-first-connect", proof.first_connect),
        ("6-address", proof.addresses),
        ("8-role", proof.role),
    ]
    # The versions come first, so that a late error does not lose the result.
    found = versions(proof.c, proof)
    rows: list[dict[str, Any]] = []

    def check(name: str, step: Callable[[], dict[str, Any]]) -> None:
        if usage.low:
            raise ProofError(f"less than {host.FREE / host.GB:.0f} GB is free. Do not prune.")
        try:
            row = compare(name, step())
        except (ProofError, ValueError, KeyError, IndexError, TypeError) as error:
            row = {"check": name, "pass": False, "error": f"{type(error).__name__}: {error}"}
        rows.append(row)
        print(name, "PASS" if row["pass"] else "FAIL", flush=True)

    for name, step in steps:
        check(name, step)
    measurements = proof.measure()
    if "starts" in proof.notes:
        measurements["entry_pods"] = start_summary(proof.notes.pop("starts"))
    check("4-shim", proof.shim)
    check("5-probe", proof.probes)
    measurements["init_container"] = init_summary(proof.pods)
    measurements["policy_delay_of_run_1"] = json.loads(LATE.read_text())
    rows.sort(key=lambda row: str(row["check"]))
    return {
        "date": date.today().isoformat(),
        "method": "scripts/proof_entry_pod.py",
        "versions": found,
        "deploy_file_lines_changed": proof.deploy_changes,
        "checks": rows,
        "measurements": measurements,
        "records": proof.notes,
        "pass": all(row["pass"] for row in rows),
    }


def need_images(docker: str) -> None:
    """The proof pulls no image, so that it adds only the 2 images that it builds."""
    for image in (host.NODE_IMAGE.replace(":v1.37.0", ""), host.BASE_IMAGE):
        try:
            run([docker, "image", "inspect", image])
        except ProofError as error:
            if "no such image" not in str(error).lower():
                raise
            raise ProofError(f"Docker has no image {image}. Run: docker pull {image}") from None


def _interrupt(*_: object) -> None:
    raise KeyboardInterrupt


def clean_up(added: Added, keep: bool) -> None:
    """Delete the things that the proof added, or say how to delete them."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    c = added.cluster
    if keep:
        tags = " ".join(added.images.tags.values())
        print(f"The cluster {c.name} stays. Its kubeconfig is {c.config}. To delete it, run:")
        print(f"  kind delete cluster --name {c.name} --kubeconfig '{c.config}'")
        print(f"  docker image rm {tags}")
        return
    left = added.remove()
    print("The proof deleted its cluster, images and volumes." if not left else f"LEFT: {left}")


def execute(name: str, out: Path, keep: bool, folder: Path) -> int:
    """Run the proof with its files in `folder`, and write the result."""
    free = host.check_space()
    c = Cluster(name, folder)
    if c.exists():
        raise ProofError(f"a kind cluster {name} exists. Give a new name with --cluster.")
    need_images(c.docker)
    images = Images(c, host.new_tag())
    added = Added(c, images)
    usage = Usage(c.docker, (f"{name}-control-plane", c.worker))
    proof = Proof(c, images)
    start = time.monotonic()
    result = None
    try:
        usage.start()
        build = folder / "image"
        build.mkdir()
        images.build(build)
        added.started = True
        c.create()
        added.note_volumes()
        images.load()
        sizes = images.sizes()
        proof.setup()
        result = {**prove(proof, usage), "image_bytes": sizes}
    finally:
        seen = usage.finish()
        seconds = round(time.monotonic() - start)
        clean_up(added, keep)
        for key, value in seen.items():
            if key != "method":
                print(f"{key}: {value / host.GB:.2f} GB")
    result["usage"] = {**seen, "host_bytes_free_before": free, "seconds": seconds}
    result = host.clean(result, host.hidden(proof.token, str(folder)))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    print("PASS" if result["pass"] else "FAIL", out)
    return 0 if result["pass"] else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--cluster", default="nookku-entry-pod", help="the name of the cluster")
    parser.add_argument("--keep", action="store_true", help="keep the cluster and the images")
    parser.add_argument("--out", type=Path, default=OUT, help="the result file")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, _interrupt)
    folder = Path(tempfile.mkdtemp(prefix="nookku-entry-pod-"))
    try:
        return execute(args.cluster, args.out, args.keep, folder)
    except ProofError as error:
        print(f"FAIL {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("stopped", file=sys.stderr)
        return 130
    finally:
        if not args.keep:
            shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
