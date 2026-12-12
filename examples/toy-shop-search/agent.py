"""A toy shop support agent that answers from the help articles that a search finds. Standard
library only.

It speaks the nookku agent contract (SPEC.md section 6). The argument selects the build. Each
build calls the tool `search_articles` of the stdio MCP server (SEARCH_MCP_COMMAND) with its own
index, `hosted` or `offline`. The reply names the first article of the result.

usage: python3 agent.py hosted|offline
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from typing import Any

BUILDS = ("hosted", "offline")


class Search:
    """The client of the stdio MCP server that searches the articles."""

    def __init__(self, index: str) -> None:
        words = shlex.split(os.environ["SEARCH_MCP_COMMAND"])
        self.server = subprocess.Popen(
            words, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8"
        )
        self.index, self.calls = index, 0
        client = {"name": "toy-shop", "version": "1"}
        self._call(
            "initialize",
            {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": client},
        )
        self._send({"method": "notifications/initialized"})

    def _send(self, message: dict[str, Any]) -> None:
        assert self.server.stdin is not None
        self.server.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.server.stdin.flush()

    def _call(self, method: str, params: dict[str, Any]) -> Any:
        assert self.server.stdout is not None
        self.calls += 1
        self._send({"id": self.calls, "method": method, "params": params})
        return json.loads(self.server.stdout.readline())["result"]

    def hits(self, query: str) -> list[dict[str, str]]:
        arguments = {"query": query, "index": self.index}
        result = self._call("tools/call", {"name": "search_articles", "arguments": arguments})
        found: list[dict[str, str]] = json.loads(result["content"][0]["text"])["hits"]
        return found


def reply(message: str, search: Search) -> str:
    hits = search.hits(message)
    if not hits:
        return json.dumps({"kind": "handoff", "answer": "A person of the shop will answer."})
    first = hits[0]
    return json.dumps({"kind": "answer", "answer": first["title"], "source": first["id"]})


def main() -> None:
    build = sys.argv[1] if len(sys.argv) > 1 else ""
    if build not in BUILDS:
        raise SystemExit(f"no such build: {build}")
    search = Search(build)
    for raw in sys.stdin.buffer:
        request = json.loads(raw)
        out: dict[str, Any] = {"v": 1, "id": request["id"]}
        try:
            out["reply"] = reply(request["message"], search)
        except Exception as e:
            out["error"] = f"{type(e).__name__}: {e}"
        sys.stdout.buffer.write(json.dumps(out).encode() + b"\n")
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
