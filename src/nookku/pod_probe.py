"""The result of the probe pod of the pod runner (SPEC.md section 7.15, "A run with the pod
runner").

Before the first test, a probe pod with no entry label connects to the bridge. A network policy
must stop this connection. `problem` is a function of 2 values: the pod object of the create
answer and the pod object of a read. It reads no file and makes no connection. It gives None
only if the probe container ended with the exit code that says "no connection".
"""

from __future__ import annotations

from typing import Any

from nookku import pod_stop

# The name of the container of a probe pod.
PROBE = "probe"
# The exit code of the runner if it cannot connect to the bridge.
BLOCKED_EXIT = 4
BLOCKED_REASON = "Error"
CONNECTED_EXIT = 0

NOT_CREATED = pod_stop.NOT_CREATED
NOT_READ = pod_stop.NOT_READ
OTHER_POD = pod_stop.OTHER_POD
NOT_ENDED = "the probe pod did not end"
NO_PROBE_STATUS = "the pod status does not have 1 container with the name probe"
RESTARTED = "the probe container has a restart count that is not 0"
CONNECTED = (
    "a pod with no entry label connected to the bridge, so the cluster does not enforce the "
    "network policy"
)
OTHER_EXIT = "the probe container did not end with the reason Error and the exit code 4"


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
    if ended.get("reason") != BLOCKED_REASON or type(code) is not int or code != BLOCKED_EXIT:
        return OTHER_EXIT
    return None
