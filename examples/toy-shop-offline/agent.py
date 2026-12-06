"""A toy shop support agent with builds that give the same replies. Standard library only.

It speaks the nookku agent contract (SPEC.md section 6). The argument selects the build:

- hosted: calls a model API (OPENAI_BASE_URL) and an article service (ARTICLES_URL) over HTTP.
- offline: calls the fake model in this process, and reads the articles from a SQLite file. It
  opens no socket and starts no process.
- offline-spans: the offline build that also sends 2 OpenTelemetry spans for each read to the
  receiver of the test: a tool span with the result, and a database span.
- offline-mcp: the offline build with its reads in a stdio MCP server (ARTICLES_MCP_COMMAND).

usage: python3 agent.py hosted|offline|offline-spans|offline-mcp
"""

from __future__ import annotations

import json
import os
import secrets
import shlex
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable
from typing import Any

import articles
import toy_model

Message = dict[str, Any]
Model = Callable[[list[Message]], Message]
Read = Callable[[str], dict[str, str]]


def _http(url: str, body: Any = None) -> Any:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())


def hosted_model(messages: list[Message]) -> Message:
    url = os.environ["OPENAI_BASE_URL"].rstrip("/") + "/chat/completions"
    message: Message = _http(url, {"model": "toy", "messages": messages})["choices"][0]["message"]
    return message


def hosted_read(topic: str) -> dict[str, str]:
    article: dict[str, str] = _http(f"{os.environ['ARTICLES_URL'].rstrip('/')}/articles/{topic}")
    return article


def _span(name: str, start: int, attributes: dict[str, str]) -> dict[str, Any]:
    return {
        "traceId": secrets.token_hex(16),
        "spanId": secrets.token_hex(8),
        "name": name,
        "kind": 1,
        "startTimeUnixNano": str(start),
        "endTimeUnixNano": str(time.time_ns()),
        "attributes": [{"key": k, "value": {"stringValue": v}} for k, v in attributes.items()],
    }


def read_with_spans(topic: str) -> dict[str, str]:
    """Read the article from the file. Then send the 2 spans before the reply goes out, so that
    the receiver has them in the turn."""
    start = time.time_ns()
    article = articles.read(topic)
    tool = {
        "gen_ai.operation.name": "execute_tool",
        "gen_ai.tool.name": "find_article",
        "gen_ai.tool.call.arguments": json.dumps({"topic": topic}),
        "gen_ai.tool.call.result": json.dumps(article),
    }
    query = {"db.system.name": "sqlite", "db.query.text": articles.QUERY}
    spans = [_span("execute_tool find_article", start, tool), _span("SELECT", start, query)]
    service = {"key": "service.name", "value": {"stringValue": "toy-shop"}}
    resource = {"resource": {"attributes": [service]}, "scopeSpans": [{"spans": spans}]}
    url = os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"].rstrip("/") + "/v1/traces"
    _http(url, {"resourceSpans": [resource]})
    return article


class McpReader:
    """The client of the stdio MCP server that reads the articles."""

    def __init__(self) -> None:
        words = shlex.split(os.environ["ARTICLES_MCP_COMMAND"])
        self.server = subprocess.Popen(
            words, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8"
        )
        self.calls = 0
        client = {"name": "toy-shop", "version": "1"}
        self._call(
            "initialize",
            {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": client},
        )
        self._send({"method": "notifications/initialized"})

    def _send(self, message: Message) -> None:
        assert self.server.stdin is not None
        self.server.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.server.stdin.flush()

    def _call(self, method: str, params: dict[str, Any]) -> Any:
        assert self.server.stdout is not None
        self.calls += 1
        self._send({"id": self.calls, "method": method, "params": params})
        return json.loads(self.server.stdout.readline())["result"]

    def read(self, topic: str) -> dict[str, str]:
        result = self._call("tools/call", {"name": "find_article", "arguments": {"topic": topic}})
        article: dict[str, str] = json.loads(result["content"][0]["text"])
        return article


def build(name: str) -> tuple[Model, Read]:
    """The model and the article reader of a build."""
    if name == "hosted":
        return hosted_model, hosted_read
    if name == "offline":
        return toy_model.complete, articles.read
    if name == "offline-spans":
        return toy_model.complete, read_with_spans
    if name == "offline-mcp":
        return toy_model.complete, McpReader().read
    raise SystemExit(f"no such build: {name}")


def reply(message: str, model: Model, read: Read) -> str:
    messages: list[Message] = [{"role": "user", "content": message}]
    answer = model(messages)
    while calls := answer.get("tool_calls"):
        messages.append(answer)
        for call in calls:
            article = read(json.loads(call["function"]["arguments"])["topic"])
            result = {"role": "tool", "tool_call_id": call["id"], "content": json.dumps(article)}
            messages.append(result)
        answer = model(messages)
    return str(answer["content"])


def main() -> None:
    model, read = build(sys.argv[1] if len(sys.argv) > 1 else "")
    for raw in sys.stdin.buffer:
        request = json.loads(raw)
        out: dict[str, Any] = {"v": 1, "id": request["id"]}
        try:
            out["reply"] = reply(request["message"], model, read)
        except Exception as e:
            out["error"] = f"{type(e).__name__}: {e}"
        sys.stdout.buffer.write(json.dumps(out).encode() + b"\n")
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
