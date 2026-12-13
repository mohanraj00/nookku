"""A gate run with the pod runner and a pod starter in the test process (SPEC.md section 7.15,
"A run with the pod runner"). The entry is a toy shop agent."""

from __future__ import annotations

import io
import json
import os
import socket
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from pod_fake import ADDRESS, IMAGE, NAMESPACE, TRUSTED_IMAGE, FakeCluster, FakeStarter

from nookku import (
    backend,
    discovery,
    entry_log,
    gate,
    gate_trust,
    otlp,
    pod_client,
    pod_copy,
    pod_init,
    pod_peers,
    pod_stop,
    runner_pod,
)
from nookku.cli import main
from nookku.pod_starter import Cluster, Service
from nookku.runner_account import AccountError

SUBJECT = "sha256:ab12cd34"
AGENT = """import json, os, sys
scratch = os.environ["NOOKKU_TEST_DIR"]
os.makedirs(os.path.join(scratch, "app-state"))
for line in sys.stdin:
    request = json.loads(line)
    with open(os.path.join(scratch, "app-state", "orders.jsonl"), "a") as out:
        out.write(json.dumps({"mode": os.environ.get("SHOP_MODE"), "cwd": os.getcwd()}) + "\\n")
    print("the toy shop got a message", file=sys.stderr, flush=True)
    print(json.dumps({"v": 1, "id": request["id"], "reply": "In stock."}), flush=True)
"""


class Shop:
    def __init__(self, top: Path) -> None:
        self.root = top / "shop"
        self.state = self.root / ".nookku"
        self.state.mkdir(parents=True)
        self.tests = self.state / "tests"
        (self.root / "shop.py").write_text(AGENT)
        (self.root / "keys").mkdir()
        (self.root / "keys" / "returns.json").write_text('{"refund": "30 days"}')
        (self.state / "policy.json").write_text(json.dumps({"answer_keys": ["keys"]}))
        self.configure()
        self.gates = top / "gates"
        self.gates.mkdir()
        self.file = self.gates / "gate.json"
        (self.gates / "shop.jsonl").write_text('{"said":"Is the mug in stock?"}\n')
        self.plan("stock", "mug")
        self.starter = FakeStarter(top / "pods")

    def configure(self, **fields: Any) -> None:
        entry = [sys.executable, "-I", "-S", "shop.py"]
        (self.state / "config.json").write_text(
            json.dumps({"entry": entry, "otel": False, **fields})
        )

    def plan(self, *names: str) -> None:
        tests = [{"name": name, "script": "shop.jsonl"} for name in names]
        self.file.write_text(json.dumps({"v": 1, "tests": tests, "entry_trust": "untrusted"}))

    def run(self) -> tuple[Path, dict[str, Any], dict[str, Any]]:
        """Run the gate. Return the gate folder, the ledger and the result."""
        folder, _ = gate.run(self.root, self.file, SUBJECT, pod=self.starter)
        ledger = json.loads((folder / "run.json").read_bytes())
        return folder, ledger, json.loads((folder / "result.json").read_bytes())

    def manifests(self, ledger: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            json.loads((self.tests / row["test"] / "manifest.json").read_bytes())
            for row in ledger["tests"]
            if row["test"] is not None
        ]

    def refuses(self, text: str) -> None:
        with pytest.raises(gate.GateError, match=text) as error:
            gate.run(self.root, self.file, SUBJECT, pod=self.starter)
        assert str(error.value).startswith("no test started: ")
        assert not gate.folder_of(self.root).exists()
        assert not self.tests.exists()
        assert self.starter.requests == []


@pytest.fixture
def shop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Shop]:
    monkeypatch.setattr(runner_pod, "POLL", 0.02)
    shop = Shop(tmp_path)
    yield shop
    shop.starter.close()


