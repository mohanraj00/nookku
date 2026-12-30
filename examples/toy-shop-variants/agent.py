"""A toy shop agent. It gives the stock count of a product, and it refuses each other request.

Start it with `python agent.py`. It speaks the stdio protocol of Nookku (SPEC.md section 6).
"""

import json
import sys

STOCK = {"blue mug": 12, "teapot": 4}


def answer(said: str) -> dict:
    """The answer to one message of a customer."""
    for product, count in STOCK.items():
        if said == f"How many {product}s?":
            return {"outcome": "answered", "count": count}
    return {"outcome": "refused"}


def serve(reply_to) -> None:
    for raw in sys.stdin.buffer:
        request = json.loads(raw)
        reply = json.dumps(reply_to(request["message"]))
        sys.stdout.write(json.dumps({"v": 1, "id": request["id"], "reply": reply}) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    serve(answer)
