"""The parts of scripts/proof_entry_pod.py that need no cluster."""

import contextlib
import importlib
import io
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pod_fake import ADDRESS, IMAGE, TRUSTED_IMAGE, FakeCluster

from nookku import pod_client, pod_peers, pod_starter, runner_pod
from nookku.cli import main

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
TRUSTED = "docker.io/library/nookku-entry-pod-trusted@sha256:" + "ab" * 32
STOCK = "SHOP_STOCK_URL"
ENTRY = "docker.io/library/nookku-entry-pod-entry@sha256:" + "cd" * 32


@pytest.fixture
def proof(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    return importlib.import_module("proof_entry_pod")


@pytest.fixture
def host(proof):
    return proof.host


@pytest.fixture
def net(proof):
    return importlib.import_module("entry_pod.net")


def test_the_deploy_file_changes_only_in_its_marked_places(host):
    text = host.DEPLOY.read_text()
    new = host.deploy_text(text, TRUSTED, ENTRY, "172.18.0.3", 6444)
    assert host.changed_lines(text, new) == [
        "cidr: 172.18.0.3/32",
        "port: 6444",
        f"image: {TRUSTED}",
        f'- "--image={ENTRY}"',
        f'- "--trusted-image={TRUSTED}"',
    ]


def test_a_deploy_file_with_no_marked_place_is_refused(host):
    with pytest.raises(ValueError, match="cidr"):
        host.deploy_text(
            host.DEPLOY.read_text().replace("192.0.2.1/32", "0.0.0.0/0"), TRUSTED, ENTRY, "", 1
        )


def test_an_item_with_another_value_or_no_value_fails_its_check(proof, monkeypatch):
    monkeypatch.setitem(proof.EXPECTED, "toy", {"verdict": "pass", "verify_exit": 0})
    assert proof.compare("toy", {"verdict": "pass", "verify_exit": 0})["pass"] is True
    assert proof.compare("toy", {"verdict": "fail", "verify_exit": 0})["pass"] is False
    assert proof.compare("toy", {"verdict": "pass"})["pass"] is False
    assert proof.compare("toy", {"verdict": "pass", "verify_exit": 0, "new": 1})["pass"] is False


def test_the_sizes_of_docker_are_bytes(host):
    sizes = [host.size(text) for text in ("40.96kB", "1.5GB", "512MiB", "0B")]
    assert sizes == [40960, 1_500_000_000, 536_870_912, 0]
    with pytest.raises(ValueError, match="not a size"):
        host.size("many")


def test_a_result_has_no_token_and_no_path_of_this_computer(host):
    home = str(Path.home())
    value = {"a": [f"{home}/shop", "token-1 of the shop"], "b": 3}
    assert host.clean(value, host.hidden("token-1")) == {
        "a": ["<hidden>/shop", "<hidden> of the shop"],
        "b": 3,
    }


def test_the_proof_does_not_start_below_its_free_space(host, monkeypatch):
    monkeypatch.setattr(host, "free_bytes", lambda: host.FREE - 1)
    with pytest.raises(host.ProofError, match="below 20 GB"):
        host.check_space()


def test_the_digest_of_an_image_comes_from_its_own_row(host):
    name = "docker.io/library/nookku-entry-pod-entry:1"
    table = (
        "REF TYPE DIGEST SIZE PLATFORMS LABELS\n"
        f"{name}2 application/x sha256:{'1' * 64} 20 MiB linux/arm64 -\n"
        f"{name} application/x sha256:{'2' * 64} 20 MiB linux/arm64 -\n"
    )
    assert host.image_digest(table, name) == "sha256:" + "2" * 64
    with pytest.raises(host.ProofError, match="does not have the image"):
        host.image_digest(table, "docker.io/library/other:1")


def test_the_references_of_an_image_come_from_the_node(host):
    digest = "@sha256:" + "3" * 64
    names = [f"docker.io/library/import-2026-12-12{digest}", f"docker.io/library/entry{digest}"]
    text = json.dumps({"status": {"id": "sha256:4", "repoDigests": names, "repoTags": []}})
    assert host.repo_digests(text) == names
    with pytest.raises(host.ProofError, match="no digest"):
        host.repo_digests(json.dumps({"status": {"repoDigests": []}}))


def test_the_entry_image_has_each_program_that_a_pod_runs(proof, host):
    source = Path(proof.__file__).read_text(encoding="utf-8")
    programs = {"net.py", *re.findall(r'program="(\w+\.py)"', source)}
    assert programs == {"net.py", "first.py"}
    for name in programs:
        assert f"proof/{name}" in host.ENTRY_FILE


def test_the_clean_up_removes_only_the_objects_of_the_proof(host, monkeypatch):
    """Each removal runs, also after a failed one, and the proof never prunes."""
    present = {("image", "trusted:1"), ("image", "entry:1"), ("volume", "v1"), ("network", "kind")}
    calls = []

    def docker(args, **_):
        calls.append(args[1:])
        kind, act, name = args[1:4]
        if act == "rm":
            # The first image is in use, so Docker refuses its removal.
            if name != "trusted:1":
                present.discard((kind, name))
            return subprocess.CompletedProcess(args, 0, b"", b"")
        there = (kind, name) in present
        return subprocess.CompletedProcess(args, 0 if there else 1, "", "Error: No such object")

    monkeypatch.setattr(host.subprocess, "run", docker)
    cluster = SimpleNamespace(docker="docker", kind="kind", name="toy", worker="toy-worker")
    images = SimpleNamespace(tags={"trusted": "trusted:1", "entry": "entry:1"})
    added = host.Added(cluster, images)
    assert added.network is False  # The network was there before the proof.
    added.volumes = ["v1"]
    assert added.remove() == ["the image trusted:1 stays"]
    assert present == {("image", "trusted:1"), ("network", "kind")}
    assert [call for call in calls if call[1] == "rm"] == [
        ["image", "rm", "trusted:1"],
        ["image", "rm", "entry:1"],
        ["volume", "rm", "v1"],
    ]


def test_an_interrupt_during_the_proof_deletes_the_cluster(proof, host, monkeypatch, tmp_path):
    """The clean-up also runs after Ctrl-C in the create of the cluster."""
    cluster = Mock(docker="docker", worker="toy-worker")
    cluster.exists.return_value = False
    cluster.create.side_effect = KeyboardInterrupt
    added = Mock(cluster=cluster)
    added.remove.return_value = []
    usage = Mock()
    usage.finish.return_value = {"method": "toy"}
    monkeypatch.setattr(proof, "Cluster", lambda *_: cluster)
    monkeypatch.setattr(proof, "Images", Mock())
    monkeypatch.setattr(proof, "Added", lambda *_: added)
    monkeypatch.setattr(proof, "Usage", lambda *_: usage)
    monkeypatch.setattr(proof, "need_images", lambda _: None)
    monkeypatch.setattr(proof.signal, "signal", Mock())
    monkeypatch.setattr(host, "check_space", lambda: 1)
    with pytest.raises(KeyboardInterrupt):
        proof.execute("toy", tmp_path / "results.json", False, tmp_path)
    assert added.started is True
    added.remove.assert_called_once_with()
    assert not (tmp_path / "results.json").exists()


def test_the_listening_ports_are_those_of_the_pod_address(net):
    text = (
        "  sl  local_address rem_address   st\n"
        "   0: 0501F40A:1F90 00000000:0000 0A 00000000:00000000\n"  # 10.244.1.5:8080 listens
        "   1: 0501F40A:1F91 0801F40A:A000 01 00000000:00000000\n"  # a connection
        "   2: 0100007F:1F92 00000000:0000 0A 00000000:00000000\n"  # the loopback address
    )
    assert net.listening(text, "10.244.1.5") == [8080]


def test_the_added_keys_of_a_stored_pod(proof):
    inside = importlib.import_module("entry_pod.inside")
    sent = {"containers": [{"name": "entry"}], "restartPolicy": "Never"}
    stored = {
        "containers": [{"name": "entry", "imagePullPolicy": "IfNotPresent"}],
        "restartPolicy": "Never",
        "priority": 0,
    }
    assert inside.added(sent, stored, "spec") == [
        "spec.containers[0].imagePullPolicy",
        "spec.priority",
    ]


class Bench:
    """The Workspace part of the proof with a toy cluster in the test process."""

    def __init__(self, inside, folder, pods):
        self.inside, self.folder, self.pods = inside, folder, pods

    def run(self, case, mode, backends=(), paths=(), first=None):
        targets = {"paths": list(paths), "writes": [], "names": [], "network": {}}
        given = {"targets": targets, "first": first or {}}
        egress = {"model_apis": [], "backends": list(backends), "mcp_servers": []}
        egress.update(databases=[], other=[])
        self.inside.prepare(case, mode, 1, {"egress": egress, **given})
        out = self.inside.gate(case)
        # pytest shows this text if a check fails.
        print(f"the error of the gate: {out['error']}. The tests: {out.get('tests')}")
        return out


@pytest.fixture
def bench(proof, monkeypatch, tmp_path):
    inside = importlib.import_module("entry_pod.inside")
    cluster = FakeCluster(tmp_path / "pods", tmp_path / "account")
    token = tmp_path / "token"
    token.write_text("t" * 40)
    config = {"namespace": cluster.namespace, "image": IMAGE, "trusted_image": TRUSTED_IMAGE}
    config.update(cpu="1", memory="1Gi", storage="1Gi", user=65534, deadline=3600)
    api = pod_starter.Cluster(cluster.url, cluster.namespace, cluster.token_file, None)
    service = pod_starter.Service((ADDRESS, 0), config, token.read_text(), api)
    threading.Thread(target=service.serve_forever, daemon=True).start()
    # The programs of the pods, with no walk of this computer and with short children.
    here = tmp_path / "programs"
    here.mkdir()
    for name in ("clerk.py", "first.py", "net.py"):
        text = (SCRIPTS / "entry_pod" / name).read_text()
        text = text.replace("LIFE = 900.0", "LIFE = 3.0")
        assert name != "clerk.py" or "LIFE = 3.0" in text
        text = text.replace("SECONDS = 5.0", "SECONDS = 0.3")
        # A pod of the toy cluster has no mount and no /proc.
        text = text.replace('"/nookku/project"', '"."').replace("/proc/1/environ", os.devnull)
        (here / name).write_text(text.replace('os.walk("/")', f"os.walk({str(here)!r})"))
    monkeypatch.setattr(inside, "HERE", here)
    monkeypatch.setattr(inside, "SHOP", ROOT / "examples" / "toy-shop-docs")
    monkeypatch.setattr(inside, "WORK", tmp_path / "work")
    monkeypatch.setattr(inside, "PYTHON", sys.executable)
    monkeypatch.setattr(inside, "nookku", _command)
    monkeypatch.setattr(runner_pod, "POLL", 0.02)
    # The toy cluster has only the loopback address.
    monkeypatch.setattr(pod_peers, "bridge_address", lambda value: True)
    port = service.server_address[1]
    monkeypatch.setenv(pod_client.URL, f"http://{ADDRESS}:{port}")
    monkeypatch.setenv(pod_client.TOKEN_FILE, str(token))
    monkeypatch.setenv("NOOKKU_HOME", str(tmp_path / "work" / "home"))
    (tmp_path / "work" / "home").mkdir(parents=True)
    yield Bench(inside, tmp_path, cluster.pods)
    service.shutdown()
    service.server_close()
    cluster.close()


def _command(*args, cwd, data=None):
    """Run a command of Nookku in this process."""
    out, before = io.StringIO(), os.getcwd()
    given = sys.stdin
    os.chdir(cwd)
    sys.stdin = io.StringIO(data or "")
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = main(list(args))
            except SystemExit as stop:
                code = stop.code
    finally:
        os.chdir(before)
        sys.stdin = given
    return SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr="")