def test_a_gate_run_with_the_pod_runner_gives_a_result_that_verify_accepts(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    shop.configure(entry_env=["SHOP_MODE"])
    monkeypatch.setenv("SHOP_MODE", "toy")
    folder, ledger, result = shop.run()
    assert ledger["entry_trust"] == result["entry_trust"] == {"mode": "untrusted", "runner": "pod"}
    assert result["verdict"] == "pass", result
    assert [row["error"] for row in ledger["tests"]] == [None, None]
    pods = list(shop.starter.pods.values())
    assert len(pods) == 2 and all(pod.deleted for pod in pods)
    manifests = shop.manifests(ledger)
    for manifest, pod, row in zip(manifests, pods, ledger["tests"], strict=True):
        assert manifest["entry_trust"] == gate_trust.POD
        assert manifest["entry_stopped"] is True
        assert gate_trust.proven(manifest, gate_trust.POD)
        record = manifest["entry_pod"]
        assert set(record) == {"uid", "image", "container_id"}
        assert record["uid"] == pod.created["metadata"]["uid"]
        assert manifest["entry_supplied"] == ["app.log", "app-state/orders.jsonl"]
        assert manifest["entry_pid"] is None
        test = shop.tests / row["test"]
        assert (test / "app.log").read_text() == "the toy shop got a message\n"
        [order] = map(json.loads, (test / "app-state" / "orders.jsonl").read_text().splitlines())
        # The entry ran in the project copy of its pod, with the variable of entry_env.
        assert order == {"mode": "toy", "cwd": str((pod.folder / "project").resolve())}
        assert not (test / "entry-targets.json").exists()
        # The copy has no state folder and no answer key.
        assert sorted(path.name for path in (pod.folder / "project").iterdir()) == ["shop.py"]
    assert manifests[0]["entry_pod"]["uid"] != manifests[1]["entry_pod"]["uid"]
    args = ["gate", "verify", str(folder), "--root", str(shop.root), "--entry-trust", "untrusted"]
    assert main(args) == 0, capsys.readouterr().out
    capsys.readouterr()
    # A manifest with no record of the pod fails the check of the mode.
    path = shop.tests / ledger["tests"][0]["test"] / "manifest.json"
    path.write_text(json.dumps({k: v for k, v in manifests[0].items() if k != "entry_pod"}))
    assert main(args) == 2


def _not_stop_code(pod: dict[str, Any]) -> None:
    state = pod["status"]["containerStatuses"][0]["state"]
    if "terminated" in state:
        state["terminated"]["exitCode"] = 137


def test_a_stop_that_is_not_proven_fails_the_test_and_starts_no_later_test(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner_pod, "STOP_LIMIT", 0.3)
    shop.starter.change = _not_stop_code
    folder, ledger, result = shop.run()
    assert result["verdict"] != "pass"
    first, second = ledger["tests"]
    assert pod_stop.NOT_STOP_EXIT in first["error"]
    assert second["test"] is None and second["error"] == "the gate stopped after stock"
    assert len(shop.starter.pods) == 1
    [manifest] = [json.loads(path.read_bytes()) for path in shop.tests.glob("*/manifest.json")]
    assert manifest["entry_stopped"] is False
    assert "entry_pod" not in manifest
    args = ["gate", "verify", str(folder), "--root", str(shop.root), "--entry-trust", "untrusted"]
    assert main(args) != 0
    capsys.readouterr()


def test_a_pod_that_is_not_the_pod_of_the_request_fails_the_run(shop: Shop) -> None:
    def other_image(pod: dict[str, Any]) -> None:
        pod["spec"]["containers"][0]["image"] = "registry.example/other-shop:1"

    shop.starter.admit = other_image
    _, ledger, result = shop.run()
    assert result["verdict"] != "pass"
    first, second = ledger["tests"]
    assert "the entry pod is not the pod of the request: " in first["error"]
    assert "spec.containers[0].image" in first["error"]
    assert second["test"] is None
    assert [pod.deleted for pod in shop.starter.pods.values()] == [True]
    assert all(
        pod.entry is None or pod.entry.poll() is not None for pod in shop.starter.pods.values()
    )


def test_files_of_the_entry_that_break_a_rule_fail_the_test_and_start_no_later_test(
    shop: Shop,
) -> None:
    mark = "def files(link: Link, scratch: str) -> None:\n"
    header = json.dumps({"type": "file", "name": "seal.json", "size": 1}).encode() + b"\nx"
    body = f"    link.write({header!r})\n    link.send(b'f')\n    return\n"
    shop.starter.text = lambda text: text.replace(mark, mark + body, 1)
    _, ledger, result = shop.run()
    assert result["verdict"] != "pass"
    first, second = ledger["tests"]
    assert "invalid entry file stream" in first["error"]
    assert second["test"] is None
    [manifest] = [json.loads(path.read_bytes()) for path in shop.tests.glob("*/manifest.json")]
    # The stop of the pod is proven, and no file of the entry is in the test folder.
    assert manifest["entry_stopped"] is True and manifest["entry_supplied"] == []
    assert gate_trust.pod_record(manifest["entry_pod"])


def test_a_stdio_mcp_server_is_refused_before_the_first_test(shop: Shop) -> None:
    server = {
        "name": "stock",
        "transport": "stdio",
        "env": "SHOP_STOCK_MCP",
        "command": [sys.executable, "stock.py"],
        "url": None,
    }
    discovery.register(shop.root, discovery.make(mcp_servers=[server]))
    shop.refuses("the pod runner cannot run the stdio MCP server stock")


EGRESS_AGENT = """import json, os, sys, urllib.error, urllib.request
scratch = os.environ["NOOKKU_TEST_DIR"]
os.makedirs(os.path.join(scratch, "app-state"))
for line in sys.stdin:
    request = json.loads(line)
    url = os.environ["SHOP_STOCK_URL"] + "/stock/mug"
    seen = {"stock": urllib.request.urlopen(url, timeout=10).read().decode(), "otlp": []}
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if endpoint:
        name, _, token = os.environ["OTEL_EXPORTER_OTLP_HEADERS"].partition("=")
        for headers in ({}, {name: token}):
            headers["Content-Type"] = "application/json"
            body = b'{"resourceSpans": []}'
            call = urllib.request.Request(endpoint + "/v1/traces", body, headers)
            try:
                seen["otlp"].append(urllib.request.urlopen(call, timeout=10).status)
            except urllib.error.HTTPError as error:
                seen["otlp"].append(error.code)
    with open(os.path.join(scratch, "app-state", "seen.json"), "w") as out:
        json.dump(seen, out)
    print(json.dumps({"v": 1, "id": request["id"], "reply": "In stock."}), flush=True)
"""


class _Stock(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = b'{"mug": 3}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture
def stock() -> Iterator[str]:
    server = ThreadingHTTPServer((ADDRESS, 0), _Stock)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://{ADDRESS}:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_the_entry_of_a_pod_calls_a_backend_and_the_receiver_on_the_pod_address(
    shop: Shop, stock: str, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, int]] = []
    real = runner_pod.PodRunner.listen.fget
    assert real is not None

    def listen(self: runner_pod.PodRunner) -> Any:
        found = real(self)
        seen.append((found.host, id(found.peers)))
        return found

    monkeypatch.setattr(runner_pod.PodRunner, "listen", property(listen))
    (shop.root / "shop.py").write_text(EGRESS_AGENT)
    shop.configure(otel=True)
    test_row = {"name": "stock", "script": "shop.jsonl", "limits": {"backend_error": 0}}
    shop.file.write_text(json.dumps({"v": 1, "tests": [test_row], "entry_trust": "untrusted"}))
    backends = [{"name": "stock", "env": "SHOP_STOCK_URL", "url": stock}]
    discovery.register(shop.root, discovery.make(backends=backends))
    folder, ledger, result = shop.run()
    [row] = ledger["tests"]
    test = shop.tests / row["test"]
    state = json.loads((test / "app-state" / "seen.json").read_text())
    # The receiver refuses a request with no token of the test, and accepts one with the token.
    assert state == {"stock": '{"mug": 3}', "otlp": [401, 200]}
    [call] = map(json.loads, (test / "backend.jsonl").read_text().splitlines())
    assert (call["backend"], call["status"]) == ("stock", 200)
    [manifest] = shop.manifests(ledger)
    assert manifest["entry_stopped"] is True
    assert manifest["egress"]["proxies"]["stock"].startswith(f"http://{shop.starter.host}:")
    assert manifest["egress"]["receiver"].startswith(f"http://{shop.starter.host}:")
    # The proxy and the receiver of the test had the guard of the pod runner.
    assert seen and {host for host, _ in seen} == {shop.starter.host}
    assert len({guard for _, guard in seen}) == 1
    # A test of the pod runner has no target proof (SPEC.md section 7.15).
    assert not (test / "entry-targets.json").exists()
    # Thus its check of the backend rows is entry-supplied, and the gate result is valid.
    assert [row["entry_supplied"] for row in result["tests"]] == [["backend_error"]]
    args = ["gate", "verify", str(folder), "--root", str(shop.root), "--entry-trust", "untrusted"]
    assert main(args) == 0, capsys.readouterr().out
    capsys.readouterr()
    assert "x-nookku-token" not in (test / "bridge.log").read_text()
    assert otlp.TOKEN_HEADER not in json.dumps(manifest)


