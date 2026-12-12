"""The result of the probe pod of the pod runner (SPEC.md section 7.15, "A run with the pod
runner").

Before the first test, a probe pod with no entry label tries to connect to the bridge and to the
cluster API. A network policy must stop the 2 connections. The probe pod has the trusted image, so
its exit code is the evidence. `problem` is a function of 2 values:
the pod object of the create answer and the pod object of a read. It reads no file and makes no
connection. It gives None only if the probe container ended with the exit code that says
"no connection".
"""

from __future__ import annotations

from typing import Any

from nookku import pod_stop

# The name of the container of a probe pod.
PROBE = "probe"
# The exit code of the runner if no try connects at the end of its time.
BLOCKED_EXIT = 4
BLOCKED_REASON = "Error"
CONNECTED_EXIT = 0
# The exit code if the runner connects only to the cluster API.
API_EXIT = 5

NOT_CREATED = pod_stop.NOT_CREATED
NOT_READ = pod_stop.NOT_READ
OTHER_POD = pod_stop.OTHER_POD
OTHER_IMAGE = "the probe pod does not have the image of the create answer"
NOT_ENDED = "the probe pod did not end"
NO_PROBE_STATUS = "the pod status does not have 1 container with the name probe"
RESTARTED = "the probe container has a restart count that is not 0"
CONNECTED = (
    "a pod with no entry label connected to the bridge, so the cluster does not enforce the "
    "network policy"
)
API_CONNECTED = (
    "a pod with no entry label connected to the cluster API, so the cluster does not enforce "
    "the network policy"
)
OTHER_EXIT = "the probe container did not end with the reason Error and the exit code 4"


def _image(pod: dict[str, Any]) -> Any:
    """The image of the 1 container of a probe pod, or None."""
    one = pod_stop._one(pod_stop._object(pod, "spec").get("containers"))
    return one.get("image") if one.get("name") == PROBE else None


def problem(created: Any, read: Any) -> str | None:
    """The reason that the probe does not pass, or None. With NOT_ENDED, a later read can give
    another result."""
    if not pod_stop._is_pod(created):
        return NOT_CREATED
    if not pod_stop._is_pod(read):
        return NOT_READ
    wanted, found = pod_stop._object(created, "metadata"), pod_stop._object(read, "metadata")
    identity = pod_stop._IDENTITY
    if not all(pod_stop._text(wanted.get(k)) and found.get(k) == wanted[k] for k in identity):
        return OTHER_POD
    image = _image(created)
    if not pod_stop._text(image) or _image(read) != image:
        return OTHER_IMAGE
    statuses = pod_stop._object(read, "status").get("containerStatuses")
    if statuses is None or statuses == []:
        return NOT_ENDED
    probe = pod_stop._one(statuses)
    if probe.get("name") != PROBE:
        return NO_PROBE_STATUS
    if not pod_stop._zero(probe.get("restartCount")):
        return RESTARTED
    state = probe.get("state")
    if not isinstance(state, dict) or set(state) != {"terminated"}:
        return NOT_ENDED
    ended = state["terminated"] if isinstance(state["terminated"], dict) else {}
    code = ended.get("exitCode")
    if type(code) is int and code == CONNECTED_EXIT:
        return CONNECTED
    if type(code) is int and code == API_EXIT:
        return API_CONNECTED
    if ended.get("reason") != BLOCKED_REASON or type(code) is not int or code != BLOCKED_EXIT:
        return OTHER_EXIT
    return None
