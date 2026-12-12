"""The template of the pod starter (SPEC.md section 7.15, "A run with the pod runner").

The functions read no file and make no connection. `config_problem` and `request_problem` give
the reason that a config or a request is not valid. `pod` gives the pod object that the pod
starter sends to the cluster API. A request gives only the runner text, the address of the
bridge and the deadline: each other value comes from the config of the pod starter.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable
from typing import Any

from nookku import pod_entry

ENTRY, PROBE = "entry", "probe"
# The label that the network policy of the entry pods uses.
COMPONENT = "app.kubernetes.io/component"
LABELS = {"app.kubernetes.io/name": "nookku"}
# The most bytes of the runner text: Linux permits 131,072 bytes for one argument of a command,
# with its NUL byte.
RUNNER_BYTES = 131071
# The user ID of a pod if the config gives none: the user `nobody` of most images.
USER = 65534
# The seconds from the delete of a pod to the SIGKILL of its containers. A chosen value.
GRACE = 5
MOST_DEADLINE = 86400
# The most seconds of a probe pod: the limit for the start of an entry pod (120 seconds) and the
# time in which the probe tries to connect. A chosen value.
PROBE_DEADLINE = 150

NOT_OBJECT = "the request is not an object with the keys runner, address and limits"
BAD_RUNNER = "the runner text is not valid"
BAD_ADDRESS = "the address is not an IPv4 address, a port and a token"
BAD_LIMITS = "the limits are not a deadline from 1 to the most deadline of the config"

CONFIG = ("namespace", "image", "trusted_image", "cpu", "memory", "storage", "user", "deadline")
_NAME = re.compile(r"nookku-(?:entry|probe)-[0-9a-f]{16}")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{32,128}")
_NAMESPACE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_IMAGE = re.compile(r"[a-z0-9][a-z0-9._/:-]*@sha256:[0-9a-f]{64}")
_CORES = re.compile(r"[1-9][0-9]{0,3}")
_MILLICORES = re.compile(r"([1-9][0-9]{0,6})m")
_BYTES = re.compile(r"([1-9][0-9]{0,6})(?:Mi|Gi)")


def _whole(value: Any, low: int, high: int) -> bool:
    # True and False are integers in Python, so the type must be int.
    return type(value) is int and low <= value <= high


def _cpu(value: str) -> bool:
    found = _MILLICORES.fullmatch(value)
    return _CORES.fullmatch(value) is not None or (
        found is not None and int(found.group(1)) % 1000 != 0
    )


def _size(value: str) -> bool:
    found = _BYTES.fullmatch(value)
    return found is not None and int(found.group(1)) % 1024 != 0


def bad_config(key: str) -> str:
    return f"the config value {key} is not valid"


def config_problem(config: dict[str, Any]) -> str | None:
    """The reason that the pod starter does not start with this config, or None. A quantity must
    have the text form that the cluster API gives back, because the bridge compares the text of
    the created pod with the text of the request."""
    rules: dict[str, Callable[[Any], bool]] = {
        "namespace": lambda v: isinstance(v, str) and _NAMESPACE.fullmatch(v) is not None,
        "image": lambda v: isinstance(v, str) and _IMAGE.fullmatch(v) is not None,
        "trusted_image": lambda v: isinstance(v, str) and _IMAGE.fullmatch(v) is not None,
        "cpu": lambda v: isinstance(v, str) and _cpu(v),
        "memory": lambda v: isinstance(v, str) and _size(v),
        "storage": lambda v: isinstance(v, str) and _size(v),
        "user": lambda v: _whole(v, 1, 2**31 - 1),
        "deadline": lambda v: _whole(v, 1, MOST_DEADLINE),
    }
    for key in CONFIG:
        if key not in config or not rules[key](config[key]):
            return bad_config(key)
    return None


def _address(value: Any) -> bool:
    if not isinstance(value, dict) or set(value) != {"host", "port", "token"}:
        return False
    host, token = value["host"], value["token"]
    try:
        usual = isinstance(host, str) and str(ipaddress.IPv4Address(host)) == host
    except ValueError:
        return False
    return (
        usual
        and _whole(value["port"], 1, 65535)
        and isinstance(token, str)
        and _TOKEN.fullmatch(token) is not None
    )


def request_problem(request: Any, most_deadline: int) -> str | None:
    """The reason that the pod starter refuses a request of create or of probe, or None."""
    if not isinstance(request, dict) or set(request) != {"runner", "address", "limits"}:
        return NOT_OBJECT
    runner = request["runner"]
    if not isinstance(runner, str) or not runner or "\0" in runner:
        return BAD_RUNNER
    try:
        if len(runner.encode("utf-8")) > RUNNER_BYTES:
            return BAD_RUNNER
    except UnicodeEncodeError:
        return BAD_RUNNER
    if not _address(request["address"]):
        return BAD_ADDRESS
    limits = request["limits"]
    if (
        not isinstance(limits, dict)
        or set(limits) != {"deadline"}
        or not _whole(limits["deadline"], 1, most_deadline)
    ):
        return BAD_LIMITS
    return None


def is_name(name: Any) -> bool:
    """True if the value has the form of a pod name of the pod starter."""
    return isinstance(name, str) and _NAME.fullmatch(name) is not None


def _container(
    config: dict[str, Any],
    request: dict[str, Any],
    role: str,
    mounts: list[dict[str, Any]],
    api: tuple[str, int] | None = None,
) -> dict[str, Any]:
    """A container of a pod. With `api`, the container tries to connect to the cluster API, so it
    has the trusted image: the image of the entry can have tested code."""
    address = request["address"]
    variables = {pod_entry.HOST: address["host"], pod_entry.PORT: str(address["port"])}
    if role != PROBE:
        variables[pod_entry.TOKEN] = address["token"]
        variables.update(dict((pod_entry.PROJECT, pod_entry.SCRATCH)))
    if api is not None:
        variables.update({pod_entry.API_HOST: api[0], pod_entry.API_PORT: str(api[1])})
    amounts = {
        "cpu": config["cpu"],
        "memory": config["memory"],
        "ephemeral-storage": config["storage"],
    }
    container: dict[str, Any] = {
        "name": role,
        "image": config["image" if api is None else "trusted_image"],
        # The command is the first process of the container, so the runner is process 1.
        "command": ["python3", "-I", "-S", "-c", request["runner"], role],
        "env": [{"name": name, "value": value} for name, value in variables.items()],
        "resources": {"limits": dict(amounts), "requests": dict(amounts)},
        "securityContext": {
            "allowPrivilegeEscalation": False,
            "capabilities": {"drop": ["ALL"]},
            "readOnlyRootFilesystem": True,
        },
    }
    if mounts:
        container["volumeMounts"] = mounts
    return container


def deadline(kind: str, request: dict[str, Any]) -> int:
    """The `activeDeadlineSeconds` of the pod."""
    asked = int(request["limits"]["deadline"])
    return asked if kind == ENTRY else min(asked, PROBE_DEADLINE)


def pod(
    config: dict[str, Any],
    kind: str,
    name: str,
    request: dict[str, Any],
    api: tuple[str, int],
) -> dict[str, Any]:
    """The pod object of a create (`kind` is ENTRY) or of a probe (PROBE). `api` is the address of
    the cluster API: the init container and the probe try to connect to it. The object has only
    keys that the cluster API gives back with the same value: no key has the value false, 0 or
    an empty value that the cluster API omits."""
    user = config["user"]
    spec: dict[str, Any] = {
        "restartPolicy": "Never",
        "automountServiceAccountToken": False,
        "enableServiceLinks": False,
        "activeDeadlineSeconds": deadline(kind, request),
        "terminationGracePeriodSeconds": GRACE,
        "securityContext": {
            "runAsNonRoot": True,
            "runAsUser": user,
            "runAsGroup": user,
            "fsGroup": user,
            "seccompProfile": {"type": "RuntimeDefault"},
        },
    }
    if kind == ENTRY:
        project = {"name": "project", "mountPath": pod_entry.PROJECT[1]}
        scratch = {"name": "scratch", "mountPath": pod_entry.SCRATCH[1]}
        spec["volumes"] = [
            {"name": volume, "emptyDir": {"sizeLimit": config["storage"]}}
            for volume in ("project", "scratch")
        ]
        spec["initContainers"] = [_container(config, request, "project", [project], api)]
        spec["containers"] = [
            _container(config, request, ENTRY, [{**project, "readOnly": True}, scratch])
        ]
    else:
        spec["containers"] = [_container(config, request, PROBE, [], api)]
    return {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {
            "name": name,
            "namespace": config["namespace"],
            "labels": {**LABELS, COMPONENT: kind},
        },
        "spec": spec,
    }
