"""The stop proof of an entry pod (SPEC.md section 7.15, "The pod runner").

`problem` is a function of 3 values: the pod object of the create answer, the container ID
that the bridge saw while the entry container ran, and the pod object of a read after the stop.
It reads no file and makes no connection. It gives the reason of the first rule that fails, or
None if the stop is proven.
"""

from __future__ import annotations

from typing import Any

# The name of the container of the entry in an entry pod.
ENTRY = "entry"
# The exit code of process 1 of the entry container on a stop. A record with another exit code
# is not a proof: after a SIGKILL of the containerd shim, a container had the exit code 255
# while its process still existed (ADR 0003, amendment of 2026-12-11).
STOP_EXIT = 3
STOP_REASON = "Error"

NOT_CREATED = "the create answer is not a pod object"
NOT_READ = "the read answer is not a pod object"
OTHER_POD = "the pod does not have the UID, the name and the namespace of the create answer"
RESTART_POLICY = "the pod does not have the restart policy Never"
CONTAINERS = (
    "the pod does not have 1 container with the name entry and the 1 init container of the "
    "create answer"
)
SHARED = "the pod shares a process namespace or a host namespace"
EPHEMERAL = "the pod has an ephemeral container"
NO_ENTRY_STATUS = "the pod status does not have 1 container with the name entry"
RESTARTED = "the entry container has a restart count that is not 0"
OTHER_CONTAINER = "the entry container does not have the container ID that the bridge saw"
NOT_TERMINATED = "the entry container is not terminated with a start time and an end time"
NOT_STOP_EXIT = "the entry container did not end with the reason Error and the exit code 3"
INIT_FAILED = "the init container did not end with the exit code 0"

_IDENTITY = ("uid", "name", "namespace")
_SHARED_KEYS = ("shareProcessNamespace", "hostPID", "hostIPC", "hostNetwork")


def _is_pod(value: Any) -> bool:
    return isinstance(value, dict) and value.get("kind") == "Pod"


def _object(value: Any, key: str) -> dict[str, Any]:
    found = value.get(key)
    return found if isinstance(found, dict) else {}


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


def _zero(value: Any) -> bool:
    # True and False are integers in Python, so the type must be int.
    return type(value) is int and value == 0


def _one(value: Any) -> dict[str, Any]:
    """The 1 object of a list, or an empty object if the value is not a list of 1 object."""
    if not isinstance(value, list) or len(value) != 1 or not isinstance(value[0], dict):
        return {}
    found: dict[str, Any] = value[0]
    return found


def _one_name(value: Any) -> str | None:
    """The name of the 1 object of a list, or None if the value is not a list of 1 object with
    a name that is not empty."""
    name = _one(value).get("name")
    return name if isinstance(name, str) and name else None


def _same_init(created: dict[str, Any], read: dict[str, Any]) -> bool:
    """True if each of the 2 pods has 1 init container, with the same name and the same image."""
    wanted = _one(_object(created, "spec").get("initContainers"))
    found = _one(_object(read, "spec").get("initContainers"))
    return all(_text(wanted.get(k)) and found.get(k) == wanted[k] for k in ("name", "image"))


def _terminated(status: dict[str, Any]) -> dict[str, Any] | None:
    """The `terminated` object of a container status whose state has only that key."""
    state = status.get("state")
    if not isinstance(state, dict) or set(state) != {"terminated"}:
        return None
    return state["terminated"] if isinstance(state["terminated"], dict) else None


def problem(created: Any, container_id: Any, read: Any) -> str | None:
    """The reason that the read pod does not prove the stop of the entry container, or None.
    The rules and their order are the 13 rules of SPEC.md section 7.15, "The pod runner"."""
    if not _is_pod(created):
        return NOT_CREATED
    if not _is_pod(read):
        return NOT_READ
    wanted, found = _object(created, "metadata"), _object(read, "metadata")
    if not all(_text(wanted.get(k)) and found.get(k) == wanted[k] for k in _IDENTITY):
        return OTHER_POD
    spec, status = _object(read, "spec"), _object(read, "status")
    if spec.get("restartPolicy") != "Never":
        return RESTART_POLICY
    if _one_name(spec.get("containers")) != ENTRY or not _same_init(created, read):
        return CONTAINERS
    init = _one_name(spec.get("initContainers"))
    # 0 is equal to False in Python, so the compare is by identity.
    if any(spec.get(key) is not None and spec.get(key) is not False for key in _SHARED_KEYS):
        return SHARED
    for value in (spec.get("ephemeralContainers"), status.get("ephemeralContainerStatuses")):
        if value is not None and value != []:
            return EPHEMERAL
    entry = _one(status.get("containerStatuses"))
    if entry.get("name") != ENTRY:
        return NO_ENTRY_STATUS
    if not _zero(entry.get("restartCount")):
        return RESTARTED
    if not _text(container_id) or entry.get("containerID") != container_id:
        return OTHER_CONTAINER
    ended = _terminated(entry)
    if ended is None or not _text(ended.get("startedAt")) or not _text(ended.get("finishedAt")):
        return NOT_TERMINATED
    code = ended.get("exitCode")
    if ended.get("reason") != STOP_REASON or type(code) is not int or code != STOP_EXIT:
        return NOT_STOP_EXIT
    first = _one(status.get("initContainerStatuses"))
    ended = _terminated(first)
    if (
        first.get("name") != init
        or not _zero(first.get("restartCount"))
        or ended is None
        or not _zero(ended.get("exitCode"))
    ):
        return INIT_FAILED
    return None
