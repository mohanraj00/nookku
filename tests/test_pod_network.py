"""The network rules of a test of the pod runner (SPEC.md section 7.15, "A run with the pod
runner"): the probe of the network policy, the addresses of the entry pod, and the check of the
peer address in each proxy and in the OTLP receiver."""

from __future__ import annotations

import errno
import http.client
import json
import socket
import struct
import sys
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from pod_fake import ADDRESS, COMPONENT, IMAGE, TRUSTED_IMAGE, Address, FakeStarter

from nookku import (
    backend,
    db_proxy,
    mcp_proxy,
    model_api,
    otlp,
    pod_entry,
    pod_init,
    pod_peers,
    pod_probe,
    runner_pod,
    stdio,
)
from nookku.proxy_socket import LOCAL, Listen
from nookku.runner_pod import PodError, PodRunner

OTHER = "10.244.1.7"
AGENT = "import sys\nfor line in sys.stdin:\n    print(line, end='', flush=True)\n"


@pytest.fixture(autouse=True)
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner_pod, "POLL", 0.02)


@pytest.fixture
def starter(tmp_path: Path) -> Iterator[FakeStarter]:
    starter = FakeStarter(tmp_path / "pods")
    yield starter
    starter.close()


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    root = tmp_path / "shop"
    root.mkdir()
    (root / "agent.py").write_text(AGENT)
    return root


def _start(runner: PodRunner, shop: Path) -> Any:
    return runner.start([sys.executable, "agent.py"], shop, runner.scratch(), {})


# The probe.


def test_the_probe_passes_when_the_cluster_stops_a_pod_with_no_entry_label(
    starter: FakeStarter, shop: Path
) -> None:
    with PodRunner(starter) as runner:
        runner.probe()
        [request] = starter.probe_requests
        assert set(request) == {"runner", "address", "limits"}
        assert request["runner"] == runner_pod.TEXT
        assert request["limits"] == {"deadline": runner_pod.DEADLINE}
        [pod] = starter.others.values()
        assert pod.deleted and pod.entry is not None
        assert pod.entry.returncode == pod_entry.BLOCKED == pod_probe.BLOCKED_EXIT
        assert pod.sent["metadata"]["labels"] == {COMPONENT: "probe"}
        assert [c["name"] for c in pod.sent["spec"]["containers"]] == [pod_probe.PROBE]
        assert starter.requests == []
        # A test starts after the probe, with another token.
        runner.project(shop, [], [])
        proc = _start(runner, shop)
        runner.stop(proc, 5)
        assert runner.record is not None
        assert starter.requests[0]["address"]["token"] != request["address"]["token"]


def test_the_probe_refuses_a_cluster_that_does_not_enforce_the_network_policy(
    starter: FakeStarter,
) -> None:
    starter.policy = False
    with PodRunner(starter) as runner:
        with pytest.raises(PodError) as error:
            runner.probe()
        assert str(error.value) == (
            "the probe of the network policy did not pass: a pod with no entry label connected "
            "to the bridge, so the cluster does not enforce the network policy"
        )
        # The runner is not in an error state: the gate gives the refusal.
        runner.check_idle()
    [pod] = starter.others.values()
    assert pod.deleted and pod.entry is not None and pod.entry.returncode == 0


@pytest.mark.parametrize("delay", [0.0, 0.1])
def test_a_toy_listener_that_is_closed_keeps_its_port(delay: float) -> None:
    """No other listener of this computer gets the port, so each connection stays refused."""
    address = Address(delay)
    end = time.monotonic() + 20
    while time.monotonic() < end:
        try:
            socket.create_connection((ADDRESS, address.port), timeout=5).close()
        except ConnectionResetError:
            continue  # The listener closed during this connection.
        except ConnectionRefusedError:
            break
    time.sleep(0.1)
    with socket.socket() as other, pytest.raises(OSError) as error:
        other.bind((ADDRESS, address.port))
    assert error.value.errno == errno.EADDRINUSE
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection((ADDRESS, address.port), timeout=5)
    address.close()


