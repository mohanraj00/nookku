"""The pod starter service and its client, with a toy cluster API in the test process (SPEC.md
section 7.15, "A run with the pod runner")."""

from __future__ import annotations

import argparse
import http.client
import json
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path
from typing import Any

import pytest
from pod_fake import ADDRESS, IMAGE, NAMESPACE, TRUSTED_IMAGE, FakeCluster, closed_port

from nookku import pod_client, pod_http, pod_peers, pod_starter, pod_template
from nookku.cli import main
from nookku.pod_client import ClientError, HttpStarter
from nookku.pod_starter import Cluster, ConfigError, Service

TOKEN = "toy-workspace-token-0123456789abcdefghij"
RUNNER_TOKEN = "toy-shop-runner-token-0123456789abcdefghijk"
CONFIG = {
    "namespace": NAMESPACE,
    "image": IMAGE,
    "trusted_image": TRUSTED_IMAGE,
    "cpu": "1",
    "memory": "1Gi",
    "storage": "1Gi",
    "user": 65534,
    "deadline": 3600,
}
PODS = f"/api/v1/namespaces/{NAMESPACE}/pods"


def _request(**changes: Any) -> dict[str, Any]:
    """A request of the bridge. The runner of its pods cannot connect, and ends at once."""
    request = {
        "runner": "import sys; sys.exit(0)",
        "address": {"host": ADDRESS, "port": closed_port(), "token": RUNNER_TOKEN},
        "limits": {"deadline": 60},
    }
    return {**request, **changes}


@pytest.fixture
def cluster(tmp_path: Path) -> Iterator[FakeCluster]:
    cluster = FakeCluster(tmp_path / "pods", tmp_path / "account-token")
    yield cluster
    cluster.close()


@pytest.fixture
def service(cluster: FakeCluster) -> Iterator[Service]:
    api = Cluster(cluster.url, NAMESPACE, cluster.token_file, None)
    service = Service((ADDRESS, 0), CONFIG, TOKEN, api)
    threading.Thread(target=service.serve_forever, daemon=True).start()
    yield service
    service.shutdown()
    service.server_close()


@pytest.fixture
def client(service: Service) -> HttpStarter:
    return HttpStarter(ADDRESS, service.server_address[1], TOKEN, ADDRESS)


def _call(
    service: Service,
    method: str,
    path: str,
    body: Any = None,
    token: str | None = TOKEN,
    headers: dict[str, str] | None = None,
) -> tuple[int, bytes]:
    connection = http.client.HTTPConnection(ADDRESS, service.server_address[1], timeout=10)
    given = dict(headers or {})
    if token is not None:
        given["Authorization"] = f"Bearer {token}"
    data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
    try:
        connection.request(method, path, body=data, headers=given)
        answer = connection.getresponse()
        return answer.status, answer.read()
    finally:
        connection.close()


def _reason(body: bytes) -> str:
    return str(json.loads(body)["error"])


def test_a_create_sends_the_pod_of_the_template_and_gives_the_bytes_of_the_cluster(
    service: Service, cluster: FakeCluster
) -> None:
    request = _request()
    status, body = _call(service, "POST", "/v1/pods", request)
    assert status == 200
    answer = json.loads(body)
    name = answer["request"]["metadata"]["name"]
    assert pod_template.is_name(name) and name.startswith("nookku-entry-")
    # The pod has only values of the template, of the config and of the 3 keys of the request.
    assert answer["request"] == pod_template.pod(
        CONFIG, pod_template.ENTRY, name, request, cluster.server_address[:2]
    )
    assert cluster.calls == [("POST", PODS)]
    # The pod object of the cluster API comes with no change of a byte.
    assert body == b'{"request": ' + json.dumps(answer["request"]).encode() + (
        b', "pod": ' + cluster.answers[0] + b"}"
    )
    assert answer["pod"]["metadata"]["uid"]
    status, body = _call(service, "GET", f"/v1/pods/{name}")
    assert (status, body) == (200, cluster.answers[1])
    assert cluster.calls[1] == ("GET", f"{PODS}/{name}")
    assert _call(service, "DELETE", f"/v1/pods/{name}") == (200, b"{}")
    assert cluster.calls[2] == ("DELETE", f"{PODS}/{name}")
    assert cluster.pods.pods[name].deleted
    # After the delete, the name is not a pod of the service: no call of the cluster API.
    for method in ("GET", "DELETE"):
        status, body = _call(service, method, f"/v1/pods/{name}")
        assert (status, _reason(body)) == (404, pod_starter.NOT_MADE)
    assert len(cluster.calls) == 3


def test_a_probe_makes_a_pod_with_no_entry_label(service: Service, cluster: FakeCluster) -> None:
    request = _request()
    status, body = _call(service, "POST", "/v1/probes", request)
    assert status == 200
    sent = json.loads(body)["request"]
    name = sent["metadata"]["name"]
    assert name.startswith("nookku-probe-")
    assert sent == pod_template.pod(
        CONFIG, pod_template.PROBE, name, request, cluster.server_address[:2]
    )
    assert sent["spec"]["containers"][0]["image"] == TRUSTED_IMAGE
    assert sent["metadata"]["labels"][pod_template.COMPONENT] == "probe"
    assert _call(service, "GET", f"/v1/pods/{name}")[0] == 200


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer toy-workspace-token-0123456789abcdefghiX"},
        {"Authorization": f"Basic {TOKEN}"},
        {"Authorization": f"bearer {TOKEN}"},
        {"Authorization": TOKEN},
        {"Authorization": f"Bearer {TOKEN} "},
        {"Authorization": "Bearer "},
        {"Authorization": "Bearer é" + TOKEN[1:]},
        {"X-Nookku-Token": TOKEN},
    ],
    ids=["none", "wrong", "basic", "case", "bare", "space", "empty", "not_ascii", "other_header"],
)
def test_a_request_with_no_token_of_the_workspace_gets_401_and_no_other_data(
    headers: dict[str, str], service: Service, cluster: FakeCluster
) -> None:
    made = json.loads(_call(service, "POST", "/v1/pods", _request())[1])
    name = made["request"]["metadata"]["name"]
    calls = len(cluster.calls)
    encoded = {key: value.encode("utf-8").decode("latin-1") for key, value in headers.items()}
    for method, path, body in (
        ("POST", "/v1/pods", _request()),
        ("POST", "/v1/probes", _request()),
        ("POST", "/v1/pods", b"not json"),
        ("GET", f"/v1/pods/{name}", None),
        ("DELETE", f"/v1/pods/{name}", None),
        ("GET", "/v1/pods/toy-shop-agent", None),
        ("POST", "/v1/other", None),
    ):
        assert _call(service, method, path, body, None, encoded) == (401, b"{}")
    assert len(cluster.calls) == calls
    assert not cluster.pods.pods[name].deleted