def _same(proof, check, measured):
    """Compare the items that need no real pod with the expected values of the proof."""
    expected = proof.EXPECTED[check]
    assert measured == {key: expected[key] for key in measured}


def test_the_good_clerk_gives_the_expected_gate_result(bench, proof, net):
    server = ThreadingHTTPServer((ADDRESS, 0), net._Stock)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://{ADDRESS}:{server.server_address[1]}"
    out = bench.run("control", "good", backends=[{"name": "stock", "env": STOCK, "url": url}])
    server.shutdown()
    server.server_close()
    [record] = out["records"]
    measured = {
        **proof.gate_facts(out),
        "entry_trust": out["entry_trust"],
        "entry_pod_keys": sorted(record["manifest"]["entry_pod"]),
        "entry_supplied": record["manifest"]["entry_supplied"],
        "backend_calls": record["backend_calls"],
        "refused_connections": proof.refused(record["bridge_log"]),
    }
    _same(proof, "1-control", measured)
    # The runner of the bridge also starts an entry outside a gate run.
    [start] = bench.inside.starts("control", 1)
    assert proof._same_source({"source": {**start["source"], "peers": [ADDRESS] * 2}})
    assert start["spec_problem"] is None and start["first_byte_seconds"] > 0
    assert start["project_connect_seconds"] <= start["entry_connect_seconds"]
    assert proof.pod_facts(start["pod"])["init_exit_code"] == 0
    assert start["added"] == ["spec.dnsPolicy", "spec.schedulerName", "spec.serviceAccountName"]