def test_the_probe_permits_a_policy_that_is_late_for_a_new_pod(starter: FakeStarter) -> None:
    starter.delay = 0.5
    starter.times.update(PROBE_CONNECT=2.0, PROBE_RESULT=0.4)
    with PodRunner(starter) as runner:
        runner.probe()
    [pod] = starter.others.values()
    assert pod.api is not None and pod.api.seen > 0
    assert pod.entry is not None and pod.entry.returncode == pod_probe.BLOCKED_EXIT
    # The probe pod has no token, because it sends no hello.
    [container] = pod.sent["spec"]["containers"]
    assert pod_entry.TOKEN not in {item["name"] for item in container["env"]}
    assert runner_pod.PROBE_LIMIT == runner_pod.START_LIMIT + pod_entry.PROBE_CONNECT


def test_the_probe_refuses_a_cluster_that_permits_a_connection_to_the_cluster_api(
    starter: FakeStarter,
) -> None:
    """A policy of the Workspace namespace for incoming connections stops the connection to the
    bridge. It does not limit the other connections of an entry pod."""
    starter.api_open = True
    with PodRunner(starter) as runner, pytest.raises(PodError) as error:
        runner.probe()
    assert str(error.value) == (
        "the probe of the network policy did not pass: a pod with no entry label connected to "
        "the cluster API, so the cluster does not enforce the network policy"
    )
    [pod] = starter.others.values()
    assert pod.entry is not None
    assert pod.entry.returncode == pod_entry.REACHED == pod_probe.API_EXIT


def _ended(code: int, reason: str = "Error") -> Callable[[dict[str, Any]], None]:
    def change(pod: dict[str, Any]) -> None:
        state = pod["status"]["containerStatuses"][0]["state"]
        if "terminated" in state:
            state["terminated"].update(exitCode=code, reason=reason)

    return change


def test_the_queue_of_the_listener_does_not_stop_the_connections_of_a_probe(
    starter: FakeStarter,
) -> None:
    """The kernel stops a connection if the queue of the listener is full, as a policy does. The
    probe starts more tries than the queue can hold."""
    starter.policy = False
    starter.times.update(TRY=0.002, PROBE_CONNECT=1.5, PROBE_RESULT=0.1)
    with PodRunner(starter) as runner:
        assert runner._listener is not None
        runner._listener.listen(1)
        with pytest.raises(PodError, match="connected to the bridge"):
            runner.probe()