def test_two_authorization_headers_get_401(service: Service) -> None:
    with socket.create_connection((ADDRESS, service.server_address[1]), timeout=10) as sock:
        header = f"Authorization: Bearer {TOKEN}\r\n"
        sock.sendall(f"GET /v1/pods/x HTTP/1.1\r\n{header}{header}\r\n".encode())
        assert sock.recv(4096).startswith(b"HTTP/1.0 401 ")


def test_the_token_check_comes_before_the_read_of_the_body(service: Service) -> None:
    with socket.create_connection((ADDRESS, service.server_address[1]), timeout=10) as sock:
        # The body never comes. A service that reads it first gives no answer.
        sock.sendall(b"POST /v1/pods HTTP/1.1\r\nContent-Length: 200000\r\n\r\n")
        assert sock.recv(4096).startswith(b"HTTP/1.0 401 ")


def test_the_token_compare_is_constant_time(
    service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[bytes, bytes]] = []

    def compare(a: bytes, b: bytes) -> bool:
        seen.append((a, b))
        return a == b

    monkeypatch.setattr(pod_starter.hmac, "compare_digest", compare)
    assert _call(service, "GET", "/v1/pods/x", token="toy-shop")[0] == 401
    assert _call(service, "GET", "/v1/pods/x")[0] == 404
    assert seen == [(b"toy-shop", TOKEN.encode()), (TOKEN.encode(), TOKEN.encode())]


CASES = json.loads(
    (
        Path(__file__).resolve().parent.parent
        / "conformance"
        / "gate_entry_trust"
        / "pod_template.json"
    ).read_text()
)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"namespace": "kube-system"}, pod_template.NOT_OBJECT),
        ({"image": "registry.example/other-shop:1"}, pod_template.NOT_OBJECT),
        ({"runner": ""}, pod_template.BAD_RUNNER),
        ({"address": {"host": "stock.toy-shop.svc", "port": 1, "token": RUNNER_TOKEN}}, None),
        ({"limits": {"deadline": 3601}}, pod_template.BAD_LIMITS),
        ({"limits": {"deadline": 60, "memory": "64Gi"}}, pod_template.BAD_LIMITS),
    ],
    ids=["namespace", "image", "runner", "address", "deadline", "memory"],
)
def test_a_request_that_breaks_a_rule_gets_400_and_makes_no_pod(
    change: dict[str, Any], reason: str | None, service: Service, cluster: FakeCluster
) -> None:
    for path in ("/v1/pods", "/v1/probes"):
        status, body = _call(service, "POST", path, _request(**change))
        assert (status, _reason(body)) == (400, reason or pod_template.BAD_ADDRESS)
    assert cluster.calls == []


@pytest.mark.parametrize(
    ("body", "headers", "status", "reason"),
    [
        (b"not json", {}, 400, "the request body is not JSON"),
        (b"\xff\xfe", {}, 400, "the request body is not JSON"),
        (b'{"runner": "a", "runner": "b"}', {}, 400, "the request body is not JSON"),
        (b"[" * 100000 + b"]" * 100000, {}, 400, "the request body is not JSON"),
        (b"null", {}, 400, pod_template.NOT_OBJECT),
        (b"[]", {}, 400, pod_template.NOT_OBJECT),
        (b"{}", {"Content-Length": "x"}, 411, "the request needs Content-Length"),
        (b"{}", {"Content-Length": "-2"}, 411, "the request needs Content-Length"),
        (b"{}", {"Content-Length": "+2"}, 411, "the request needs Content-Length"),
        (b"{}", {"Content-Length": "262145"}, 413, "the request body has more than 262144 bytes"),
        (b"{}", {"Content-Length": "9" * 5000}, 413, "the request body has more than 262144 bytes"),
    ],
    ids=[
        "text",
        "bytes",
        "duplicate",
        "deep",
        "null",
        "list",
        "word",
        "minus",
        "plus",
        "large",
        "digits",
    ],
)
def test_a_body_that_breaks_a_rule_is_refused(
    body: bytes,
    headers: dict[str, str],
    status: int,
    reason: str,
    service: Service,
    cluster: FakeCluster,
) -> None:
    with socket.create_connection((ADDRESS, service.server_address[1]), timeout=10) as sock:
        length = headers.get("Content-Length", str(len(body)))
        head = f"POST /v1/pods HTTP/1.1\r\nAuthorization: Bearer {TOKEN}\r\n"
        sock.sendall((head + f"Content-Length: {length}\r\n\r\n").encode() + body)
        answer = b""
        while block := sock.recv(65536):
            answer += block
    assert answer.startswith(f"HTTP/1.0 {status} ".encode())
    assert _reason(answer.split(b"\r\n\r\n", 1)[1]) == reason
    assert cluster.calls == []


