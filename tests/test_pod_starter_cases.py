"""The hand-written cases of the pod starter, of the peer address check and of the probe (SPEC.md
section 7.15, "A run with the pod runner")."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from nookku import pod_entry, pod_init, pod_peers, pod_probe, pod_spec, pod_stop, pod_template

FOLDER = Path(__file__).resolve().parent.parent / "conformance" / "gate_entry_trust"


def _given(name: str) -> Any:
    return json.loads((FOLDER / name).read_text("utf-8"))


TEMPLATE = _given("pod_template.json")
PEERS = _given("pod_peers.json")
PROBE = _given("pod_probe.json")
INIT = _given("pod_init.json")
CONFIG = TEMPLATE["config"]
API = (TEMPLATE["api"]["host"], TEMPLATE["api"]["port"])


def _ids(cases: list[dict[str, Any]]) -> list[str]:
    return [case["name"] or "empty" for case in cases]


def _changed(base: Any, changes: list[dict[str, Any]]) -> Any:
    """A value after the changes of a case (conformance/gate_entry_trust/README.md)."""
    value = copy.deepcopy(base)
    for change in changes:
        new = "#" * change["repeat"] if "repeat" in change else change.get("value")
        path = change["path"]
        if not path:
            value = new
            continue
        at = value
        for key in path[:-1]:
            at = at[key]
        if change.get("remove"):
            del at[path[-1]]
        elif isinstance(at, list) and path[-1] == len(at):
            at.append(new)
        else:
            at[path[-1]] = new
    return value


@pytest.mark.parametrize("kind", [pod_template.ENTRY, pod_template.PROBE])
def test_the_template_gives_the_exact_pod_object_of_the_case_file(kind: str) -> None:
    assert pod_template.config_problem(CONFIG) is None
    assert pod_template.request_problem(TEMPLATE["request"], CONFIG["deadline"]) is None
    name = TEMPLATE[f"{kind}_name"]
    pod = pod_template.pod(CONFIG, kind, name, TEMPLATE["request"], API)
    # The text compare also checks the order of the keys and the type of each value.
    assert json.dumps(pod) == json.dumps(TEMPLATE[kind])
    assert pod_template.is_name(name)
    assert pod["metadata"]["labels"][pod_template.COMPONENT] == kind


@pytest.mark.parametrize("kind", [pod_template.ENTRY, pod_template.PROBE])
def test_a_pod_of_the_template_passes_the_check_of_a_created_pod(kind: str) -> None:
    """The cluster API adds default values to a pod. The bridge accepts the result."""
    sent = TEMPLATE[kind]
    created = copy.deepcopy(sent)
    created["metadata"]["uid"] = "8d3f5a17-2b6c-4e09-b1d4-7a9c0e2f4b68"
    created["spec"].update(dnsPolicy="ClusterFirst", schedulerName="default-scheduler")
    created["spec"].update(serviceAccountName="default", serviceAccount="default", priority=0)
    for container in created["spec"]["containers"] + created["spec"].get("initContainers", []):
        container.update(imagePullPolicy="IfNotPresent", terminationMessagePolicy="File")
    assert pod_spec.problem(sent, created) is None


def test_the_template_has_the_rules_of_the_design() -> None:
    """The values that keep the entry in its pod, in each container of the 2 kinds of pod."""
    for kind in (pod_template.ENTRY, pod_template.PROBE):
        spec = TEMPLATE[kind]["spec"]
        assert spec["automountServiceAccountToken"] is False
        assert spec["enableServiceLinks"] is False
        assert spec["restartPolicy"] == "Never"
        assert spec["securityContext"]["runAsNonRoot"] is True
        assert spec["securityContext"]["seccompProfile"] == {"type": "RuntimeDefault"}
        assert not {"hostNetwork", "hostPID", "hostIPC", "serviceAccountName"} & set(spec)
        containers = spec["containers"] + spec.get("initContainers", [])
        for container in containers:
            assert "@sha256:" in container["image"]
            assert container["command"][:4] == ["python3", "-I", "-S", "-c"]
            assert container["command"][5] == container["name"]
            assert container["securityContext"] == {
                "allowPrivilegeEscalation": False,
                "capabilities": {"drop": ["ALL"]},
                "readOnlyRootFilesystem": True,
            }
            limits = container["resources"]["limits"]
            assert set(limits) == {"cpu", "memory", "ephemeral-storage"}
            assert container["resources"]["requests"] == limits
    entry = TEMPLATE["entry"]["spec"]
    assert [c["name"] for c in entry["containers"]] == [pod_stop.ENTRY]
    assert entry["containers"][0]["volumeMounts"][0]["readOnly"] is True
    assert all("sizeLimit" in volume["emptyDir"] for volume in entry["volumes"])
    probe = TEMPLATE["probe"]["spec"]
    assert probe["containers"][0]["image"] == CONFIG["trusted_image"] != CONFIG["image"]
    assert probe["activeDeadlineSeconds"] == pod_template.PROBE_DEADLINE
    assert [c["name"] for c in probe["containers"]] == [pod_probe.PROBE]
    assert "volumes" not in probe and "initContainers" not in probe


@pytest.mark.parametrize("case", TEMPLATE["configs"], ids=_ids(TEMPLATE["configs"]))
def test_a_config_of_the_pod_starter_gives_its_reason(case: dict[str, Any]) -> None:
    assert pod_template.config_problem({**CONFIG, **case["change"]}) == case["expect"]


def test_a_config_with_no_value_for_a_key_is_not_valid() -> None:
    for key in pod_template.CONFIG:
        config = {k: v for k, v in CONFIG.items() if k != key}
        assert pod_template.config_problem(config) == pod_template.bad_config(key)
    keys = {key for case in TEMPLATE["configs"] for key in case["change"]}
    assert keys == set(pod_template.CONFIG) == set(CONFIG)


@pytest.mark.parametrize("case", TEMPLATE["requests"], ids=_ids(TEMPLATE["requests"]))
def test_a_request_to_the_pod_starter_gives_its_reason(case: dict[str, Any]) -> None:
    request = _changed(TEMPLATE["request"], case["change"])
    assert pod_template.request_problem(request, CONFIG["deadline"]) == case["expect"]


def test_the_cases_of_a_request_cover_each_reason() -> None:
    reasons = {
        pod_template.NOT_OBJECT,
        pod_template.BAD_RUNNER,
        pod_template.BAD_ADDRESS,
        pod_template.BAD_LIMITS,
    }
    assert {case["expect"] for case in TEMPLATE["requests"]} == reasons | {None}
    surrogate = {**TEMPLATE["request"], "runner": "print('\udcff')"}
    assert pod_template.request_problem(surrogate, 3600) == pod_template.BAD_RUNNER


@pytest.mark.parametrize("case", TEMPLATE["names"], ids=_ids(TEMPLATE["names"]))
def test_a_pod_name_has_the_form_of_the_pod_starter_or_not(case: dict[str, Any]) -> None:
    assert pod_template.is_name(case["name"]) is case["expect"]
    assert pod_template.is_name(None) is False


@pytest.mark.parametrize("case", PEERS["pods"], ids=_ids(PEERS["pods"]))
def test_a_pod_status_gives_the_addresses_of_the_pod(case: dict[str, Any]) -> None:
    assert pod_peers.addresses(case["status"]) == case["expect"]


@pytest.mark.parametrize("case", PEERS["peers"], ids=_ids(PEERS["peers"]))
def test_a_peer_address_is_permitted_or_not(case: dict[str, Any]) -> None:
    assert pod_peers.allowed(case["peer"], case["addresses"]) is case["expect"]
    guard = pod_peers.Guard()
    guard.permit(case["addresses"])
    assert guard((case["peer"], 40001)) is case["expect"]
    guard.clear()
    assert guard((case["peer"], 40001)) is False


@pytest.mark.parametrize("case", PEERS["runners"], ids=_ids(PEERS["runners"]))
def test_the_connections_of_the_runner_come_from_the_entry_pod_or_not(
    case: dict[str, Any],
) -> None:
    assert pod_peers.runner_allowed(case["peers"], case["status"]) is case["expect"]


@pytest.mark.parametrize("case", PEERS["bridges"], ids=_ids(PEERS["bridges"]))
def test_the_run_accepts_a_pod_address_of_the_bridge_or_not(case: dict[str, Any]) -> None:
    assert pod_peers.bridge_address(case["address"]) is case["expect"]


def test_a_guard_refuses_a_peer_that_is_not_an_address() -> None:
    guard = pod_peers.Guard()
    guard.permit(["10.244.1.7"])
    assert guard(("10.244.1.7", 40001, 0, 0)) is True
    for peer in (None, (), "10.244.1.7", b"10.244.1.7", (b"10.244.1.7", 40001)):
        assert guard(peer) is False


@pytest.mark.parametrize("case", PROBE["cases"], ids=_ids(PROBE["cases"]))
def test_the_probe_pod_gives_its_reason(case: dict[str, Any]) -> None:
    values = {name: PROBE[name] for name in ("created", "read")}
    for change in case["changes"]:
        values[change["in"]] = _changed(values[change["in"]], [change])
    assert pod_probe.problem(values["created"], values["read"]) == case["expect"]


def test_the_cases_of_the_probe_cover_each_reason() -> None:
    reasons = {
        pod_probe.NOT_CREATED,
        pod_probe.NOT_READ,
        pod_probe.OTHER_POD,
        pod_probe.OTHER_IMAGE,
        pod_probe.API_CONNECTED,
        pod_probe.NOT_ENDED,
        pod_probe.NO_PROBE_STATUS,
        pod_probe.RESTARTED,
        pod_probe.CONNECTED,
        pod_probe.OTHER_EXIT,
    }
    assert {case["expect"] for case in PROBE["cases"]} == reasons | {None}
    assert sum(case["expect"] is None for case in PROBE["cases"]) == 1


@pytest.mark.parametrize("case", INIT["cases"], ids=_ids(INIT["cases"]))
def test_an_init_container_permits_the_start_of_the_entry_or_gives_its_reason(
    case: dict[str, Any],
) -> None:
    values = {
        name: _changed(INIT[name], [c for c in case["changes"] if c["in"] == name])
        for name in ("created", "read")
    }
    assert pod_init.problem(values["created"], values["read"]) == case["expect"]


def test_each_reason_of_the_init_container_has_a_case() -> None:
    reasons = {
        pod_stop.NOT_CREATED,
        pod_stop.NOT_READ,
        pod_stop.INIT_FAILED,
        pod_init.OTHER_IMAGE,
        pod_init.NOT_ACTIVE,
    }
    assert {case["expect"] for case in INIT["cases"]} == reasons | {None}


def test_the_init_container_has_the_trusted_image_and_the_address_of_the_cluster_api() -> None:
    spec = TEMPLATE["entry"]["spec"]
    [first], [entry] = spec["initContainers"], spec["containers"]
    assert first["image"] == CONFIG["trusted_image"] and entry["image"] == CONFIG["image"]
    names = [{item["name"] for item in one["env"]} for one in (first, entry)]
    api = {pod_entry.API_HOST, pod_entry.API_PORT}
    assert api <= names[0] and not api & names[1]