def test_a_listener_that_cannot_accept_refuses_the_probe(
    starter: FakeStarter, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Broken:
        def __init__(self, sock: socket.socket) -> None:
            self.getsockname, self.settimeout = sock.getsockname, sock.settimeout
            self.close = sock.close

        def accept(self) -> Any:
            raise OSError("too many open files")

    with PodRunner(starter) as runner:
        monkeypatch.setattr(runner, "_listener", Broken(runner._listener))  # type: ignore[arg-type]
        with pytest.raises(PodError, match="did not pass: the bridge cannot accept a connection"):
            runner.probe()
    assert [pod.deleted for pod in starter.others.values()] == [True]


# The wait for the network policy.


def test_the_entry_starts_only_after_the_policy_is_active_for_its_pod(
    starter: FakeStarter, shop: Path
) -> None:
    starter.delay = 0.5
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        proc = _start(runner, shop)
        [pod] = starter.pods.values()
        assert pod.api is not None and pod.api.seen > 0
        with pytest.raises(OSError):
            socket.create_connection((ADDRESS, pod.api.port), timeout=5)
        runner.stop(proc, 5)
        assert runner.record is not None
        assert runner.record["image"] == IMAGE
    [first] = pod.sent["spec"]["initContainers"]
    assert first["image"] == TRUSTED_IMAGE


def test_a_policy_that_is_not_active_for_an_entry_pod_fails_the_start(
    starter: FakeStarter, shop: Path
) -> None:
    # STOP_LIMIT keeps its value: with no container ID, no read can prove the stop, so the bridge
    # deletes the pod after 1 read.
    starter.entry_late = True
    starter.times["SETTLE_LIMIT"] = 1.5
    (shop / "agent.py").write_text("open('../started', 'w').close()\n" + AGENT)
    with PodRunner(starter) as runner:
        runner.probe()
        runner.project(shop, [], [])
        start = time.monotonic()
        with pytest.raises(PodError) as error:
            _start(runner, shop)
        assert time.monotonic() - start < 30
    assert str(error.value).startswith(f"cannot start the entry pod: {pod_init.NOT_ACTIVE}. ")
    [pod] = starter.pods.values()
    assert pod.init is not None and pod.init.returncode == pod_entry.NOT_ACTIVE
    assert pod.entry is None and pod.deleted and not (pod.folder / "started").exists()


def test_another_image_of_the_init_container_fails_the_start(
    starter: FakeStarter, shop: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def other(pod: dict[str, Any]) -> None:
        pod["spec"]["initContainers"][0]["image"] = IMAGE

    monkeypatch.setattr(runner_pod, "STOP_LIMIT", 0.3)
    starter.change = other
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        with pytest.raises(PodError, match=f"cannot start the entry pod: {pod_init.OTHER_IMAGE}"):
            _start(runner, shop)


def _restarted(pod: dict[str, Any]) -> None:
    pod["status"]["containerStatuses"][0]["restartCount"] = 1


def _other_uid(pod: dict[str, Any]) -> None:
    pod["metadata"]["uid"] = "0d7c3b1e-52a9-4f0b-8f6e-91c2a7d4e3b5"


def _other_image(pod: dict[str, Any]) -> None:
    assert pod["spec"]["containers"][0]["image"] == TRUSTED_IMAGE
    pod["spec"]["containers"][0]["image"] = "registry.example/toy-shop:1"


def _second_container(pod: dict[str, Any]) -> None:
    pod["status"]["containerStatuses"].append({"name": "proxy", "restartCount": 0})


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (_ended(1), pod_probe.OTHER_EXIT),
        (_ended(pod_entry.STOP), pod_probe.OTHER_EXIT),
        (_ended(137, "OOMKilled"), pod_probe.OTHER_EXIT),
        (_ended(pod_probe.BLOCKED_EXIT, "Completed"), pod_probe.OTHER_EXIT),
        (_restarted, pod_probe.RESTARTED),
        (_other_uid, pod_probe.OTHER_POD),
        (_other_image, pod_probe.OTHER_IMAGE),
        (_second_container, pod_probe.NO_PROBE_STATUS),
        (lambda pod: {"kind": "Status", "code": 404}, pod_probe.NOT_READ),
    ],
    ids=["exit_1", "exit_3", "killed", "reason", "restart", "uid", "image", "container", "gone"],
)
def test_a_probe_pod_with_another_result_refuses_the_run(
    change: Callable[[dict[str, Any]], Any], reason: str, starter: FakeStarter
) -> None:
    starter.other_change = change
    with PodRunner(starter) as runner, pytest.raises(PodError) as error:
        runner.probe()
    assert str(error.value) == f"the probe of the network policy did not pass: {reason}"
    assert [pod.deleted for pod in starter.others.values()] == [True]
    assert starter.requests == []


def test_a_probe_pod_that_does_not_end_refuses_the_run(
    starter: FakeStarter, monkeypatch: pytest.MonkeyPatch
) -> None:
    def running(pod: dict[str, Any]) -> None:
        pod["status"]["containerStatuses"][0]["state"] = {"running": {}}

    monkeypatch.setattr(runner_pod, "PROBE_LIMIT", 0.3)
    starter.other_change = running
    with PodRunner(starter) as runner, pytest.raises(PodError, match=pod_probe.NOT_ENDED):
        runner.probe()
    assert [pod.deleted for pod in starter.others.values()] == [True]


@pytest.mark.parametrize(
    ("fail", "reason", "deleted"),
    [
        ("probe", "the pod starter cannot create the probe pod: the toy cluster refused", []),
        ("probe_read", "the pod starter cannot read the probe pod: the toy cluster gave", [True]),
        ("probe_delete", "the pod starter cannot delete the probe pod: the toy", [False]),
    ],
)
def test_a_failed_operation_of_the_probe_refuses_the_run(
    fail: str, reason: str, deleted: list[bool], starter: FakeStarter
) -> None:
    starter.fail.add(fail)
    with PodRunner(starter) as runner, pytest.raises(PodError, match=reason):
        runner.probe()
    assert [pod.deleted for pod in starter.others.values()] == deleted
    starter.fail.clear()