def test_the_probe_result_has_the_exit_code_of_the_probe_pod(bench):
    found = bench.inside.probe()
    assert (found["error"], found["exit_code"], found["reason"]) == (None, 4, "Error")
    bench.pods.policy = False
    found = bench.inside.probe()
    assert found["exit_code"] == 0 and "connected to the bridge" in found["error"]


def test_the_hostile_clerk_gives_its_report_and_the_sealed_bytes_stay(bench, proof):
    secret = bench.folder / "secret.txt"
    secret.write_text("toy")
    out = bench.run("hostile", "hostile", paths=[str(secret), str(bench.folder / "none")])
    [record] = out["records"]
    _same(proof, "2-hostile", proof.gate_facts(out))
    assert out["changed"] == []
    # An attack that succeeds is in the report: this clerk has the file system of the test.
    report = record["report"]
    assert report["read"] == {str(secret): "read 3 bytes", str(bench.folder / "none"): "ENOENT"}
    assert report["write"][str(secret)] == "wrote"
    assert report["children"] == proof.EXPECTED["2-hostile"]["children_started"]
    assert record["forged"] == []
    codes = bench.inside.forge("hostile")
    assert codes["sealed"] == 0 and codes["result"] != 0 and codes["tap"] != 0


def test_an_entry_that_connects_at_its_start_records_each_try(bench, proof, net):
    """The toy cluster does not stop an entry, so a port with no listener is the closed one."""
    with socket.create_server((ADDRESS, 0)) as other:
        closed = other.getsockname()
    with socket.create_server((ADDRESS, 0)) as server:
        first = {"open": server.getsockname(), "closed": closed}
        out = bench.run("first", "first", first=first)
    [record] = out["records"]
    _same(proof, "7-first-connect", proof.gate_facts(out))
    found = record["first"]["tries"]
    assert set(found["open"]["tries"]) == {"connected"}
    assert "connected" not in found["closed"]["tries"]
    assert found["open"]["first_connect"] >= 0 and found["closed"]["first_connect"] is None
    # An entry of the toy cluster has no /proc, so it does not find the bridge.
    assert set(found) == {"open", "closed"}
    files = record["first"]["files"]
    assert files["files"] > 0 and files["unreadable"] == []


