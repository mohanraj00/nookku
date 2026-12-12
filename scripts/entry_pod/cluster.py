"""The host side of the proof of the entry pod (scripts/proof_entry_pod.py): the kind cluster,
the 2 images, the measurement of the disk and the memory, and the removal of each thing that the
proof added."""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
HERE = Path(__file__).resolve().parent
DEPLOY = ROOT / "examples" / "pod-starter" / "pod-starter.yaml"
SHOP = ROOT / "examples" / "toy-shop-docs"
# The default node image of kind 0.33.0, with its digest.
NODE_IMAGE = (
    "kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5"
)
BASE_IMAGE = "python:3.13-alpine"
KIND_CONFIG = """kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
nodes:
  - role: control-plane
  - role: worker
"""
# The image of the Workspace, the pod starter and the probe has Nookku. The image of the entry
# has only Python and the programs of the proof.
TRUSTED_FILE = f"""FROM {BASE_IMAGE}
COPY *.whl /tmp/
RUN pip install --no-index --no-cache-dir /tmp/*.whl && rm /tmp/*.whl
COPY proof/ /proof/
"""
ENTRY_FILE = f"""FROM {BASE_IMAGE}
COPY proof/net.py proof/first.py /proof/
"""
GB = 1000**3
# The proof does not start, and does not continue, below this free space. A chosen value.
FREE = 20 * GB
ZERO = "0" * 64
NOOKKU_IMAGE = f"registry.example/nookku@sha256:{ZERO}"
SHOP_IMAGE = f"registry.example/toy-shop-entry@sha256:{ZERO}"
UNITS = {"B": 1, "KB": 10**3, "MB": 10**6, "GB": 10**9, "TB": 10**12}
UNITS |= {"KIB": 2**10, "MIB": 2**20, "GIB": 2**30, "TIB": 2**40}


class ProofError(RuntimeError):
    """A step of the proof failed."""


