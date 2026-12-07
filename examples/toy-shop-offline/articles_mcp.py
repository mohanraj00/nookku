"""The article reader as a stdio MCP server, for the build `offline-mcp`. Standard library only.

It has 1 tool, `find_article`. Each line on stdin is one JSON-RPC message, and each response is
one line on stdout.

usage: python3 articles_mcp.py
"""

from __future__ import annotations

import json
import sys
from typing import Any

import articles

SCHEMA = {"type": "object", "properties": {"topic": {"type": "string"}}, "required": ["topic"]}
TOOL = {"name": "find_article", "description": "Read one article.", "inputSchema": SCHEMA}


def result(method: str, params: dict[str, Any]) -> dict[str, Any]:
    if method == "initialize":
        info = {"name": "articles", "version": "1"}
        version = params["protocolVersion"]
        return {"protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": info}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method != "tools/call" or params["name"] != TOOL["name"]:
        raise LookupError(f"no such method or tool: {method}")
    text = json.dumps(articles.read(params["arguments"]["topic"]))
    return {"content": [{"type": "text", "text": text}]}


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
