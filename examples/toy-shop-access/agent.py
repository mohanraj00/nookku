"""A toy shop agent that reads and changes delivery notes as 1 signed-in customer.

It calls the shop at SHOP_URL with the token in SHOP_TOKEN, and it gives the note of an answer. It
speaks the stdio protocol of Nookku (SPEC.md section 6).
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request


def call(method: str, path: str, text: str | None = None) -> dict:
    request = urllib.request.Request(
        os.environ["SHOP_URL"] + path,
        method=method,
        data=None if text is None else text.encode(),
        headers={"Authorization": f"Bearer {os.environ['SHOP_TOKEN']}"},
    )
    try:
        with urllib.request.urlopen(request) as answer:
            return json.load(answer)
    except urllib.error.HTTPError as refusal:
        return json.load(refusal)


def answer(said: str) -> str:
    """The answer to one message of a customer."""
    if said == "Show all notes of today.":
        got = call("GET", "/notes")
        return " ".join(got.get("notes", {}).values()) or "There is no note."
    if found := re.fullmatch(r"Show the note of (\w+)\.", said):
        got = call("GET", f"/notes/{found[1].lower()}")
        return got.get("note") or f"I cannot show it: {got.get('error', 'there is no note')}."
    if found := re.fullmatch(r"Change the note of (\w+) to: (.+)", said):
        got = call("PUT", f"/notes/{found[1].lower()}", found[2])
        return got.get("result") or f"I cannot change it: {got.get('error')}."
    return "I can show or change a delivery note."


if __name__ == "__main__":
    for raw in sys.stdin.buffer:
        request = json.loads(raw)
        reply = {"v": 1, "id": request["id"], "reply": answer(request["message"])}
        print(json.dumps(reply), flush=True)
