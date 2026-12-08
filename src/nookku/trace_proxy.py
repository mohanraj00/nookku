"""The trace readers of the proxy records: backend, MCP, database and model API (SPEC.md section
8.4). A reader takes the file, or the rows that proxy_rows read from held bytes."""

from __future__ import annotations

import base64
import hashlib
import json
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal, NamedTuple

from . import approvals, backend, db_proxy, mcp_proxy, model_api
from .findings import finding as _finding
from .trace_items import _item, _json, _lines, _text

ProxyRows = list[tuple[int, dict[str, Any]]]


def proxy_rows(data: bytes) -> ProxyRows | None:
    """Read held proxy bytes. A malformed row cannot prove a check."""
    ignored: Counter[str] = Counter()
    try:
        rows = list(_lines(data, ignored))
    except UnicodeDecodeError:
        return None
    if ignored or any(not isinstance(row, dict) for _, row in rows):
        return None
    return rows


def _proxy_lines(source: Path | ProxyRows, ignored: Counter[str]) -> Iterator[tuple[int, Any]]:
    return _lines(source, ignored) if isinstance(source, Path) else iter(source)


def cut_note(body: dict[str, Any]) -> str:
    """The note of a cut body in backend.jsonl or model_api.jsonl: the count of bytes that the
    record holds, and the size of all of the body."""
    text, data = body.get("text"), body.get("base64")
    try:
        kept = len(text.encode()) if isinstance(text, str) else len(base64.b64decode(str(data)))
    except ValueError:
        kept = 0
    size = body.get("size")
    if body.get("decoded"):
        encoding = body["decoded"]
        return (
            f"the record holds the first {kept} decoded bytes of a {encoding} body of {size} bytes"
        )
    return f"the record holds the first {kept} of {size} bytes"


def _body(body: Any) -> str | None:
    """The text of a body in backend.jsonl, or a note for a binary body."""
    if not isinstance(body, dict) or not body.get("size"):
        return None
    if isinstance(body.get("text"), str):
        return str(body["text"]) + (f"\n(cut: {cut_note(body)})" if body.get("cut") else "")
    return f"({body['size']} bytes that are not UTF-8: base64 in backend.jsonl)"


