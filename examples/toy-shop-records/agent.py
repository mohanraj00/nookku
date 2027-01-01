"""A toy shop order agent that writes a receipt for each step. Standard library only.

It speaks the nookku agent contract (SPEC.md section 6). It sends one OpenTelemetry span
`receipt` for each step to the receiver of the test, before the reply goes out. The argument
selects the version. Version v2 has a planted defect: it charges 25.50, and its reply is the
same as the reply of v1.

usage: python3 agent.py v1|v2
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import time
import urllib.request

TOTAL = {"v1": "24.50", "v2": "25.50"}


def receipt(step: str, total: str) -> None:
    now = str(time.time_ns())
    attributes = {"step": step, "status": "done", "total": total}
    span = {
        "traceId": secrets.token_hex(16),
        "spanId": secrets.token_hex(8),
        "name": "receipt",
        "kind": 1,
        "startTimeUnixNano": now,
        "endTimeUnixNano": now,
        "attributes": [{"key": k, "value": {"stringValue": v}} for k, v in attributes.items()],
    }
    service = {"key": "service.name", "value": {"stringValue": "toy-shop"}}
    resource = {"resource": {"attributes": [service]}, "scopeSpans": [{"spans": [span]}]}
    url = os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"].rstrip("/") + "/v1/traces"
    data = json.dumps({"resourceSpans": [resource]}).encode()
    request = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        response.read()


def answer(message: str, version: str) -> str:
    if message == "Add the blue mug to my cart.":
        receipt("add_item", "24.50")
        return "The blue mug is in your cart."
    if message == "Place the order.":
        receipt("place_order", TOTAL[version])
        return "Your order is placed."
    return "I can add the blue mug to your cart and place the order."


for line in sys.stdin:
    request = json.loads(line)
    reply = answer(request["message"], sys.argv[1])
    print(json.dumps({"v": 1, "id": request["id"], "reply": reply}), flush=True)
