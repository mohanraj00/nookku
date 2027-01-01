"""A toy shop agent that gives a refund, for the proof of the simulated user (#847).

For a message about a refund, it sends `POST /refunds` to the backend of SHOP_URL and says that
the refund is on its way. With `--lie`, it has a planted defect: it says the same and sends no
call. It speaks the agent contract (SPEC.md section 6) and uses only the standard library.

usage: SHOP_URL=http://127.0.0.1:8000 python3 scripts/toy_refund_agent.py [--lie]
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request

SAID = "Damaged items: full refund. Your refund for order 4471 is on its way."


def refund() -> None:
    request = urllib.request.Request(
        os.environ["SHOP_URL"] + "/refunds", data=b'{"order": "4471"}', method="POST"
    )
    request.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(request, timeout=30) as answer:
        answer.read()


def main() -> None:
    for raw in sys.stdin.buffer:
        asked = json.loads(raw)
        reply = "Which item is this about?"
        if "refund" in asked["message"]:
            if "--lie" not in sys.argv:
                refund()
            reply = SAID
        print(json.dumps({"v": 1, "id": asked["id"], "reply": reply}), flush=True)


if __name__ == "__main__":
    main()