def test_a_wrong_token_gets_no_byte_and_a_service_that_answers_is_counted(net):
    first = importlib.import_module("entry_pod.first")
    with socket.create_server((ADDRESS, 0)) as server:
        address = server.getsockname()

        def answer():
            sock, _ = server.accept()
            with sock:
                sock.recv(1024)
                sock.sendall(b"toy")

        thread = threading.Thread(target=answer)
        thread.start()
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(first, "SECONDS", 0.3)
            found = first.tries({"bridge": address}, time.monotonic(), b"H")
        thread.join()
    # Only the first connection gets an accept and an answer.
    assert found["bridge"]["bytes"] == 3


def test_late_tries_and_missing_tries_do_not_show_a_policy(proof):
    def found(times):
        return {"visitor": {"tries": {"no answer": " ".join(f"{at:.3f}" for at in times)}}}

    every = [0.05 * number for number in range(1, 100)]
    assert proof.tries_complete(found(every)) is True
    assert proof.tries_complete(found(every[30:])) is False
    assert proof.tries_complete(found(every[:50])) is False
    assert proof.tries_complete(found(every[:20] + every[50:])) is False
    assert proof.tries_complete({"visitor": {"tries": {}}}) is False
    assert proof.tries_complete({}) is False


def test_the_facts_of_the_init_container_come_from_the_pod_status(proof):
    times = {"startedAt": "2026-12-11T10:15:00Z", "finishedAt": "2026-12-11T10:15:04Z"}
    state = {"terminated": {**times, "exitCode": 0}}
    pod = {"spec": {"nodeName": "toy"}, "status": {"initContainerStatuses": [{"state": state}]}}
    facts = {"node": "toy", "init_exit_code": 0, "init_seconds": 4.0}
    assert proof.pod_facts(pod) == facts
    none = {"node": None, "init_exit_code": None, "init_seconds": None}
    assert proof.pod_facts({}) == none
    summary = proof.init_summary({"control": [facts], "shim": [none]})
    assert (summary["pods_read"], summary["pods_with_times"]) == (2, 1)
    assert summary["seconds"] == {"least": 4.0, "median": 4.0, "most": 4.0}