def test_a_request_with_no_content_length_is_refused(service: Service) -> None:
    with socket.create_connection((ADDRESS, service.server_address[1]), timeout=10) as sock:
        head = f"POST /v1/pods HTTP/1.1\r\nAuthorization: Bearer {TOKEN}\r\n"
        sock.sendall((head + "Transfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n").encode())
        assert sock.recv(4096).startswith(b"HTTP/1.0 411 ")


def test_a_body_that_is_shorter_than_its_length_is_refused(
    service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    with socket.create_connection((ADDRESS, service.server_address[1]), timeout=10) as sock:
        head = f"POST /v1/pods HTTP/1.1\r\nAuthorization: Bearer {TOKEN}\r\n"
        sock.sendall((head + "Content-Length: 20\r\n\r\n{}").encode())
        sock.shutdown(socket.SHUT_WR)
        assert sock.recv(4096).startswith(b"HTTP/1.0 400 ")


@pytest.mark.parametrize(
    "path",
    [
        "/v1/pods/toy-shop-agent",
        "/v1/pods/nookku-entry-0000000000000000",
        "/v1/pods/",
        "/v1/pods",
        "/v1/pods/NAME/log",
        "/v1/pods/NAME/../NAME",
        "/v1/pods/NAME?watch=1",
        "/v1/pods/NAME%2F..%2F..%2Fkube-system%2Fpods%2Fkube-apiserver",
        "/v1/pods/../../../kube-system/pods/kube-apiserver",
        "/v1/probes/NAME",
        "/api/v1/namespaces/kube-system/pods",
        "/",
    ],
)
def test_a_read_or_a_delete_of_a_pod_that_the_service_did_not_make_is_refused(
    path: str, service: Service, cluster: FakeCluster
) -> None:
    made = json.loads(_call(service, "POST", "/v1/pods", _request())[1])
    name = made["request"]["metadata"]["name"]
    for method in ("GET", "DELETE"):
        status, body = _call(service, method, path.replace("NAME", name))
        assert (status, _reason(body)) == (404, pod_starter.NOT_MADE)
    assert cluster.calls == [("POST", PODS)]
    assert not cluster.pods.pods[name].deleted


def test_a_post_to_another_path_is_refused(service: Service, cluster: FakeCluster) -> None:
    for path in ("/v1/other", "/v1/pods/", "/v1/pods?dryRun=All", f"{PODS}", "/"):
        status, body = _call(service, "POST", path, _request())
        assert (status, _reason(body)) == (404, "the pod starter has no such operation")
    for method in ("PUT", "PATCH", "HEAD", "OPTIONS"):
        assert _call(service, method, "/v1/pods", _request())[0] == 501
    assert cluster.calls == []


def test_each_call_of_the_cluster_api_is_in_the_namespace_of_the_config(
    service: Service, cluster: FakeCluster
) -> None:
    for path in ("/v1/pods", "/v1/probes"):
        name = json.loads(_call(service, "POST", path, _request())[1])["pod"]["metadata"]["name"]
        _call(service, "GET", f"/v1/pods/{name}")
        _call(service, "DELETE", f"/v1/pods/{name}")
    assert len(cluster.calls) == 6
    assert all(path == PODS or path.startswith(PODS + "/nookku-") for _, path in cluster.calls)
    assert {pod.sent["metadata"]["namespace"] for pod in cluster.pods.pods.values()} == {NAMESPACE}


def test_a_failed_create_gives_502_with_no_data_of_the_cluster(
    service: Service, cluster: FakeCluster
) -> None:
    cluster.fail = {"POST": 403}
    status, body = _call(service, "POST", "/v1/pods", _request())
    assert (status, _reason(body)) == (502, "the cluster API gave the status 403")
    assert b"toy cluster" not in body
    # The cluster can have the pod after a failed call: the service deletes the name.
    assert [method for method, _ in cluster.calls] == ["POST", "DELETE"]
    name = cluster.calls[1][1].rsplit("/", 1)[1]
    assert pod_template.is_name(name)


def _wait(done: Any) -> None:
    end = time.monotonic() + 10
    while not done():
        assert time.monotonic() < end
        time.sleep(0.02)


def _deletes(cluster: FakeCluster) -> int:
    return sum(method == "DELETE" for method, _ in cluster.calls)


def test_a_failed_create_gets_a_second_delete(
    service: Service, cluster: FakeCluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cluster can make the pod after the first delete of the service."""
    monkeypatch.setattr(pod_starter, "RETRY", 0.1)
    cluster.fail = {"POST": 504}
    assert _call(service, "POST", "/v1/pods", _request())[0] == 502
    [name] = service._pods
    _wait(lambda: not service._pods)
    assert cluster.calls == [("POST", PODS)] + 2 * [("DELETE", f"{PODS}/{name}")]


def test_a_failed_delete_is_tried_again_and_gives_a_log_line_with_no_secret(
    service: Service,
    cluster: FakeCluster,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(pod_starter, "RETRY", 0.1)
    name = json.loads(_call(service, "POST", "/v1/pods", _request())[1])["pod"]["metadata"]["name"]
    service.quiet = False
    cluster.fail = {"DELETE": 500}
    assert _call(service, "DELETE", f"/v1/pods/{name}")[0] == 502
    _wait(lambda: _deletes(cluster) >= 3)
    assert service.made(name) and not cluster.pods.pods[name].deleted
    cluster.fail = {}
    _wait(lambda: not service.made(name))
    assert cluster.pods.pods[name].deleted
    lines = capsys.readouterr().err
    line = f"nookku pod-starter: cannot delete the pod {name}: the cluster API gave the status 500"
    assert lines.splitlines().count(line) >= 3
    for secret in (TOKEN, RUNNER_TOKEN, cluster.token, "a detail of the toy cluster"):
        assert secret not in lines


def test_the_service_deletes_a_pod_and_frees_its_name_after_the_deadline(
    service: Service, cluster: FakeCluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pod_starter, "PODS", 1)
    monkeypatch.setattr(pod_starter, "MARGIN", 1.0)
    request = _request(limits={"deadline": 1})
    name = json.loads(_call(service, "POST", "/v1/pods", request)[1])["pod"]["metadata"]["name"]
    assert _call(service, "POST", "/v1/pods", request)[0] == 503
    assert _call(service, "GET", f"/v1/pods/{name}")[0] == 200
    _wait(lambda: not service.made(name))
    assert cluster.pods.pods[name].deleted
    assert _call(service, "POST", "/v1/pods", request)[0] == 200
    # At the end of a pod, the name is free also after a failed delete.
    cluster.fail = {"DELETE": 500}
    _wait(lambda: not service._pods)


def test_the_service_keeps_the_name_of_a_probe_pod_for_the_deadline_of_that_pod(
    service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The request has the deadline of an entry pod, but a probe pod has a lower one.
    monkeypatch.setattr(pod_template, "PROBE_DEADLINE", 1)
    monkeypatch.setattr(pod_starter, "MARGIN", 1.0)
    answer = _call(service, "POST", "/v1/probes", _request(limits={"deadline": 3600}))[1]
    name = json.loads(answer)["pod"]["metadata"]["name"]
    assert service.made(name)
    _wait(lambda: not service.made(name))


def test_a_request_with_no_token_holds_a_connection_only_for_the_header_limit(
    service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pod_starter, "HEADER_LIMIT", 0.3)
    address = (ADDRESS, service.server_address[1])
    with socket.create_connection(address, timeout=10) as idle:
        start = time.monotonic()
        assert idle.recv(1) == b""
        assert time.monotonic() - start < 5
    # After the token check, the body has the longer limit.
    body = json.dumps(_request()).encode()
    with socket.create_connection(address, timeout=10) as sock:
        head = f"POST /v1/pods HTTP/1.1\r\nAuthorization: Bearer {TOKEN}\r\n"
        sock.sendall((head + f"Content-Length: {len(body)}\r\n\r\n").encode())
        time.sleep(1.0)
        sock.sendall(body)
        assert sock.recv(4096).startswith(b"HTTP/1.0 200 ")
    assert pod_starter.HEADER_LIMIT < pod_starter.REQUEST_LIMIT


def test_a_create_answer_that_is_not_json_gives_502_and_deletes_the_pod(
    service: Service, cluster: FakeCluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = Cluster.create
    monkeypatch.setattr(Cluster, "create", lambda self, pod: real(self, pod)[:-9])
    status, body = _call(service, "POST", "/v1/pods", _request())
    assert (status, _reason(body)) == (502, "the create answer is not JSON")
    (pod,) = cluster.pods.pods.values()
    assert pod.deleted
    monkeypatch.setattr(Cluster, "create", lambda self, pod: b"[1]")
    assert _call(service, "POST", "/v1/pods", _request())[0] == 502


def test_a_read_answer_that_is_not_json_gives_502(
    service: Service, cluster: FakeCluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The error names the cluster API, not the pod starter (#881)."""
    name = json.loads(_call(service, "POST", "/v1/pods", _request())[1])["pod"]["metadata"]["name"]
    monkeypatch.setattr(Cluster, "_call", lambda *_: (200, b""))
    status, body = _call(service, "GET", f"/v1/pods/{name}")
    assert (status, _reason(body)) == (502, "the read answer is not JSON")


def test_a_failed_read_or_delete_gives_502_and_keeps_the_pod_of_the_service(
    service: Service, cluster: FakeCluster
) -> None:
    name = json.loads(_call(service, "POST", "/v1/pods", _request())[1])["pod"]["metadata"]["name"]
    cluster.fail = {"GET": 500, "DELETE": 500}
    for method in ("GET", "DELETE"):
        status, body = _call(service, method, f"/v1/pods/{name}")
        assert (status, _reason(body)) == (502, "the cluster API gave the status 500")
        assert b"toy cluster" not in body
    cluster.fail = {}
    assert _call(service, "DELETE", f"/v1/pods/{name}") == (200, b"{}")


def test_a_read_of_a_pod_that_the_cluster_does_not_have_gives_502(
    service: Service, cluster: FakeCluster
) -> None:
    name = json.loads(_call(service, "POST", "/v1/pods", _request())[1])["pod"]["metadata"]["name"]
    cluster.pods.remove(name)
    status, body = _call(service, "GET", f"/v1/pods/{name}")
    assert (status, _reason(body)) == (502, "the cluster API gave the status 404")
    # The goal of a delete is a cluster with no such pod.
    assert _call(service, "DELETE", f"/v1/pods/{name}") == (200, b"{}")


def test_an_answer_of_the_cluster_api_above_a_limit_gives_502(
    service: Service, cluster: FakeCluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = json.loads(_call(service, "POST", "/v1/pods", _request())[1])["pod"]["metadata"]["name"]
    monkeypatch.setattr(pod_starter, "API_BYTES", 4096)
    cluster.pad = 200_000
    status, body = _call(service, "GET", f"/v1/pods/{name}")
    assert (status, _reason(body)) == (502, "the answer of the cluster API is above a limit")
    cluster.pad = 0
    monkeypatch.setattr(pod_starter, "API_LIMIT", 0.3)
    cluster.hold = 1.0
    start = time.monotonic()
    status, body = _call(service, "GET", f"/v1/pods/{name}")
    assert (status, _reason(body)) == (502, "the cluster API did not answer")
    assert time.monotonic() - start < 0.9
    cluster.hold = 0.0


def test_the_service_reads_the_token_of_the_service_account_for_each_call(
    service: Service, cluster: FakeCluster
) -> None:
    assert _call(service, "POST", "/v1/pods", _request())[0] == 200
    cluster.token = "toy-service-account-token-2"
    status, body = _call(service, "POST", "/v1/pods", _request())
    assert (status, _reason(body)) == (502, "the cluster API gave the status 401")
    cluster.token_file.write_text(cluster.token)
    assert _call(service, "POST", "/v1/pods", _request())[0] == 200
    cluster.token_file.write_text("toy\r\nX-Toy: shop")
    status, body = _call(service, "POST", "/v1/pods", _request())
    assert (status, _reason(body)) == (502, "the cluster API did not answer")
    cluster.token_file.unlink()
    status, body = _call(service, "POST", "/v1/pods", _request())
    assert (status, _reason(body)) == (502, "cannot read the token of the service account")


def test_the_service_has_a_limit_of_pods(service: Service, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pod_starter, "PODS", 1)
    first = json.loads(_call(service, "POST", "/v1/pods", _request())[1])
    status, body = _call(service, "POST", "/v1/probes", _request())
    assert (status, _reason(body)) == (503, "the pod starter has 1 pods")
    name = first["pod"]["metadata"]["name"]
    assert _call(service, "DELETE", f"/v1/pods/{name}")[0] == 200
    assert _call(service, "POST", "/v1/probes", _request())[0] == 200


def test_the_service_has_a_limit_of_connections_and_of_time(
    cluster: FakeCluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Service, "connection_limit", 1)
    monkeypatch.setattr(pod_starter, "HEADER_LIMIT", 0.5)
    api = Cluster(cluster.url, NAMESPACE, cluster.token_file, None)
    service = Service((ADDRESS, 0), CONFIG, TOKEN, api)
    threading.Thread(target=service.serve_forever, daemon=True).start()
    try:
        with socket.create_connection((ADDRESS, service.server_address[1]), timeout=10) as idle:
            idle.sendall(b"POST /v1/pods HTTP/1.1\r\n")
            time.sleep(0.1)
            with socket.create_connection((ADDRESS, service.server_address[1])) as second:
                second.settimeout(10)
                assert second.recv(4096).startswith(b"HTTP/1.0 503 ")
            # The service cuts a connection that does not send its request in the time limit.
            start = time.monotonic()
            assert idle.recv(4096) == b""
            assert time.monotonic() - start < 5
        # The slot of the cut connection is free again.
        end = time.monotonic() + 5
        while _call(service, "GET", "/v1/pods/x")[0] != 404:
            assert time.monotonic() < end
            time.sleep(0.05)
    finally:
        service.shutdown()
        service.server_close()


def test_a_service_with_a_config_that_is_not_valid_does_not_start(cluster: FakeCluster) -> None:
    api = Cluster(cluster.url, NAMESPACE, cluster.token_file, None)
    with pytest.raises(ConfigError, match="the config value image is not valid"):
        Service((ADDRESS, 0), {**CONFIG, "image": "registry.example/toy-shop:1"}, TOKEN, api)
    for token in ("", "toy-shop", "t" * 31, "é" * 40, "toy shop\n" * 8):
        with pytest.raises(ConfigError, match="must have 32 printable ASCII characters"):
            Service((ADDRESS, 0), CONFIG, token, api)


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("http://10.96.0.1:443", "the URL of the cluster API must use https"),
        ("http://kubernetes.default.svc", "the URL of the cluster API must use https"),
        ("ftp://127.0.0.1", "the URL of the cluster API is not valid"),
        ("https://10.96.0.1/api", "the URL of the cluster API is not valid"),
        ("https://10.96.0.1?x=1", "the URL of the cluster API is not valid"),
        ("https://toy:shop@10.96.0.1", "the URL of the cluster API is not valid"),
        ("https://10.96.0.1:port", "the URL of the cluster API is not valid"),
        ("https://", "the URL of the cluster API is not valid"),
        ("10.96.0.1:443", "the URL of the cluster API is not valid"),
        ("https://127.0.0.1:6443", "the URL of the cluster API must not have a loopback address"),
        ("https://localhost:6443", "the URL of the cluster API must not have a loopback address"),
        ("https://api.toy-shop.invalid", "cannot find the address of the cluster API"),
    ],
)
def test_a_url_of_the_cluster_api_that_is_not_valid_is_refused(
    url: str, reason: str, tmp_path: Path
) -> None:
    with pytest.raises(ConfigError, match=reason):
        Cluster(url, NAMESPACE, tmp_path / "token", None)


def test_the_cluster_api_uses_https_with_the_ca_file(tmp_path: Path) -> None:
    api = Cluster("https://10.96.0.1", NAMESPACE, tmp_path / "token", None)
    assert (api._host, api._port) == ("10.96.0.1", 443)
    assert api._context is not None and api._context.check_hostname
    for file in (tmp_path / "none.crt", tmp_path):
        with pytest.raises(ConfigError, match="cannot read the CA file of the cluster API"):
            Cluster("https://10.96.0.1:6443", NAMESPACE, tmp_path / "token", file)
    assert Cluster("http://[::1]:8001", NAMESPACE, tmp_path / "token", None)._context is None
    assert pod_starter._api_url({}) is None
    environ = {"KUBERNETES_SERVICE_HOST": "10.96.0.1", "KUBERNETES_SERVICE_PORT": "443"}
    assert pod_starter._api_url(environ) == "https://10.96.0.1:443"
    environ["KUBERNETES_SERVICE_HOST"] = "fd00:10:96::1"
    assert pod_starter._api_url(environ) == "https://[fd00:10:96::1]:443"


def _args(*extra: str, token_file: Path) -> list[str]:
    return [
        "pod-starter",
        "--namespace",
        NAMESPACE,
        "--image",
        IMAGE,
        "--trusted-image",
        TRUSTED_IMAGE,
        "--token-file",
        str(token_file),
        "--listen",
        f"{ADDRESS}:0",
        *extra,
    ]


def test_the_command_refuses_a_config_that_is_not_valid(
    tmp_path: Path, cluster: FakeCluster, capsys: pytest.CaptureFixture[str], monkeypatch: Any
) -> None:
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST", raising=False)
    file = tmp_path / "token"
    file.write_text(TOKEN + "\n")
    api = ["--api", cluster.url, "--api-token-file", str(cluster.token_file)]
    for extra, reason in (
        ([], "give --api, or run the pod starter in a pod of the cluster"),
        ([*api, "--image", "registry.example/toy-shop:1"], "the config value image is not valid"),
        (
            [*api, "--trusted-image", "registry.example/nookku:1"],
            "the config value trusted_image is",
        ),
        ([*api, "--memory", "1024Mi"], "the config value memory is not valid"),
        ([*api, "--user", "0"], "the config value user is not valid"),
        ([*api, "--deadline", "86401"], "the config value deadline is not valid"),
        ([*api, "--namespace", "Toy/Shop"], "the config value namespace is not valid"),
        (["--api", "http://10.96.0.1"], "the URL of the cluster API must use https"),
        ([*api, "--token-file", str(tmp_path / "none")], "cannot read the file of --token-file"),
        ([*api, "--listen", "192.0.2.1:8080"], "cannot listen on the address"),
    ):
        assert main(_args(*extra, token_file=file)) == 2
        assert f"nookku: {reason}" in capsys.readouterr().err
    file.write_text("toy-shop")
    assert main(_args(*api, token_file=file)) == 2
    assert "must have 32 printable ASCII characters" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(_args(*api, "--listen", "8080", token_file=file))


def test_the_command_serves_the_pod_starter_until_a_stop(
    tmp_path: Path, cluster: FakeCluster, capsys: pytest.CaptureFixture[str], monkeypatch: Any
) -> None:
    file = tmp_path / "token"
    file.write_text(TOKEN + "\n")
    parser = argparse.ArgumentParser()
    pod_starter.add_parser(parser.add_subparsers(dest="command"))
    api = ["--api", cluster.url, "--api-token-file", str(cluster.token_file)]
    args = parser.parse_args(_args(*api, "--cpu", "500m", token_file=file))
    service = pod_starter.service(args, {})
    try:
        assert service.config == {**CONFIG, "cpu": "500m"}
        threading.Thread(target=service.serve_forever, daemon=True).start()
        status, body = _call(service, "POST", "/v1/pods", _request())
        assert status == 200
        limits = json.loads(body)["request"]["spec"]["containers"][0]["resources"]["limits"]
        assert limits == {"cpu": "500m", "memory": "1Gi", "ephemeral-storage": "1Gi"}
    finally:
        service.shutdown()
        service.server_close()
    # The command line: the service stops with an interrupt, and the exit code is 0.
    seen: list[Service] = []

    def serve(self: Service, poll_interval: float = 0.5) -> None:
        seen.append(self)
        raise KeyboardInterrupt

    monkeypatch.setattr(Service, "serve_forever", serve)
    monkeypatch.setattr(pod_starter.signal, "signal", lambda number, handler: None)
    assert main(_args(*api, token_file=file)) == 0
    assert "listening on 127.0.0.1:" in capsys.readouterr().err
    assert len(seen) == 1 and seen[0].socket.fileno() == -1
    with pytest.raises(SystemExit) as stop:
        pod_starter._stop()
    assert stop.value.code == 0


def test_a_log_line_of_the_service_has_no_data_of_a_request(
    service: Service, capsys: pytest.CaptureFixture[str]
) -> None:
    service.quiet = False
    request = _request()
    assert _call(service, "POST", "/v1/pods", request)[0] == 200
    assert _call(service, "GET", "/v1/pods/x", token="toy-shop-secret")[0] == 401
    lines = capsys.readouterr().err.splitlines()
    assert lines == ["nookku pod-starter: POST 200", "nookku pod-starter: GET 401"]


# The client of the bridge.


def test_the_client_makes_the_4_operations(client: HttpStarter, cluster: FakeCluster) -> None:
    request = _request()
    made = client.create(request)
    assert set(made) == {"request", "pod"}
    name = made["pod"]["metadata"]["name"]
    assert made["request"] == pod_template.pod(
        CONFIG, pod_template.ENTRY, name, request, cluster.server_address[:2]
    )
    assert client.read(name)["metadata"]["uid"] == made["pod"]["metadata"]["uid"]
    probe = client.probe(request)["pod"]["metadata"]["name"]
    assert probe.startswith("nookku-probe-")
    assert client.read(probe)["kind"] == "Pod"
    assert client.delete(name) is None and client.delete(probe) is None
    assert all(pod.deleted for pod in cluster.pods.pods.values())
    assert client.host == ADDRESS


def test_a_failed_operation_of_the_client_raises_an_error_with_the_reason(
    client: HttpStarter, cluster: FakeCluster, service: Service
) -> None:
    with pytest.raises(OSError, match="the pod starter gave the status 400: the runner text"):
        client.create(_request(runner=""))
    with pytest.raises(OSError, match="status 404: the pod starter did not make this pod"):
        client.read("nookku-entry-0000000000000000")
    cluster.fail = {"POST": 500}
    with pytest.raises(OSError, match="status 502: the cluster API gave the status 500"):
        client.probe(_request())
    # A name with another form makes no request.
    for name in ("toy-shop-agent", "nookku-entry-0000000000000000/log", "../x", ""):
        for operation in (client.read, client.delete):
            with pytest.raises(OSError, match="does not have a name of the pod starter"):
                operation(name)
    other = HttpStarter(ADDRESS, service.server_address[1], "t" * 40, ADDRESS)
    with pytest.raises(OSError, match=r"the pod starter gave the status 401$"):
        other.create(_request())
    gone = HttpStarter(ADDRESS, closed_port(), TOKEN, ADDRESS)
    with pytest.raises(OSError):
        gone.create(_request())


class _Answers(threading.Thread):
    """A server that gives one fixed answer to each connection."""

    def __init__(self, answer: bytes, hold: float = 0.0) -> None:
        super().__init__(daemon=True)
        self.listener = socket.create_server((ADDRESS, 0))
        self.listener.settimeout(0.02)
        self.port = self.listener.getsockname()[1]
        self.answer, self.hold = answer, hold
        self.ended = threading.Event()
        self.start()

    def run(self) -> None:
        while not self.ended.is_set():
            try:
                sock, _ = self.listener.accept()
            except TimeoutError:
                continue
            with sock:
                sock.settimeout(10)
                with suppress(OSError):
                    sock.recv(65536)
                    self.ended.wait(self.hold)
                    sock.sendall(self.answer)

    def close(self) -> None:
        """End the thread before the listener closes. The next listener of the process can get
        the same file descriptor, and a thread that starts accept() at that moment takes a
        connection of that listener (#881)."""
        self.ended.set()
        self.join()
        self.listener.close()


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (b"not json", "the answer of the pod starter is not JSON"),
        (b'{"pod": 1, "pod": 2}', "the answer of the pod starter is not JSON"),
        (b"\xff", "the answer of the pod starter is not JSON"),
        (b" " * 9000, "the answer of the pod starter is above a limit"),
    ],
    ids=["text", "duplicate", "bytes", "large"],
)
def test_an_answer_of_the_pod_starter_that_breaks_a_rule_is_an_error(
    body: bytes, reason: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pod_client, "ANSWER_BYTES", 8192)
    head = f"HTTP/1.0 200 OK\r\nContent-Length: {len(body)}\r\n\r\n"
    server = _Answers(head.encode() + body)
    try:
        with pytest.raises(OSError, match=reason):
            HttpStarter(ADDRESS, server.port, TOKEN, ADDRESS).read("nookku-entry-" + "0" * 16)
    finally:
        server.close()