def run(
    args: list[str], *, data: bytes | None = None, timeout: float = 300, check: bool = True
) -> bytes:
    """Run a command and return its stdout. Raise ProofError if it fails."""
    try:
        p = subprocess.run(args, input=data, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ProofError(f"{Path(args[0]).name} did not end in {timeout:g} seconds") from None
    if check and p.returncode != 0:
        text = p.stderr.decode(errors="replace").strip()[-600:]
        what = " ".join([Path(args[0]).name, *args[1:4]])
        raise ProofError(f"{what} ... failed (exit {p.returncode}): {text}")
    return p.stdout


def tool(name: str) -> str:
    found = shutil.which(name)
    if found is None:
        raise ProofError(f"{name} is not on PATH. The proof needs Docker, kind, kubectl and uv.")
    return found


def free_bytes() -> int:
    """The free space of the data volume of this computer."""
    data = Path("/System/Volumes/Data")
    return shutil.disk_usage(data if data.exists() else ROOT).free


def check_space() -> int:
    free = free_bytes()
    if free < FREE:
        raise ProofError(f"{free / GB:.1f} GB is free, below {FREE / GB:.0f} GB. Do not prune.")
    return free


def size(text: str) -> int:
    """The bytes of a size that Docker prints, for example `1.2GB` or `512MiB`."""
    found = re.fullmatch(r"([0-9.]+)\s*([A-Za-z]+)", text.strip())
    if found is None or found.group(2).upper() not in UNITS:
        raise ValueError(f"not a size: {text!r}")
    return round(float(found.group(1)) * UNITS[found.group(2).upper()])


def deploy_text(text: str, trusted: str, entry: str, host: str, port: int) -> str:
    """The deploy file with only its marked places replaced: the 2 images, and the address and
    the port of the cluster API. The proof uses the names of the Workspace that the file has.
    Raise ValueError if the file does not have the places."""
    places = (
        (NOOKKU_IMAGE, trusted, 2),
        (SHOP_IMAGE, entry, 1),
        ("cidr: 192.0.2.1/32", f"cidr: {host}/32", 1),
        ("the port of the API server.\n          port: 6443\n", None, 1),
    )
    for old, new, count in places:
        if text.count(old) != count:
            raise ValueError(f"the deploy file does not have {count} times: {old.strip()}")
        text = text.replace(old, new or old.replace("6443", str(port)))
    return text


def changed_lines(old: str, new: str) -> list[str]:
    """The new text of each line that differs. The 2 texts have the same number of lines."""
    pairs = zip(old.splitlines(), new.splitlines(), strict=True)
    return [after.strip() for before, after in pairs if before != after]


def clean(value: Any, hidden: Iterable[str]) -> Any:
    """The value with no secret, no personal path and no name of this computer."""
    if isinstance(value, dict):
        return {clean(k, hidden): clean(v, hidden) for k, v in value.items()}
    if isinstance(value, list):
        return [clean(item, hidden) for item in value]
    if isinstance(value, str):
        for text in sorted({text for text in hidden if text}, key=len, reverse=True):
            value = value.replace(text, "<hidden>")
    return value


def image_digest(text: str, name: str) -> str:
    """The digest of an image in the table of `ctr images ls`: name, type, digest, size."""
    for line in text.splitlines():
        found = re.search(r"sha256:[0-9a-f]{64}", line.partition(" ")[2])
        if line.split()[:1] == [name] and found is not None:
            return found.group()
    raise ProofError(f"the node does not have the image {name}")


def import_references(names: str) -> list[str]:
    """The references that `kind load` adds to an image: import-DATE@DIGEST, with the digest of the
    archive. With such a reference, the cluster gives it as the `imageID` of a container. An image
    from a registry does not have it."""
    return [name for name in names.split() if "/import-" in name and "@sha256:" in name]


def restricted_pod(
    name: str, namespace: str, labels: dict[str, str], image: str, command: list[str]
) -> dict[str, Any]:
    """A pod at the level restricted, with no right on the cluster API."""
    inner = {
        "allowPrivilegeEscalation": False,
        "capabilities": {"drop": ["ALL"]},
        "readOnlyRootFilesystem": True,
    }
    return {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": name, "namespace": namespace, "labels": labels},
        "spec": {
            "restartPolicy": "Never",
            "automountServiceAccountToken": False,
            "enableServiceLinks": False,
            "terminationGracePeriodSeconds": 1,
            "securityContext": {
                "runAsNonRoot": True,
                "runAsUser": 65534,
                "runAsGroup": 65534,
                "fsGroup": 65534,
                "seccompProfile": {"type": "RuntimeDefault"},
            },
            "containers": [
                {"name": "main", "image": image, "command": command, "securityContext": inner}
            ],
        },
    }


class Cluster:
    """A kind cluster with 2 nodes and its own kubeconfig. The default network of kind enforces a
    network policy since kind 0.24.0 (https://github.com/kubernetes-sigs/kind/releases/tag/v0.24.0),
    so the proof adds no network plugin. The probe with and without a policy measures it."""

    def __init__(self, name: str, folder: Path) -> None:
        self.name, self.worker = name, f"{name}-worker"
        self.config = folder / "kubeconfig"
        self.docker, self.kind, self.kubectl = tool("docker"), tool("kind"), tool("kubectl")

    def k(
        self, *args: str, data: bytes | None = None, timeout: float = 300, check: bool = True
    ) -> bytes:
        command = [self.kubectl, "--kubeconfig", str(self.config), *args]
        return run(command, data=data, timeout=timeout, check=check)

    def get(self, *args: str) -> Any:
        return json.loads(self.k("get", *args, "-o", "json"))

    def apply(self, value: Any) -> None:
        """Apply a YAML text, 1 object or a list of objects."""
        if isinstance(value, list):
            value = {"apiVersion": "v1", "kind": "List", "items": value}
        text = value if isinstance(value, str) else json.dumps(value)
        self.k("apply", "-f", "-", data=text.encode())

    def node(self, *args: str, check: bool = True) -> str:
        """Run a command on the worker node."""
        return run([self.docker, "exec", self.worker, *args], check=check).decode()

    def exists(self) -> bool:
        return self.name in run([self.kind, "get", "clusters"]).decode().split()

    def create(self) -> None:
        run(
            [
                *(self.kind, "create", "cluster", "--name", self.name, "--image", NODE_IMAGE),
                *("--kubeconfig", str(self.config), "--wait", "180s", "--config", "-"),
            ],
            data=KIND_CONFIG.encode(),
            timeout=600,
        )

    def processes(self, container: str) -> int:
        """The number of processes of a container, from the cgroups of the node."""
        script = 'grep -l -- "$1" /proc/[0-9]*/cgroup 2>/dev/null | wc -l'
        return int(self.node("sh", "-c", script, "sh", container))

    def shim(self, container: str) -> int:
        """The parent of process 1 of a container: the containerd shim of its pod."""
        info = json.loads(self.node("crictl", "inspect", container))["info"]
        stat = self.node("cat", f"/proc/{int(info['pid'])}/stat")
        parent = int(stat.rpartition(")")[2].split()[1])
        name = self.node("cat", f"/proc/{parent}/comm").strip()
        if not name.startswith("containerd-shim"):
            raise ProofError(f"the parent of process 1 is {name}")
        return parent


class Images:
    """The 2 images of the proof. `docker build` makes them, and `kind load` puts them on the
    worker node. A pod needs an image with a digest, and `kind load` gives a tag only. Thus the
    proof adds the reference NAME@DIGEST to the image on the node. This needs no registry, and no
    node pulls an image: the default pull policy of a digest is IfNotPresent."""

    def __init__(self, cluster: Cluster, tag: str) -> None:
        self.cluster = cluster
        self.tags = {kind: f"nookku-entry-pod-{kind}:{tag}" for kind in ("trusted", "entry")}
        self.refs: dict[str, str] = {}

    def build(self, folder: Path) -> None:
        proof = folder / "proof"
        shutil.copytree(SHOP, proof / "shop", ignore=shutil.ignore_patterns("README.md"))
        for name in ("net.py", "clerk.py", "first.py", "inside.py"):
            shutil.copy(HERE / name, proof / name)
        run([tool("uv"), "build", "--wheel", "-q", "--out-dir", str(folder), str(ROOT)])
        for path in (folder, *folder.rglob("*")):
            path.chmod(0o755 if path.is_dir() else 0o644)
        for kind, text in (("trusted", TRUSTED_FILE), ("entry", ENTRY_FILE)):
            file = folder / f"{kind}.Dockerfile"
            file.write_text(text)
            # One manifest with no attestation, so that the digest on the node is the image.
            options = ["--network=none", "--provenance=false", "--sbom=false", "-q"]
            run(
                [
                    *(self.cluster.docker, "build", *options, "-t", self.tags[kind]),
                    *("-f", str(file), str(folder)),
                ],
                timeout=600,
            )

    def load(self) -> None:
        c = self.cluster
        for kind, tag in self.tags.items():
            run(
                [c.kind, "load", "docker-image", tag, "--name", c.name, "--nodes", c.worker],
                timeout=600,
            )
            full = f"docker.io/library/{tag}"
            digest = image_digest(c.node("ctr", "-n", "k8s.io", "images", "ls"), full)
            ref = f"{full.rpartition(':')[0]}@{digest}"
            c.node("ctr", "-n", "k8s.io", "images", "tag", full, ref)
            # The kubelet sees the new reference after an event of containerd.
            wait(f"the image {ref}", lambda ref=ref: c.node("crictl", "inspecti", "-q", ref), 30)
            self.refs[kind] = ref
        added = import_references(c.node("ctr", "-n", "k8s.io", "images", "ls", "-q"))
        for name in added:
            c.node("ctr", "-n", "k8s.io", "images", "rm", name)
        # The kubelet gives the references of the CRI, which sees the removal after an event.
        wait("the removal", lambda: "/import-" not in c.node("crictl", "images", "--digests"), 30)

    def sizes(self) -> dict[str, int]:
        """The bytes of each image that the proof uses, as Docker gives them."""
        names = {"node": NODE_IMAGE.replace(":v1.37.0", ""), "base": BASE_IMAGE, **self.tags}
        inspect = [self.cluster.docker, "image", "inspect", "--format", "{{.Size}}"]
        return {kind: int(run([*inspect, name])) for kind, name in names.items()}


def wait(what: str, act: Callable[[], Any], limit: float, pause: float = 0.5) -> Any:
    """Call `act` until it gives a true value. An error of a step is not a value."""
    end = time.monotonic() + limit
    reason = ""
    while True:
        try:
            found = act()
            if found:
                return found
        except (ProofError, ValueError, KeyError, IndexError) as error:
            reason = f": {error}"
        if time.monotonic() >= end:
            raise ProofError(f"{what} did not come in {limit:g} seconds{reason}")
        time.sleep(pause)


class Usage(threading.Thread):
    """Measure the disk and the memory of the cluster until the stop. `docker` is the space of
    the images, the containers, the volumes and the build cache that Docker reports."""

    def __init__(self, docker: str, nodes: Iterable[str]) -> None:
        super().__init__(daemon=True)
        self.docker, self.nodes = docker, set(nodes)
        self.start_docker, self.start_free = self.docker_bytes(), free_bytes()
        self.most_docker, self.least_free, self.most_memory = 0, self.start_free, 0
        self.low = False
        self._end = threading.Event()

    def docker_bytes(self) -> dict[str, int]:
        text = run([self.docker, "system", "df", "--format", "{{json .}}"]).decode()
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        return {row["Type"]: size(row["Size"]) for row in rows}

    def memory_bytes(self) -> int:
        args = [self.docker, "stats", "--no-stream", "--format", "{{.Name}} {{.MemUsage}}"]
        rows = [line.split(maxsplit=1) for line in run(args).decode().splitlines()]
        return sum(size(use.split("/")[0]) for name, use in rows if name in self.nodes)

    def sample(self) -> None:
        added = sum(self.docker_bytes().values()) - sum(self.start_docker.values())
        self.most_docker = max(self.most_docker, added)
        self.most_memory = max(self.most_memory, self.memory_bytes())
        self.least_free = min(self.least_free, free_bytes())
        self.low = self.low or self.least_free < FREE

    def run(self) -> None:
        while not self._end.wait(10):
            try:
                self.sample()
            except (ProofError, ValueError):
                continue  # A container can end during the sample. The next sample comes.

    def finish(self) -> dict[str, Any]:
        self._end.set()
        self.join(timeout=60)
        return {
            "method": "docker system df, docker stats and the free space of the data volume, "
            "each 10 seconds",
            "most_docker_bytes_added": self.most_docker,
            "most_memory_bytes_of_the_nodes": self.most_memory,
            "most_host_bytes_added": self.start_free - self.least_free,
        }


class Added:
    """The things that the proof added to this computer. `remove` deletes them and nothing
    else. It never prunes."""

    def __init__(self, cluster: Cluster, images: Images) -> None:
        self.cluster, self.images = cluster, images
        self.started = False
        self.volumes: list[str] = []
        self.network = not self._has("network", "kind")

    def _docker(self, *args: str, check: bool = False) -> bytes:
        return run([self.cluster.docker, *args], check=check, timeout=300)

    def _has(self, kind: str, name: str) -> bool:
        """True if Docker has the object. An error of Docker itself is not an answer."""
        args = [self.cluster.docker, kind, "inspect", name]
        p = subprocess.run(args, capture_output=True, text=True, timeout=60)
        text = p.stderr.lower()
        if p.returncode != 0 and "no such" not in text and "not found" not in text:
            raise ProofError(f"docker {kind} inspect failed: {p.stderr.strip()[-300:]}")
        return p.returncode == 0

    def note_volumes(self) -> None:
        """Keep the names of the volumes of the 2 nodes."""
        for node in (f"{self.cluster.name}-control-plane", self.cluster.worker):
            mounts = json.loads(self._docker("inspect", "--format", "{{json .Mounts}}", node))
            self.volumes += [m["Name"] for m in mounts if m.get("Type") == "volume"]

    def _remove_object(self, kind: str, name: str) -> None:
        if self._has(kind, name):
            self._docker(kind, "rm", name)
        if self._has(kind, name):
            raise ProofError(f"the {kind} {name} stays")

    def _remove_cluster(self) -> None:
        c = self.cluster
        run([c.kind, "delete", "cluster", "--name", c.name, "--kubeconfig", str(c.config)])
        if c.exists():
            raise ProofError(f"the cluster {c.name} stays")

    def remove(self) -> list[str]:
        """Delete each thing, also if the delete of another one fails. Give the reasons of the
        things that stay."""
        steps: list[Callable[[], None]] = [self._remove_cluster] if self.started else []
        objects = [("image", tag) for tag in self.images.tags.values()]
        objects += [("volume", volume) for volume in self.volumes]
        # Docker refuses the removal of the network if another cluster uses it.
        objects += [("network", "kind")] if self.network else []
        steps += [lambda item=item: self._remove_object(*item) for item in objects]
        left = []
        for step in steps:
            try:
                step()
            except ProofError as error:
                left.append(str(error))
        return left


def new_token() -> str:
    return secrets.token_urlsafe(32)


def new_tag() -> str:
    return secrets.token_hex(4)


def hidden(*more: str) -> list[str]:
    """The texts that no result file can have."""
    name = os.uname().nodename
    return [str(Path.home()), str(ROOT), name, name.removesuffix(".local"), *more]


def commit() -> dict[str, Any]:
    git = [tool("git"), "-C", str(ROOT)]
    dirty = run([*git, "status", "--porcelain", "--untracked-files=no"]).strip() != b""
    return {"commit": run([*git, "rev-parse", "HEAD"]).decode().strip(), "changed": dirty}
