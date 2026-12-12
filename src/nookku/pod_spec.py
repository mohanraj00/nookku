"""The check of a created entry pod (SPEC.md section 7.15, "A run with the pod runner").

An admission step of the cluster can change a pod before the cluster API stores it. `problem` is
a function of 2 values: the pod object that the pod starter sent, and the pod object of the
create answer. It reads no file and makes no connection. It gives the reason of the first rule
that fails, or None.
"""

from __future__ import annotations

from typing import Any

NOT_REQUEST = "the request is not a pod object"
NOT_CREATED = "the create answer is not a pod object"
OTHER_POD = "the pod does not have the name and the namespace of the request"
OTHER_MARKS = "the pod does not have the labels and the annotations of the request"
OTHER_OWNERS = "the pod does not have the owner references and the finalizers of the request"
OTHER_SPEC = "the pod spec is not the spec of the request: "

# The keys that the cluster API sets when a request does not have them. The lists are fixed, from
# the default values of the cluster API, and the kind cluster of the proof added no other key.
ADDED_SPEC = frozenset(
    {
        "dnsPolicy",
        "preemptionPolicy",
        "priority",
        "schedulerName",
        "serviceAccount",
        "serviceAccountName",
        "terminationGracePeriodSeconds",
        "tolerations",
    }
)
ADDED_CONTAINER = frozenset(
    {"imagePullPolicy", "terminationMessagePath", "terminationMessagePolicy"}
)
_CONTAINER_LISTS = ("containers", "initContainers")
# The tolerations that the cluster API adds to each pod.
DEFAULT_ACCOUNT = "default"
TOLERATED = frozenset({"node.kubernetes.io/not-ready", "node.kubernetes.io/unreachable"})


def _is_pod(value: Any) -> bool:
    return isinstance(value, dict) and value.get("kind") == "Pod"


def _object(value: Any, key: str) -> dict[str, Any]:
    found = value.get(key)
    return found if isinstance(found, dict) else {}


def _added(where: tuple[str | int, ...]) -> frozenset[str]:
    """The permitted added keys of the object at a place: `spec`, or an element of
    `spec.containers` or of `spec.initContainers`."""
    if where == ("spec",):
        return ADDED_SPEC
    if len(where) == 3 and where[0] == "spec" and where[1] in _CONTAINER_LISTS:
        return ADDED_CONTAINER
    return frozenset()


def _toleration(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and set(value) <= {"effect", "key", "operator", "tolerationSeconds"}
        and value.get("effect") == "NoExecute"
        and value.get("operator") == "Exists"
        and value.get("key") in TOLERATED
        and type(value.get("tolerationSeconds", 0)) is int
    )


def _added_value(key: str, value: Any, wanted: dict[str, Any]) -> bool:
    """True if a permitted added key of `spec` has a permitted value. A wrong value of 3 of
    the keys can weaken the isolation of the pod. Each other key passes with any value."""
    if key == "serviceAccountName":
        return bool(value == DEFAULT_ACCOUNT)
    if key == "serviceAccount":
        return bool(value == wanted.get("serviceAccountName", DEFAULT_ACCOUNT))
    if key == "tolerations":
        return isinstance(value, list) and all(_toleration(item) for item in value)
    return True


def _path(where: tuple[str | int, ...]) -> str:
    out = ""
    for part in where:
        out += f"[{part}]" if isinstance(part, int) else f".{part}" if out else part
    return out


def _difference(wanted: Any, found: Any, where: tuple[str | int, ...]) -> str | None:
    """The path of the first difference between a value of the request and the value of the
    create answer at the same place, or None."""
    if isinstance(wanted, dict) and isinstance(found, dict):
        added = _added(where)
        for key in sorted(set(wanted) | set(found)):
            if key not in wanted:
                if key in added and _added_value(key, found[key], wanted):
                    continue
                return _path((*where, key))
            if key not in found:
                return _path((*where, key))
            path = _difference(wanted[key], found[key], (*where, key))
            if path is not None:
                return path
        return None
    if isinstance(wanted, list) and isinstance(found, list):
        if len(wanted) != len(found):
            return _path(where)
        for n, (one, other) in enumerate(zip(wanted, found, strict=True)):
            path = _difference(one, other, (*where, n))
            if path is not None:
                return path
        return None
    # True is equal to 1 in Python, so the types must also be the same.
    return None if type(wanted) is type(found) and wanted == found else _path(where)


def problem(request: Any, created: Any) -> str | None:
    """The reason that the created pod is not the pod of the request, or None. The rules and
    their order are the 6 rules of SPEC.md section 7.15, "The check of a created pod"."""
    if not _is_pod(request):
        return NOT_REQUEST
    if not _is_pod(created):
        return NOT_CREATED
    wanted, found = _object(request, "metadata"), _object(created, "metadata")
    for key in ("name", "namespace"):
        if not isinstance(wanted.get(key), str) or not wanted[key] or found.get(key) != wanted[key]:
            return OTHER_POD
    for keys, empty, reason in (
        (("labels", "annotations"), {}, OTHER_MARKS),
        (("ownerReferences", "finalizers"), [], OTHER_OWNERS),
    ):
        for key in keys:
            one, other = wanted.get(key, empty), found.get(key, empty)
            one, other = (empty if one is None else one), (empty if other is None else other)
            if type(one) is not type(empty) or _difference(one, other, ()) is not None:
                return reason
    if not isinstance(request.get("spec"), dict) or "spec" not in created:
        return OTHER_SPEC + "spec"
    path = _difference(request["spec"], created["spec"], ("spec",))
    return None if path is None else OTHER_SPEC + path