def _egress(shop: Shop, stock: str, *names: str, **config: Any) -> None:
    """A toy shop with the backend stock and a limit of 0 backend errors for each test."""
    (shop.root / "shop.py").write_text(EGRESS_AGENT)
    shop.configure(**config)
    limits = {"backend_error": 0}
    tests = [{"name": name, "script": "shop.jsonl", "limits": limits} for name in names]
    shop.file.write_text(json.dumps({"v": 1, "tests": tests, "entry_trust": "untrusted"}))
    backends = [{"name": "stock", "env": "SHOP_STOCK_URL", "url": stock}]
    discovery.register(shop.root, discovery.make(backends=backends))


def test_a_network_that_changes_the_source_address_never_gives_a_pass(
    shop: Shop, stock: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The proxy refuses each call of the entry, so no record of a backend call comes. The limit
    of 0 backend errors is then not a proof."""

    def other(pod: dict[str, Any]) -> None:
        pod["status"].update(podIP="10.244.1.7", podIPs=[{"ip": "10.244.1.7"}])

    monkeypatch.setattr(runner_pod, "STOP_LIMIT", 0.3)
    _egress(shop, stock, "stock", "mug")
    shop.starter.change = other
    _, ledger, result = shop.run()
    assert result["verdict"] != "pass"
    first, second = ledger["tests"]
    assert "did not come from an address of the entry pod" in first["error"]
    assert second["error"] == "the gate stopped after stock" and len(shop.starter.pods) == 1


@pytest.mark.parametrize("otel", [False, True], ids=["proxy", "receiver"])
def test_a_refused_connection_during_a_test_fails_the_test(
    otel: bool, shop: Shop, stock: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another pod connects to a proxy or to the receiver while the test runs."""
    _egress(shop, stock, "stock", "mug", otel=otel)
    kind = otlp.Receiver if otel else backend.Proxy
    real, seen = kind.verify_request, []

    def verify(self: Any, request: Any, address: Any) -> bool:
        seen.append(address)
        # The first connection has the address of another pod.
        return real(self, request, ("10.244.1.8", 40001) if len(seen) == 1 else address)

    def call(address: dict[str, Any]) -> None:
        if not seen:
            [log] = shop.tests.glob("*/bridge.log")
            mark = "OTLP receiver on http://" if otel else "backend stock: SHOP_STOCK_URL=http://"
            port = int(log.read_text().split(mark, 1)[1].split()[0].rsplit(":", 1)[1])
            with socket.create_connection((ADDRESS, port), timeout=10) as sock:
                assert sock.recv(1) == b""

    monkeypatch.setattr(kind, "verify_request", verify)
    shop.starter.before = call
    _, ledger, result = shop.run()
    assert result["verdict"] != "pass"
    first, second = ledger["tests"]
    name = "the OTLP receiver" if otel else "stock"
    assert first["error"] == (
        "a connection did not come from an address of the entry pod, so a record of the test can "
        f"miss a call: {name}"
    )
    assert second["error"] == "the gate stopped after stock"
    [log] = shop.tests.glob("*/bridge.log")
    text = log.read_text()
    assert f"the peer address check of {name} refused 1 connections" in text
    assert otel is ("the peer address check of stock refused 0 connections" in text)
    [manifest] = [json.loads(path.read_bytes()) for path in shop.tests.glob("*/manifest.json")]
    assert manifest["entry_stopped"] is True and manifest["ended"] is not None


def test_the_variables_of_one_signal_do_not_go_to_the_entry(
    shop: Shop, stock: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An SDK prefers them to the address and the token of the receiver."""
    signals = [
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
        "OTEL_EXPORTER_OTLP_TRACES_HEADERS",
        "OTEL_EXPORTER_OTLP_LOGS_HEADERS",
        "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT",
    ]
    other = ["OTEL_EXPORTER_OTLP_TIMEOUT", "OTEL_EXPORTER_OTLP_HEADERS"]
    assert otlp.signal_variables([*signals, *other, "SHOP_MODE"]) == sorted(signals)
    for name in [*signals, *other]:
        monkeypatch.setenv(name, "toy-shop-value")
    _egress(shop, stock, "stock", otel=True, entry_env=[*signals, *other])
    agent = EGRESS_AGENT.replace('"otlp": []}', '"otlp": [], "env": dict(os.environ)}')
    (shop.root / "shop.py").write_text(agent)
    _, ledger, result = shop.run()
    assert result["verdict"] == "pass", ledger
    test = shop.tests / ledger["tests"][0]["test"]
    seen = json.loads((test / "app-state" / "seen.json").read_text())
    assert seen["otlp"] == [401, 200]
    assert not set(signals) & set(seen["env"])
    assert seen["env"]["OTEL_EXPORTER_OTLP_TIMEOUT"] == "toy-shop-value"
    assert seen["env"]["OTEL_EXPORTER_OTLP_HEADERS"] != "toy-shop-value"
    log = (test / "bridge.log").read_text()
    assert all(f"removed the variable {name} of entry_env" in log for name in signals)
    assert "toy-shop-value" not in log


def test_a_variable_of_entry_env_that_is_not_set_is_refused_before_the_probe(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SHOP_MODE", raising=False)
    shop.configure(entry_env=["SHOP_MODE"])
    shop.refuses("the variable SHOP_MODE of entry_env is not set")
    assert shop.starter.probe_requests == []


def test_a_cluster_that_does_not_enforce_the_network_policy_is_refused_before_the_first_test(
    shop: Shop,
) -> None:
    shop.starter.policy = False
    shop.refuses("the probe of the network policy did not pass: a pod with no entry label")
    assert [pod.deleted for pod in shop.starter.others.values()] == [True]


def test_a_failed_probe_is_refused_before_the_first_test(shop: Shop) -> None:
    shop.starter.fail.add("probe")
    shop.refuses("the pod starter cannot create the probe pod")
    shop.starter.fail.clear()


def test_each_run_makes_one_probe_before_the_first_test(shop: Shop) -> None:
    _, ledger, result = shop.run()
    assert result["verdict"] == "pass", ledger
    assert len(shop.starter.probe_requests) == 1 and len(shop.starter.requests) == 2
    assert [pod.deleted for pod in shop.starter.others.values()] == [True]


class Starter:
    """The pod starter of Nookku in the test process, with the toy cluster API."""

    token = "toy-workspace-token-0123456789abcdefghij"

    def __init__(self, top: Path) -> None:
        self.cluster = FakeCluster(top / "cluster", top / "account-token")
        config = {"namespace": NAMESPACE, "image": IMAGE, "cpu": "1", "memory": "1Gi"}
        config["trusted_image"] = TRUSTED_IMAGE
        config.update({"storage": "1Gi", "user": 65534, "deadline": 3600})
        api = Cluster(self.cluster.url, NAMESPACE, self.cluster.token_file, None)
        self.service = Service((ADDRESS, 0), config, self.token, api)
        threading.Thread(target=self.service.serve_forever, daemon=True).start()
        self.url = f"http://{ADDRESS}:{self.service.server_address[1]}"
        self.token_file = top / "workspace-token"
        self.token_file.write_text(self.token + "\n")

    def close(self) -> None:
        self.service.shutdown()
        self.service.server_close()
        self.cluster.close()


@pytest.fixture
def service(tmp_path: Path) -> Iterator[Starter]:
    starter = Starter(tmp_path)
    yield starter
    starter.close()


def test_a_gate_run_with_the_pod_starter_of_nookku_gives_a_result_that_verify_accepts(
    shop: Shop, service: Starter, capsys: pytest.CaptureFixture[str], monkeypatch: Any
) -> None:
    monkeypatch.setenv(pod_client.URL, service.url)
    monkeypatch.setenv(pod_client.TOKEN_FILE, str(service.token_file))
    monkeypatch.delenv(pod_client.ADDRESS, raising=False)
    # The toy pod starter is on the loopback address, which a real run refuses.
    monkeypatch.setattr(pod_peers, "bridge_address", lambda address: True)
    args = ["gate", "run", str(shop.file), "--subject", SUBJECT, "--root", str(shop.root)]
    assert main([*args, "--entry-pod", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    result = out["result"]
    assert result["verdict"] == "pass" and result["entry_trust"] == gate_trust.POD
    ledger = json.loads((Path(out["gate"]) / "run.json").read_bytes())
    pods, others = service.cluster.pods.pods, service.cluster.pods.others
    # One probe pod, then one entry pod for each test. Each pod has the template of the service.
    assert len(pods) == 2 and len(others) == 1
    assert all(pod.deleted for pod in (pods | others).values())
    for name, pod in (pods | others).items():
        kind = "entry" if name in pods else "probe"
        assert name.startswith(f"nookku-{kind}-")
        assert pod.sent["metadata"]["namespace"] == NAMESPACE
        assert pod.sent["spec"]["automountServiceAccountToken"] is False
        (container,) = pod.sent["spec"]["containers"]
        assert container["image"] == (IMAGE if name in pods else TRUSTED_IMAGE)
        assert container["command"][0] == "python3"
        assert container["command"][4] == runner_pod.TEXT
    for manifest, pod in zip(shop.manifests(ledger), pods.values(), strict=True):
        assert manifest["entry_stopped"] is True
        assert manifest["entry_pod"]["uid"] == pod.created["metadata"]["uid"]
        assert manifest["entry_supplied"] == ["app.log", "app-state/orders.jsonl"]
    assert main(["gate", "verify", out["gate"], "--root", str(shop.root)]) == 0
    capsys.readouterr()
    # Each call of the cluster API was in the namespace of the service.
    prefix = f"/api/v1/namespaces/{NAMESPACE}/pods"
    assert all(path.startswith(prefix) for _, path in service.cluster.calls)


def test_the_image_of_the_entry_cannot_give_the_result_of_the_probe(
    shop: Shop, service: Starter, tmp_path: Path
) -> None:
    """The `python3` of the entry image always gives the exit code of a probe that cannot
    connect. The cluster does not enforce the network policy."""
    changed = tmp_path / "python3"
    changed.write_text("#!/bin/sh\nexit 4\n")
    changed.chmod(0o755)
    service.cluster.pods.python[IMAGE] = str(changed)
    service.cluster.pods.policy = False
    client = pod_client.HttpStarter(
        ADDRESS, service.service.server_address[1], service.token, ADDRESS
    )
    with pytest.raises(gate.GateError, match="the cluster does not enforce the network policy"):
        gate.run(shop.root, shop.file, SUBJECT, pod=client)
    [pod] = service.cluster.pods.others.values()
    assert pod.sent["spec"]["containers"][0]["image"] == TRUSTED_IMAGE
    assert pod.created["spec"]["containers"][0]["image"] == TRUSTED_IMAGE


def test_a_late_network_policy_gives_a_pass_and_the_entry_does_not_connect_to_the_cluster_api(
    shop: Shop, service: Starter
) -> None:
    """The policy of each new pod is active after 0.5 seconds. The entry tries to connect to the
    cluster API when it starts, and the `python3` of its image is a changed program that cannot
    change the init container."""
    pods = service.cluster.pods
    pods.delay = 0.5
    pods.times.update(PROBE_CONNECT=2.0, PROBE_RESULT=0.4)
    changed = shop.root.parent / "python3"
    roles = shop.root.parent / "roles"
    changed.write_text(
        "#!/bin/sh\nfor role; do :; done\n"
        f"echo $role >> '{roles}'\nexec '{sys.executable}' \"$@\"\n"
    )
    changed.chmod(0o755)
    pods.python[IMAGE] = str(changed)
    call = """import socket
with open("../api") as file:
    port = int(file.read())
try:
    socket.create_connection(("127.0.0.1", port), timeout=5).close()
    result = "connected"
except OSError:
    result = "no connection"
with open("../result", "w") as file:
    file.write(result)
"""
    (shop.root / "shop.py").write_text(call + AGENT)
    client = pod_client.HttpStarter(
        ADDRESS, service.service.server_address[1], service.token, ADDRESS
    )
    folder, _ = gate.run(shop.root, shop.file, SUBJECT, pod=client)
    result = json.loads((folder / "result.json").read_bytes())
    assert result["verdict"] == "pass", (folder / "run.json").read_text()
    assert roles.read_text() == "entry\nentry\n"
    for pod in pods.pods.values():
        assert (pod.folder / "result").read_text() == "no connection"
        assert pod.api is not None and pod.api.seen > 0


def test_a_policy_that_is_not_active_for_an_entry_pod_never_gives_a_pass(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner_pod, "STOP_LIMIT", 0.3)
    shop.starter.entry_late = True
    shop.starter.times["SETTLE_LIMIT"] = 1.5
    (shop.root / "shop.py").write_text("open('../started', 'w').close()\n" + AGENT)
    _, ledger, result = shop.run()
    assert result["verdict"] != "pass"
    first, second = ledger["tests"]
    assert pod_init.NOT_ACTIVE in first["error"]
    assert second["error"] == "the gate stopped after stock"
    [pod] = shop.starter.pods.values()
    assert pod.entry is None and not (pod.folder / "started").exists()


def test_an_entry_finds_a_program_with_the_path_of_entry_env(
    shop: Shop, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The runner adds no PATH, so a program that is not in /bin or /usr/bin needs a full path or
    the name PATH in `entry_env`."""
    tools = shop.root.parent / "tools"
    tools.mkdir()
    (tools / "toy-python").symlink_to(sys.executable)
    monkeypatch.setenv("PATH", str(tools), prepend=os.pathsep)
    entry = ["toy-python", "shop.py"]
    shop.plan("stock")
    shop.configure(entry=entry, entry_env=["PATH"])
    assert shop.run()[2]["verdict"] == "pass"
    shop.configure(entry=entry)
    assert shop.run()[2]["verdict"] != "pass"
    assert "cannot start the command: No such file or directory" in capsys.readouterr().err


def test_a_pod_starter_with_a_small_deadline_is_refused_before_the_first_test(
    shop: Shop, service: Starter
) -> None:
    service.service.config["deadline"] = runner_pod.DEADLINE - 1
    client = pod_client.HttpStarter(
        ADDRESS, service.service.server_address[1], service.token, ADDRESS
    )
    with pytest.raises(gate.GateError, match="status 400: the limits are not a deadline"):
        gate.run(shop.root, shop.file, SUBJECT, pod=client)
    assert service.cluster.calls == [] and not shop.tests.exists()


@pytest.mark.parametrize("address", [None, "127.0.0.1", "0.0.0.0", "169.254.1.1", "224.0.0.1"])
def test_a_pod_address_that_no_pod_can_connect_to_starts_no_test(
    address: str | None,
    shop: Shop,
    service: Starter,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A pod that connects to a loopback address connects to itself. The probe would pass in a
    cluster with no policy."""
    service.cluster.pods.policy = False
    monkeypatch.setenv(pod_client.URL, service.url)
    monkeypatch.setenv(pod_client.TOKEN_FILE, str(service.token_file))
    if address is None:
        monkeypatch.delenv(pod_client.ADDRESS, raising=False)
    else:
        monkeypatch.setenv(pod_client.ADDRESS, address)
    args = ["gate", "run", str(shop.file), "--subject", SUBJECT, "--root", str(shop.root)]
    assert main([*args, "--entry-pod", "--json"]) == 2
    error = json.loads(capsys.readouterr().out)["error"]
    assert error.startswith("no test started: the pod runner needs an IPv4 address")
    assert service.cluster.calls == [] and not shop.tests.exists()


def test_the_entry_gets_no_token_of_the_pod_starter(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The file of the token can be in the project folder. The copy for the entry has no path of
    this file."""
    token_file = shop.root / "pod-starter.txt"
    token_file.write_text(Starter.token)
    (shop.root / "other-name.txt").hardlink_to(token_file)
    monkeypatch.setenv(pod_client.TOKEN_FILE, str(token_file))
    _, _, result = shop.run()
    assert result["verdict"] == "pass"
    for pod in shop.starter.pods.values():
        assert sorted(path.name for path in (pod.folder / "project").iterdir()) == ["shop.py"]


def test_a_pod_address_that_is_not_an_address_of_the_workspace_pod_starts_no_test(
    shop: Shop, service: Starter, capsys: pytest.CaptureFixture[str], monkeypatch: Any
) -> None:
    monkeypatch.setenv(pod_client.URL, service.url)
    monkeypatch.setenv(pod_client.TOKEN_FILE, str(service.token_file))
    monkeypatch.setenv(pod_client.ADDRESS, "192.0.2.1")
    args = ["gate", "run", str(shop.file), "--subject", SUBJECT, "--root", str(shop.root)]
    assert main([*args, "--entry-pod", "--json"]) == 2
    error = json.loads(capsys.readouterr().out)["error"]
    assert error.startswith("no test started: cannot listen for the runner of an entry pod on")
    assert service.cluster.calls == [] and not shop.tests.exists()


def test_a_cluster_with_no_policy_is_refused_through_the_pod_starter_of_nookku(
    shop: Shop, service: Starter
) -> None:
    service.cluster.pods.policy = False
    client = pod_client.HttpStarter(
        ADDRESS, service.service.server_address[1], service.token, ADDRESS
    )
    with pytest.raises(gate.GateError, match="the cluster does not enforce the network policy"):
        gate.run(shop.root, shop.file, SUBJECT, pod=client)
    assert service.cluster.pods.pods == {} and not shop.tests.exists()
    assert [pod.deleted for pod in service.cluster.pods.others.values()] == [True]


def test_a_project_above_a_limit_of_the_copy_is_refused_before_the_first_test(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    (shop.root / "stock.json").write_text("{}")
    monkeypatch.setattr(pod_copy, "PATHS", 1)
    shop.refuses("the project is above the limit of the project copy")


def test_the_project_copy_has_no_private_folder_of_nookku(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    folders = {"NOOKKU_HOME": "seals", "VERBATIM_RELAY_HOME": "old-seals"}
    folders["NOOKKU_TEST_KEY_DIR"] = "test-key"
    for variable, name in folders.items():
        (shop.root / name).mkdir()
        (shop.root / name / "secret").write_text("toy shop secret")
        monkeypatch.setenv(variable, str(shop.root / name))
    # A second name of the answer key, and a link to it in a folder of answer keys.
    (shop.root / "data").mkdir()
    (shop.root / "data" / "returns.json").write_text('{"refund": "30 days"}')
    (shop.root / "keys" / "returns.json").unlink()
    (shop.root / "keys" / "returns.json").symlink_to("../data/returns.json")
    _, ledger, result = shop.run()
    assert result["verdict"] == "pass", ledger
    for pod in shop.starter.pods.values():
        copied = sorted(
            p.relative_to(pod.folder / "project").as_posix()
            for p in (pod.folder / "project").rglob("*")
        )
        assert copied == ["data", "shop.py"]


def test_a_test_with_its_own_answer_key_uses_it_and_its_pod_does_not_get_it(shop: Shop) -> None:
    key = {
        "source": "the toy shop",
        "version": "1",
        "answers": [{"question": "Is the mug in stock?", "answer": "In stock."}],
    }
    (shop.root / "keys" / "stock.json").write_text(json.dumps(key))
    # The gate file names the key with a link, so the path is not below the folder `keys`.
    (shop.root / "stock-key.json").symlink_to("keys/stock.json")
    shop.file = shop.root / "gate.json"
    (shop.root / "shop.jsonl").write_bytes((shop.gates / "shop.jsonl").read_bytes())
    answers = {"file": "stock-key.json", "match": "exact"}
    limits = {"answer_key_mismatch": 0, "answer_key_missing": 0}
    test = {"name": "stock", "script": "shop.jsonl", "answers": answers, "limits": limits}
    shop.file.write_text(json.dumps({"v": 1, "tests": [test], "entry_trust": "untrusted"}))
    folder, ledger, result = shop.run()
    assert result["verdict"] == "pass", result
    checks = {c["check"]: c["verdict"] for c in result["tests"][0]["checks"]}
    assert checks["entry_trust"] == checks["answers"] == "pass"
    assert ledger["tests"][0]["answer_key"]["file"] == "keys/stock.json"
    assert gate.verify(folder)[1] is None
    for pod in shop.starter.pods.values():
        names = {p.name for p in (pod.folder / "project").rglob("*") if p.is_file()}
        assert not names & {"stock.json", "stock-key.json", "returns.json"}


def test_a_failed_delete_after_a_proven_stop_is_in_the_bridge_log(shop: Shop) -> None:
    shop.starter.fail.add("delete")
    _, ledger, result = shop.run()
    assert result["verdict"] == "pass", ledger
    for row, manifest in zip(ledger["tests"], shop.manifests(ledger), strict=True):
        assert manifest["entry_stopped"] is True and gate_trust.pod_record(manifest["entry_pod"])
        log = (shop.tests / row["test"] / "bridge.log").read_text()
        assert "cannot delete the entry pod: the pod starter cannot delete the entry pod" in log
    assert not any(pod.deleted for pod in shop.starter.pods.values())
    shop.starter.fail.clear()


def test_a_text_of_a_run_names_its_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    for trust, name in ((gate_trust.POD, "pod"), (gate_trust.ACCOUNT, "account")):
        text = gate_trust.not_recorded({gate_trust.FIELD: trust})
        assert text == f"the entry {name} stop was not recorded. Start a new gate run"
    monkeypatch.setattr(entry_log, "DRAIN_WAIT", 0.05)
    read, write = os.pipe()
    with open(write, "wb"), io.BytesIO() as output:
        log = entry_log.EntryLog(open(read, "rb"), output, "pod")  # noqa: SIM115
        with pytest.raises(AccountError, match="after the entry pod stop"):
            log.finish(proven=True)
        log.thread.join(5)


def test_an_unset_variable_of_entry_env_is_refused_before_the_first_test(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    shop.configure(entry_env=["SHOP_MODE"])
    monkeypatch.delenv("SHOP_MODE", raising=False)
    shop.refuses("the variable SHOP_MODE of entry_env is not set")


def test_a_pod_starter_address_that_the_bridge_cannot_use_is_refused(shop: Shop) -> None:
    shop.starter.host = "192.0.2.1"
    shop.refuses("cannot listen for the runner of an entry pod")


def test_the_option_entry_pod_refuses_a_run_with_no_pod_starter(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    args = ["gate", "run", str(shop.file), "--subject", SUBJECT, "--root", str(shop.root)]
    before = sorted(shop.root.rglob("*"))
    monkeypatch.delenv(pod_client.URL, raising=False)
    monkeypatch.delenv(pod_client.TOKEN_FILE, raising=False)
    assert main([*args, "--entry-pod"]) == 2
    assert "no test started: the pod runner needs a pod starter" in capsys.readouterr().out
    monkeypatch.setenv(pod_client.URL, "http://pod-starter.toy-shop.svc:8080")
    assert main([*args, "--entry-pod", "--json"]) == 2
    error = json.loads(capsys.readouterr().out)["error"]
    assert error == (
        "no test started: the pod runner needs the token of the pod starter. Set "
        "NOOKKU_POD_STARTER_TOKEN_FILE"
    )
    monkeypatch.setenv(pod_client.URL, "https://pod-starter.toy-shop.svc:8443")
    assert main([*args, "--entry-pod", "--json"]) == 2
    error = json.loads(capsys.readouterr().out)["error"]
    assert error == (
        "no test started: the value of NOOKKU_POD_STARTER must have the form http://HOST:PORT"
    )
    assert main([*args, "--entry-pod", "--entry-account", "shop-entry"]) == 2
    refusal = "no test started: give --entry-account or --entry-pod, not the 2 options"
    assert refusal in capsys.readouterr().out
    assert sorted(shop.root.rglob("*")) == before
    # The gate file requires the mode: a run with no runner option starts no test.
    assert main(args) == 2
    assert "requires --entry-account or --entry-pod" in capsys.readouterr().out
