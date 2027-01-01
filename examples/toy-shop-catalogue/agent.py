"""A toy catalogue agent with 2 operations: it looks up the price of a product, and it reserves
pieces of a product. It asks the catalogue service for each answer.

Start it with `python agent.py VERSION`. Each version but `v1` and `v2` has 1 planted fault:

- `v1` and `v2` have no fault.
- `slow` uses a service path that is slower for a lookup.
- `wrong` does not ask the service for a price. It is fast, and each price is 1 too high.
- `cut` uses a service path that stops some streams after the status 200. The agent asks again, so
  each reply is correct.

It speaks the stdio protocol of Nookku (SPEC.md section 6).
"""

import http.client
import json
import os
import re
import sys
import urllib.request

LOOKUP = re.compile(r"Look up (sku-(\d+))\.")
RESERVE = re.compile(r"Reserve (\d+) of (sku-\d+)\.")
TRIES = 2


def ask(version: str, path: str) -> dict:
    """The answer of the service: the JSON object of its one stream event."""
    url = f"{os.environ['CATALOGUE_URL']}/{version}/{path}"
    for left in reversed(range(TRIES)):
        try:
            with urllib.request.urlopen(url, timeout=10) as response:
                return json.loads(response.read().decode().removeprefix("data: "))
        except (http.client.HTTPException, OSError):
            if not left:
                raise
    raise AssertionError("no try")


def answer(version: str, said: str) -> dict:
    """The answer to one message of a customer."""
    if found := LOOKUP.fullmatch(said):
        if version == "wrong":
            return {"price": 101 + int(found[2])}
        return ask(version, f"lookup?sku={found[1]}")
    if found := RESERVE.fullmatch(said):
        return ask(version, f"reserve?sku={found[2]}&count={found[1]}")
    return {"error": "unknown request"}


if __name__ == "__main__":
    for raw in sys.stdin.buffer:
        request = json.loads(raw)
        reply = json.dumps(answer(sys.argv[1], request["message"]))
        sys.stdout.write(json.dumps({"v": 1, "id": request["id"], "reply": reply}) + "\n")
        sys.stdout.flush()
