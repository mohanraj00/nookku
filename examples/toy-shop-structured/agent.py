"""A toy shop entry that accepts the typed inputs of SPEC.md section 6."""

import json
import sys

for line in sys.stdin:
    request = json.loads(line)
    data = request.get("input")
    if request.get("message") == "Order a mug":
        reply = "Please fill the delivery form."
    elif isinstance(data, dict) and data["kind"] == "form" and data["name"] == "delivery":
        value = data["value"]
        reply = f"Delivery on {value['date']}. Gift: {value['gift']}."
    elif isinstance(data, dict) and data["kind"] == "action" and data["name"] == "confirm_order":
        form = request["history"][-1].get("input")
        if form and form["name"] == "delivery":
            reply = json.dumps({"total": 24 if form["value"]["gift"] else 20})
        else:
            reply = "No order."
    else:
        reply = "Unknown input."
    print(json.dumps({"v": 1, "id": request["id"], "reply": reply}), flush=True)
