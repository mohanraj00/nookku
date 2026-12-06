"""The citation checks of the trace (SPEC.md section 8.6): `citation_not_read` for a source
locator of a reply that no tool result of its turn contains, `citation_out_of_scope` for a
locator that is not in the citation scope of its turn, and `citation_missing` for a reply that
must have a locator and has none. The checks use no model."""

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
            out.append(_found("citation_not_read", i, detail))
            continue
        results = [
            it["output"]
            for it in items
            if it["turn"] == i
            and it["kind"] in RESULT_KINDS
            and not it["harness_internal"]
            and isinstance(it["output"], str)
            and succeeded(it)
        ]
        for locator in found:
            key = locator[len(prefix) :] if prefix and locator.startswith(prefix) else locator
            # A locator that is only the prefix resolves in no result.
            if not key.strip() or not any(key in text for text in results):
                detail = f"{json.dumps(locator)}: no tool result of this turn contains it"
                out.append(_found("citation_not_read", i, detail))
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
