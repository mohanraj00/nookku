"""A toy agent for the tests of the access groups. Each customer has its own user of a toy
database, and the agent replies with the user of its DATABASE_URL."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from nookku import discovery

AGENT = """
import json, os, sys
from urllib.parse import urlsplit
for raw in sys.stdin:
    reply = urlsplit(os.environ["DATABASE_URL"]).username
    print(json.dumps({"v": 1, "id": json.loads(raw)["id"], "reply": reply}), flush=True)
"""
URLS = {
    f"{name.upper()}_DATABASE": f"postgres://{name}:toy-{name}@127.0.0.1:9/shop"
    for name in ("asha", "ben")
}


def answer() -> dict[str, Any]:
    shop = {"name": "shop", "env": "SHOP_URL", "url": "http://127.0.0.1:9"}
    database = {
        "name": "notes",
        "kind": "postgres",
        "env": "DATABASE_URL",
        "address": None,
        "record": "proxy",
    }
    return discovery.make(backends=[shop], databases=[database])


def identities(top: dict[str, Any]) -> None:
    group = top["access"][0]
    group["owner"]["env"] = {"DATABASE_URL": "ASHA_DATABASE"}
    group["other"]["env"] = {"DATABASE_URL": "BEN_DATABASE"}


def users(result: dict[str, Any], tests: Path) -> dict[str, str]:
    """The reply of each test."""
    found = {}
    for test in result["tests"]:
        text = (tests / test["test"] / "tap.jsonl").read_text()
        found[test["name"]] = json.loads(text.splitlines()[0])["reply"]
    return found
