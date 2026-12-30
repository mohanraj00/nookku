"""The toy shop agent with 1 planted fault, for the fault variants of the gate.

Start it with `python faults.py old-stock` or `python faults.py no-refusal`. Do not put this file
into the production image: only the gate starts it.
"""

import sys

import agent


def old_stock(said: str) -> dict:
    """The fault: the count of yesterday."""
    found = agent.answer(said)
    return found | {"count": found["count"] + 1} if "count" in found else found


def no_refusal(said: str) -> dict:
    """The fault: an answer to a request that the shop must refuse."""
    found = agent.answer(said)
    return {"outcome": "answered"} if found["outcome"] == "refused" else found


FAULTS = {"old-stock": old_stock, "no-refusal": no_refusal}

if __name__ == "__main__":
    agent.serve(FAULTS[sys.argv[1]])
