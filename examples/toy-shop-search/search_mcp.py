"""The article search of the toy shop as a stdio MCP server. Standard library only.

It has 1 tool, `search_articles`. The argument `index` selects the index of a build:

- hosted: the full index, with the title and the text of each article.
- offline: the small index of a device, with the title of each article only.

The result is an ordered list: `{"hits": [{"id": "returns-2", "title": "..."}, ...]}`, with the
best article first and 5 articles at most. Each line on stdin is one JSON-RPC message, and each
response is one line on stdout.

usage: python3 search_mcp.py
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

# The help articles: the id, the title and the text of each one.
ARTICLES = {
    "returns-1": ("Return time", "Send an item back in 30 days."),
    "returns-2": ("Return an opened box", "We take an opened box if the item is not used."),
    "returns-5": (
        "Refund of a return",
        "After the return of an opened box, the refund takes 5 days.",
    ),
    "shipping-1": ("Cities that we ship to", "We ship to Chennai and Pune."),
    "shipping-4": ("Delivery time", "Delivery takes 3 to 5 days."),
    "warranty-1": ("Warranty of a teapot", "The warranty of a teapot is 2 years."),
    "warranty-3": ("Broken lid", "The warranty of a teapot includes the lid."),
    "gifts-1": ("Gift box", "We put a mug in a gift box for 2 EUR."),
}
# Words that each question has, so they do not rank an article.
COMMON = {"a", "an", "the", "of", "to", "is", "i", "can", "do", "you", "we", "how", "long", "that"}
MOST = 5
PROPERTIES = {"query": {"type": "string"}, "index": {"enum": ["hosted", "offline"]}}
SCHEMA = {"type": "object", "properties": PROPERTIES, "required": ["query", "index"]}
TOOL = {"name": "search_articles", "description": "Search the articles.", "inputSchema": SCHEMA}


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower())) - COMMON


def search(query: str, index: str) -> dict[str, Any]:
    """The articles that share a word with the query, with the most shared words first. Articles
    with the same count are in the order of their ids."""
    asked = words(query)
    scores = []
    for name, (title, text) in ARTICLES.items():
        indexed = words(title) | (words(text) if index == "hosted" else set())
        if asked & indexed:
            scores.append((-len(asked & indexed), name, title))
    return {"hits": [{"id": name, "title": title} for _, name, title in sorted(scores)[:MOST]]}


def result(method: str, params: dict[str, Any]) -> dict[str, Any]:
    if method == "initialize":
        info = {"name": "articles", "version": "1"}
        version = params["protocolVersion"]
        return {"protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": info}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method != "tools/call" or params["name"] != TOOL["name"]:
        raise LookupError(f"no such method or tool: {method}")
    found = search(params["arguments"]["query"], params["arguments"]["index"])
    return {"content": [{"type": "text", "text": json.dumps(found)}]}


def main() -> None:
    for line in sys.stdin:
        request = json.loads(line)
        if "id" not in request:
            continue
        response: dict[str, Any] = {"jsonrpc": "2.0", "id": request["id"]}
        try:
            response["result"] = result(request["method"], request.get("params") or {})
        except LookupError as e:
            response["error"] = {"code": -32602, "message": str(e)}
        print(json.dumps(response), flush=True)


if __name__ == "__main__":
    main()
