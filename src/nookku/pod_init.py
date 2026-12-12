"""The init container of an entry pod (SPEC.md section 7.15, "The wait for the network policy").

The init container runs the trusted image. It gets the project copy and ends with the exit code 0
only after the network policy is active for the pod. `problem` is a function of 2 values: the pod
object of the create answer and the pod object of a read. It reads no file and makes no
connection. None does not say that the init container ended: rule 13 of the stop proof needs its
exit code 0.
"""

from __future__ import annotations

from typing import Any

from nookku import pod_entry, pod_stop

OTHER_IMAGE = "the pod does not have the init container and the image of the create answer"
NOT_ACTIVE = (
    "the network policy was not active for the entry pod in the time limit: the init container "
    "connected to the cluster API"
)


def problem(created: Any, read: Any) -> str | None:
    """The reason that no entry can start in the pod, or None."""
    if not pod_stop._is_pod(created):
        return pod_stop.NOT_CREATED
    if not pod_stop._is_pod(read):
        return pod_stop.NOT_READ
    if not pod_stop._same_init(created, read):
        return OTHER_IMAGE
    statuses = pod_stop._object(read, "status").get("initContainerStatuses")
    ended = pod_stop._terminated(pod_stop._one(statuses))
    if ended is None or pod_stop._zero(ended.get("exitCode")):
        return None
    code = ended.get("exitCode")
    if type(code) is int and code == pod_entry.NOT_ACTIVE:
        return NOT_ACTIVE
    return pod_stop.INIT_FAILED