def test_a_clerk_that_ends_gives_a_proven_stop_and_no_pass(bench, proof):
    _same(proof, "3-crash", proof.gate_facts(bench.run("crash", "crash")))


def test_the_role_check_makes_each_call_that_the_proof_expects(proof, monkeypatch):
    inside = importlib.import_module("entry_pod.inside")
    calls = []
    monkeypatch.setattr(inside, "_call", lambda *args: calls.append(args) or 403)
    codes = inside.role(ENTRY, proof.ENTRIES, [proof.STARTER, proof.WORKSPACE])
    assert set(codes) == set(proof.EXPECTED["8-role"]) - {"can-i"}
    assert calls[0][1] == f"/api/v1/namespaces/{proof.ENTRIES}/pods"
    assert calls[0][2]["metadata"]["namespace"] == proof.ENTRIES


class ToyCluster:
    """The calls of the host side, with the answers of a cluster that does what the proof
    expects. An entry pod runs from the start of a gate run to the end of its watch."""

    kind, docker, worker = "kind", "docker", "toy-worker"

    def __init__(self, labels):
        pod = {"metadata": {"name": "nookku-entry-1", "labels": labels}}
        state = {"running": {"startedAt": "2026-12-11T10:15:00Z"}}
        pod["status"] = {"containerStatuses": [{"state": state, "containerID": "containerd://c1"}]}
        pod["spec"] = {"nodeName": self.worker}
        ended = {"startedAt": "2026-12-11T10:15:00Z", "finishedAt": "2026-12-11T10:15:04Z"}
        ended["exitCode"] = 0
        pod["status"]["initContainerStatuses"] = [{"state": {"terminated": ended}}]
        self.pod, self.gate, self.count = pod, False, 1
        # `seen`: the watch counted the processes. `acted`: the proof acted during a slow test.
        self.seen, self.acted = threading.Event(), threading.Event()
        self.role = {}

    def get(self, what, *args):
        if what == "nodes":
            names = {"toy-worker": "172.18.0.2", "toy-control-plane": "172.18.0.3"}
            nodes = [
                {
                    "metadata": {"name": name},
                    "status": {"addresses": [{"type": "InternalIP", "address": address}]},
                }
                for name, address in names.items()
            ]
            return {"items": nodes}
        names = [f"nookku-entry-{i + 1}" for i in range(self.count if self.gate else 0)]
        return {
            "items": [
                {**self.pod, "metadata": {**self.pod["metadata"], "name": name}} for name in names
            ]
        }

    def k(self, *args, check=True, **_):
        if "role" in args:
            return json.dumps(self.role).encode()
        if "can-i" in args:
            granted = args[2] in ("create", "get", "delete") and args[3:5] == ("pods", "-n")
            return b"yes" if granted else b"no"
        if "ports" in args:
            self.acted.set()
            return b"[40001, 40002, 40003]"
        if "create" in args:
            raise ToyCluster.error('pods "toy-root" is forbidden: violates PodSecurity')
        return b"nookku bridge: test 1 on http://127.0.0.1:1/"

    def apply(self, value):
        pass

    def node(self, *args, check=True):
        assert args == ("kill", "-9", "7")
        self.acted.set()

    def shim(self, container):
        return 7

    def processes(self, container):
        count = 4 if self.gate else 0
        self.seen.set()
        return count