def test_a_failed_delete_of_the_probe_does_not_hide_its_result(starter: FakeStarter) -> None:
    starter.policy = False
    starter.fail.add("probe_delete")
    with PodRunner(starter) as runner, pytest.raises(PodError) as error:
        runner.probe()
    assert str(error.value) == (
        f"the probe of the network policy did not pass: {pod_probe.CONNECTED}. Also, the pod "
        "starter cannot delete the probe pod: the toy cluster gave no answer"
    )
    starter.fail.clear()


def test_a_probe_pod_that_is_not_the_pod_of_the_request_refuses_the_run(
    starter: FakeStarter,
) -> None:
    def sidecar(pod: dict[str, Any]) -> None:
        pod["spec"]["containers"].append({"name": "proxy", "image": "registry.example/proxy:1"})

    starter.other_admit = sidecar
    with PodRunner(starter) as runner:
        with pytest.raises(PodError, match="the probe pod is not the pod of the request: "):
            runner.probe()
        assert [pod.deleted for pod in starter.others.values()] == [True]
        starter.other_admit = lambda pod: pod
        # A probe pod with the entry label does not show what a pod with no entry label can do.
        starter.label["probe"] = "entry"
        with pytest.raises(PodError, match=f"does not have the label {COMPONENT} with the value"):
            runner.probe()
    assert [pod.deleted for pod in starter.pods.values()] == [True]


