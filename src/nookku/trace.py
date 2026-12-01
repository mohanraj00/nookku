"""The trace of SPEC.md section 8: read the app's model sessions, tie each item to a turn, check.

The readers take the copied session files of a test folder and its otel.jsonl. Each session reader
keeps the messages, the tool calls and the commands, and counts each other line type. A reader
never fails on a line that it does not know.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import json
from collections import Counter
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, Literal, NamedTuple
from urllib.parse import urlsplit

from . import (
    answer_key,
    app_spec,
    approvals,
    backend,
    db_proxy,
    egress_spans,
    gateway,
    ingress_spans,
    mcp_proxy,
    model_api,
    openinference,
    otlp,
)
from .adapters import AdapterError, pick
from .config import MATCHES, is_host_list, is_scope
from .discovery import db_system, driver_address
from .record import VERSION, json_text, read_manifest, read_rows
from .structured import loads as _loads
from .structured import structured as _structured

# The version of a trace row. 0.3 adds the kinds span and log, and the field service.
TRACE_VERSION = "0.3"

# The versions that the conformance cases and proofs/trace/ cover.
TESTED = {
    "claude-code": (
        "2.1.286",
        "2.1.292",
        "2.1.293",
        "2.1.294",
        "2.1.295",
        "2.1.296",
        "2.1.299",
        "2.1.300",
        "2.1.301",
    ),
    "codex": ("0.160.0", "0.162.1", "0.169.0"),
}
# Tools that the harness itself gives to the model. They are not tools of the app.
HARNESS_INTERNAL = {"claude-code": {"ToolSearch"}, "codex": set()}
# The start of the detail of the answer_key_missing finding for a key that the check cannot
# use (SPEC.md section 7.17).
KEY_UNUSABLE = "the answer key cannot be used: "
# The start of the detail of the citation_out_of_scope finding for a scope that the check cannot
# use (SPEC.md section 8.6).
SCOPE_UNUSABLE = "the citation scope cannot be used: "
CHECKS = (
    "agent_error",
    "repeated_reply",
    "reply_not_from_model",
    "citation_not_read",
    "citation_out_of_scope",
    "answer_key_mismatch",
    "answer_key_missing",
    "tool_error",
    "command_failed",
    "span_error",
    "backend_error",
    "model_api_error",
    "questions_lost",
    "database_error",
    "proxy_call_without_span",
    "mcp_task_unfinished",
    "replay_changed",
    "replay_miss",
    "unseen_call",
    "driver_without_span",
    "other_without_span",
    "egress_not_in_discovery",
    "egress_denied",
    "model_error",
    "turn_without_model",
    "item_between_turns",
    "otel_tool_not_in_session",
    "server_not_from_app",
    "session_inferred",
    "version_untested",
    "missing_trace_point",
    "trace_points_unread",
    "action_without_approval",
    "call_cut",
)
# The default of the config key repeated_reply: the count of consecutive turns with the same
# reply that gives a repeated_reply finding (SPEC.md section 8.6).
REPEATED_REPLY = 2
# The config keys of the checks, with their defaults. The manifest records their values.
TRACE_KEYS: dict[str, Any] = {
    "repeated_reply": REPEATED_REPLY,
    "model_reply_field": "",
    "model_reply_match": "normalized",
    # The dot path of the source locators in the JSON of a reply, and the prefix that the
    # citation_not_read check removes from a locator (SPEC.md section 8.6). Empty: no check.
    "citation_field": "",
    "citation_prefix": "",
    # The locators and the prefixes that a reply can cite (citation_out_of_scope). Empty: no
    # scope for the test.
    "citation_scope": [],
    # The hosts that the checks of the egress spans skip (SPEC.md section 8.8).
    "egress_ignore": [],
}
# The harnesses of the items that hold a model output: the session files and the model APIs.
MODEL_HARNESSES = ("claude-code", "codex", "model_api", "gateway")
# The length of the excerpt of a reply in the detail of a finding.
EXCERPT = 60
# The kinds that a model session file gives.
SESSION_KINDS = ("message", "tool_call", "command")
# The key of the tool use id of a Claude Code tool call, and of the item id of a Codex command or
# tool call. The check of section 8.6 uses it. The trace does not write it to trace.jsonl.
CALL_ID = "_tool_use_id"
# The response items of a Codex rollout that are tool calls of the model. A tool_result event of
# the outer `exec` tool has the `call_id` of its call (SPEC.md section 8.6).
CODEX_CALLS = ("function_call", "custom_tool_call", "local_shell_call")
# The marks at the end of a cut string of a tool_result event.
CUT_MARKS = ("...", "\u2026")
# Codex tools that run a command. The session file has a command item for them.
CODEX_COMMANDS = {"exec_command", "shell", "local_shell"}
# MCP servers that the MCP configuration of an app cannot give: the claude.ai connectors of the
# account and the servers of plugins. A session file names a server in one of 2 forms: as it
# is (`claude.ai Toy Mail`) or as the server part of a tool name (`claude_ai_Toy_Mail`).
NOT_FROM_APP = {
    "claude.ai ": "a claude.ai connector",
    "claude_ai_": "a claude.ai connector",
    "plugin:": "a plugin server",
    "plugin_": "a plugin server",
}


def _lines(path: Path, ignored: Counter[str]) -> Iterator[tuple[int, Any]]:
    """Each JSON line with its line number. Split on \\n only: a text can hold U+2028. Count each
    blank line as `blank` in `ignored`. The empty text after the last \\n is not a line."""
    raws = path.read_text(encoding="utf-8").split("\n")
    if raws[-1] == "":
        raws.pop()
    for n, raw in enumerate(raws, 1):
        if not raw.strip():
            ignored["blank"] += 1
            continue
        try:
            yield n, _loads(raw)
        except (ValueError, RecursionError):  # RecursionError: JSON that nests too deep
            yield n, None


def _time(value: Any) -> float | None:
    """Unix seconds from an ISO 8601 time, for example 2026-10-06T08:17:35.859Z."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _item(harness: str, session: str, file: str, line: int, ts: float | None) -> dict[str, Any]:
    return {
        "v": TRACE_VERSION,
        "type": "model_item",
        "turn": None,
        "harness": harness,
        "session": session,
        "ts": ts,
        "kind": None,
        "role": None,
        "server": None,
        "name": None,
        "input": None,
        "output": None,
        "error": None,
        "exit_code": None,
        "harness_internal": False,
        "service": None,
        "source": {"file": file, "line": line},
    }


def _text(blocks: Any, kinds: tuple[str, ...]) -> str:
    """The text of the content blocks of the given types. Other blocks show as JSON."""
    if isinstance(blocks, str):
        return blocks
    if not isinstance(blocks, list):
        return ""
    parts = []
    for b in blocks:
        if isinstance(b, dict) and b.get("type") in kinds and isinstance(b.get("text"), str):
            parts.append(b["text"])
        else:
            parts.append(json.dumps(b, ensure_ascii=False))
    return "\n".join(parts)


def _tool(harness: str, name: str) -> tuple[str | None, str]:
    """The MCP server and the tool name. Claude Code names an MCP tool mcp__<server>__<tool>."""
    if harness == "claude-code" and name.startswith("mcp__"):
        server, _, tool = name[5:].partition("__")
        if server and tool:
            return server, tool
    return None, name


