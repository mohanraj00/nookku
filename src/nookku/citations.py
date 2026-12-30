"""The citation checks of the trace (SPEC.md section 8.6): `citation_not_read` for a source
locator of a reply that no tool result of its turn contains, `citation_out_of_scope` for a
locator that is not in the citation scope of its turn, and `citation_missing` for a reply that
must have a locator and has none. With the config key citation_evidence `app`, a tool span of
the app also resolves a locator. The checks use no model."""

from __future__ import annotations

import json
from typing import Any

from . import answer_key
from .adapters import AdapterError, pick
from .findings import finding as _found
from .structured import structured as _structured

# The start of the detail of the citation_out_of_scope finding for a scope that the check cannot
# use (SPEC.md section 8.6).
SCOPE_UNUSABLE = "the citation scope cannot be used: "


# The kinds of the items whose output is a tool result for the citation_not_read check.
RESULT_KINDS = ("tool_call", "command", "http", "query")
# The attributes of a tool span of the app (SPEC.md section 8.6, "Citation evidence"), with the
# names of release v0.1.0 of the OpenTelemetry GenAI semantic conventions.
OPERATION = "gen_ai.operation.name"
TOOL_NAME = "gen_ai.tool.name"
TOOL_RESULT = "gen_ai.tool.call.result"
ERROR_TYPE = "error.type"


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


def succeeded(it: dict[str, Any]) -> bool:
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


def span_result(it: dict[str, Any]) -> str | None:
    """The result text of a tool span of the app (SPEC.md section 8.6, "Citation evidence"), or
    None for each other item. A tool span has the operation `execute_tool`. A result that is not
    a string is its JSON text. A span with an `error.type` or with the status code 2 has no
    result text: the result of a failed call can repeat its input."""
    attrs = it["input"]
    if it["kind"] != "span" or it["harness"] != "otel" or not isinstance(attrs, dict):
        return None
    if attrs.get(OPERATION) != "execute_tool" or ERROR_TYPE in attrs or it["error"] is not None:
        return None
    result = attrs.get(TOOL_RESULT)
    if result is None or isinstance(result, str):
        return result
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"))


def _evidence(
    items: list[dict[str, Any]], turn: int, app: bool
) -> list[tuple[str, str, dict[str, Any]]]:
    """The evidence of a turn, in the order of the check: the type (`record` or `app`), the text
    and the item of each tool result, then of each tool span if `app` is true."""
    here = [it for it in items if it["turn"] == turn]
    out = [
        ("record", it["output"], it)
        for it in here
        if it["kind"] in RESULT_KINDS
        and not it["harness_internal"]
        and isinstance(it["output"], str)
        and succeeded(it)
    ]
    if app:
        out += [("app", text, it) for it in here if (text := span_result(it)) is not None]
    return out


def _resolved(
    locator: str, prefix: str, evidence: list[tuple[str, str, dict[str, Any]]]
) -> tuple[str, dict[str, Any]] | None:
    """The type and the item of the first evidence whose text contains the locator, byte for
    byte, or None. A locator loses `prefix` at its start before the match. A locator that is
    only the prefix resolves in no text."""
    key = locator[len(prefix) :] if prefix and locator.startswith(prefix) else locator
    if not key.strip():
        return None
    return next(((kind, it) for kind, text, it in evidence if key in text), None)


def citations_not_read(
    exchanges: list[dict[str, Any]],
    items: list[dict[str, Any]],
    field: str,
    prefix: str,
    app: bool = False,
) -> list[dict[str, Any]]:
    """One citation_not_read finding for each locator of a reply that no tool result of its
    turn contains, byte for byte. A locator loses `prefix` at its start before the match. An
    empty field turns the check off. If `app` is true (the config key citation_evidence), a tool
    span of the app in the turn also resolves a locator."""
    out: list[dict[str, Any]] = []
    if not field:
        return out
    what = "no tool result and no tool span" if app else "no tool result"
    for i, r in enumerate(exchanges, 1):
        reply = r.get("reply")
        if not isinstance(reply, str):
            continue
        found = locators(reply, field)
        if found is None:
            detail = f"the value of {field} in the reply is not a locator or a list of locators"
            out.append(_found("citation_not_read", i, detail))
            continue
        evidence = _evidence(items, i, app)
        for locator in found:
            if _resolved(locator, prefix, evidence) is None:
                detail = f"{json.dumps(locator)}: {what} of this turn contains it"
                out.append(_found("citation_not_read", i, detail))
    return out