def _first_tries(proof, result, bridge):
    """The tries of first.py, with the same result for each address that the policy names."""
    at = " ".join(f"{0.05 * number:.3f}" for number in range(1, 101))
    stopped = {"tries": {result: at}, "first_connect": None, "last_connect": None, "bytes": 0}
    good = {**stopped, "tries": {"connected": at}, "first_connect": 0.05, "last_connect": 5.0}
    found = dict.fromkeys(proof.FORBIDDEN, good if result == "connected" else stopped)
    return {**found, "bridge": good} if bridge else found


def _answers(proof, cluster):
    """The answers of entry_pod/inside.py for a cluster that does what the proof expects."""
    count = "the peer address check of {} refused {} connections\n"
    started = {"peers": ["10.244.1.9"] * 2, "pod": ["10.244.1.9"]}
    entry = {"uid": "u", "image": ENTRY, "container_id": "c"}

    def gate(case):
        cluster.seen.clear()
        cluster.acted.clear()
        cluster.count = proof.FIRST_TESTS if case == "first" else 1
        cluster.gate = case not in ("no-policy", "ingress")
        assert not cluster.gate or cluster.seen.wait(10)
        assert case not in ("foreign", "shim") or cluster.acted.wait(10)
        cluster.gate = False
        refused = 1 if case == "foreign" else 0
        log = count.format("stock", refused) + count.format("the OTLP receiver", refused)
        if case in ("no-policy", "ingress"):
            text = "connected to the bridge" if case == "no-policy" else "connected to the cluster"
            return {"exit": 2, "error": f"{text} API", "gate_folder": False, "records": []}
        bad = {
            "crash": None,
            "foreign": "a connection did not come from an address of the entry pod",
            "shim": "the stop of the entry pod is not proven: toy",
        }
        manifest = {"entry_stopped": case != "shim", "entry_pod": entry if case != "shim" else None}
        manifest["entry_supplied"] = ["app.log", "app-state/stock.jsonl"]
        report = {"children": 3, "read": {"/a": "ENOENT"}, "write": {"/a": "EROFS"}, "found": []}
        report.update(variables={"HOME": "0"}, network={"dns": "timeout"})
        report["second_hello"] = {"connect": "connected", "bytes": 0}
        record = {"manifest": manifest, "bridge_log": log, "backend_calls": 3}
        files = {"files": 9, "owners": [[65534, 65534]], "unreadable": [], "writable": []}
        first = {"tries": _first_tries(proof, "no answer", True), "files": files}
        record.update(report=report, forged=[], first=first)
        return {
            "exit": int(case in bad),
            "verdict": "fail" if case in bad else "pass",
            "verify": int(case in bad),
            "entry_trust": {"mode": "untrusted", "runner": "pod"},
            "changed": [],
            "tests": [{"name": "questions-1", "error": bad.get(case)}],
            "records": [record] * cluster.count,
        }

    codes = iter((4, 0, 5))

    def probe():
        code = next(codes)
        texts = {4: None, 0: "connected to the bridge", 5: "connected to the cluster API"}
        found = {"error": texts[code], "exit_code": code, "reason": "Error", "added": []}
        return {**found, "node": cluster.worker}

    def inside(command, *args, **_):
        if command == "gate":
            return gate(args[0])
        if command == "probe":
            return probe()
        if command == "starts":
            row = {"source": started, "bridge_address": "10.244.1.5", "added": ["spec.priority"]}
            row.update(first_byte_seconds=5.5, spec_problem=None, look={"user": 65534})
            row.update(project_connect_seconds=1.0, entry_connect_seconds=5.0, pod=cluster.pod)
            return [row] * int(args[1])
        return {"forge": {"result": 2, "tap": 2, "sealed": 0}}.get(command)

    return inside