def read_backend(path: Path | ProxyRows) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The call rows of backend.jsonl (SPEC.md section 8.4)."""
    items: list[dict[str, Any]] = []
    ignored: Counter[str] = Counter()
    rows = 0
    for n, row in _proxy_lines(path, ignored):
        rows += 1
        if not isinstance(row, dict) or row.get("type") != "call":
            ignored[str(row.get("type")) if isinstance(row, dict) else "invalid_json"] += 1
            continue
        it = _item("backend", str(row.get("backend") or ""), backend.FILE, n, row.get("started"))
        call = {
            "query": row.get("query"),
            "headers": row.get("request_headers"),
            "body": _body(row.get("request_body")),
        }
        it.update(
            kind="http",
            name=f"{row.get('method')} {row.get('path')}",
            input=call,
            output=_body(row.get("response_body")),
            error=row.get("error"),
            exit_code=row.get("status"),
        )
        items.append(it)
    return items, {
        "file": backend.FILE,
        "rows": rows,
        "items": len(items),
        "ignored": dict(ignored),
    }


def _rpc(body: Any) -> list[dict[str, Any]]:
    """The JSON-RPC messages of a body in mcp.jsonl: one message, a batch, or the `data` lines
    of an event stream. Of a cut body, only the events that end before the cut."""
    text = body.get("text") if isinstance(body, dict) else None
    if isinstance(body, dict) and body.get("cut"):
        if not isinstance(text, str) and isinstance(body.get("base64"), str):
            # The cut can split a letter. The bytes after the last complete event are not read.
            text = base64.b64decode(body["base64"]).decode("utf-8", "replace")
        text = text.rpartition("\n\n")[0] if isinstance(text, str) else None
    if not isinstance(text, str):
        return []
    value = _json(text) if not (isinstance(body, dict) and body.get("cut")) else None
    if value is None:
        values = [_json(line[5:].strip()) for line in text.split("\n") if line.startswith("data:")]
    else:
        values = [value]
    out: list[dict[str, Any]] = []
    for v in values:
        out += [m for m in (v if isinstance(v, list) else [v]) if isinstance(m, dict)]
    return out


def _mcp_result(message: dict[str, Any]) -> tuple[str | None, str | None]:
    """The output and the error of the response to a tool call."""
    if isinstance(message.get("error"), dict):
        return None, str(message["error"].get("message") or "error")
    result = message["result"] if isinstance(message.get("result"), dict) else {}
    text = _text(result.get("content"), ("text",))
    return (None, text or "error") if result.get("isError") is True else (text, None)


class _McpMessage(NamedTuple):
    line: int
    ts: Any
    server: str
    up: bool
    body: dict[str, Any]
    channel: int | None


_MCP_TERMINAL = {"completed", "failed", "cancelled"}
_MCP_STATES = _MCP_TERMINAL | {"working", "input_required"}
_MCP_RELATED_TASK = "io.modelcontextprotocol/related-task"
_MCP_TASK_CALLS = {"tools/call", "sampling/createMessage", "elicitation/create"}
_MCP_TASK_READS = {"tasks/get", "tasks/cancel", "tasks/list", "tasks/result"}


def _header_values(headers: Any, name: str) -> Iterator[str]:
    for pair in headers if isinstance(headers, list) else []:
        if (
            isinstance(pair, list)
            and len(pair) == 2
            and isinstance(pair[0], str)
            and pair[0].lower() == name
            and isinstance(pair[1], str)
        ):
            yield pair[1]


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _mcp_auth(row: dict[str, Any], server: str, line: int) -> Iterator[dict[str, Any]]:
    for value in _header_values(row.get("response_headers"), "www-authenticate"):
        for challenge in mcp_proxy.bearer_challenges(value):
            it = _item("mcp", server, mcp_proxy.FILE, line, row.get("ts"))
            it.update(kind="mcp_auth", server=server, name="Bearer", input=challenge)
            it["exit_code"] = row.get("status")
            yield it


def _task_snapshots(request: dict[str, Any], result: dict[str, Any]) -> list[Any]:
    method = request.get("method")
    params = _object(request.get("params"))
    if method in _MCP_TASK_CALLS and isinstance(params.get("task"), dict):
        return [result.get("task")]
    if method in ("tasks/get", "tasks/cancel") and params.get("taskId") == result.get("taskId"):
        return [result]
    listed = result.get("tasks")
    if method == "tasks/list" and isinstance(listed, list):
        return listed
    if method == "tasks/result":
        task_id = params.get("taskId")
        related = _object(_object(result.get("_meta")).get(_MCP_RELATED_TASK))
        if isinstance(task_id, str) and related.get("taskId") == task_id:
            status = "failed" if result.get("isError") is True else "completed"
            return [{"taskId": task_id, "status": status}]
    return []


def _mcp_tasks(messages: list[_McpMessage]) -> Iterator[dict[str, Any]]:
    pending: dict[tuple[str, int | None, bool, int | str], dict[str, Any]] = {}
    states: dict[tuple[str, int | None, bool, str], str] = {}
    for msg in messages:
        method = msg.body.get("method")
        call_id = msg.body.get("id")
        if method == "notifications/tasks/status":
            snapshots = [msg.body.get("params")]
        elif not isinstance(call_id, (int, str)) or isinstance(call_id, bool):
            continue
        elif isinstance(method, str):
            if method in _MCP_TASK_READS or (
                method in _MCP_TASK_CALLS
                and isinstance(_object(msg.body.get("params")).get("task"), dict)
            ):
                pending[msg.server, msg.channel, msg.up, call_id] = msg.body
            continue
        else:
            request = pending.pop((msg.server, msg.channel, not msg.up, call_id), None)
            if request is None:
                continue
            snapshots = _task_snapshots(request, _object(msg.body.get("result")))
        for snapshot in snapshots:
            task = _object(snapshot)
            task_id, status = task.get("taskId"), task.get("status")
            if not isinstance(task_id, str) or not task_id or not isinstance(status, str):
                continue
            key = (msg.server, msg.channel, msg.up, task_id)
            if status not in _MCP_STATES or states.get(key) in (_MCP_TERMINAL | {status}):
                continue
            states[key] = status
            it = _item("mcp", msg.server, mcp_proxy.FILE, msg.line, msg.ts)
            peer = "app" if msg.up else "server"
            it.update(
                kind="mcp_task",
                server=msg.server,
                name=task_id,
                input={"task_id": task_id, "peer": peer, "session_index": msg.channel},
                output=status,
            )
            yield it


def _unfinished_mcp_tasks(items: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    last: dict[tuple[str, int | None, str, str], dict[str, Any]] = {}
    for it in items:
        if it["kind"] != "mcp_task":
            continue
        task = it["input"]
        key = (it["session"], task["session_index"], task["peer"], task["task_id"])
        previous = last.get(key)
        if previous is None or previous["output"] not in _MCP_TERMINAL:
            last[key] = it
    for it in last.values():
        if it["output"] not in _MCP_TERMINAL:
            detail = (
                f"{it['session']}: task {it['name']} was {it['output']} at the end of the record"
            )
            yield _finding(
                "mcp_task_unfinished",
                it["turn"],
                detail,
                harness="mcp",
                session=it["session"],
                source=it["source"],
            )


def _mcp_elicitations(
    messages: list[_McpMessage], failed: dict[int, str], calls: list[dict[str, Any]]
) -> Iterator[dict[str, Any]]:
    """One `elicitation` item for each `elicitation/create` request of a server (SPEC.md section
    7.18). The `output` is the `action` of the answer of the app: `accept`, `decline` or
    `cancel`. The `ts` is the time of the answer, because an approval counts from its answer.
    A request with no answer has the time of the request, no `output` and an `error`.

    The answer is the first message to the server with the same `id` and no `method`, of the
    same server and the same MCP session, that no earlier elicitation has. An HTTP record has
    the row of the answer before the row of the stream that holds the request, so the reader
    looks at each message. `calls` holds the tool calls of the record. `input.during` names
    each one of the same server and session that had no result at the time of the answer."""
    used: set[int] = set()
    for msg in messages:
        if msg.up or msg.body.get("method") != "elicitation/create" or "id" not in msg.body:
            continue
        params = _object(msg.body.get("params"))
        found = next(
            (
                j
                for j, a in enumerate(messages)
                if j not in used
                and a.up
                and a.server == msg.server
                and a.channel == msg.channel
                and a.body.get("id") == msg.body["id"]
                and "method" not in a.body
            ),
            None,
        )
        it = _item("mcp", msg.server, mcp_proxy.FILE, msg.line, msg.ts)
        # A request with no mode has the mode `form` (MCP 2025-11-25).
        mode = params.get("mode", approvals.FORM)
        it.update(
            kind="elicitation", server=msg.server, name=mode if isinstance(mode, str) else None
        )
        it["input"] = {"message": params.get("message"), "during": []}
        if found is None:
            it["error"] = failed.get(msg.line, "no answer in mcp.jsonl")
            yield it
            continue
        used.add(found)
        answer = messages[found]
        it["ts"] = answer.ts
        it["source"]["result_line"] = answer.line
        it["input"]["during"] = [
            {"line": c["line"], "tool": c["tool"]}
            for c in calls
            if (c["server"], c["channel"]) == (msg.server, msg.channel) and _open_at(c, answer.ts)
        ]
        if isinstance(answer.body.get("error"), dict):
            it["error"] = str(answer.body["error"].get("message") or "error")
        else:
            action = _object(answer.body.get("result")).get("action")
            it["output"] = action if isinstance(action, str) else None
            if it["output"] is None:
                it["error"] = "the answer has no action"
        yield it


def _open_at(call: dict[str, Any], ts: Any) -> bool:
    """True if a tool call had its request and no result at a time."""
    start, end = call["ts"], call["end"]
    if not _is_time(ts) or not _is_time(start) or start > ts:
        return False
    return end is None or (_is_time(end) and ts <= end)


def _is_time(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def read_mcp(path: Path | ProxyRows) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The tool calls, task states and scope steps of mcp.jsonl (SPEC.md section 8.4)."""
    ignored: Counter[str] = Counter()
    rows = 0
    # Each JSON-RPC message, in the order of the record: line, ts, server, to the server.
    messages: list[_McpMessage] = []
    channels: dict[tuple[str, str], int] = {}
    items: list[dict[str, Any]] = []
    failed: dict[int, str] = {}
    for n, row in _proxy_lines(path, ignored):
        rows += 1
        if not isinstance(row, dict) or row.get("type") not in ("call", "message"):
            ignored[str(row.get("type")) if isinstance(row, dict) else "invalid_json"] += 1
            continue
        kind = row["type"]
        server = str(row.get("server") or "")
        if kind == "message":
            up = row.get("direction") == "to_server"
            messages += [
                _McpMessage(n, row.get("ts"), server, up, m, None) for m in _rpc(row.get("body"))
            ]
            continue
        session_id = next(_header_values(row.get("request_headers"), "mcp-session-id"), None)
        if session_id is None:
            session_id = next(_header_values(row.get("response_headers"), "mcp-session-id"), None)
        channel = (
            channels.setdefault((server, session_id), len(channels) + 1) if session_id else None
        )
        items.extend(_mcp_auth(row, server, n))
        messages += [
            _McpMessage(n, row.get("started"), server, True, m, channel)
            for m in _rpc(row.get("request_body"))
        ]
        messages += [
            _McpMessage(n, row.get("ts"), server, False, m, channel)
            for m in _rpc(row.get("response_body"))
        ]
        if row.get("error") is not None:
            failed[n] = str(row["error"])
    items.extend(_mcp_tasks(messages))
    calls: list[dict[str, Any]] = []
    for i, (n, ts, server, up, m, channel) in enumerate(messages):
        if not up or m.get("method") != "tools/call" or "id" not in m:
            continue
        params = m["params"] if isinstance(m.get("params"), dict) else {}
        it = _item("mcp", server, mcp_proxy.FILE, n, ts)
        it.update(kind="tool_call", server=server, name=params.get("name"))
        it["input"] = params.get("arguments")
        answer = next(
            (
                (ln, r, at)
                for ln, at, srv, to, r, _ in messages[i + 1 :]
                if not to and srv == server and r.get("id") == m["id"] and "method" not in r
            ),
            None,
        )
        if answer is None:
            it["error"] = failed.get(n, "no response in mcp.jsonl")
        else:
            it["output"], it["error"] = _mcp_result(answer[1])
            it["source"]["result_line"] = answer[0]
        items.append(it)
        end = None if answer is None else answer[2]
        calls.append(
            {
                "server": server,
                "channel": channel,
                "line": n,
                "tool": it["name"],
                "ts": ts,
                "end": end,
            }
        )
    items.extend(_mcp_elicitations(messages, failed, calls))
    return items, {
        "file": mcp_proxy.FILE,
        "rows": rows,
        "items": len(items),
        "ignored": dict(ignored),
    }