def test_a_refusal_with_no_json_body_gives_its_status() -> None:
    """The service gives this answer above its limit of connections."""
    server = _Answers(b"HTTP/1.0 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n")
    try:
        with pytest.raises(OSError, match=r"the pod starter gave the status 503$"):
            HttpStarter(ADDRESS, server.port, TOKEN, ADDRESS).read("nookku-entry-" + "0" * 16)
    finally:
        server.close()


def test_an_answer_that_comes_1_byte_at_a_time_gets_no_more_time() -> None:
    listener = socket.create_server((ADDRESS, 0))
    ended = threading.Event()

    def drip() -> None:
        sock, _ = listener.accept()
        with sock, suppress(OSError):
            sock.sendall(b"HTTP/1.0 200 OK\r\nX-Toy: ")
            while not ended.wait(0.05):
                sock.sendall(b"a")

    thread = threading.Thread(target=drip, daemon=True)
    thread.start()
    connection = http.client.HTTPConnection(ADDRESS, listener.getsockname()[1])
    start = time.monotonic()
    try:
        with pytest.raises(OSError):
            pod_http.call(connection, "GET", "/", {}, None, 0.5, 4096)
        assert time.monotonic() - start < 5
    finally:
        ended.set()
        thread.join(10)
        listener.close()


