"""The deploy file of the pod starter (examples/pod-starter/pod-starter.yaml). The repo has no
YAML parser, so the test reads the small part of YAML that the file uses, and it refuses each
other form. The proof in a kind cluster applies the file to a real cluster."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

import pytest

from nookku import pod_starter, pod_template

FILE = Path(__file__).resolve().parent.parent / "examples" / "pod-starter" / "pod-starter.yaml"
_KEY = re.compile(r"([A-Za-z0-9./_-]+):(?: (.*))?")
_PLAIN = re.compile(r"[A-Za-z0-9/][A-Za-z0-9./_:@=-]*")


def _scalar(text: str) -> Any:
    """A value of one line: a JSON value, or a plain text with no character that YAML reads in
    another way."""
    if text[0] in '[{"' or text in ("true", "false") or text.isdigit():
        return json.loads(text)
    assert _PLAIN.fullmatch(text), text
    assert text not in ("null", "yes", "no", "on", "off", "~"), text
    return text


def _block(lines: list[tuple[int, str]], at: int, indent: int) -> tuple[Any, int]:
    """The mapping or the sequence that starts at a line with this indent."""
    if lines[at][1].startswith("- "):
        items = []
        while at < len(lines) and lines[at][0] == indent:
            assert lines[at][1].startswith("- "), lines[at]
            # The text after "- " is the first line of the item, with 2 more spaces of indent.
            lines[at] = (indent + 2, lines[at][1][2:])
            if _KEY.fullmatch(lines[at][1]):
                item, at = _block(lines, at, indent + 2)
            else:
                item, at = _scalar(lines[at][1]), at + 1
            items.append(item)
        assert at == len(lines) or lines[at][0] < indent, lines[at]
        return items, at
    out: dict[str, Any] = {}
    while at < len(lines) and lines[at][0] == indent:
        found = _KEY.fullmatch(lines[at][1])
        assert found, lines[at]
        key, text = found.group(1), found.group(2)
        assert key not in out, key
        if text is not None:
            out[key], at = _scalar(text), at + 1
        else:
            assert lines[at + 1][0] > indent, lines[at]
            out[key], at = _block(lines, at + 1, lines[at + 1][0])
    assert at == len(lines) or lines[at][0] < indent, lines[at]
    return out, at


def _documents() -> list[dict[str, Any]]:
    out = []
    for text in FILE.read_text("utf-8").split("\n---\n"):
        lines = []
        for line in text.splitlines():
            assert "\t" not in line and line == line.rstrip(), line
            if line.lstrip().startswith("#") or not line:
                continue
            assert " #" not in line, line
            lines.append((len(line) - len(line.lstrip(" ")), line.lstrip(" ")))
        document, end = _block(lines, 0, 0)
        assert end == len(lines)
        out.append(document)
    return out


DOCUMENTS = _documents()
STARTER, ENTRIES = "nookku-pod-starter", "nookku-entries"
WORKSPACE = {
    "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "toy-shop-workspace"}},
    "podSelector": {"matchLabels": {"app.kubernetes.io/name": "toy-shop-workspace"}},
}
STARTER_LABELS = {"app.kubernetes.io/name": "nookku", "app.kubernetes.io/component": "pod-starter"}


def _one(kind: str, name: str) -> dict[str, Any]:
    found = [d for d in DOCUMENTS if d["kind"] == kind and d["metadata"]["name"] == name]
    assert len(found) == 1, (kind, name)
    return found[0]


def test_the_reader_of_the_test_refuses_other_yaml() -> None:
    assert _scalar('["create", "get"]') == ["create", "get"]
    assert _scalar("8080") == 8080 and _scalar("true") is True and _scalar("{}") == {}
    for text in ("yes", "null", "a b", "*anchor", "&anchor", "|", ">", "'text'", "a: b"):
        with pytest.raises(AssertionError):
            _scalar(text)


def test_the_file_has_exactly_the_objects_of_the_design() -> None:
    kinds = sorted((d["kind"], d["metadata"]["name"]) for d in DOCUMENTS)
    assert kinds == [
        ("Deployment", STARTER),
        ("Namespace", ENTRIES),
        ("Namespace", STARTER),
        ("NetworkPolicy", "default-deny"),
        ("NetworkPolicy", "entry-to-workspace"),
        ("NetworkPolicy", "pod-starter-to-cluster-api"),
        ("NetworkPolicy", "workspace-to-pod-starter"),
        ("Role", STARTER),
        ("RoleBinding", STARTER),
        ("Service", STARTER),
        ("ServiceAccount", STARTER),
    ]
    # No object for the whole cluster, and no secret value.
    assert not {"ClusterRole", "ClusterRoleBinding", "Secret"} & {d["kind"] for d in DOCUMENTS}
    for document in DOCUMENTS:
        if document["kind"] != "Namespace":
            assert document["metadata"]["namespace"] in (STARTER, ENTRIES)


def test_each_namespace_enforces_the_restricted_level() -> None:
    for name in (STARTER, ENTRIES):
        labels = _one("Namespace", name)["metadata"]["labels"]
        assert labels == {"pod-security.kubernetes.io/enforce": "restricted"}


def test_the_role_permits_only_create_get_and_delete_of_a_pod_in_the_entry_namespace() -> None:
    role = _one("Role", STARTER)
    assert role["metadata"]["namespace"] == ENTRIES
    assert role["rules"] == [
        {"apiGroups": [""], "resources": ["pods"], "verbs": ["create", "get", "delete"]}
    ]
    binding = _one("RoleBinding", STARTER)
    assert binding["metadata"]["namespace"] == ENTRIES
    assert binding["subjects"] == [
        {"kind": "ServiceAccount", "name": STARTER, "namespace": STARTER}
    ]
    assert binding["roleRef"] == {
        "apiGroup": "rbac.authorization.k8s.io",
        "kind": "Role",
        "name": STARTER,
    }
    assert _one("ServiceAccount", STARTER)["metadata"]["namespace"] == STARTER


def test_the_network_policies_permit_only_the_connections_of_the_design() -> None:
    deny = _one("NetworkPolicy", "default-deny")
    assert deny["metadata"]["namespace"] == ENTRIES
    # Each pod of the namespace, the 2 directions, and no rule that permits a connection.
    assert deny["spec"] == {"podSelector": {}, "policyTypes": ["Ingress", "Egress"]}
    entry = _one("NetworkPolicy", "entry-to-workspace")
    assert entry["metadata"]["namespace"] == ENTRIES
    labels = pod_template.pod(
        {**dict.fromkeys(pod_template.CONFIG, "x"), "user": 1},
        pod_template.ENTRY,
        "nookku-entry-0000000000000000",
        {
            "runner": "x",
            "address": {"host": "x", "port": 1, "token": "x"},
            "limits": {"deadline": 1},
        },
        ("10.96.0.1", 443),
    )["metadata"]["labels"]
    assert entry["spec"] == {
        "podSelector": {"matchLabels": labels},
        "policyTypes": ["Egress"],
        # One element with the 2 selectors: a pod with the label in the namespace with the label.
        "egress": [{"to": [WORKSPACE]}],
    }
    starter = _one("NetworkPolicy", "workspace-to-pod-starter")
    assert starter["metadata"]["namespace"] == STARTER
    assert starter["spec"] == {
        "podSelector": {"matchLabels": STARTER_LABELS},
        "policyTypes": ["Ingress"],
        "ingress": [{"from": [WORKSPACE], "ports": [{"protocol": "TCP", "port": 8080}]}],
    }


def test_the_namespace_of_the_pod_starter_connects_only_to_the_cluster_api() -> None:
    policy = _one("NetworkPolicy", "pod-starter-to-cluster-api")
    assert policy["metadata"]["namespace"] == STARTER
    # An address of the documentation range: the person who applies the file must replace it.
    api = {"to": [{"ipBlock": {"cidr": "192.0.2.1/32"}}]}
    assert policy["spec"] == {
        "podSelector": {},
        "policyTypes": ["Egress"],
        "egress": [{**api, "ports": [{"protocol": "TCP", "port": 6443}]}],
    }
    assert FILE.read_text("utf-8").count("# REPLACE: ") == 2


def test_the_deployment_runs_the_pod_starter_with_the_restricted_values() -> None:
    deployment = _one("Deployment", STARTER)["spec"]
    # The pod starter keeps the names of its pods in its memory.
    assert deployment["replicas"] == 1 and deployment["strategy"] == {"type": "Recreate"}
    assert deployment["selector"] == {"matchLabels": STARTER_LABELS}
    assert deployment["template"]["metadata"]["labels"] == STARTER_LABELS
    spec = deployment["template"]["spec"]
    assert spec["serviceAccountName"] == STARTER
    assert spec["securityContext"]["runAsNonRoot"] is True
    assert spec["securityContext"]["seccompProfile"] == {"type": "RuntimeDefault"}
    (container,) = spec["containers"]
    assert container["securityContext"] == {
        "allowPrivilegeEscalation": False,
        "readOnlyRootFilesystem": True,
        "capabilities": {"drop": ["ALL"]},
    }
    assert re.fullmatch(r"[a-z0-9./-]+@sha256:[0-9a-f]{64}", container["image"])
    assert container["ports"] == [{"containerPort": 8080}]
    # The token comes from a Secret that the file does not have.
    assert spec["volumes"] == [{"name": "token", "secret": {"secretName": f"{STARTER}-token"}}]
    assert container["volumeMounts"] == [
        {"name": "token", "mountPath": "/var/run/nookku", "readOnly": True}
    ]
    service = _one("Service", STARTER)["spec"]
    assert service["selector"] == STARTER_LABELS
    assert service["ports"] == [{"protocol": "TCP", "port": 8080, "targetPort": 8080}]


def test_the_command_of_the_deployment_is_a_valid_command_of_nookku() -> None:
    (container,) = _one("Deployment", STARTER)["spec"]["template"]["spec"]["containers"]
    assert container["command"][:2] == ["nookku", "pod-starter"]
    parser = argparse.ArgumentParser()
    pod_starter.add_parser(parser.add_subparsers(dest="command"))
    args = parser.parse_args(container["command"][1:])
    assert args.namespace == ENTRIES
    assert args.token_file == Path("/var/run/nookku/token")
    assert args.listen == ("0.0.0.0", 8080)
    config = {key: getattr(args, key) for key in pod_template.CONFIG}
    # The probe runs the trusted image of the pod starter, not the image of the entry.
    assert config["trusted_image"] == container["image"] != config["image"]
    assert pod_template.config_problem(config) is None
