"""The stop proof of an entry pod (SPEC.md section 7.15, "The pod runner")."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from nookku import gate_trust, pod_stop

ROOT = Path(__file__).resolve().parent.parent
GIVEN = json.loads((ROOT / "conformance" / "gate_entry_trust" / "pod_stop.json").read_text("utf-8"))
CASES = GIVEN["cases"]
REASONS = {
    pod_stop.NOT_CREATED,
    pod_stop.NOT_READ,
    pod_stop.OTHER_POD,
    pod_stop.RESTART_POLICY,
    pod_stop.CONTAINERS,
    pod_stop.SHARED,
    pod_stop.EPHEMERAL,
    pod_stop.NO_ENTRY_STATUS,
    pod_stop.RESTARTED,
    pod_stop.OTHER_CONTAINER,
    pod_stop.NOT_TERMINATED,
    pod_stop.NOT_STOP_EXIT,
    pod_stop.INIT_FAILED,
}


def _changed(case: dict[str, Any]) -> dict[str, Any]:
    """The 3 values of the file after the changes of a case (conformance/gate_entry_trust/
    README.md)."""
    values = {name: copy.deepcopy(GIVEN[name]) for name in ("created", "container_id", "read")}
    for change in case["changes"]:
        path = change["path"]
        if not path:
            values[change["in"]] = copy.deepcopy(change["value"])
            continue
        at = values[change["in"]]
        for key in path[:-1]:
            at = at[key]
        last = path[-1]
        if change.get("remove"):
            del at[last]
        elif isinstance(at, list) and last == len(at):
            at.append(copy.deepcopy(change["value"]))
        else:
            at[last] = copy.deepcopy(change["value"])
    return values


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_each_case_gives_its_reason(case: dict[str, Any]) -> None:
    values = _changed(case)
    found = pod_stop.problem(values["created"], values["container_id"], values["read"])
    assert found == case["expect"]


def test_the_cases_cover_each_reason_and_a_proven_stop() -> None:
    assert {c["expect"] for c in CASES} == REASONS | {None}
    assert len({c["name"] for c in CASES}) == len(CASES)


def test_the_given_pod_is_an_entry_pod_with_the_stop_exit_code() -> None:
    status = GIVEN["read"]["status"]["containerStatuses"][0]
    assert status["name"] == pod_stop.ENTRY
    assert status["state"]["terminated"]["exitCode"] == pod_stop.STOP_EXIT
    assert status["state"]["terminated"]["reason"] == pod_stop.STOP_REASON
    assert status["containerID"] == GIVEN["container_id"]


def test_the_proof_does_not_change_its_values() -> None:
    values = _changed(CASES[0])
    before = copy.deepcopy(values)
    assert pod_stop.problem(values["created"], values["container_id"], values["read"]) is None
    assert values == before


@pytest.mark.parametrize("value", [None, 7, "Pod", [], {"kind": "PodList"}, {"kind": ["Pod"]}])
def test_a_value_that_is_not_a_pod_object_is_no_proof(value: object) -> None:
    created, seen, read = GIVEN["created"], GIVEN["container_id"], GIVEN["read"]
    assert pod_stop.problem(value, seen, read) == pod_stop.NOT_CREATED
    assert pod_stop.problem(created, seen, value) == pod_stop.NOT_READ


@pytest.mark.parametrize("key", ["metadata", "spec", "status"])
@pytest.mark.parametrize("value", [None, 7, "text", [], [{}]])
def test_a_part_of_the_read_pod_with_a_wrong_type_is_no_proof(key: str, value: object) -> None:
    read = {**GIVEN["read"], key: value}
    assert pod_stop.problem(GIVEN["created"], GIVEN["container_id"], read) in REASONS


@pytest.mark.parametrize(
    "path",
    [
        ("containerStatuses",),
        ("containerStatuses", 0),
        ("containerStatuses", 0, "state"),
        ("containerStatuses", 0, "state", "terminated"),
        ("initContainerStatuses",),
        ("initContainerStatuses", 0),
        ("initContainerStatuses", 0, "state"),
        ("initContainerStatuses", 0, "state", "terminated"),
    ],
)
@pytest.mark.parametrize("value", [None, 7, "text", [], [[]], {}])
def test_a_part_of_the_status_with_a_wrong_type_is_no_proof(
    path: tuple[Any, ...], value: object
) -> None:
    read = copy.deepcopy(GIVEN["read"])
    at = read["status"]
    for key in path[:-1]:
        at = at[key]
    at[path[-1]] = value
    assert pod_stop.problem(GIVEN["created"], GIVEN["container_id"], read) in REASONS


def test_the_integer_1_is_not_the_value_true_or_false() -> None:
    # True is equal to 1 and False is equal to 0 in Python. The proof compares the types.
    read = copy.deepcopy(GIVEN["read"])
    read["spec"]["hostPID"] = 0
    assert pod_stop.problem(GIVEN["created"], GIVEN["container_id"], read) == pod_stop.SHARED
    read = copy.deepcopy(GIVEN["read"])
    read["status"]["initContainerStatuses"][0]["state"]["terminated"]["exitCode"] = False
    assert pod_stop.problem(GIVEN["created"], GIVEN["container_id"], read) == pod_stop.INIT_FAILED
    read = copy.deepcopy(GIVEN["read"])
    read["status"]["containerStatuses"][0]["state"]["terminated"]["exitCode"] = 3.0
    assert pod_stop.problem(GIVEN["created"], GIVEN["container_id"], read) == pod_stop.NOT_STOP_EXIT


RECORD = {"uid": "5b0e2f0c", "image": "registry.example/toy-shop@sha256:9f2b", "container_id": "c"}


def _manifest(trust: dict[str, str], **more: object) -> dict[str, object]:
    return {"entry_trust": trust, "entry_stopped": True, **more}


def test_a_manifest_proves_a_stop_only_for_the_runner_of_the_ledger() -> None:
    account, pod = gate_trust.ACCOUNT, gate_trust.POD
    assert gate_trust.proven(_manifest(account), account)
    assert gate_trust.proven(_manifest(pod, entry_pod=RECORD), pod)
    assert not gate_trust.proven(_manifest(account), pod)
    assert not gate_trust.proven(_manifest(account, entry_pod=RECORD), pod)
    assert not gate_trust.proven(_manifest(pod, entry_pod=RECORD), account)
    assert not gate_trust.proven(_manifest(pod, entry_pod=RECORD) | {"entry_stopped": False}, pod)
    assert not gate_trust.proven(_manifest(pod, entry_pod=RECORD) | {"entry_stopped": 1}, pod)
    assert not gate_trust.proven(None, pod)


@pytest.mark.parametrize(
    "record",
    [
        None,
        [],
        {},
        {**RECORD, "uid": ""},
        {**RECORD, "image": 7},
        {k: v for k, v in RECORD.items() if k != "container_id"},
    ],
)
def test_a_pod_manifest_needs_the_record_of_its_entry_pod(record: object) -> None:
    assert not gate_trust.proven(_manifest(gate_trust.POD, entry_pod=record), gate_trust.POD)
    assert not gate_trust.proven(_manifest(gate_trust.POD), gate_trust.POD)


def test_the_record_of_an_entry_pod_can_have_other_keys() -> None:
    manifest = _manifest(gate_trust.POD, entry_pod={**RECORD, "namespace": "toy-shop-entries"})
    assert gate_trust.proven(manifest, gate_trust.POD)


@pytest.mark.parametrize(
    "trust",
    [
        None,
        {},
        "untrusted",
        {"mode": "untrusted"},
        {"mode": "untrusted", "runner": "unknown"},
        {"mode": "untrusted", "runner": "pod", "image": "toy-shop"},
        {"mode": "trusted", "runner": "pod"},
    ],
)
def test_a_trust_object_that_is_not_exact_names_no_runner(trust: object) -> None:
    assert gate_trust.runner_of(trust) is None
    # A manifest with the same wrong object proves no stop.
    assert not gate_trust.proven({"entry_trust": trust, "entry_stopped": True}, trust)


def test_the_2_runners_are_the_2_exact_values() -> None:
    assert gate_trust.runner_of({"runner": "account", "mode": "untrusted"}) == gate_trust.ACCOUNT
    assert gate_trust.runner_of({"runner": "pod", "mode": "untrusted"}) == gate_trust.POD
    assert gate_trust.RUNNERS == (gate_trust.ACCOUNT, gate_trust.POD)


def _base(manifest: dict[str, object]) -> tuple[dict[str, object], dict[str, object]]:
    """The ledger pin and the evidence of a base test with the given manifest."""
    from nookku import seal

    data = {
        "manifest.json": json.dumps(manifest).encode(),
        "relay.jsonl": b"",
        "tap.jsonl": b"",
    }
    files = {name: seal.sha256_of(body) for name, body in data.items()}
    pin = {"base": "t-base", "files": files}
    return pin, {"exists": True, "seal": None, "copy": dict(files), "files": data}


@pytest.mark.parametrize("ledger", [gate_trust.ACCOUNT, gate_trust.POD])
@pytest.mark.parametrize("base", [gate_trust.ACCOUNT, gate_trust.POD])
def test_the_base_of_a_replay_check_needs_the_runner_of_the_ledger(
    ledger: dict[str, str], base: dict[str, str]
) -> None:
    from nookku import gate_base

    want = {"base": "t-base", "changed": 0, "recorded": False}
    pin, info = _base(_manifest(base, entry_pod=RECORD))
    problem = gate_base.problem(want, pin, info, ledger)
    if ledger == base:
        assert problem is None
    else:
        assert problem == (
            "The base test t-base does not record the untrusted entry mode and a proven stop."
        )
    # A ledger of the default mode does not read the mode of the base.
    assert gate_base.problem(want, {**pin, "files": pin["files"]}, info, None) is None