def read_claude(path: Path, session: str, file: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read a Claude Code session file. Return the items and the file info."""
    items: list[dict[str, Any]] = []
    calls: dict[str, dict[str, Any]] = {}
    ignored: Counter[str] = Counter()
    version = None
    for n, row in _lines(path, ignored):
        if not isinstance(row, dict):
            ignored["invalid_json"] += 1
            continue
        kind = str(row.get("type"))
        version = version or (row.get("version") if isinstance(row.get("version"), str) else None)
        message = row.get("message")
        if kind not in ("user", "assistant") or not isinstance(message, dict) or row.get("isMeta"):
            if kind not in ("user", "assistant"):
                ignored[kind] += 1
            else:
                ignored[f"{kind}.meta" if row.get("isMeta") else f"{kind}.no_message"] += 1
            continue
        ts = _time(row.get("timestamp"))
        content = message.get("content")
        blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
        for b in blocks:
            btype = b.get("type") if isinstance(b, dict) else None
            if btype == "text" and isinstance(b.get("text"), str):
                it = _item("claude-code", session, file, n, ts)
                it.update(kind="message", role=kind, output=b["text"])
                items.append(it)
            elif btype == "tool_use" and kind == "assistant":
                it = _item("claude-code", session, file, n, ts)
                server, name = _tool("claude-code", str(b.get("name")))
                it.update(kind="tool_call", server=server, name=name, input=b.get("input"))
                it["harness_internal"] = str(b.get("name")) in HARNESS_INTERNAL["claude-code"]
                it["error"] = "no tool_result in the session file"
                if isinstance(b.get("id"), str) and b["id"]:
                    it[CALL_ID] = b["id"]
                calls[str(b.get("id"))] = it
                items.append(it)
            elif btype == "tool_result" and kind == "user":
                call = calls.pop(str(b.get("tool_use_id")), None)
                if call is None:
                    ignored["tool_result.unmatched"] += 1
                    continue
                text = _text(b.get("content"), ("text",))
                call["source"]["result_line"] = n
                call["output"], call["error"] = (None, text) if b.get("is_error") else (text, None)
            else:
                ignored[f"{kind}.{btype}"] += 1
    return items, {"version": version, "ignored": dict(sorted(ignored.items()))}


def read_claude_servers(path: Path) -> list[dict[str, Any]]:
    """The MCP servers that a Claude Code session file names, each with its first line. An
    attachment line names the servers and the tools that the session loaded, and a tool call
    names the server of its tool."""
    found: dict[str, dict[str, Any]] = {}
    for n, row in _lines(path, Counter()):
        if not isinstance(row, dict):
            continue
        names: list[str] = []
        att = row.get("attachment")
        message = row.get("message")
        if row.get("type") == "attachment" and isinstance(att, dict):
            raw = att.get("addedNames")
            added: list[Any] = raw if isinstance(raw, list) else []
            if att.get("type") == "mcp_instructions_delta":
                names = [str(x) for x in added]
            elif att.get("type") == "deferred_tools_delta":
                names = [s for s in (_tool("claude-code", str(x))[0] for x in added) if s]
        elif row.get("type") == "assistant" and isinstance(message, dict):
            content = message.get("content")
            for b in content if isinstance(content, list) else []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    server = _tool("claude-code", str(b.get("name")))[0]
                    names += [server] if server else []
        for name in names:
            found.setdefault(name, {"server": name, "line": n})
    return list(found.values())


def _codex_item(it: dict[str, Any], item: dict[str, Any]) -> bool:
    """Fill a trace item from a Codex item. Return False for an item type that the trace skips."""
    kind = item.get("type")
    if kind in ("UserMessage", "AgentMessage"):
        role = "user" if kind == "UserMessage" else "assistant"
        it.update(kind="message", role=role, output=_text(item.get("content"), ("text", "Text")))
    elif kind == "CommandExecution":
        code = item.get("exit_code")
        it.update(kind="command", input=item.get("command"), output=item.get("aggregated_output"))
        it["exit_code"] = code if isinstance(code, int) else None
        if it["exit_code"] is None and item.get("status") != "completed":
            it["error"] = f"status {item.get('status')}"
    elif kind == "DynamicToolCall":
        text = _text(item.get("content_items"), ("inputText",))
        it.update(kind="tool_call", server=item.get("namespace"), name=item.get("tool"))
        it["input"] = item.get("arguments")
        it["output"], it["error"] = (text, None) if item.get("success") else (None, text)
    elif kind == "McpToolCall":
        it.update(kind="tool_call", server=item.get("server"), name=item.get("tool"))
        it["input"] = item.get("arguments")
        result: dict[str, Any] = item["result"] if isinstance(item.get("result"), dict) else {}
        out = _text(result.get("content"), ("text",)) if result else None
        error = item.get("error")
        if isinstance(error, dict):
            it["error"] = str(error.get("message"))
        elif result.get("isError"):
            it["error"] = out
        else:
            it["output"] = out
    else:
        return False
    if isinstance(item.get("id"), str) and item["id"]:
        it[CALL_ID] = item["id"]
    it["harness_internal"] = it["name"] in HARNESS_INTERNAL["codex"]
    return True


def read_codex(path: Path, session: str, file: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read a Codex rollout file. Return the items and the file info."""
    items: list[dict[str, Any]] = []
    ignored: Counter[str] = Counter()
    version = None
    for n, row in _lines(path, ignored):
        if not isinstance(row, dict):
            ignored["invalid_json"] += 1
            continue
        payload: dict[str, Any] = row["payload"] if isinstance(row.get("payload"), dict) else {}
        ptype = payload.get("type")
        if row.get("type") == "session_meta" and isinstance(payload.get("cli_version"), str):
            version = payload["cli_version"]
        item = payload.get("item")
        if (
            row.get("type") != "event_msg"
            or ptype != "item_completed"
            or not isinstance(item, dict)
        ):
            ignored[f"{row.get('type')}.{ptype}" if ptype else str(row.get("type"))] += 1
            continue
        at = item.get("completed_at_ms", payload.get("completed_at_ms"))
        ts = at / 1000 if isinstance(at, (int, float)) else _time(row.get("timestamp"))
        it = _item("codex", session, file, n, ts)
        if _codex_item(it, item):
            items.append(it)
        else:
            ignored[f"item_completed.{item.get('type')}"] += 1
    return items, {"version": version, "ignored": dict(sorted(ignored.items()))}


def _codex_error_class(info: Any) -> str | None:
    """The class of a Codex model error from its codex_error_info: a string, or an object with 1
    key, for example {"http_connection_failed": {"http_status_code": 503}}. The key is the class.
    An http_status_code in the value of the key adds the status."""
    if isinstance(info, str):
        return info
    if not isinstance(info, dict) or len(info) != 1:
        return None
    kind, value = next(iter(info.items()))
    code = value.get("http_status_code") if isinstance(value, dict) else None
    if isinstance(code, int) and not isinstance(code, bool):
        return f"{kind} (status {code})"
    return str(kind)


def _codex_error_status(info: Any) -> int | None:
    """The http_status_code of a codex_error_info with 1 key, or None (SPEC.md section 8.13)."""
    value = next(iter(info.values())) if isinstance(info, dict) and len(info) == 1 else None
    code = value.get("http_status_code") if isinstance(value, dict) else None
    return code if isinstance(code, int) and not isinstance(code, bool) else None


def read_codex_errors(path: Path) -> list[dict[str, Any]]:
    """The model errors of a Codex rollout file: each task_complete event with an error, with
    its line, its time and its detail. The event ends a turn of the harness."""
    found: list[dict[str, Any]] = []
    for n, row in _lines(path, Counter()):
        if not isinstance(row, dict) or row.get("type") != "event_msg":
            continue
        payload = row.get("payload")
        if not isinstance(payload, dict) or payload.get("type") != "task_complete":
            continue
        error = payload.get("error")
        if error is None:
            continue
        status = None
        if isinstance(error, str):
            detail = error
        elif isinstance(error, dict) and isinstance(error.get("message"), str):
            kind = _codex_error_class(error.get("codex_error_info"))
            detail = f"{kind}: {error['message']}" if kind else error["message"]
            status = _codex_error_status(error.get("codex_error_info"))
        else:
            detail = json_text(error)
        ts = _time(row.get("timestamp"))
        found.append({"line": n, "ts": ts, "detail": detail, "status": status})
    return found


def read_codex_calls(path: Path) -> list[dict[str, Any]]:
    """The tool calls of the response items of a Codex rollout file: the `call_id` and the name
    of each. They are not trace items, because a completed item gives the same call."""
    found: list[dict[str, Any]] = []
    for _, row in _lines(path, Counter()):
        if not isinstance(row, dict) or row.get("type") != "response_item":
            continue
        payload = row.get("payload")
        if not isinstance(payload, dict):
            continue
        call_id = payload.get("call_id")
        if payload.get("type") in CODEX_CALLS and isinstance(call_id, str) and call_id:
            found.append({"call_id": call_id, "name": payload.get("name")})
    return found


READERS = {"claude-code": read_claude, "codex": read_codex}


def _json(text: Any) -> Any:
    """A JSON text of an attribute as its value, or None."""
    if not isinstance(text, str):
        return None
    try:
        return _loads(text)
    except (ValueError, RecursionError):
        return None


def read_otel(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The span and log rows of otel.jsonl (SPEC.md section 8.4)."""
    items: list[dict[str, Any]] = []
    ignored: Counter[str] = Counter()
    rows = 0
    for n, row in _lines(path, ignored):
        rows += 1
        kind = row.get("type") if isinstance(row, dict) else None
        if kind not in ("span", "log"):
            ignored[str(kind) if isinstance(row, dict) else "invalid_json"] += 1
            continue
        service = row.get("service")
        harness = otlp.harness_of(service) or "otel"
        attrs = row.get("attributes") if isinstance(row.get("attributes"), dict) else {}
        if kind == "span":
            it = _item(harness, str(row.get("trace_id") or ""), otlp.FILE, n, row.get("start"))
            status = row.get("status") or {}
            error = None
            if status.get("code") == 2:
                raised = [
                    e.get("attributes", {}).get("exception.message")
                    for e in row.get("events") or []
                    if e.get("name") == "exception"
                ]
                error = status.get("message") or next((x for x in raised if x), "status error")
            it.update(kind="span", name=row.get("name"), input=attrs, error=error)
        else:
            session = attrs.get("session.id") or attrs.get("conversation.id") or row.get("trace_id")
            it = _item(harness, str(session or ""), otlp.FILE, n, row.get("time"))
            name = row.get("event_name")
            body = row.get("body")
            if body == name or body is None:
                output = None
            else:
                output = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
            name = otlp.short(name) if harness != "otel" else name
            it.update(kind="log", name=name, input=attrs, output=output)
            if name == "tool_result" and str(attrs.get("success", "true")).lower() == "false":
                it["error"] = str(attrs.get("error") or "the event has success: false")
        it["service"] = service
        items.append(it)
    return items, {"file": otlp.FILE, "rows": rows, "items": len(items), "ignored": dict(ignored)}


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


def read_backend(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The call rows of backend.jsonl (SPEC.md section 8.4)."""
    items: list[dict[str, Any]] = []
    ignored: Counter[str] = Counter()
    rows = 0
    for n, row in _lines(path, ignored):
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


def read_mcp(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The tool calls, task states and scope steps of mcp.jsonl (SPEC.md section 8.4)."""
    ignored: Counter[str] = Counter()
    rows = 0
    # Each JSON-RPC message, in the order of the record: line, ts, server, to the server.
    messages: list[_McpMessage] = []
    channels: dict[tuple[str, str], int] = {}
    items: list[dict[str, Any]] = []
    failed: dict[int, str] = {}
    for n, row in _lines(path, ignored):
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


def read_database(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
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
    for n, row in _lines(path, ignored):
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
    path: Path,
) -> tuple[list[tuple[int, dict[str, Any], str, dict[str, Any]]], dict[str, Any]]:
    """The direct model calls of model_api.jsonl, each with its line, its row, its format and its
    request, and the counts of the read. The calls of a harness are only counted."""
    ignored: Counter[str] = Counter()
    harness_calls: Counter[str] = Counter()
    other_calls = 0
    calls: list[tuple[int, dict[str, Any], str, dict[str, Any]]] = []
    rows = 0
    for n, row in _lines(path, ignored):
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


def read_model_api(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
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
# The margin of the time rule of the match of a gateway call and a direct call, in seconds
# (SPEC.md section 8.9). A chosen value, not a measurement. The tester gives a larger skew of the
# 2 clocks with --gateway-skew.
SAME_CALL_MARGIN = 1.0


def _seconds(value: Any) -> float | None:
    """A time of a record as a float, or None if it is not a number."""
    ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    return float(value) if ok else None


def _answer(row: dict[str, Any]) -> tuple[str, list[tuple[Any, Any]]] | None:
    """The text and the tool calls (name and input) of the result of a call, or None if the
    record holds only a cut copy of the response."""
    given = row.get("result")
    result: dict[str, Any] = given if isinstance(given, dict) else {}
    if result.get("cut") or row.get("response_cut") is True:
        return None
    calls = result.get("tool_calls")
    pairs = [
        (c.get("name"), c.get("input"))
        for c in (calls if isinstance(calls, list) else [])
        if isinstance(c, dict)
    ]
    text = result.get("text")
    return (text if isinstance(text, str) else ""), pairs


def same_call(direct: dict[str, Any], direct_form: str, row: dict[str, Any], form: str) -> bool:
    """True if a gateway call and a direct call of model_api.jsonl are 1 call (SPEC.md section
    8.9): the same format, the times of the gateway call in the time of the direct call with the
    margin, and the same text and tool calls in the 2 results."""
    start, end = _seconds(direct.get("started")), _seconds(direct.get("ts"))
    if direct_form != form or start is None:
        return False
    end = start if end is None else end
    times = [t for t in (_seconds(row.get("started")), _seconds(row.get("ts"))) if t is not None]
    margin = SAME_CALL_MARGIN
    if not times or not all(start - margin <= t <= end + margin for t in times):
        return False
    answer = _answer(row)
    return answer is not None and answer == _answer(direct)


def read_gateway(
    path: Path,
    direct: list[tuple[int, dict[str, Any], str]] | None = None,
    results: dict[int, list[dict[str, Any]]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The call rows of gateway.jsonl (SPEC.md section 8.9). They give the items of a model API
    call (section 8.4). The session of an item is the key alias of its call. A call of a harness
    is only counted, because its session file has it. A call that is also a call of `direct`, the
    direct calls of model_api.jsonl, is only counted, because model_api.jsonl has its bytes. Its
    request still gives the results of the tool calls of earlier gateway calls. `results` gets
    its tool call items, by the line of its direct call in model_api.jsonl, so that the trace
    can give their results to the tool calls of the direct call (fill_results)."""
    ignored: Counter[str] = Counter()
    harness_calls: Counter[str] = Counter()
    other_calls = 0
    calls: list[tuple[int, dict[str, Any], str, dict[str, Any]]] = []
    rows = 0
    matched: set[int] = set()
    # The line in gateway.jsonl of each gateway call that matches a direct call, and the line of
    # that direct call in model_api.jsonl.
    hidden: dict[int, int] = {}
    for n, row in _lines(path, ignored):
        rows += 1
        if not isinstance(row, dict) or row.get("type") != "call":
            ignored[str(row.get("type")) if isinstance(row, dict) else "invalid_json"] += 1
            continue
        form = model_api.call_format(str(row.get("api")), str(row.get("path")))
        agent = gateway.harness(row)
        if agent is not None:
            harness_calls[agent] += 1
            continue
        if form is None or form == "decisions":
            other_calls += 1
            continue
        # Each direct call matches 1 gateway call at most: the first one in gateway.jsonl.
        same = next(
            (
                j
                for j, (_, d, f) in enumerate(direct or [])
                if j not in matched and same_call(d, f, row, form)
            ),
            None,
        )
        given = row.get("request")
        # A request that LiteLLM cut gives no user message and no tool result.
        request = given if isinstance(given, dict) and row.get("request_cut") is not True else {}
        if same is not None:
            # The call gives no item, but its request can hold the result of an earlier tool call.
            matched.add(same)
            hidden[n] = (direct or [])[same][0]
        calls.append((n, row, form, request))
    sessions = [str(row.get("key_alias") or "") for _, row, _, _ in calls]
    items = []
    for it in _call_items("gateway", gateway.FILE, calls, sessions):
        line = it["source"]["line"]
        if line not in hidden:
            items.append(it)
        elif results is not None and it["kind"] == "tool_call":
            results.setdefault(hidden[line], []).append(it)
    return items, {
        "file": gateway.FILE,
        "rows": rows,
        "items": len(items),
        "ignored": dict(ignored),
        "harness_calls": dict(harness_calls),
        "other_calls": other_calls,
        "same_calls": len(matched),
    }


def fill_results(items: list[dict[str, Any]], results: dict[int, list[dict[str, Any]]]) -> None:
    """Give the results of the tool calls of the matched gateway calls to the tool calls of their
    direct calls (SPEC.md section 8.9). The k-th tool call of a direct call gets the result of
    the k-th tool call of its gateway call, only if it has no output and no error."""
    count: Counter[int] = Counter()
    for it in items:
        if it["harness"] != "model_api" or it["kind"] != "tool_call":
            continue
        line = it["source"]["line"]
        found = results.get(line, [])
        k = count[line]
        count[line] += 1
        if k >= len(found) or it["output"] is not None or it["error"] is not None:
            continue
        it["output"], it["error"] = found[k]["output"], found[k]["error"]


def _event_tool(it: dict[str, Any]) -> tuple[str | None, Any]:
    """The tool name and input of a harness tool_result event."""
    attrs = it["input"]
    if it["harness"] == "codex":
        return attrs.get("tool_name"), _json(attrs.get("arguments"))
    params = _json(attrs.get("tool_parameters")) or {}
    name = params.get("mcp_tool_name") if isinstance(params, dict) else None
    return name or attrs.get("tool_name"), _json(attrs.get("tool_input"))


def _cut_equal(event: Any, session: Any) -> bool:
    """True if the input of an event agrees with the input of a session item. An event string
    can be cut: it agrees if the session string starts with it, without a cut mark at its end."""
    if isinstance(event, dict) and isinstance(session, dict):
        same_keys = event.keys() == session.keys()
        return same_keys and all(_cut_equal(v, session[k]) for k, v in event.items())
    if isinstance(event, list) and isinstance(session, list):
        same_size = len(event) == len(session)
        return same_size and all(_cut_equal(a, b) for a, b in zip(event, session, strict=True))
    if isinstance(event, str) and isinstance(session, str) and len(event) < len(session):
        for mark in CUT_MARKS:
            event = event.removesuffix(mark)
        return session.startswith(event)
    return bool(event == session)


def _codex_id(
    event: dict[str, Any], own: list[dict[str, Any]], calls: list[dict[str, Any]]
) -> bool | None:
    """The id rule of a Codex event (SPEC.md section 8.6), or None if the event has no
    `call_id` or the session has no id. An id has a layer: the outer `exec` tool has the
    `call_id` of a response item, and a command, MCP or dynamic tool has the `id` of its
    completed item. Thus the id must agree with a call of the same tool."""
    given = event["input"].get("call_id")
    if not isinstance(given, str) or not given:
        return None
    if not calls and not any(it.get(CALL_ID) for it in own):
        return None
    name = _event_tool(event)[0]
    if any(c["call_id"] == given and c["name"] == name for c in calls):
        return True
    for it in own:
        if it.get(CALL_ID) != given:
            continue
        if name in CODEX_COMMANDS and it["kind"] == "command":
            return True
        if it["kind"] == "tool_call" and it["name"] == name:
            return True
    return False


def _in_session(
    event: dict[str, Any],
    items: list[dict[str, Any]],
    calls: list[dict[str, Any]] | None = None,
) -> bool:
    """True if the session items have the tool call of the event (SPEC.md section 8.6). The
    items are those of the session of the event, or of each session of its harness if the event
    names no session of the test. `calls` holds the response item calls of the Codex sessions
    (read_codex_calls), with the same rule. If the event has a tool use id or a call id and the
    session has ids, only the id must agree. The scope is one for the items and the calls: the
    session of the event if the items or the calls have it, else each session of the harness."""
    name, args = _event_tool(event)
    given = event["input"].get("tool_use_id") if event["harness"] == "claude-code" else None
    own = [it for it in items if it["harness"] == event["harness"]]
    mine = list(calls or []) if event["harness"] == "codex" else []
    if any(x["session"] == event["session"] for x in own + mine):
        own = [it for it in own if it["session"] == event["session"]]
        mine = [c for c in mine if c["session"] == event["session"]]
    known = [it for it in own if it.get(CALL_ID)]
    if isinstance(given, str) and given and known:
        return any(it[CALL_ID] == given for it in known)
    if event["harness"] == "codex":
        by_id = _codex_id(event, own, mine)
        if by_id is not None:
            return by_id
    command = event["harness"] == "codex" and name in CODEX_COMMANDS
    for it in own:
        if it["turn"] != event["turn"]:
            continue
        if command and it["kind"] == "command":
            return True
        same_input = not isinstance(args, dict) or not isinstance(it["input"], dict)
        same_input = same_input or _cut_equal(args, it["input"])
        if not command and it["kind"] == "tool_call" and it["name"] == name and same_input:
            return True
    return False


def _exchanges(tap: Path) -> list[dict[str, Any]]:
    """The exchange rows of tap.jsonl. An invalid line raises a RecordError (SPEC.md section 2)."""
    return [r for _, r in read_rows("tap", tap, missing_ok=True) if r["type"] == "exchange"]


def windows(exchanges: list[dict[str, Any]]) -> list[tuple[float, float]]:
    """The time window of each turn. A 0.1 row has no `started`: its window starts at the end of
    the turn before it. A row with `replied` ends at that time: the reply of a second message
    came before the tap wrote its row (SPEC.md section 8.3)."""
    out: list[tuple[float, float]] = []
    for r in exchanges:
        replied = r.get("replied")
        end = float(replied) if isinstance(replied, (int, float)) else float(r.get("ts", 0.0))
        started = r.get("started")
        if isinstance(started, (int, float)):
            start = float(started)
        else:
            start = out[-1][1] if out else float("-inf")
        out.append((start, end))
    return out


def second_messages(exchanges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The second messages of a test (SPEC.md section 8.3): each exchange whose `started` is
    in the window of the exchange before it, and before the end of that window. `turn` is the
    turn of the second message, and `during` is the turn before it. `after` is the seconds from
    the start of that turn to the second message. `reply_first` is True if the reply of the
    second message came before the end of that turn."""
    spans = windows(exchanges)
    out: list[dict[str, Any]] = []
    for n in range(2, len(exchanges) + 1):
        started, before = exchanges[n - 1].get("started"), exchanges[n - 2].get("started")
        start, end = spans[n - 2]
        if not isinstance(started, (int, float)) or not isinstance(before, (int, float)):
            continue
        if not start <= started < end:
            continue
        row = {"turn": n, "during": n - 1, "after": round(started - start, 3)}
        out.append({**row, "reply_first": spans[n - 1][1] < end})
    return out


# The readers whose item has `result_line` in its `source` if the call has a result.
RESULT_LINE_HARNESSES = ("claude-code", "mcp", "database")


def _no_result(it: dict[str, Any]) -> bool:
    """True if the record shows the start of a call and no result (SPEC.md section 8.6,
    `call_cut`): an `http` item with no status, or a `tool_call` or `query` item of a reader
    that gives `result_line`, with no `result_line`."""
    if it["kind"] == "http":
        return it["exit_code"] is None
    if it["kind"] in ("tool_call", "query") and it["harness"] in RESULT_LINE_HARNESSES:
        return "result_line" not in it["source"]
    return False


def calls_cut(items: list[dict[str, Any]], exchanges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One call_cut finding for each call of a turn that started before a second message came
    during that turn, and that has no result (SPEC.md section 8.6)."""
    out: list[dict[str, Any]] = []
    for second in second_messages(exchanges):
        came = exchanges[second["turn"] - 1]["started"]
        for it in items:
            if it["turn"] != second["during"] or not _no_result(it):
                continue
            if not _is_time(it["ts"]) or it["ts"] > came:
                continue
            name = str(it["name"])
            if it["kind"] in ("http", "query"):
                name = f"{it['session']}: {name}"
            detail = f"{name}: no result. The call started before the message of turn "
            detail += f"{second['turn']}, which came during this turn"
            where = {"harness": it["harness"], "session": it["session"], "source": it["source"]}
            out.append(_finding("call_cut", second["during"], detail, **where))
    return out


def _turn(ts: float | None, spans: list[tuple[float, float]]) -> int | None:
    """The 1-based number of the exchange whose window holds the time `ts`, or None. The
    windows of a turn and of a second message during it share a time. An item at such a time
    is in the first of the 2 turns."""
    return next((i for i, (a, b) in enumerate(spans, 1) if ts is not None and a <= ts <= b), None)


def assign(items: list[dict[str, Any]], spans: list[tuple[float, float]]) -> None:
    """Set the turn of each item: the 1-based number of the exchange whose window holds it."""
    for it in items:
        it["turn"] = _turn(it["ts"], spans)


def _finding(check: str, turn: int | None, detail: str, **where: Any) -> dict[str, Any]:
    return {"check": check, "turn": turn, "detail": detail, **where}


def repeated(exchanges: list[dict[str, Any]], count: int) -> list[dict[str, Any]]:
    """One repeated_reply finding for each run of `count` or more consecutive turns with the
    same reply bytes. A turn with no reply ends a run. A count below 2 turns the check off."""
    runs: list[list[int]] = []
    last: str | None = None
    for i, r in enumerate(exchanges, 1):
        reply = r.get("reply")
        if not isinstance(reply, str):
            last = None
            continue
        if reply == last:
            runs[-1].append(i)
        else:
            runs.append([i])
        last = reply
    out: list[dict[str, Any]] = []
    for run in runs:
        if count < 2 or len(run) < count:
            continue
        names = ", ".join(map(str, run[:-1])) + f" and {run[-1]}"
        detail = f"the same reply in turns {names}: {_excerpt(exchanges[run[0] - 1]['reply'])}"
        out.append(_finding("repeated_reply", run[0], detail, turns=run))
    return out


def _excerpt(text: str) -> str:
    """The first EXCERPT code points of a reply as a JSON string, for the detail of a finding."""
    excerpt = json.dumps(text[:EXCERPT], ensure_ascii=False)
    return excerpt + (" (cut)" if len(text) > EXCERPT else "")


def _normal(text: str) -> str:
    """A text for the match `normalized`: each run of white space is one space, with no space at
    the start or the end, and the case is folded."""
    return " ".join(text.split()).casefold()


def _at(data: Any, path: str) -> Any:
    """The value at a dot path, or None."""
    try:
        return pick(data, path)
    except AdapterError:
        return None


def model_texts(items: list[dict[str, Any]], turn: int, field: str) -> list[str]:
    """The model texts of a turn (SPEC.md section 8.6): the text of each assistant message of a
    session file or a model API call. With a field, the value at the field in the JSON of each
    such message and in the input of each tool call of the app. An empty text does not count."""
    out = []
    for it in items:
        if it["turn"] != turn or it["harness"] not in MODEL_HARNESSES:
            continue
        value = None
        if it["kind"] == "message" and it["role"] == "assistant" and isinstance(it["output"], str):
            value = _at(_structured(it["output"]), field) if field else it["output"]
        elif field and it["kind"] == "tool_call" and not it["harness_internal"]:
            value = _at(it["input"], field)
        if isinstance(value, str) and value.strip():
            out.append(value)
    return out


def not_from_model(
    exchanges: list[dict[str, Any]], items: list[dict[str, Any]], field: str, match: str
) -> list[dict[str, Any]]:
    """One reply_not_from_model finding for each turn whose reply contains none of the model
    texts of the turn. A turn with no reply or no model text gives no finding."""
    out: list[dict[str, Any]] = []
    if match not in ("exact", "normalized"):
        return out
    for i, r in enumerate(exchanges, 1):
        reply = r.get("reply")
        texts = model_texts(items, i, field) if isinstance(reply, str) else []
        if not texts or not isinstance(reply, str):
            continue
        if match == "exact":
            found = any(t in reply for t in texts)
        else:
            found = any(_normal(t) in _normal(reply) for t in texts)
        if not found:
            what = f"the value of {field}" if field else "the text"
            detail = f"the reply does not contain {what} of a model output of this turn"
            detail += f" ({len(texts)} checked): {_excerpt(reply)}"
            out.append(_finding("reply_not_from_model", i, detail))
    return out


# The kinds of the items whose output is a tool result for the citation_not_read check.
RESULT_KINDS = ("tool_call", "command", "http", "query")


def locators(reply: str, field: str) -> list[str] | None:
    """The source locators at the dot path `field` in the JSON of a reply (SPEC.md section 8.6),
    each one time, in their order. A string is one locator, and a list gives each string in it. A
    locator with only white space does not count. No JSON or no value at the path gives no
    locators. None if the value is not a string or a list of strings, also a JSON null."""
    try:
        value = pick(_structured(reply), field)
    except AdapterError:
        return []
    values = [value] if isinstance(value, str) else value
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        return None
    return list(dict.fromkeys(v for v in values if v.strip()))


def _succeeded(it: dict[str, Any]) -> bool:
    """True if a call has no error, a command has the exit code 0 or none, and an HTTP call has
    a status below 400. The output of a failed call can repeat its input, for example the file
    name in the error of `cat`, so it does not resolve a locator."""
    code = it.get("exit_code")
    if it.get("error") is not None:
        return False
    if it["kind"] == "command":
        return code in (0, None)
    if it["kind"] == "http":
        return not isinstance(code, int) or code < 400
    return True


def citations_not_read(
    exchanges: list[dict[str, Any]], items: list[dict[str, Any]], field: str, prefix: str
) -> list[dict[str, Any]]:
    """One citation_not_read finding for each locator of a reply that no tool result of its
    turn contains, byte for byte. A locator loses `prefix` at its start before the match. An
    empty field turns the check off."""
    out: list[dict[str, Any]] = []
    if not field:
        return out
    for i, r in enumerate(exchanges, 1):
        reply = r.get("reply")
        if not isinstance(reply, str):
            continue
        found = locators(reply, field)
        if found is None:
            detail = f"the value of {field} in the reply is not a locator or a list of locators"
            out.append(_finding("citation_not_read", i, detail))
            continue
        results = [
            it["output"]
            for it in items
            if it["turn"] == i
            and it["kind"] in RESULT_KINDS
            and not it["harness_internal"]
            and isinstance(it["output"], str)
            and _succeeded(it)
        ]
        for locator in found:
            key = locator[len(prefix) :] if prefix and locator.startswith(prefix) else locator
            # A locator that is only the prefix resolves in no result.
            if not key.strip() or not any(key in text for text in results):
                detail = f"{json.dumps(locator)}: no tool result of this turn contains it"
                out.append(_finding("citation_not_read", i, detail))
    return out


def citations_out_of_scope(
    exchanges: list[dict[str, Any]], keys: dict[str, Any], key: dict[str, Any] | str | None
) -> list[dict[str, Any]]:
    """One citation_out_of_scope finding for each locator of a reply that is not in the scope of
    its turn (SPEC.md section 8.6). The scope of a turn with a question of the answer key that
    has a `scope` is that scope. The scope of each other turn is the config key citation_scope.
    The check runs only if the test has a scope. A scope that the check cannot use gives one
    finding with no turn and the reason."""
    scope, field, prefix = keys["citation_scope"], keys["citation_field"], keys["citation_prefix"]
    answers = key["answers"] if isinstance(key, dict) else {}
    scopes = {q: a["scope"] for q, a in answers.items() if a.get("scope")}
    if scope is None:
        reason = "the key citation_scope of manifest.json is not valid"
        return [_finding("citation_out_of_scope", None, SCOPE_UNUSABLE + reason)]
    if not scope and not scopes:
        return []
    if not field:
        reason = "the config key citation_field is not set"
        return [_finding("citation_out_of_scope", None, SCOPE_UNUSABLE + reason)]
    out: list[dict[str, Any]] = []
    for i, r in enumerate(exchanges, 1):
        reply, question = r.get("reply"), r.get("input")
        own = scopes.get(question) if isinstance(question, str) else None
        applies = own or scope
        if not isinstance(reply, str) or not applies:
            continue
        # A value that is not a locator gives its citation_not_read finding.
        for locator in locators(reply, field) or []:
            name = locator[len(prefix) :] if prefix and locator.startswith(prefix) else locator
            if not answer_key.in_scope(name, applies):
                what = "the question" if own else "the test"
                shown = answer_key.shown(applies)
                detail = f"{json.dumps(locator)}: not in the citation scope of {what}: {shown}"
                out.append(_finding("citation_out_of_scope", i, detail))
    return out


# The detail of the action_without_approval finding for approvals that the check cannot use.
APPROVALS_UNUSABLE = "the approvals cannot be used: the key approvals of manifest.json is not valid"


def actions_without_approval(
    items: list[dict[str, Any]], rows: Sequence[dict[str, str]] | None
) -> list[dict[str, Any]]:
    """The findings of the approvals (SPEC.md section 7.18): one action_without_approval
    finding for each action of a row with no approval before it in its turn. `rows` holds the
    rows of the manifest (approvals.valid), or None for a key that is not valid. Then the check
    gives 1 finding with no turn, so it fails closed."""
    if rows is None:
        return [_finding("action_without_approval", None, APPROVALS_UNUSABLE)]
    found, _ = approvals.check(list(rows), items, _succeeded)
    out = []
    for f in found:
        it = f["item"]
        where = {"harness": it["harness"], "session": it["session"], "source": it["source"]}
        out.append(_finding("action_without_approval", f["turn"], f["detail"], **where))
    return out


def answer_results(
    exchanges: list[dict[str, Any]], key: dict[str, Any] | str | None
) -> list[dict[str, Any]] | None:
    """One row for each turn with a question of the answer key (SPEC.md section 7.17): the
    `turn`, the `question`, the `match` and the `tolerance` of its rule, the `answer` of the
    key, the `value` of the reply and the `result`, `match` or `mismatch`. For an answer with
    `fields`, the row has `fields` in place of the rule, the answer and the value: one row for
    each field, with its `field` and its `result`. None if the test has no key, or a key that
    the check cannot use."""
    if not isinstance(key, dict):
        return None
    out: list[dict[str, Any]] = []
    answers = key["answers"]
    for i, r in enumerate(exchanges, 1):
        question = r.get("input")
        if not isinstance(question, str) or question not in answers:
            continue
        reply = r.get("reply")
        rule = answers[question]
        if "fields" not in rule:
            row = _answer_row(reply, key["field"], rule)
            out.append({"turn": i, "question": question, **row})
            continue
        rows = [{"field": f["field"], **_answer_row(reply, f["field"], f)} for f in rule["fields"]]
        ok = all(f["result"] == "match" for f in rows)
        result = "match" if ok else "mismatch"
        out.append({"turn": i, "question": question, "fields": rows, "result": result})
    return out


def _answer_row(reply: Any, field: str, rule: dict[str, Any]) -> dict[str, Any]:
    """The `match`, the `tolerance`, the `answer`, the `value` and the `result` of one value of
    a reply: the value at the dot path `field` in the JSON of the reply, or the full reply with
    no field."""
    value = reply if isinstance(reply, str) else None
    if value is not None and field:
        value = _at(_structured(value, exact=True), field)
    ok = answer_key.matches(value, rule["answer"], rule["match"], rule["tolerance"])
    return {
        "match": rule["match"],
        "tolerance": None if rule["tolerance"] is None else str(rule["tolerance"]),
        "answer": answer_key.shown(rule["answer"]),
        "value": None if value is None else answer_key.shown(value),
        "result": "match" if ok else "mismatch",
    }


def answers_not_in_key(
    exchanges: list[dict[str, Any]], key: dict[str, Any] | str | None
) -> list[dict[str, Any]]:
    """The findings of the answer key (SPEC.md section 7.17). One answer_key_mismatch finding
    for each turn with a question of the key and a reply value that does not match its answer.
    One answer_key_missing finding, with no turn, for each question that no turn asked. A key
    that cannot be used gives one answer_key_missing finding with the reason."""
    if key is None:
        return []
    if isinstance(key, str):
        return [_finding("answer_key_missing", None, KEY_UNUSABLE + key)]
    out: list[dict[str, Any]] = []
    results = answer_results(exchanges, key) or []
    for r in results:
        if r["result"] == "match":
            continue
        parts = [f for f in r["fields"] if f["result"] != "match"] if "fields" in r else [r]
        said = []
        for f in parts:
            got = "no value" if f["value"] is None else f["value"]
            name = f"{f['field']}: " if "field" in f else ""
            said.append(f"{name}the key gives {f['answer']}, and the reply gives {got}")
        detail = f"{json.dumps(r['question'])}: " + "; ".join(said)
        out.append(_finding("answer_key_mismatch", r["turn"], detail))
    seen = {r["question"] for r in results}
    for question in key["answers"]:
        if question not in seen:
            detail = f"{json.dumps(question)}: no turn asked it"
            out.append(_finding("answer_key_missing", None, detail))
    return out


# The attributes of an OpenTelemetry span or log that name a call of the app (the semantic
# conventions of OpenTelemetry): the URL of an HTTP client call, the system of a database call,
# and the method of an MCP call. A span with a server attribute is a call to the app, not a call
# of the app, so the coverage check skips it.
CALL_URL = ("url.full", "http.url")
CALL_DB = ("db.system.name", "db.system")
CALL_MCP = "mcp.method.name"
SERVER_KEYS = ("http.route", "http.target", "url.path")
SERVER_ADDRESS = ("server.address", "server.port")
DEFAULT_PORTS = {"http": 80, "https": 443}
# The detail of an HTTP call with a URL that the URL parser cannot read.
BAD_URL = "(a URL that does not parse)"
# The attributes of a database span that give the query text, the database and each parameter,
# the new name of the semantic conventions first (SPEC.md section 8.4).
DB_TEXT = ("db.query.text", "db.statement")
DB_NAME = ("db.namespace", "db.name")
DB_OPERATION = ("db.operation.name", "db.operation")
DB_PARAMETER = "db.query.parameter."
# The start of the marks in `seen` of the databases with a driver trace (egress_seen). A mark is
# not an address, because it has a space, so only a database span can match it.
DRIVER_SEEN = "driver trace "
# The attribute of a messaging span that names its system, for example `kafka` or `rabbitmq`.
CALL_MESSAGING = "messaging.system"
# The kind of an `other` part whose client trace is the instrumentation of an HTTP client.
HTTP_KIND = "http"


def _first(attrs: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    return next((attrs[k] for k in keys if isinstance(attrs.get(k), str)), None)


def _db_system(it: dict[str, Any]) -> str | None:
    """The database system of a span of the app that is a call to a database, else None."""
    if it["harness"] != "otel" or it["kind"] != "span" or not isinstance(it["input"], dict):
        return None
    if any(k in it["input"] for k in SERVER_KEYS):
        return None
    return _first(it["input"], CALL_DB)


def with_driver_queries(items: list[dict[str, Any]], answer: Any) -> list[dict[str, Any]]:
    """The items, with a `query` item right after each database span of the app that a
    `record: driver` database of the egress answer covers: the driver trace (SPEC.md section
    8.4). A span of a `record: proxy` database gets no item, because the proxy records the query.
    A span has no rows, so the item has no output. The session is the database name of the span,
    else the name of the one driver database that covers it, else the system."""
    databases = driver_marks(answer)
    out = []
    for it in items:
        out.append(it)
        system = _db_system(it)
        marks = _db_marks(it["input"]) if system is not None else set()
        covers = [name for name, seen in databases if marks & seen]
        if system is None or not covers:
            continue
        attrs = it["input"]
        query = _first(attrs, DB_TEXT)
        params = {k[len(DB_PARAMETER) :]: v for k, v in attrs.items() if k.startswith(DB_PARAMETER)}
        session = _first(attrs, DB_NAME) or (covers[0] if len(covers) == 1 else system)
        q = _item("driver", session, otlp.FILE, it["source"]["line"], it["ts"])
        q.update(kind="query", name=_query_name(query or _first(attrs, DB_OPERATION)))
        q.update(input={"query": query, "parameters": params or None}, error=it["error"])
        q["service"] = it["service"]
        out.append(q)
    return out


def _address(host: Any, port: Any) -> str | None:
    if not isinstance(host, str) or not host:
        return None
    return f"{host.lower()}:{port}" if type(port) is int else host.lower()


def _url_address(url: str) -> tuple[str | None, str]:
    """The host:port of a URL, and the URL with no user, query or fragment, for the detail."""
    try:
        parts = urlsplit(url)
        port = parts.port or DEFAULT_PORTS.get(parts.scheme)
    except ValueError:
        return None, BAD_URL
    host = parts.hostname
    shown = f"{parts.scheme}://{host}" + (f":{parts.port}" if parts.port else "") + parts.path
    return _address(host, port), shown


def egress_seen(manifest: dict[str, Any]) -> set[str] | None:
    """The host:port of each proxy and of the OTLP receiver of the test (SPEC.md section 7.11),
    or None if the manifest has no egress answer. Then the coverage check does not run."""
    egress = manifest.get("egress")
    if not isinstance(egress, dict) or not isinstance(egress.get("proxies"), dict):
        return None
    urls = [*egress["proxies"].values(), egress.get("receiver")]
    seen = {a for u in urls if isinstance(u, str) for a in [_url_address(u)[0]] if a}
    # The wrappers see the MCP calls with no network address only if each stdio server of the
    # answer has a wrapper. A span does not name its server, so one server with no wrapper can
    # make each of these calls.
    answer = egress.get("answer")
    servers = answer.get("mcp_servers") if isinstance(answer, dict) else None
    stdio = (
        [s for s in servers if isinstance(s, dict) and s.get("transport") == "stdio"]
        if isinstance(servers, list)
        else []
    )
    wrapped = bool(stdio) and all(
        egress["proxies"].get(s.get("name")) == mcp_proxy.STDIO for s in stdio
    )
    return seen | ({mcp_proxy.STDIO} if wrapped else set()) | _driver_seen(answer)


def _driver_seen(answer: Any) -> set[str]:
    """The marks of all databases with a driver trace (driver_marks)."""
    return {m for _, marks in driver_marks(answer) for m in marks}


def driver_marks(answer: Any) -> list[tuple[str, set[str]]]:
    """The name and the marks of each database with a driver trace (SPEC.md section 8.6). A
    span does not name the database of the answer. Thus a driver database makes each call of its
    system seen, if no `record: proxy` database has the same system. Else only a call of its
    system to the host:port of its `address`, and to its database if the address names one, is
    seen. Thus a call around the proxy still gives a finding."""
    databases = answer.get("databases") if isinstance(answer, dict) else None
    parts = [d for d in databases if isinstance(d, dict)] if isinstance(databases, list) else []
    kinds = [(d, db_system(d["kind"])) for d in parts if isinstance(d.get("kind"), str)]
    proxied = {k for d, k in kinds if d.get("record") == "proxy"}
    out = []
    for d, kind in kinds:
        if d.get("record") != "driver":
            continue
        marks = set()
        if kind not in proxied:
            marks.add(DRIVER_SEEN + kind)
        elif (where := driver_address(d.get("address"))) is not None:
            host, port, database = where
            marks.add(_driver_mark(kind, f"{host}:{port}", database))
        out.append((str(d.get("name")), marks))
    return out


def drivers_without_span(
    items: list[dict[str, Any]], drivers: list[tuple[str, set[str]]]
) -> list[dict[str, Any]]:
    """The `driver_without_span` findings: each database with a driver trace that no database
    span of the app covers (SPEC.md section 8.6)."""
    found = [_db_marks(it["input"]) for it in items if _db_system(it) is not None]
    return [
        _finding("driver_without_span", None, f"{name}: no database span of its driver")
        for name, marks in drivers
        if not any(m & marks for m in found)
    ]


def client_parts(answer: Any) -> list[tuple[str, str]]:
    """The name and the kind, in lowercase, of each `other` part of the egress answer with
    `record: driver` (SPEC.md section 7.11)."""
    others = answer.get("other") if isinstance(answer, dict) else None
    parts = [o for o in others if isinstance(o, dict)] if isinstance(others, list) else []
    return [
        (str(o.get("name")), o["kind"].lower())
        for o in parts
        if o.get("record") == "driver" and isinstance(o.get("kind"), str)
    ]


def _client_covers(it: dict[str, Any], kind: str) -> bool:
    """True if the item is a span of a client of the app for an `other` part of this kind: a
    messaging span of the same system, or an HTTP client span for the kind `http`."""
    if it["harness"] != "otel" or it["kind"] != "span" or not isinstance(it["input"], dict):
        return False
    attrs = it["input"]
    if any(k in attrs for k in SERVER_KEYS):
        return False
    if kind == HTTP_KIND:
        return _first(attrs, CALL_URL) is not None
    system = attrs.get(CALL_MESSAGING)
    return isinstance(system, str) and system.lower() == kind


def others_without_span(
    items: list[dict[str, Any]], clients: list[tuple[str, str]]
) -> list[dict[str, Any]]:
    """The `other_without_span` findings: each `other` part with `record: driver` that no span
    of its client covers (SPEC.md section 8.6)."""
    return [
        _finding("other_without_span", None, f"{name}: no span of its client")
        for name, kind in clients
        if not any(_client_covers(it, kind) for it in items)
    ]


def _driver_mark(system: str, address: str, database: str | None) -> str:
    return DRIVER_SEEN + " ".join([system, address] + ([database] if database else []))


def _span_address(attrs: dict[str, Any]) -> str | None:
    """The host:port of a span, with the old semantic conventions, which many instrumentations
    write by default, if the span has no `server.address`."""
    old = "server.address" not in attrs
    host, port = ("net.peer.name", "net.peer.port") if old else SERVER_ADDRESS
    return _address(attrs.get(host), attrs.get(port))


def _db_marks(attrs: dict[str, Any]) -> set[str]:
    """The marks of _driver_seen that a database span of the app matches."""
    db = _first(attrs, CALL_DB)
    if db is None:
        return set()
    system, address = db_system(db), _span_address(attrs)
    marks = {DRIVER_SEEN + system}
    if address is not None:
        database = _first(attrs, DB_NAME)
        marks |= {_driver_mark(system, address, None), _driver_mark(system, address, database)}
    return marks


def unseen_calls(items: list[dict[str, Any]], seen: set[str]) -> list[dict[str, Any]]:
    """The `unseen_call` findings: each call of the app in its OpenTelemetry spans and logs that
    goes to an address that no proxy of the test has (SPEC.md section 8.6)."""
    out = []
    for it in items:
        if it["harness"] != "otel" or it["kind"] not in ("span", "log"):
            continue
        attrs = it["input"] if isinstance(it["input"], dict) else {}
        if any(k in attrs for k in SERVER_KEYS):
            continue
        url = next((attrs[k] for k in CALL_URL if isinstance(attrs.get(k), str)), None)
        db = next((attrs[k] for k in CALL_DB if isinstance(attrs.get(k), str)), None)
        mcp = attrs.get(CALL_MCP)
        if url is not None:
            address, shown = _url_address(url)
            what = f"HTTP {shown}"
        elif db is not None or isinstance(mcp, str):
            address = _span_address(attrs)
            what = f"database {db}" if db is not None else f"MCP {mcp}"
        else:
            continue
        if address is not None and address in seen:
            continue
        if address is None and db is None and isinstance(mcp, str) and mcp_proxy.STDIO in seen:
            continue
        if db is not None and _db_marks(attrs) & seen:
            continue
        detail = f"{what} at {address or 'no network address'}: no proxy saw this call"
        where = {"harness": it["harness"], "session": it["session"], "source": it["source"]}
        out.append(_finding("unseen_call", it["turn"], detail, **where))
    return out


def check(
    exchanges: list[dict[str, Any]],
    spans: list[tuple[float, float]],
    items: list[dict[str, Any]],
    sessions: list[dict[str, Any]],
    servers: list[dict[str, Any]] | None = None,
    keys: dict[str, Any] | None = None,
    errors: list[dict[str, Any]] | None = None,
    seen: set[str] | None = None,
    points: list[dict[str, Any]] | None = None,
    unread: list[str] | None = None,
    drivers: list[tuple[str, set[str]]] | None = None,
    clients: list[tuple[str, str]] | None = None,
    egress: list[dict[str, Any]] | None = None,
    key: dict[str, Any] | str | None = None,
    calls: list[dict[str, Any]] | None = None,
    approved: Sequence[dict[str, str]] | None = (),
) -> list[dict[str, Any]]:
    """The findings of SPEC.md section 8.6. They do not change the audit's exit code. `seen`
    holds the addresses of the proxies (egress_seen), or None if the test has no egress answer.
    `servers`
    holds the MCP servers that the Claude Code session files name (read_claude_servers).
    `keys` holds the config keys of the checks that the manifest records (trace_keys).
    `errors` holds the model errors of the Codex session files (read_codex_errors).
    `points` holds the trace points of the app spec in the manifest (app_spec.valid).
    `unread` holds the details of the parts of the app spec that the trace does not check
    (app_spec.unread).
    `drivers` holds the name and the marks of each database with a driver trace (driver_marks).
    `clients` holds the name and the kind of each other part with a client trace (client_parts).
    `calls` holds the response item calls of the Codex sessions, with their session.
    `egress` holds the findings of the egress spans (egress_findings).
    `key` holds the answer key of the test (answer_key.load), the reason that the key cannot be
    used, or None if the test has no answer key."""
    keys = {**TRACE_KEYS, **(keys or {})}
    out: list[dict[str, Any]] = []
    # A call to an MCP server is a call of the app, not an item of the model.
    session_items = [it for it in items if it["kind"] in SESSION_KINDS and it["harness"] != "mcp"]
    for i, r in enumerate(exchanges, 1):
        if r.get("status") != 200:
            what = "a timeout or a crash" if r.get("status") is None else f"status {r['status']}"
            out.append(_finding("agent_error", i, f"the agent gave {what}"))
    out += repeated(exchanges, keys["repeated_reply"])
    out += not_from_model(exchanges, items, keys["model_reply_field"], keys["model_reply_match"])
    out += citations_not_read(exchanges, items, keys["citation_field"], keys["citation_prefix"])
    out += citations_out_of_scope(exchanges, keys, key)
    out += answers_not_in_key(exchanges, key)
    # The lines of otel.jsonl with a driver query (with_driver_queries).
    driven = {it["source"]["line"] for it in items if it["harness"] == "driver"}
    for it in items:
        where = {"harness": it["harness"], "session": it["session"], "source": it["source"]}
        if it["kind"] == "tool_call" and it["error"] is not None:
            detail = f"{it['name']}: {it['error']}"
            out.append(_finding("tool_error", it["turn"], detail, **where))
        if it["kind"] == "command" and (it["exit_code"] not in (0, None) or it["error"]):
            what = f"exit code {it['exit_code']}" if it["exit_code"] is not None else it["error"]
            out.append(_finding("command_failed", it["turn"], what, **where))
        failed = it["error"] is not None or (it["exit_code"] or 0) >= 500
        if it["kind"] == "http" and failed:
            what = it["error"] or f"status {it['exit_code']}"
            detail = f"{it['session']}: {it['name']}: {what}"
            out.append(_finding("backend_error", it["turn"], detail, **where))
        model_call = it["harness"] in ("model_api", "gateway") and it["role"] == "assistant"
        if model_call and (it["error"] is not None or (it["exit_code"] or 0) >= 400):
            what = it["error"] or f"status {it['exit_code']}"
            detail = f"{it['session']}: {it['input']['path']}: {what}"
            out.append(_finding("model_api_error", it["turn"], detail, **where))
        if model_call and "questions_lost" in it["input"]:
            lost = it["input"]["questions_lost"]
            what = (
                "the record does not have the questions of the request"
                if lost is None
                else f"{lost} questions of the request are not in the record"
                if lost != 1
                else "1 question of the request is not in the record"
            )
            detail = f"{it['session']}: {it['input']['path']}: {what}"
            out.append(_finding("questions_lost", it["turn"], detail, **where))
        if it["kind"] == "query" and it["error"] is not None:
            detail = f"{it['session']}: {it['name']}: {it['error']}"
            out.append(_finding("database_error", it["turn"], detail, **where))
        # The driver query of a database span gives its database_error.
        if it["kind"] == "span" and it["error"] is not None and it["source"]["line"] not in driven:
            detail = f"{it['service'] or 'a service'}: {it['name']}: {it['error']}"
            out.append(_finding("span_error", it["turn"], detail, **where))
        harness_event = it["kind"] == "log" and it["harness"] in ("claude-code", "codex")
        if (
            harness_event
            and it["name"] == "tool_result"
            and not _in_session(it, session_items, calls)
        ):
            name = _event_tool(it)[0]
            detail = f"{name}: a tool_result event with no tool call in the session file"
            out.append(_finding("otel_tool_not_in_session", it["turn"], detail, **where))
        first = spans[0][0] if spans else None
        late = it["turn"] is None and first is not None and it["ts"] is not None
        # A driver query and its span are one call: the span gives the finding.
        # An export of app spans can cover the whole test, so its spans give no finding.
        if late and it["harness"] not in ("driver", "openinference") and it["ts"] >= first:
            out.append(_finding("item_between_turns", None, f"a {it['kind']} item", **where))
    if seen is not None:
        out += unseen_calls(items, seen)
    out += drivers_without_span(items, drivers or [])
    out += others_without_span(items, clients or [])
    out.extend(_unfinished_mcp_tasks(items))
    out += actions_without_approval(items, approved)
    out += calls_cut(items, exchanges)
    out += egress or []
    for e in errors or []:
        turn = _turn(e["ts"], spans)
        where = {"harness": e["harness"], "session": e["session"]}
        where["source"] = {"file": e["file"], "line": e["line"]}
        out.append(_finding("model_error", turn, e["detail"], **where))
    if any(s.get("items") for s in sessions):
        used = {it["turn"] for it in session_items}
        for i in range(1, len(exchanges) + 1):
            if i not in used:
                out.append(_finding("turn_without_model", i, "no model item in this turn"))
    for srv in servers or []:
        name = str(srv["server"])
        origin = next((v for start, v in NOT_FROM_APP.items() if name.startswith(start)), None)
        if origin is not None:
            where = {"harness": srv["harness"], "session": srv["session"]}
            where["source"] = {"file": srv["file"], "line": srv["line"]}
            detail = f"{srv['server']}: {origin}, not a server of the app"
            out.append(_finding("server_not_from_app", None, detail, **where))
    for s in sessions:
        where = {"harness": s["harness"], "session": s["session"]}
        if s.get("inferred"):
            out.append(_finding("session_inferred", None, "found by directory and time", **where))
        tested = TESTED.get(s["harness"], ())
        if s.get("version") is not None and s["version"] not in tested:
            detail = f"version {s.get('version')}, tested: {', '.join(tested)}"
            out.append(_finding("version_untested", None, detail, **where))
    try:
        for turn, detail in app_spec.missing(points or [], items, len(exchanges)):
            out.append(_finding("missing_trace_point", turn, detail))
    except Exception as e:
        # A bad row must not stop the trace: the finding trace_points_unread names the error.
        failed = f"The trace could not check the trace points: {type(e).__name__}."
        unread = [*(unread or []), failed]
    for detail in unread or []:
        out.append(_finding("trace_points_unread", None, detail))
    order = {c: n for n, c in enumerate(CHECKS)}
    big = len(exchanges) + 1
    out.sort(key=lambda f: (order[f["check"]], f["turn"] if f["turn"] is not None else big))
    return out


def build(folder: Path) -> dict[str, Any]:
    """Build trace.jsonl and findings.json in a test folder from its copied session files."""
    manifest = read_manifest(folder)
    exchanges = _exchanges(folder / "tap.jsonl")
    spans = windows(exchanges)
    items: list[dict[str, Any]] = []
    sessions: list[dict[str, Any]] = []
    servers: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    codex_calls: list[dict[str, Any]] = []
    for s in manifest.get("model_sessions", []):
        info: dict[str, Any] = {
            "harness": s["harness"],
            "session": s["session"],
            "file": s.get("file"),
            "inferred": bool(s.get("inferred")),
            "version": None,
            "items": 0,
            "ignored": {},
        }
        reader = READERS.get(s["harness"])
        if reader is not None and s.get("file") and (folder / s["file"]).exists():
            found, more = reader(folder / s["file"], s["session"], s["file"])
            info.update(more, items=len(found))
            info["version"] = info["version"] or "unknown"
            items += found
            if s["harness"] == "claude-code":
                where = {"harness": s["harness"], "session": s["session"], "file": s["file"]}
                servers += [{**where, **x} for x in read_claude_servers(folder / s["file"])]
            if s["harness"] == "codex":
                where = {"harness": s["harness"], "session": s["session"], "file": s["file"]}
                errors += [{**where, **x} for x in read_codex_errors(folder / s["file"])]
                codex_calls += [{**where, **x} for x in read_codex_calls(folder / s["file"])]
        sessions.append(info)
    egress = manifest.get("egress")
    answer = egress.get("answer") if isinstance(egress, dict) else None
    otel = None
    if (folder / otlp.FILE).exists():
        found, otel = read_otel(folder / otlp.FILE)
        items += with_driver_queries(found, answer)
    calls = None
    if (folder / backend.FILE).exists():
        found, calls = read_backend(folder / backend.FILE)
        items += found
    direct = None
    direct_rows: list[tuple[int, dict[str, Any], str]] = []
    if (folder / model_api.FILE).exists():
        found, direct = read_model_api(folder / model_api.FILE)
        direct_rows = direct_calls(folder / model_api.FILE)
        items += found
    gateway_calls = None
    if (folder / gateway.FILE).exists():
        # A call that a model API proxy and the gateway both record gives 1 item (section 8.9).
        results: dict[int, list[dict[str, Any]]] = {}
        found, gateway_calls = read_gateway(folder / gateway.FILE, direct_rows, results)
        fill_results(items, results)
        items += found
    servers_mcp = None
    if (folder / mcp_proxy.FILE).exists():
        found, servers_mcp = read_mcp(folder / mcp_proxy.FILE)
        items += found
    queries = None
    if (folder / db_proxy.FILE).exists():
        found, queries = read_database(folder / db_proxy.FILE)
        items += found
    keys = trace_keys(manifest)
    egress_info, egress_found = egress_findings(folder, manifest, keys, spans)
    ingress_info = ingress_counts(folder, manifest, spans)
    exported = None
    if (folder / openinference.FILE).exists():
        exported = openinference.read(folder / openinference.FILE)
        for span in exported:
            it = _item(
                "openinference", span["trace_id"], openinference.FILE, span["line"], span["start"]
            )
            it.update(
                kind="span",
                name=span["name"],
                input={"openinference.span.kind": span["kind"], "span_id": span["span_id"]},
            )
            items.append(it)
    items.sort(key=lambda it: it["ts"] if it["ts"] is not None else float("inf"))
    assign(items, spans)
    approved = approvals.of_manifest(manifest)
    if approved:
        # The interrupts and the resumes of the tap record (SPEC.md section 7.18). Each one has
        # the turn of its exchange.
        items += _tap_items(folder, approved)
        items.sort(key=lambda it: it["ts"] if it["ts"] is not None else float("inf"))
    if exported is not None:
        egress_found += openinference.missing(items, exported)
    seen = egress_seen(manifest)
    drivers = driver_marks(answer)
    points = app_spec.valid(manifest.get("trace_points"))
    unread = app_spec.unread(manifest.get("trace_points_unread"))
    key = answer_key_of(folder, manifest)
    findings = check(
        exchanges,
        spans,
        items,
        sessions,
        servers,
        keys,
        errors,
        seen,
        points,
        unread,
        drivers,
        client_parts(answer),
        egress_found,
        key,
        calls=codex_calls,
        approved=approved,
    )
    # The checks of a replay with the recorded backends (SPEC.md section 8.6).
    from nookku import replay

    findings += replay.findings(folder, manifest, lambda ts: _turn(ts, spans))
    order = {c: n for n, c in enumerate(CHECKS)}
    big = len(exchanges) + 1
    findings.sort(key=lambda f: (order[f["check"]], f["turn"] if f["turn"] is not None else big))
    try:
        point_summary = app_spec.summary(manifest.get("trace_points"), items, len(exchanges))
    except Exception:  # check() gives the finding trace_points_unread for the same error.
        point_summary = None
    lines = [json_text({k: v for k, v in it.items() if k != CALL_ID}) + "\n" for it in items]
    (folder / "trace.jsonl").write_text("".join(lines), encoding="utf-8")
    counts = Counter(f["check"] for f in findings)
    report = {
        "v": VERSION,
        "test": manifest.get("test"),
        "turns": len(exchanges),
        "items": len(items),
        "sessions": sessions,
        "otel": otel,
        "backend": calls,
        "model_api": direct,
        "mcp": servers_mcp,
        "database": queries,
        "egress": egress_info,
        "trace_points": point_summary,
        "counts": {c: counts[c] for c in CHECKS},
        "findings": findings,
    }
    if key is not None:
        # Only a test with an answer key has the key (SPEC.md section 7.17).
        report["answers"] = answer_results(exchanges, key)
    if approved or approved is None:
        # Only a test with approvals has the key (SPEC.md section 7.18).
        report["approvals"] = (
            None if approved is None else approvals.check(approved, items, _succeeded)[1]
        )
    seconds = second_messages(exchanges)
    if seconds:
        # Only a test with a second message has the key (SPEC.md section 8.3).
        cut = Counter(f["turn"] for f in findings if f["check"] == "call_cut")
        report["second_messages"] = [{**s, "calls_cut": cut[s["during"]]} for s in seconds]
    from nookku import outside_failures

    outside = outside_failures.of_trace(folder, items, errors, lambda ts: _turn(ts, spans))
    if outside:
        # Only a test with such a call has the key (SPEC.md section 8.13).
        report[outside_failures.KEY] = outside
    if exported is not None:
        report["openinference"] = {"file": openinference.FILE, "spans": len(exported)}
    if gateway_calls is not None:
        # Only a test with gateway logs has the key (SPEC.md section 8.9).
        report["gateway"] = gateway_calls
    if ingress_info is not None:
        # Only a test with ingress spans has the key (SPEC.md section 8.12).
        report["ingress"] = ingress_info
    text = json_text(report, indent=1) + "\n"
    (folder / "findings.json").write_text(text, encoding="utf-8")
    # The caller prints the report, so it gets the escaped text of findings.json.
    return dict(json.loads(text))


def _tap_items(folder: Path, rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    """The interrupt and resume items of tap.jsonl for the rows of the approvals."""
    path = folder / approvals.TAP_FILE
    exchanges = [
        (n, r) for n, r in read_rows("tap", path, missing_ok=True) if r["type"] == "exchange"
    ]

    def value_at(reply: str, field: str) -> Any:
        return _at(_structured(reply), field)

    def new_item(line: int, ts: Any) -> dict[str, Any]:
        return _item(approvals.TAP, "", approvals.TAP_FILE, line, ts)

    return approvals.tap_items(rows, exchanges, value_at, new_item)


def answer_key_of(folder: Path, manifest: dict[str, Any]) -> dict[str, Any] | str | None:
    """The answer key of a test folder for check(): the loaded key, the reason that it cannot be
    used, or None if the manifest has no key `answer_key`."""
    if manifest.get("answer_key") is None:
        return None
    try:
        return answer_key.load(folder, manifest["answer_key"])
    except (OSError, ValueError) as e:
        return str(e)


def egress_findings(
    folder: Path, manifest: dict[str, Any], keys: dict[str, Any], spans: list[tuple[float, float]]
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """The counts and the findings of egress.jsonl in a test folder (SPEC.md section 8.8), or
    None and no findings if the folder has no such file. A span of a later contract version
    raises RecordError."""
    path = folder / egress_spans.FILE
    if not path.exists():
        return None, []
    start, end = manifest.get("started"), manifest.get("ended")
    found, info = egress_spans.read(path, start, end, keys["egress_ignore"])
    egress = manifest.get("egress")
    answer = egress.get("answer") if isinstance(egress, dict) else None
    out = egress_spans.not_in_discovery(found, egress_spans.answer_hosts(answer))
    out += egress_spans.denied(found, lambda ts: _turn(ts, spans))
    return info, out


def ingress_counts(
    folder: Path, manifest: dict[str, Any], spans: list[tuple[float, float]]
) -> dict[str, Any] | None:
    """The counts of ingress.jsonl in a test folder (SPEC.md section 8.12), or None if the folder
    has no such file. A span of a later format version raises RecordError."""
    path = folder / ingress_spans.FILE
    if not path.exists():
        return None
    start, end = manifest.get("started"), manifest.get("ended")
    return ingress_spans.read(path, start, end, lambda ts: _turn(ts, spans), len(spans))


def trace_keys(manifest: dict[str, Any]) -> dict[str, Any]:
    """The config keys of the checks that the manifest records. A key that a manifest from
    before the key does not have, or a value that config.check refuses, gives the default."""
    keys = manifest.get("trace")
    keys = keys if isinstance(keys, dict) else {}
    out = dict(TRACE_KEYS)
    count = keys.get("repeated_reply")
    if isinstance(count, int) and not isinstance(count, bool) and (count == 0 or count >= 2):
        out["repeated_reply"] = count
    field = keys.get("model_reply_field")
    if isinstance(field, str) and (field == "" or all(field.split("."))):
        out["model_reply_field"] = field
    if keys.get("model_reply_match") in MATCHES:
        out["model_reply_match"] = keys["model_reply_match"]
    field = keys.get("citation_field")
    if isinstance(field, str) and (field == "" or all(field.split("."))):
        out["citation_field"] = field
    if isinstance(keys.get("citation_prefix"), str):
        out["citation_prefix"] = keys["citation_prefix"]
    if "citation_scope" in keys:
        # A scope that the check cannot use is None, so the check fails closed.
        scope = keys["citation_scope"]
        out["citation_scope"] = scope if is_scope(scope) else None
    ignore = keys.get("egress_ignore")
    if is_host_list(ignore):
        out["egress_ignore"] = ignore
    return out


def summary(report: dict[str, Any]) -> str:
    found = ", ".join(f"{n} {c}" for c, n in report["counts"].items() if n) or "no findings"
    return f"Trace: {report['items']} model items in {report['turns']} turns, {found}."


# The characters that can move the cursor, clear the terminal or end a line: the C0 and C1
# control characters, and the line and paragraph separators. Each one shows as its escape.
_CONTROL = {c: f"\\u{c:04x}" for c in (*range(0x20), *range(0x7F, 0xA0), 0x2028, 0x2029)}


def one_line(value: Any) -> str:
    """The text of a value on one line, with each control character as its escape `\\uXXXX`.
    A finding detail can hold text of the app, the model or a tester, so the text output of the
    trace shows each value of a finding with this function."""
    return str(value).translate(_CONTROL)


_MULTILINE_CONTROL = {code: escape for code, escape in _CONTROL.items() if code != ord("\n")}


def multiline(text: str) -> str:
    """Escape terminal controls and keep the line feeds of formatted text."""
    return text.translate(_MULTILINE_CONTROL)


def _item_key(f: dict[str, Any]) -> tuple[str, str, int] | None:
    source = f.get("source")
    if not isinstance(source, dict) or not isinstance(source.get("line"), int):
        return None
    return (one_line(f.get("harness") or ""), one_line(source.get("file")), source["line"])


def finding_lines(report: dict[str, Any]) -> list[str]:
    """The lines of the findings of a report for `nookku trace` (#251). The findings show in
    groups by turn, and the findings with no turn show last. In a group, 2 or more findings
    about the same item, for example a tool call, show under the file and the line of that item.
    Each group keeps the order of findings.json."""
    turns: dict[int | None, list[dict[str, Any]]] = {}
    for f in report["findings"]:
        turns.setdefault(f["turn"] if isinstance(f["turn"], int) else None, []).append(f)
    out: list[str] = []
    for turn in sorted(turns, key=lambda t: (t is None, t or 0)):
        out.append(f"Turn {turn}:" if turn is not None else "No turn:")
        groups: list[list[dict[str, Any]]] = []
        by_item: dict[tuple[str, str, int], list[dict[str, Any]]] = {}
        for f in turns[turn]:
            key = _item_key(f)
            if key is None:
                groups.append([f])
            elif key in by_item:
                by_item[key].append(f)
            else:
                groups.append(by_item.setdefault(key, [f]))
        for found in groups:
            key = _item_key(found[0])
            if key is None or len(found) < 2:
                out += [_finding_line(f, "  ", True) for f in found]
                continue
            harness, file, line = key
            out.append(f"  {file}:{line}" + (f" ({harness}):" if harness else ":"))
            out += [_finding_line(f, "    ", False) for f in found]
    return out


def _finding_line(f: dict[str, Any], indent: str, harness: bool) -> str:
    where = f" ({one_line(f['harness'])})" if harness and f.get("harness") else ""
    return f"{indent}{one_line(f['check'])}{where}: {one_line(f['detail'])}"
