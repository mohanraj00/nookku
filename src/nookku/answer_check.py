"""The answer key check of the trace (SPEC.md section 7.17): the `answers` rows of each turn
with a question of the key, and the findings `answer_key_mismatch` and `answer_key_missing`.
The check uses no model."""

from __future__ import annotations

import json
from typing import Any

from . import answer_key
from .adapters import AdapterError, pick
from .findings import finding as _found
from .structured import structured

# The start of the detail of the answer_key_missing finding for a key that the check cannot
# use (SPEC.md section 7.17).
KEY_UNUSABLE = "the answer key cannot be used: "


def _at(data: Any, path: str) -> Any:
    """The value at a dot path, or None."""
    try:
        return pick(data, path)
    except AdapterError:
        return None


def _stop(reply: Any, path: str) -> tuple[bool, Any]:
    """If the JSON of a reply gives no value at a dot path (SPEC.md section 7.17, the match
    `absent`), and else the value that stopped the match: the value at the path, the value where
    the path stopped, or the full reply if it is not JSON. None for a turn with no reply."""
    data = structured(reply, exact=True) if isinstance(reply, str) else None
    if data is None:
        return False, reply if isinstance(reply, str) else None
    for part in path.split("."):
        if isinstance(data, dict):
            data = data.get(part)
        elif isinstance(data, list) and part.isdigit():
            data = data[int(part)] if int(part) < len(data) else None
        else:
            return False, data
        if data is None:
            return True, None
    return False, data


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
        if "answer" not in rule and "fields" not in rule:
            # Only a retrieval rule: the check compares no value of the reply (SPEC.md 7.17).
            continue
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
    absent = rule["match"] == answer_key.ABSENT
    if absent:
        ok, value = _stop(reply, field)
    else:
        value = reply if isinstance(reply, str) else None
        if value is not None and field:
            value = _at(structured(value, exact=True), field)
        ok = answer_key.matches(value, rule["answer"], rule["match"], rule["tolerance"])
    return {
        "match": rule["match"],
        "tolerance": None if rule["tolerance"] is None else str(rule["tolerance"]),
        "answer": None if absent else answer_key.shown(rule["answer"]),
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
        return [_found("answer_key_missing", None, KEY_UNUSABLE + key)]
    out: list[dict[str, Any]] = []
    results = answer_results(exchanges, key) or []
    for r in results:
        if r["result"] == "match":
            continue
        parts = [f for f in r["fields"] if f["result"] != "match"] if "fields" in r else [r]
        said = []
        for f in parts:
            got = "the reply gives " + ("no value" if f["value"] is None else f["value"])
            if f["match"] == answer_key.ABSENT and f["value"] is None:
                got = "the turn has no reply"
            key_gives = "no value" if f["answer"] is None else f["answer"]
            name = f"{f['field']}: " if "field" in f else ""
            said.append(f"{name}the key gives {key_gives}, and {got}")
        detail = f"{json.dumps(r['question'])}: " + "; ".join(said)
        out.append(_found("answer_key_mismatch", r["turn"], detail))
    # Each asked question, also a question with only a retrieval rule, which has no row.
    seen = {r.get("input") for r in exchanges if isinstance(r.get("input"), str)}
    for question in key["answers"]:
        if question not in seen:
            detail = f"{json.dumps(question)}: no turn asked it"
            out.append(_found("answer_key_missing", None, detail))
    return out