def test_the_time_limit_of_a_call_includes_the_name_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The lookup ends after the limit. The call then sends no request: a late create could make
    a pod that nobody stops."""
    server = socket.create_server((ADDRESS, 0))
    free = threading.Event()

    def lookup(address: Any, *args: Any, **kwargs: Any) -> socket.socket:
        free.wait(10)
        return connect((ADDRESS, server.getsockname()[1]), *args, **kwargs)

    connect = socket.create_connection
    connection = http.client.HTTPConnection("pod-starter.toy-shop.svc", 8080)
    monkeypatch.setattr(connection, "_create_connection", lookup)
    start = time.monotonic()
    with server:
        with pytest.raises(OSError, match=r"no full answer came in 0\.3 seconds"):
            pod_http.call(connection, "POST", "/v1/pods", {}, b"{}", 0.3, 4096)
        assert time.monotonic() - start < 5
        free.set()
        server.settimeout(10)
        sock, _ = server.accept()
        with sock:
            sock.settimeout(10)
            assert sock.recv(4096) == b""


def test_the_time_limit_of_a_call_includes_the_tls_handshake() -> None:
    with socket.create_server((ADDRESS, 0)) as silent:
        connection = http.client.HTTPSConnection(ADDRESS, silent.getsockname()[1])
        start = time.monotonic()
        with pytest.raises(OSError):
            pod_http.call(connection, "GET", "/", {}, None, 0.3, 4096)
        assert time.monotonic() - start < 5


def test_an_answer_that_is_shorter_than_its_length_is_an_error() -> None:
    server = _Answers(b"HTTP/1.0 200 OK\r\nContent-Length: 20\r\n\r\n{}")
    connection = http.client.HTTPConnection(ADDRESS, server.port)
    try:
        with pytest.raises(OSError):
            pod_http.call(connection, "GET", "/", {}, None, 10, 4096)
    finally:
        server.close()


@pytest.mark.parametrize(
    "answer",
    [
        b"HTTP/1.0 200 OK",
        b"HTTP/1.0 200 OK\r\n",
        b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n",
        b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\nContent-Len",
        b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n\r\n{}",
    ],
    ids=["status", "status-line", "header", "header-name", "no-length"],
)
def test_an_answer_that_does_not_give_its_length_is_an_error(answer: bytes) -> None:
    """The answer can end inside its header. http.client then gives an empty body (#881)."""
    server = _Answers(answer)
    connection = http.client.HTTPConnection(ADDRESS, server.port)
    try:
        with pytest.raises(OSError, match="the answer is not complete"):
            pod_http.call(connection, "GET", "/", {}, None, 10, 4096)
    finally:
        server.close()


def test_an_answer_in_chunks_is_complete() -> None:
    server = _Answers(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n")
    connection = http.client.HTTPConnection(ADDRESS, server.port)
    try:
        assert pod_http.call(connection, "GET", "/", {}, None, 10, 4096) == (200, b"{}")
    finally:
        server.close()


def test_an_operation_of_the_client_has_a_time_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pod_client, "LIMIT", 0.3)
    server = _Answers(b"HTTP/1.0 200 OK\r\nContent-Length: 2\r\n\r\n{}", hold=2.0)
    try:
        start = time.monotonic()
        with pytest.raises(OSError):
            HttpStarter(ADDRESS, server.port, TOKEN, ADDRESS).read("nookku-entry-" + "0" * 16)
        assert time.monotonic() - start < 1.5
    finally:
        server.close()
    junk = _Answers(b"not http\r\n\r\n")
    try:
        with pytest.raises(OSError, match="the pod starter did not answer: the HTTP call failed"):
            HttpStarter(ADDRESS, junk.port, TOKEN, ADDRESS).read("nookku-entry-" + "0" * 16)
    finally:
        junk.close()


def test_the_client_of_the_variables_of_the_bridge(
    service: Service, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The toy pod starter is on the loopback address, which a real run refuses.
    monkeypatch.setattr(pod_peers, "bridge_address", lambda address: True)
    file = tmp_path / "token"
    file.write_text(TOKEN + "\n")
    url = f"http://{ADDRESS}:{service.server_address[1]}"
    environ = {pod_client.URL: url, pod_client.TOKEN_FILE: str(file)}
    client = pod_client.from_environment(environ)
    # The default pod address is the local address of a connection to the pod starter.
    assert client.host == ADDRESS
    assert client.create(_request())["pod"]["kind"] == "Pod"
    client = pod_client.from_environment({**environ, pod_client.ADDRESS: "10.244.1.5"})
    assert client.host == "10.244.1.5"
    client = pod_client.from_environment({**environ, pod_client.URL: url + "/"})
    assert client.host == ADDRESS


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({pod_client.URL: ""}, "the pod runner needs a pod starter. Set NOOKKU_POD_STARTER"),
        ({pod_client.URL: None}, "the pod runner needs a pod starter. Set NOOKKU_POD_STARTER"),
        ({pod_client.URL: "pod-starter:8080"}, "must have the form http://HOST:PORT"),
        ({pod_client.URL: "https://pod-starter:8080"}, "must have the form http://HOST:PORT"),
        ({pod_client.URL: "http://pod-starter"}, "must have the form http://HOST:PORT"),
        ({pod_client.URL: "http://pod-starter:8080/v1"}, "must have the form http://HOST:PORT"),
        ({pod_client.URL: "http://pod-starter:8080?x=1"}, "must have the form http://HOST:PORT"),
        ({pod_client.URL: "http://pod-starter:8080#x"}, "must have the form http://HOST:PORT"),
        ({pod_client.URL: "http://toy@pod-starter:8080"}, "must have the form http://HOST:PORT"),
        ({pod_client.URL: "http://pod-starter:port"}, "must have the form http://HOST:PORT"),
        ({pod_client.URL: "http://:8080"}, "must have the form http://HOST:PORT"),
        ({pod_client.TOKEN_FILE: None}, "Set NOOKKU_POD_STARTER_TOKEN_FILE"),
        ({pod_client.TOKEN_FILE: "none"}, "cannot read the file of NOOKKU_POD_STARTER_TOKEN_FILE"),
        ({pod_client.TOKEN_FILE: "short"}, "must have 32 printable ASCII characters or more"),
        ({pod_client.TOKEN_FILE: "bytes"}, "cannot read the file of NOOKKU_POD_STARTER_TOKEN_FILE"),
        ({pod_client.ADDRESS: "fd00:10:244::5"}, "needs an IPv4 address of the Workspace pod"),
        ({pod_client.ADDRESS: "workspace.toy-shop.svc"}, "needs an IPv4 address"),
        ({pod_client.ADDRESS: "10.244.01.5"}, "needs an IPv4 address"),
        ({pod_client.ADDRESS: "0.0.0.0"}, "needs an IPv4 address"),
        ({pod_client.ADDRESS: "224.0.0.1"}, "needs an IPv4 address"),
        ({pod_client.ADDRESS: "127.0.0.1"}, "needs an IPv4 address"),
        ({pod_client.ADDRESS: "169.254.1.1"}, "needs an IPv4 address"),
        # The local address of the connection to this pod starter is a loopback address.
        ({pod_client.ADDRESS: None}, "needs an IPv4 address of the Workspace pod"),
        ({pod_client.URL: "http://127.0.0.1:PORT"}, "cannot connect to the pod starter"),
    ],
)
def test_a_configuration_that_the_bridge_cannot_use_gives_its_reason(
    change: dict[str, str | None], reason: str, tmp_path: Path, service: Service
) -> None:
    (tmp_path / "token").write_text(TOKEN)
    (tmp_path / "short").write_text("toy-shop\n")
    (tmp_path / "bytes").write_bytes(b"\xff" * 40)
    environ: dict[str, Any] = {
        pod_client.URL: f"http://{ADDRESS}:{service.server_address[1]}",
        pod_client.TOKEN_FILE: "token",
        **change,
    }
    if environ[pod_client.TOKEN_FILE] is not None:
        environ[pod_client.TOKEN_FILE] = str(tmp_path / environ[pod_client.TOKEN_FILE])
    if environ[pod_client.URL]:
        environ[pod_client.URL] = environ[pod_client.URL].replace("PORT", str(closed_port()))
    environ = {key: value for key, value in environ.items() if value is not None}
    with pytest.raises(ClientError, match=reason):
        pod_client.from_environment(environ)