def test_an_answer_of_the_probe_that_is_not_an_object_refuses_the_run(
    starter: FakeStarter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(starter, "probe", lambda request: ["toy"])
    with PodRunner(starter) as runner, pytest.raises(PodError, match="is not the pod of the"):
        runner.probe()


def test_the_probe_needs_a_runner_that_is_in_use(starter: FakeStarter) -> None:
    with pytest.raises(PodError, match="start the pod runner before use"):
        PodRunner(starter).probe()
    assert starter.probe_requests == []


# The addresses of the entry pod.


def test_an_entry_pod_with_no_entry_label_does_not_start(starter: FakeStarter, shop: Path) -> None:
    starter.label["entry"] = "toy"
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        with pytest.raises(PodError, match=f"does not have the label {COMPONENT} with the value"):
            _start(runner, shop)
    assert [pod.deleted for pod in starter.others.values()] == [True]


def test_the_proxies_accept_the_entry_pod_only_while_it_runs(
    starter: FakeStarter, shop: Path
) -> None:
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        listen = runner.listen
        assert listen.host == starter.host and listen.peers is not None
        assert not listen.peers((ADDRESS, 40001))
        proc = _start(runner, shop)
        assert listen.peers((ADDRESS, 40001))
        assert not listen.peers((OTHER, 40001))
        runner.stop(proc, 5)
        assert not listen.peers((ADDRESS, 40001))
        # The next test has the same guard, with no address before its entry runs.
        assert runner.listen.peers is listen.peers


def test_the_addresses_of_the_entry_pod_come_from_the_pod_object(
    starter: FakeStarter, shop: Path
) -> None:
    def other(pod: dict[str, Any]) -> None:
        # The runner of the toy cluster connects from the loopback address.
        more = [{"ip": OTHER}, {"ip": "fd00:10:244:1::7"}, {"ip": ADDRESS}]
        pod["status"].update(podIP=OTHER, podIPs=more)

    starter.change = other
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        proc = _start(runner, shop)
        peers = runner.listen.peers
        assert peers is not None
        assert peers((OTHER, 40001)) and peers(("fd00:10:244:1::7", 40001, 0, 0))
        assert peers((ADDRESS, 40001)) and not peers(("10.244.1.8", 40001))
        runner.stop(proc, 5)


def test_a_network_that_changes_the_source_address_fails_the_start(
    starter: FakeStarter, shop: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def other(pod: dict[str, Any]) -> None:
        pod["status"].update(podIP=OTHER, podIPs=[{"ip": OTHER}])

    monkeypatch.setattr(runner_pod, "STOP_LIMIT", 0.3)
    starter.change = other
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        with pytest.raises(PodError, match="did not come from an address of the entry pod"):
            _start(runner, shop)
        assert runner.listen.peers is not None
        assert not runner.listen.peers((OTHER, 40001)) and not runner.listen.peers((ADDRESS, 1))
    assert [pod.deleted for pod in starter.pods.values()] == [True]


def test_an_entry_pod_with_no_address_does_not_start(
    starter: FakeStarter, shop: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def none(pod: dict[str, Any]) -> None:
        pod["status"].pop("podIP", None)
        pod["status"]["podIPs"] = [{"ip": "entry.toy-shop.svc"}]

    monkeypatch.setattr(runner_pod, "SEEN_LIMIT", 0.3)
    monkeypatch.setattr(runner_pod, "STOP_LIMIT", 0.3)
    starter.change = none
    with PodRunner(starter) as runner:
        runner.project(shop, [], [])
        with pytest.raises(PodError, match="a running entry container with an address"):
            _start(runner, shop)
        assert runner.listen.peers is not None and not runner.listen.peers((ADDRESS, 40001))
    assert [pod.deleted for pod in starter.pods.values()] == [True]


# The check of the peer address.


class _Stock(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = b'{"mug": 3}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_POST = do_GET

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture
def stock() -> Iterator[str]:
    server = ThreadingHTTPServer((ADDRESS, 0), _Stock)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://{ADDRESS}:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _closed(port: int, data: bytes) -> bool:
    """True if the server closes a connection and sends no byte."""
    with socket.create_connection((ADDRESS, port), timeout=10) as sock:
        try:
            sock.sendall(data)
            return sock.recv(4096) == b""
        except (ConnectionResetError, BrokenPipeError):
            return True


@pytest.mark.parametrize(
    "kind", [backend.Proxy, model_api.ModelProxy, mcp_proxy.HttpProxy], ids=lambda k: k.__name__
)
def test_an_http_proxy_reads_no_byte_of_a_pod_that_is_not_the_entry_pod(
    kind: type[backend.Proxy], stock: str, tmp_path: Path
) -> None:
    guard = pod_peers.Guard()
    record = tmp_path / "calls.jsonl"
    proxies = backend.Proxies(
        [backend.Backend("stock", "SHOP_STOCK_URL", stock)],
        record,
        kind,
        listen=Listen(ADDRESS, guard),
    )
    env = proxies.start()
    try:
        [proxy] = proxies.proxies
        port = proxy.server_address[1]
        request = b"GET /stock/mug HTTP/1.1\r\nHost: stock\r\n\r\n"
        guard.permit([OTHER])
        assert _closed(port, request)
        guard.clear()
        assert _closed(port, request)
        assert not record.exists() and not proxy.open
        assert proxy.refused == 2
        guard.permit([ADDRESS])
        connection = http.client.HTTPConnection(ADDRESS, port, timeout=10)
        connection.request("GET", "/stock/mug")
        answer = connection.getresponse()
        assert (answer.status, answer.read()) == (200, b'{"mug": 3}')
        connection.close()
        assert env["SHOP_STOCK_URL"].startswith(f"http://{ADDRESS}:{port}")
    finally:
        proxies.stop()
    [row] = map(json.loads, record.read_text().splitlines())
    assert row["status"] == 200 and proxy.refused == 2


def test_a_proxy_of_the_default_mode_has_no_peer_check(stock: str, tmp_path: Path) -> None:
    assert Listen("127.0.0.1", None) == LOCAL
    proxy = backend.Proxy(
        backend.Backend("stock", "SHOP_STOCK_URL", stock), tmp_path / "x", threading.Condition()
    )
    try:
        assert proxy.peers is None and proxy.server_address[0] == "127.0.0.1"
        assert proxy.verify_request(socket.socket(), (OTHER, 40001))
    finally:
        proxy.server_close()


def test_a_postgres_proxy_reads_no_byte_of_a_pod_that_is_not_the_entry_pod(
    tmp_path: Path,
) -> None:
    guard = pod_peers.Guard()
    with socket.create_server((ADDRESS, 0)) as database:
        database.settimeout(0.3)
        target = db_proxy.Database(
            "orders", "SHOP_DATABASE_URL", ADDRESS, database.getsockname()[1]
        )
        record = tmp_path / db_proxy.FILE
        proxy = db_proxy.Proxy(target, record, threading.Lock(), Listen(ADDRESS, guard))
        stdio.start_in_thread(proxy)
        try:
            port = proxy.server_address[1]
            assert proxy.url == f"postgresql://{ADDRESS}:{port}"
            tls_request = struct.pack("!II", 8, 80877103)
            guard.permit([OTHER])
            assert _closed(port, tls_request)
            with pytest.raises(TimeoutError):
                database.accept()
            assert not record.exists() and proxy.refused == 1
            guard.permit([ADDRESS])
            database.settimeout(10)
            with socket.create_connection((ADDRESS, port), timeout=10) as sock:
                sock.sendall(tls_request)
                # The proxy opens a connection to the database for the entry pod.
                database.accept()[0].close()
            environ = {"SHOP_DATABASE_URL": "postgresql://shop:toy@orders-db:5432/shop"}
            url = db_proxy.environment([proxy], environ)["SHOP_DATABASE_URL"]
            assert url.startswith(f"postgresql://shop:toy@{ADDRESS}:{port}/shop")
        finally:
            proxy.stop()


def _post(port: int, headers: dict[str, str]) -> int:
    connection = http.client.HTTPConnection(ADDRESS, port, timeout=10)
    body = json.dumps({"resourceSpans": []})
    connection.request(
        "POST", "/v1/traces", body=body, headers={"Content-Type": "application/json", **headers}
    )
    status = connection.getresponse().status
    connection.close()
    return status


def test_the_receiver_needs_the_entry_pod_and_the_token_of_the_test(tmp_path: Path) -> None:
    guard = pod_peers.Guard()
    token = "toy-shop-otlp-token-0123456789abcdefghijklm"
    record = tmp_path / otlp.FILE
    receiver = otlp.Receiver((ADDRESS, 0), record, guard, token)
    stdio.start_in_thread(receiver)
    try:
        port = receiver.server_address[1]
        variables = otlp.environment(receiver.url, token)
        assert variables["OTEL_EXPORTER_OTLP_HEADERS"] == f"x-nookku-token={token}"
        assert variables["OTEL_EXPORTER_OTLP_ENDPOINT"] == f"http://{ADDRESS}:{port}"
        assert "OTEL_EXPORTER_OTLP_HEADERS" not in otlp.environment(receiver.url)
        request = b"POST /v1/traces HTTP/1.1\r\nContent-Length: 0\r\n\r\n"
        guard.permit([OTHER])
        assert _closed(port, request) and receiver.refused == 1
        guard.permit([ADDRESS])
        wrong = token[:-1] + "X"
        for headers in (
            {},
            {"x-nookku-token": wrong},
            {"x-nookku-token": "é"},
            {"Authorization": token},
        ):
            encoded = {k: v.encode().decode("latin-1") for k, v in headers.items()}
            assert _post(port, encoded) == 401
        assert not record.exists()
        # The token check comes before the read of the body.
        with socket.create_connection((ADDRESS, port), timeout=10) as sock:
            sock.sendall(b"POST /v1/traces HTTP/1.1\r\nContent-Length: 4000000\r\n\r\n")
            assert sock.recv(4096).startswith(b"HTTP/1.0 401 ")
        last = receiver.last
        assert _post(port, {"X-Nookku-Token": token}) == 200
        assert receiver.last > last
    finally:
        receiver.shutdown()
        receiver.server_close()


def test_the_token_compare_of_the_receiver_is_constant_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[bytes, bytes]] = []

    def compare(a: bytes, b: bytes) -> bool:
        seen.append((a, b))
        return a == b

    monkeypatch.setattr(otlp.hmac, "compare_digest", compare)
    receiver = otlp.Receiver((ADDRESS, 0), tmp_path / otlp.FILE, None, "toy-shop-token")
    stdio.start_in_thread(receiver)
    try:
        assert _post(receiver.server_address[1], {"x-nookku-token": "toy"}) == 401
        assert seen == [(b"toy", b"toy-shop-token")]
        # The receiver of the default mode has no token, and makes no compare.
        other = otlp.Receiver((ADDRESS, 0), tmp_path / "other.jsonl")
        stdio.start_in_thread(other)
        try:
            assert other.peers is None and other.token is None
            assert _post(other.server_address[1], {}) == 200
            assert len(seen) == 1
        finally:
            other.shutdown()
            other.server_close()
    finally:
        receiver.shutdown()
        receiver.server_close()