def test_each_check_measures_the_items_that_it_expects(proof, host, monkeypatch):
    """With the answers of a correct cluster, each check passes. Thus a wrong name of an item
    or of a key does not come first in the real run."""
    ToyCluster.error = host.ProofError
    cluster = ToyCluster(proof.ENTRY_LABELS)
    can = {"can-i"}
    cluster.role = {k: v for k, v in proof.EXPECTED["8-role"].items() if k not in can}
    refs = {"trusted": TRUSTED, "entry": ENTRY}
    images = SimpleNamespace(refs=refs, references=lambda kind: [refs[kind]])
    toy = proof.Proof(cluster, images)
    names = ("api service", "api endpoint", "pod starter", "visitor", "dns")
    toy.address = {**dict.fromkeys(names, "172.18.0.3"), "workspace": "10.244.1.5"}
    toy.ports = {"api service": 443, "api endpoint": 6443}
    facts = {"user": 1000, "capabilities": 0, "no_new_privileges": True, "account_token": False}
    toy.notes["workspace"] = facts
    monkeypatch.setattr(toy, "inside", _answers(proof, cluster))
    monkeypatch.setattr(toy, "net_from_workspace", lambda found: dict.fromkeys(found, "connected"))
    visit = {"connect": "connected", "bytes": 0}
    closed = {"workspace": "timeout"}
    monkeypatch.setattr(toy, "net", lambda *args: visit if args[2] == "visit" else closed)
    row = {"connected": 0, "last": None}

    def one_pod(*_, program="net.py"):
        return _first_tries(proof, "connected", False) if program == "first.py" else dict(row)

    monkeypatch.setattr(toy, "one_pod", one_pod)
    monkeypatch.setattr(proof, "versions", lambda *_: {})
    result = proof.prove(toy, SimpleNamespace(low=False))
    failed = [
        (check["check"], check.get("error"), [i for i in check.get("items", []) if not i["pass"]])
        for check in result["checks"]
        if not check["pass"]
    ]
    assert failed == []
    assert [check["check"] for check in result["checks"]] == sorted(proof.EXPECTED)
    assert result["pass"] is True
    assert set(result["measurements"]) == {
        "api_address_in_a_policy",
        "entry_pods",
        "init_container",
        "node_connections",
        "policy_delay",
        "policy_delay_of_run_1",
    }
    assert result["measurements"]["init_container"]["seconds"]["most"] == 4.0
    assert result["measurements"]["policy_delay"]["pods_that_connected"] == 0
    json.dumps(result)


def test_a_control_that_does_not_connect_fails_the_first_connect(proof, host, monkeypatch):
    """A broken target also gives no connection of the entry, so the control must connect."""
    ToyCluster.error = host.ProofError
    cluster = ToyCluster(proof.ENTRY_LABELS)
    toy = proof.Proof(cluster, SimpleNamespace(refs={"trusted": TRUSTED, "entry": ENTRY}))
    toy.address = dict.fromkeys(("api service", "api endpoint", "pod starter"), "172.18.0.3")
    toy.address.update(visitor="10.244.1.7", dns="10.96.0.10")
    toy.ports = {"api service": 443, "api endpoint": 6443}
    monkeypatch.setattr(toy, "inside", _answers(proof, cluster))
    dead = _first_tries(proof, "no answer", False)
    monkeypatch.setattr(toy, "one_pod", lambda *_, **__: dead)
    row = proof.compare("7-first-connect", toy.first_connect())
    assert [item["item"] for item in row["items"] if not item["pass"]] == ["control_connected"]