def citation_evidence(
    exchanges: list[dict[str, Any]], items: list[dict[str, Any]], field: str, prefix: str
) -> list[dict[str, Any]]:
    """The list `citations` of findings.json for a test with citation_evidence `app` (SPEC.md
    section 8.6): one row for each locator of each reply, with the evidence that resolves it
    (`record`, `app` or None) and the source of the first item with that evidence. A tool result
    comes before a tool span. A reply whose value is not a locator has no row."""
    out: list[dict[str, Any]] = []
    for i, r in enumerate(exchanges, 1):
        reply = r.get("reply")
        found = locators(reply, field) if field and isinstance(reply, str) else None
        evidence = _evidence(items, i, True) if found else []
        for locator in found or []:
            kind, it = _resolved(locator, prefix, evidence) or (None, None)
            name = None
            if it is not None:
                name = it["input"].get(TOOL_NAME) if kind == "app" else it["name"]
            out.append(
                {
                    "turn": i,
                    "locator": locator,
                    "evidence": kind,
                    "source": it["source"] if it is not None else None,
                    "name": name if isinstance(name, str) else None,
                }
            )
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
        return [_found("citation_out_of_scope", None, SCOPE_UNUSABLE + reason)]
    if not scope and not scopes:
        return []
    if not field:
        reason = "the config key citation_field is not set"
        return [_found("citation_out_of_scope", None, SCOPE_UNUSABLE + reason)]
    out: list[dict[str, Any]] = []
    for i, r in enumerate(exchanges, 1):
        reply, question = r.get("reply"), answer_key.question_of(r, answers)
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
                out.append(_found("citation_out_of_scope", i, detail))
    return out


def _same(value: Any, want: Any) -> bool:
    """True if a JSON value of a reply is the value of a rule: the same string, the same boolean
    or the same number. A boolean is not a number."""
    if isinstance(want, bool) or isinstance(value, bool):
        return value is want
    if isinstance(want, str):
        return bool(value == want)
    return isinstance(value, (int, float)) and bool(value == want)


def must_cite(body: Any, rule: dict[str, Any]) -> bool:
    """True if the JSON of a reply must have a locator (the config key citation_required): the
    JSON is an object, and each dot path of the rule has its value. An empty rule takes each
    object."""
    if not isinstance(body, dict):
        return False
    for path, want in rule.items():
        try:
            value = pick(body, path)
        except AdapterError:
            return False
        if not _same(value, want):
            return False
    return True


def citations_missing(
    exchanges: list[dict[str, Any]], field: str, rule: dict[str, Any], need_json: bool = False
) -> list[dict[str, Any]]:
    """One citation_missing finding for each reply that must have a source locator and has
    none: an empty list, an empty string, no value at `field`, or a value that is not a locator,
    also a JSON null. Such a value also gives its citation_not_read finding. If `need_json` is
    True (the config key citation_required_json), a reply that is not a JSON object also gives
    one, with any rule. An empty field turns the check off."""
    out: list[dict[str, Any]] = []
    if not field:
        return out
    for i, r in enumerate(exchanges, 1):
        reply = r.get("reply")
        if not isinstance(reply, str):
            continue
        body = _structured(reply)
        if need_json and not isinstance(body, dict):
            detail = f"the reply is not a JSON object, so it has no source locator at {field}"
            out.append(_found("citation_missing", i, detail))
        elif must_cite(body, rule) and not locators(reply, field):
            detail = f"the reply has no source locator at {field}"
            out.append(_found("citation_missing", i, detail))
    return out