def _query_name(query: Any) -> str:
    words = query.split() if isinstance(query, str) else []
    return words[0].upper() if words else "query"


def _done(it: dict[str, Any], rows: list[Any], tags: list[str], line: int) -> None:
    lines = [json.dumps(r, ensure_ascii=False) for r in rows] + tags
    it["output"] = "\n".join(lines) if lines else None
    it["source"]["result_line"] = line


def _binary(values: Any, formats: list[Any]) -> Any:
    """The values of a data row, with base64 for each column that the Bind asked in binary. The
    proxy gives the UTF-8 text of bytes that are UTF-8, so the text gives the same bytes."""
    if not isinstance(values, list):
        return values
    out = []
    for i, v in enumerate(values):
        if len(formats) > 1:
            fmt = formats[i] if i < len(formats) else 0
        else:
            fmt = formats[0] if formats else 0
        if fmt == 1 and isinstance(v, str):
            v = {"base64": base64.b64encode(v.encode("utf-8")).decode()}
        out.append(v)
    return out


def read_database(path: Path | ProxyRows) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The queries of database.jsonl (SPEC.md section 8.4)."""
    ignored: Counter[str] = Counter()
    rows = 0
    items: list[dict[str, Any]] = []
    # The open queries of each connection, oldest first, with their rows, command tags and batch.
    # A batch ends at a Sync or at a simple query, and one ReadyForQuery ends the oldest batch.
    queues: dict[tuple[str, Any], list[tuple[dict[str, Any], bool, list[Any], list[str], int]]] = {}
    batches: dict[tuple[str, Any], int] = {}
    # The batches of each connection that have their end but no ReadyForQuery, oldest first.
    ends: dict[tuple[str, Any], list[int]] = {}
    statements: dict[tuple[tuple[str, Any], str], Any] = {}
    portals: dict[tuple[tuple[str, Any], str], tuple[Any, Any, list[Any]]] = {}
    # The result formats of each open extended query, by its item.
    results: dict[int, list[Any]] = {}
    for n, row in _proxy_lines(path, ignored):
        rows += 1
        if not isinstance(row, dict) or row.get("type") != "message":
            ignored[str(row.get("type")) if isinstance(row, dict) else "invalid_json"] += 1
            continue
        name = str(row.get("database") or "")
        conn = (name, row.get("connection"))
        queue = queues.setdefault(conn, [])
        f = row["fields"] if isinstance(row.get("fields"), dict) else {}
        tag = row.get("tag")
        if row.get("direction") == "to_server":
            if tag == "S":
                ends.setdefault(conn, []).append(batches.get(conn, 0))
                batches[conn] = batches.get(conn, 0) + 1
            elif tag == "P":
                statements[(conn, str(f.get("statement")))] = f.get("query")
            elif tag == "B":
                query = statements.get((conn, str(f.get("statement"))))
                given = f.get("results")
                formats: list[Any] = given if isinstance(given, list) else []
                portals[(conn, str(f.get("portal")))] = (query, f.get("parameters"), formats)
            elif tag in ("Q", "E"):
                it = _item("database", name, db_proxy.FILE, n, row.get("ts"))
                if tag == "Q":
                    query, params = f.get("query"), None
                else:
                    query, params, formats = portals.get(
                        (conn, str(f.get("portal"))), (None, None, [])
                    )
                    results[id(it)] = formats
                it.update(kind="query", name=_query_name(query))
                it["input"] = {"query": query, "parameters": params}
                items.append(it)
                queue.append((it, tag == "E", [], [], batches.get(conn, 0)))
                if tag == "Q":
                    ends.setdefault(conn, []).append(batches.get(conn, 0))
                    batches[conn] = batches.get(conn, 0) + 1
            continue
        if tag == "Z":
            # A ReadyForQuery ends its batch, also if each query of the batch has its end.
            pending = ends.get(conn)
            batch = pending.pop(0) if pending else batches.get(conn, 0)
        if not queue:
            continue
        it, extended, values, tags, _ = queue[0]
        if tag == "D":
            values.append(_binary(f.get("values"), results.get(id(it), [])))
        elif tag in ("I", "s"):
            # An empty query, or a portal that stops at its row limit: the execute ends with
            # no error.
            if extended:
                _done(it, values, tags, n)
                queue.pop(0)
        elif tag == "C":
            tags.append(str(f.get("command")))
            if extended:
                _done(it, values, tags, n)
                queue.pop(0)
        elif tag == "E":
            it["error"] = str(f.get("message") or "error")
            if extended:
                _done(it, values, tags, n)
                queue.pop(0)
        elif tag == "Z":
            # Ready: each open query of the oldest batch has its result. After an error, the
            # database skips each execute up to the next sync.
            while queue and queue[0][4] <= batch:
                it, extended, values, tags, _ = queue.pop(0)
                if extended and it["error"] is None:
                    it["error"] = "the database did not run it: an earlier error"
                _done(it, values, tags, n)
    for queue in queues.values():
        for it, _, values, tags, _ in queue:
            it["error"] = it["error"] or "no result in database.jsonl"
            it["output"] = (
                "\n".join([json.dumps(r, ensure_ascii=False) for r in values] + tags) or None
            )
    return items, {
        "file": db_proxy.FILE,
        "rows": rows,
        "items": len(items),
        "ignored": dict(ignored),
    }


def _request(row: dict[str, Any]) -> dict[str, Any]:
    """The JSON of the request body of a model_api.jsonl row, or {} if the record has no JSON."""
    body = row.get("request_body")
    text = body.get("text") if isinstance(body, dict) and not body.get("cut") else None
    data = _json(text) if isinstance(text, str) else None
    return data if isinstance(data, dict) else {}


def _said(form: str, request: dict[str, Any]) -> str | None:
    """The text of the last message of a request, if it is a user message with text. For the
    Responses API, the messages are the `input` items, and a string `input` is a user message."""
    kinds: tuple[str, ...] = ("text",)
    messages = request.get("messages")
    if form == "responses":
        messages, kinds = request.get("input"), ("input_text",)
        if isinstance(messages, str):
            return messages
    last = messages[-1] if isinstance(messages, list) and messages else None
    if not isinstance(last, dict) or last.get("role") != "user":
        return None
    if form == "responses" and last.get("type", "message") != "message":
        return None
    content = last.get("content")
    if isinstance(content, str):
        return content
    parts = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
    texts = [str(b.get("text")) for b in parts if b.get("type") in kinds and "text" in b]
    return "\n".join(texts) if texts else None


def _results(form: str, request: dict[str, Any]) -> dict[str, tuple[str, bool]]:
    """The tool results in the messages of a request: (text, is_error) by tool call id."""
    out: dict[str, tuple[str, bool]] = {}
    if form == "responses":
        items = request.get("input")
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict) or it.get("type") != "function_call_output":
                continue
            if it.get("call_id"):
                text = _text(it.get("output"), ("input_text",))
                out.setdefault(str(it["call_id"]), (text, False))
        return out
    messages = request.get("messages")
    for m in messages if isinstance(messages, list) else []:
        if not isinstance(m, dict):
            continue
        if form == "chat" and m.get("role") == "tool" and m.get("tool_call_id"):
            out.setdefault(str(m["tool_call_id"]), (_text(m.get("content"), ("text",)), False))
        content = m.get("content") if form == "messages" else None
        for b in content if isinstance(content, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id"):
                text = _text(b.get("content"), ("text",))
                out.setdefault(str(b["tool_use_id"]), (text, b.get("is_error") is True))
    return out


def _image(url: Any) -> dict[str, Any]:
    """The media type, the size and the SHA-256 of an inline image (a base64 data URL). The trace
    keeps no image data. An image that is not base64 data gives no size and no SHA-256."""
    out: dict[str, Any] = {"media_type": None, "size": None, "sha256": None}
    if not isinstance(url, str) or not url.startswith("data:") or "," not in url:
        return out
    head, data = url[5:].split(",", 1)
    params = head.split(";")
    out["media_type"] = params[0] or None
    if "base64" in params[1:]:
        try:
            raw = base64.b64decode("".join(data.split()), validate=True)
        except ValueError:  # binascii.Error, or a character that is not ASCII
            return out
        out.update(size=len(raw), sha256=hashlib.sha256(raw).hexdigest())
    return out


def _decision_request(
    request: dict[str, Any], row: dict[str, Any]
) -> tuple[str | None, dict[str, Any]] | None:
    """The user text, the questions and the images of a request to the Decisions API, or None if
    the request has none of them. The text is a string `input`, or the joined text of the user
    messages of `input`. The questions come from the request body if the record has all of it.
    Else they are the `questions` of the row, which the proxy read from the whole body."""
    given = request.get("input")
    texts = [given] if isinstance(given, str) else []
    images = []
    for m in given if isinstance(given, list) else []:
        if not isinstance(m, dict) or m.get("role") != "user":
            continue
        content = m.get("content")
        if isinstance(content, str):
            texts.append(content)
        for part in content if isinstance(content, list) else []:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "input_text" and isinstance(part.get("text"), str):
                texts.append(part["text"])
            elif part.get("type") == "input_image":
                images.append(_image(part.get("image_url")))
    asked = request.get("questions")
    questions = [
        model_api.question(q)
        for q in (asked if isinstance(asked, list) else [])
        if isinstance(q, dict)
    ]
    if not _whole_request(row) and isinstance(row.get("questions"), list):
        questions = [q for q in row["questions"] if isinstance(q, dict)]
    if not (texts or images or questions):
        return None
    return ("\n".join(texts) if texts else None), {"questions": questions, "images": images}


def _whole_request(row: dict[str, Any]) -> bool:
    """True if the record has all of the request body of a row as a JSON object."""
    body = row.get("request_body")
    text = body.get("text") if isinstance(body, dict) and not body.get("cut") else None
    return isinstance(text, str) and isinstance(_json(text), dict)


def _cut_or_encoded(row: dict[str, Any]) -> bool:
    """True if the record does not have the request body of a row as it came: the body is cut, or
    it has a Content-Encoding."""
    body = row.get("request_body")
    if not isinstance(body, dict) or body.get("cut"):
        return True
    headers = row.get("request_headers")
    pairs = headers if isinstance(headers, list) else []
    return any(isinstance(h, list) and h and str(h[0]).lower() == "content-encoding" for h in pairs)


def _questions_lost(row: dict[str, Any]) -> int | Literal[False] | None:
    """The count of the questions of a /decisions call that the record does not have, None if the
    record cannot give the count, or False if it has each question."""
    if _whole_request(row):
        return False
    kept, count = row.get("questions"), row.get("questions_count")
    if "questions_count" in row:
        if not (isinstance(kept, list) and isinstance(count, int) and not isinstance(count, bool)):
            # The proxy could not read the body. If the record has all of its bytes as they came,
            # the body is not a JSON object, so it has no questions.
            return None if _cut_or_encoded(row) else False
        return count - len(kept) if count > len(kept) else False
    # A row of an older proxy has no count: if its body is cut, its questions are not in the
    # record.
    body = row.get("request_body")
    return None if isinstance(body, dict) and body.get("cut") else False


def _call_items(
    harness: str,
    file: str,
    calls: list[tuple[int, dict[str, Any], str, dict[str, Any]]],
    sessions: list[str],
) -> list[dict[str, Any]]:
    """The items of the model calls of model_api.jsonl or gateway.jsonl (SPEC.md sections 8.4
    and 8.9): the user message, the assistant message and the tool calls of each call."""
    items: list[dict[str, Any]] = []
    for i, (n, row, form, request) in enumerate(calls):
        api = sessions[i]
        said, asked = _said(form, request), None
        if form == "decisions":
            said, asked = _decision_request(request, row) or (None, None)
        if said is not None or asked is not None:
            it = _item(harness, api, file, n, row.get("started"))
            it.update(kind="message", role="user", input=asked, output=said)
            items.append(it)
        result: dict[str, Any] = row["result"] if isinstance(row.get("result"), dict) else {}
        it = _item(harness, api, file, n, row.get("ts"))
        info = {k: result.get(k) for k in ("model", "stop_reason", "usage")}
        if form == "decisions":
            info["answers"] = result.get("answers") or []
            lost = _questions_lost(row)
            if lost is not False:
                info["questions_lost"] = lost
        body = row.get("response_body")
        if result.get("cut") and isinstance(body, dict) and body.get("cut"):
            # The result is of the start of the response only (SPEC.md section 7.7).
            info["cut"] = cut_note(body)
        if row.get("response_cut") is True:
            # A gateway row: LiteLLM cut a string of the response before it stored the log.
            info["cut"] = GATEWAY_CUT
        it.update(
            kind="message",
            role="assistant",
            input={"path": row.get("path"), **info},
            output=result.get("text") or None,
            error=row.get("error") or result.get("error"),
            exit_code=row.get("status"),
        )
        items.append(it)
        # A tool call id is unique only in one API format, so a result must have the same format.
        # Gateway keys are independent apps, so a gateway result must also have the same key alias.
        later = [
            _results(f, r)
            for j, (_, _, f, r) in enumerate(calls[i + 1 :], i + 1)
            if f == form and (harness != "gateway" or sessions[j] == api)
        ]
        for call in result.get("tool_calls") or []:
            it = _item(harness, api, file, n, row.get("ts"))
            it.update(kind="tool_call", name=call.get("name"), input=call.get("input"))
            found = next((r[str(call.get("id"))] for r in later if str(call.get("id")) in r), None)
            if found is not None:
                it["error" if found[1] else "output"] = found[0]
            items.append(it)
    return items


def _model_api_calls(
    path: Path | ProxyRows,
) -> tuple[list[tuple[int, dict[str, Any], str, dict[str, Any]]], dict[str, Any]]:
    """The direct model calls of model_api.jsonl, each with its line, its row, its format and its
    request, and the counts of the read. The calls of a harness are only counted."""
    ignored: Counter[str] = Counter()
    harness_calls: Counter[str] = Counter()
    other_calls = 0
    calls: list[tuple[int, dict[str, Any], str, dict[str, Any]]] = []
    rows = 0
    for n, row in _proxy_lines(path, ignored):
        rows += 1
        if not isinstance(row, dict) or row.get("type") != "call":
            ignored[str(row.get("type")) if isinstance(row, dict) else "invalid_json"] += 1
            continue
        form = model_api.call_format(str(row.get("api")), str(row.get("path")))
        if row.get("harness"):
            harness_calls[str(row["harness"])] += 1
        elif form is None:
            other_calls += 1
        else:
            calls.append((n, row, form, _request(row)))
    return calls, {
        "file": model_api.FILE,
        "rows": rows,
        "ignored": dict(ignored),
        "harness_calls": dict(harness_calls),
        "other_calls": other_calls,
    }


def read_model_api(path: Path | ProxyRows) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The call rows of model_api.jsonl (SPEC.md section 8.4). The calls of a harness are only
    counted, because its session file has them."""
    calls, counts = _model_api_calls(path)
    sessions = [str(row.get("api") or "") for _, row, _, _ in calls]
    items = _call_items("model_api", model_api.FILE, calls, sessions)
    return items, {
        "file": counts["file"],
        "rows": counts["rows"],
        "items": len(items),
        "ignored": counts["ignored"],
        "harness_calls": counts["harness_calls"],
        "other_calls": counts["other_calls"],
    }


def direct_calls(path: Path) -> list[tuple[int, dict[str, Any], str]]:
    """The line, the row and the format of each direct model call of model_api.jsonl, for the
    match of the gateway calls (SPEC.md section 8.9)."""
    return [(n, row, form) for n, row, form, _ in _model_api_calls(path)[0]]


GATEWAY_CUT = "the gateway log holds a cut copy of the response"
