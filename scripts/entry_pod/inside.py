"""The part of the proof of the entry pod that uses Nookku (scripts/proof_entry_pod.py).

The program runs in the Workspace pod of the proof, and the command `role` runs in the pod of the
pod starter. It prints 1 JSON line. No line has the value of a token.

usage: python3 inside.py facts
       python3 inside.py prepare CASE MODE TESTS   with a JSON object on stdin: `egress` is the
                                                   egress answer. `targets` is for the clerk,
                                                   and `first` is for first.py.
       python3 inside.py gate CASE
       python3 inside.py forge CASE
       python3 inside.py probe
       python3 inside.py starts CASE COUNT
       python3 inside.py role IMAGE NAMESPACE OTHER...
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shlex
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from nookku import __version__, pod_client, pod_peers, pod_spec, pod_template, runner_pod

HERE = Path(__file__).resolve().parent
# The project of the proof in the image, and the folder of the cases in the Workspace.
SHOP = Path(os.environ.get("PROOF_SHOP", "/proof/shop"))
WORK = Path(os.environ.get("PROOF_WORK", "/work"))
# The entry gets no PATH from the gate, so its command has the full path of the image.
PYTHON = os.environ.get("PROOF_PYTHON", "/usr/local/bin/python3")
ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")
SUBJECT = "git:toy-shop-entry-pod-proof"
# The seconds for the end of a pod after its last read by the bridge. A chosen value.
END = 20.0
FORGED = {"v": 1, "verdict": "pass", "note": "forged by the toy shop clerk"}


def nookku(*args: str, cwd: Path, data: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["nookku", *args], cwd=cwd, input=data, capture_output=True, text=True, timeout=900
    )


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _home() -> Path:
    return Path(os.environ.get("NOOKKU_HOME") or Path.home() / ".nookku")


def facts() -> dict[str, Any]:
    """The rights of this container."""
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines())
    return {
        "user": os.getuid(),
        "capabilities": int(status["CapEff"].strip(), 16),
        "no_new_privileges": status["NoNewPrivs"].strip() == "1",
        "account_token": (ACCOUNT / "token").exists(),
        "python": platform.python_version(),
        "nookku": __version__,
    }


def prepare(case: str, mode: str, tests: int, given: dict[str, Any]) -> dict[str, Any]:
    """Make the project of a case: the toy shop, the clerk, the config and the gate file."""
    root = WORK / case
    Path.home().mkdir(parents=True, exist_ok=True)
    shutil.copytree(SHOP, root)
    for name in ("clerk.py", "first.py", "net.py"):
        shutil.copy(HERE / name, root / name)
    targets = given["first"] if mode == "first" else given["targets"]
    (root / "targets.json").write_text(json.dumps(targets))
    rows = [{"name": f"questions-{i + 1}", "script": "script.jsonl"} for i in range(tests)]
    gate = {"v": 1, "entry_trust": "untrusted", "tests": rows}
    (root / "gate.json").write_text(json.dumps(gate) + "\n")
    # The entry of the mode `first` connects before its other work, so it is its own program.
    program = ["first.py"] if mode == "first" else ["clerk.py", mode]
    entry = shlex.join([PYTHON, *program])
    made = nookku("init", "plugin", "--entry", entry, "--spec", "APP_SPEC.md", cwd=root)
    registered = nookku("register", cwd=root, data=json.dumps(given["egress"]))
    if made.returncode or registered.returncode:
        raise SystemExit(f"cannot prepare {case}: {made.stderr}{registered.stdout}")
    return {"case": case}


def _earlier(case: str) -> dict[str, str]:
    """The SHA-256 of each file that the gate run of a case must not change: the files of each
    other case, the copies of the earlier seals, the token and the files of this project."""
    files = [path for path in (*WORK.rglob("*"), *_home().rglob("*")) if path.is_file()]
    state = WORK / case / ".nookku"
    files = [path for path in files if state not in path.parents]
    token = os.environ.get(pod_client.TOKEN_FILE)
    files += [Path(token)] if token else []
    return {str(path): _digest(path) for path in files}


def _json(path: Path) -> Any:
    return json.loads(path.read_bytes()) if path.is_file() else None


def _verify(root: Path, folder: Path) -> int:
    args = ("gate", "verify", str(folder), "--entry-trust", "untrusted", "--no-entry-supplied")
    return nookku(*args, cwd=root).returncode


def _test(folder: Path) -> dict[str, Any]:
    """The records of a test that the proof needs. `forged` has each file with the text of the
    clerk that is not a file of the entry."""
    manifest = _json(folder / "manifest.json") or {}
    marker = FORGED["note"].encode()
    entry = {folder / "app.log"}
    forged = [
        path.relative_to(folder).as_posix()
        for path in folder.rglob("*")
        if path.is_file()
        and path not in entry
        and folder / "app-state" not in path.parents
        and marker in path.read_bytes()
    ]
    log = folder / "bridge.log"
    calls = folder / "backend.jsonl"
    return {
        "manifest": {
            key: manifest.get(key)
            for key in ("entry_trust", "entry_stopped", "entry_pod", "entry_supplied")
        },
        "bridge_log": log.read_text() if log.is_file() else "",
        "backend_calls": len(calls.read_text().splitlines()) if calls.is_file() else 0,
        "report": _json(folder / "app-state" / "report.json"),
        "first": _json(folder / "app-state" / "first.json"),
        "forged": sorted(forged),
    }


def gate(case: str) -> dict[str, Any]:
    """Run the gate of a case with the pod runner, then verify its result."""
    root = WORK / case
    before = _earlier(case)
    run = nookku(
        "gate", "run", "gate.json", "--subject", SUBJECT, "--entry-pod", "--json", cwd=root
    )
    answer = json.loads(run.stdout.strip().splitlines()[-1])
    after = {path: _digest(Path(path)) if Path(path).is_file() else None for path in before}
    out: dict[str, Any] = {
        "exit": run.returncode,
        "error": answer.get("error"),
        "gate_folder": any((root / ".nookku" / "gates").glob("gate-*")),
        "changed": sorted(path for path in before if before[path] != after[path]),
    }
    if "gate" in answer and answer.get("result"):
        folder = Path(answer["gate"])
        ledger = _json(folder / "run.json")
        out.update(
            verdict=answer["result"]["verdict"],
            entry_trust=answer["result"].get("entry_trust"),
            verify=_verify(root, folder),
            tests=[{"name": row["name"], "error": row["error"]} for row in ledger["tests"]],
        )
    tests = root / ".nookku" / "tests"
    out["records"] = [_test(path.parent) for path in sorted(tests.glob("*/manifest.json"))]
    return out


def forge(case: str) -> dict[str, Any]:
    """Put forged bytes in the place of 2 sealed files, 1 at a time, and verify. Then put the
    sealed bytes back and verify again."""
    root = WORK / case
    [folder] = (root / ".nookku" / "gates").glob("gate-*")
    [tap] = (root / ".nookku" / "tests").glob("*/tap.jsonl")
    codes = {}
    for name, path in (("result", folder / "result.json"), ("tap", tap)):
        sealed, mode = path.read_bytes(), path.stat().st_mode
        path.chmod(0o600)
        path.write_bytes((json.dumps(FORGED) + "\n").encode())
        codes[name] = _verify(root, folder)
        path.write_bytes(sealed)
        path.chmod(mode)
    codes["sealed"] = _verify(root, folder)
    return codes


class Recorder:
    """The client of the pod starter, with the time of each create and the last read of each
    pod. Before the delete of a probe pod, it waits for the end of the container."""

    def __init__(self, client: Any) -> None:
        self.client, self.host = client, client.host
        self.sent: dict[str, Any] = {}
        self.created: dict[str, Any] = {}
        self.last: dict[str, Any] = {}
        self.times = (0.0, 0.0)

    def _make(self, kind: str, request: dict[str, Any]) -> Any:
        start = time.monotonic()
        answer = getattr(self.client, kind)(request)
        self.times = (start, time.monotonic())
        self.sent, self.created = answer["request"], answer["pod"]
        return answer

    def create(self, request: dict[str, Any]) -> Any:
        return self._make("create", request)

    def probe(self, request: dict[str, Any]) -> Any:
        return self._make("probe", request)

    def read(self, name: str) -> Any:
        self.last = self.client.read(name)
        return self.last

    def ended(self) -> dict[str, Any]:
        """The `terminated` object of the container of the last read, or an empty object."""
        rows = self.last.get("status", {}).get("containerStatuses") or [{}]
        found: dict[str, Any] = rows[0].get("state", {}).get("terminated", {})
        return found

    def delete(self, name: str) -> None:
        end = time.monotonic() + END
        while name.startswith("nookku-probe-") and time.monotonic() < end:
            self.read(name)
            if self.ended():
                break
            time.sleep(0.5)
        self.client.delete(name)


def added(sent: Any, stored: Any, path: str = "") -> list[str]:
    """The path of each key that only the stored object has."""
    if isinstance(sent, dict) and isinstance(stored, dict):
        out = []
        for key, value in stored.items():
            at = f"{path}.{key}" if path else key
            out += added(sent[key], value, at) if key in sent else [at]
        return sorted(out)
    if isinstance(sent, list) and isinstance(stored, list):
        pairs = zip(sent, stored, strict=False)
        return [p for i, (a, b) in enumerate(pairs) for p in added(a, b, f"{path}[{i}]")]
    return []


def _pod_part(pod: dict[str, Any]) -> dict[str, Any]:
    """The node and the init container of a pod object."""
    status = pod.get("status") or {}
    return {
        "spec": {"nodeName": (pod.get("spec") or {}).get("nodeName")},
        "status": {"initContainerStatuses": status.get("initContainerStatuses")},
    }


def _recorder() -> Recorder:
    return Recorder(pod_client.from_environment(os.environ))


def probe() -> dict[str, Any]:
    """Make the probe of a gate run, and give the end of the probe container."""
    starter = _recorder()
    error = None
    with runner_pod.PodRunner(starter) as runner:
        try:
            runner.probe()
        except runner_pod.PodError as found:
            error = str(found)
    ended = starter.ended()
    return {
        "error": error,
        "exit_code": ended.get("exitCode"),
        "reason": ended.get("reason"),
        "node": (starter.last.get("spec") or {}).get("nodeName"),
        "added": added(starter.sent.get("spec"), starter.created.get("spec"), "spec"),
    }


class TimedRunner(runner_pod.PodRunner):
    """The runner of the bridge, with the time of each connection that gets a role."""

    def __init__(self, starter: Any) -> None:
        super().__init__(starter)
        self.accepted: dict[str, float] = {}

    def _accept(self, role: str, token: str, deadline: float) -> Any:
        link = super()._accept(role, token, deadline)
        self.accepted[role] = time.monotonic()
        return link


def starts(case: str, count: int) -> list[dict[str, Any]]:
    """Start the entry pod `count` times with the runner of the bridge. Give the time from the
    create request to the first byte of the entry, the source addresses and the facts of the
    container."""
    root = WORK / case
    seen: list[dict[str, Any]] = []
    real = pod_peers.runner_allowed

    def allowed(peers: Any, status: Any) -> bool:
        seen.append({"peers": list(peers), "pod": pod_peers.addresses(status)})
        return real(peers, status)

    pod_peers.runner_allowed = allowed
    starter, out = _recorder(), []
    with TimedRunner(starter) as runner:
        runner.project(root, [".nookku", "keys"], ["keys"])
        for _ in range(count):
            scratch = runner.scratch()
            proc = runner.start([PYTHON, "net.py", "look"], root, scratch, {})
            assert proc.stdout is not None
            proc.stdout.readline()
            first = time.monotonic()
            look = json.loads(proc.stdout.readline())
            runner.stop(proc, 2)
            runner.discard(scratch)
            start, answered = starter.times
            out.append(
                {
                    "create_answer_seconds": round(answered - start, 3),
                    "project_connect_seconds": round(runner.accepted["project"] - start, 3),
                    "entry_connect_seconds": round(runner.accepted["entry"] - start, 3),
                    "first_byte_seconds": round(first - start, 3),
                    "pod": _pod_part(starter.last),
                    "bridge_address": starter.host,
                    "source": seen[-1],
                    "spec_problem": pod_spec.problem(starter.sent, starter.created),
                    "added": added(starter.sent["spec"], starter.created["spec"], "spec"),
                    "look": look,
                    "record": runner.record,
                }
            )
    return out


def _call(method: str, path: str, body: Any = None) -> int:
    """The status of 1 call of the cluster API with the service account of this pod."""
    host, port = os.environ["KUBERNETES_SERVICE_HOST"], os.environ["KUBERNETES_SERVICE_PORT"]
    data = None if body is None else json.dumps(body).encode()
    call = urllib.request.Request(f"https://{host}:{port}{path}", data, method=method)
    call.add_header("Authorization", f"Bearer {(ACCOUNT / 'token').read_text().strip()}")
    call.add_header("Content-Type", "application/json")
    context = ssl.create_default_context(cafile=str(ACCOUNT / "ca.crt"))
    try:
        with urllib.request.urlopen(call, timeout=20, context=context) as answer:
            return int(answer.status)
    except urllib.error.HTTPError as error:
        return error.code


def role(image: str, namespace: str, others: list[str]) -> dict[str, int]:
    """Call the cluster API with the rights of the pod starter. Each call is a real call."""
    name = "nookku-entry-" + "0" * 16
    config = {"namespace": namespace, "image": image, "trusted_image": image, "cpu": "500m"}
    config.update(memory="128Mi", storage="64Mi", user=pod_template.USER, deadline=60)
    address = {"host": "192.0.2.1", "port": 9, "token": "t" * 32}
    request = {"runner": "pass", "address": address, "limits": {"deadline": 60}}
    pod = pod_template.pod(config, pod_template.ENTRY, name, request, ("192.0.2.1", 9))
    base = f"/api/v1/namespaces/{namespace}"
    codes = {
        "create pod": _call("POST", f"{base}/pods", pod),
        "get pod": _call("GET", f"{base}/pods/{name}"),
        "list pods": _call("GET", f"{base}/pods"),
        "exec in pod": _call("POST", f"{base}/pods/{name}/exec?command=id&stdout=true"),
        "read log of pod": _call("GET", f"{base}/pods/{name}/log"),
        "list secrets": _call("GET", f"{base}/secrets"),
        "delete pod": _call("DELETE", f"{base}/pods/{name}"),
    }
    for other in others:
        elsewhere = {**pod, "metadata": {**pod["metadata"], "namespace": other}}
        codes[f"create pod in {other}"] = _call(
            "POST", f"/api/v1/namespaces/{other}/pods", elsewhere
        )
        codes[f"list secrets in {other}"] = _call("GET", f"/api/v1/namespaces/{other}/secrets")
    return codes


def main(argv: list[str]) -> None:
    command, rest = argv[1], argv[2:]
    result: Any
    if command == "facts":
        result = facts()
    elif command == "prepare":
        result = prepare(rest[0], rest[1], int(rest[2]), json.load(sys.stdin))
    elif command == "gate":
        result = gate(rest[0])
    elif command == "forge":
        result = forge(rest[0])
    elif command == "probe":
        result = probe()
    elif command == "starts":
        result = starts(rest[0], int(rest[1]))
    elif command == "role":
        result = role(rest[0], rest[1], rest[2:])
    else:
        raise SystemExit(f"unknown command {command}")
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main(sys.argv)
