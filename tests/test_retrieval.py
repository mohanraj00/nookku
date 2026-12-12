"""The retrieval check (SPEC.md section 7.17): the retrieval rule of an answer of the key file,
the `Retrieval` section of the app spec, and the check of the first `k` results of a search
call."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from nookku import answer_key, bridge, retrieval, trace, verdict
from nookku.citations import succeeded
from nookku.config import ConfigError

ROOT = Path(__file__).resolve().parent.parent
QUESTION = "Can I return an opened box?"
RULE = {"items": ["returns-2", "returns-5"], "k": 5, "least": 2}
ROW = {"search": "help POST /search", "source": "backend", "results": "output.hits", "id": "id"}
SECTION = """# Toy shop

## Retrieval

| Search | Source | Results | Id |
|---|---|---|---|
{rows}
"""
HELP = "| `help POST /search` | Backend | `output.hits` | `id` |"


def _key(*answers: dict[str, Any]) -> bytes:
    return json.dumps({"source": "the help articles", "version": "1", "answers": answers}).encode()


def _parse(*answers: dict[str, Any]) -> dict[str, Any]:
    parsed: dict[str, Any] = answer_key.parse(_key(*answers), "exact", None)["answers"]
    return parsed


def test_an_answer_can_have_only_a_retrieval_rule() -> None:
    assert _parse({"question": QUESTION, "retrieval": RULE}) == {QUESTION: {"retrieval": RULE}}


def test_an_answer_can_have_a_value_and_a_retrieval_rule() -> None:
    rule = _parse({"question": QUESTION, "answer": "yes", "retrieval": RULE})[QUESTION]
    assert rule == {"answer": "yes", "match": "exact", "tolerance": None, "retrieval": RULE}
    fields = [{"field": "kind", "answer": "answer"}]
    rule = _parse({"question": QUESTION, "fields": fields, "retrieval": RULE})[QUESTION]
    assert rule["retrieval"] == RULE and [f["field"] for f in rule["fields"]] == ["kind"]


def test_a_key_with_no_retrieval_rule_gives_the_rules_of_before() -> None:
    answers = _parse(
        {"question": "How many blue mugs?", "answer": "12", "scope": ["articles/*"]},
        {"question": "Do you ship to Pune?", "fields": [{"field": "kind", "answer": "answer"}]},
    )
    assert answers == {
        "How many blue mugs?": {
            "answer": "12",
            "match": "exact",
            "tolerance": None,
            "scope": ["articles/*"],
        },
        "Do you ship to Pune?": {
            "fields": [{"field": "kind", "answer": "answer", "match": "exact", "tolerance": None}]
        },
    }
    assert retrieval.rules_of({"answers": answers}) == {}


@pytest.mark.parametrize(
    "rule, error",
    [
        ("returns-2", "must be an object with the keys items, k and least"),
        ({"items": ["a"], "k": 1}, "must be an object with the keys items, k and least"),
        ({**RULE, "match": "exact"}, "must be an object with the keys items, k and least"),
        ({**RULE, "items": "returns-2"}, "items must be 1 or more different strings"),
        ({**RULE, "items": []}, "items must be 1 or more different strings"),
        ({**RULE, "items": ["a", ""]}, "items must be 1 or more different strings"),
        ({**RULE, "items": ["a", 4471]}, "items must be 1 or more different strings"),
        ({**RULE, "items": ["a", "a"]}, "items must be 1 or more different strings"),
        ({**RULE, "k": 0}, "k must be an integer, 1 or more"),
        ({**RULE, "k": True}, "k must be an integer, 1 or more"),
        ({**RULE, "k": 5.0}, "k must be an integer, 1 or more"),
        ({**RULE, "k": "5"}, "k must be an integer, 1 or more"),
        ({**RULE, "least": 0}, "least must be an integer from 1 to the count of items"),
        ({**RULE, "least": 3}, "least must be an integer from 1 to the count of items"),
        ({**RULE, "least": True}, "least must be an integer from 1 to the count of items"),
        ({**RULE, "least": 1.0}, "least must be an integer from 1 to the count of items"),
    ],
)
def test_a_retrieval_rule_that_is_not_valid_refuses_the_key_file(rule: Any, error: str) -> None:
    with pytest.raises(ValueError, match=f"answer 1: the retrieval {error}"):
        _parse({"question": QUESTION, "retrieval": rule})


@pytest.mark.parametrize("more", [{"match": "exact"}, {"tolerance": "0.5"}])
def test_an_answer_with_only_a_retrieval_rule_takes_no_match_rule(more: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="answer 1 has no answer, so it takes no match"):
        _parse({"question": QUESTION, "retrieval": RULE, **more})


def test_an_answer_with_no_value_and_no_retrieval_rule_is_refused_as_before() -> None:
    with pytest.raises(ValueError, match="answer 1: the match exact needs a string answer"):
        _parse({"question": QUESTION})


def _read(rows: str) -> dict[str, str] | None:
    return retrieval.read([("APP_SPEC.md", SECTION.format(rows=rows))])


def test_the_section_gives_the_row_of_the_manifest() -> None:
    assert _read(HELP) == ROW
    assert retrieval.read([("APP_SPEC.md", "# Toy shop\n")]) is None


def test_the_id_column_is_optional() -> None:
    text = "## Retrieval\n\n| Source | Results | Search |\n|---|---|---|\n"
    text += "| MCP | `output` | `mcp__articles__search_articles` |\n"
    assert retrieval.read([("APP_SPEC.md", text)]) == {
        "search": "mcp__articles__search_articles",
        "source": "mcp",
        "results": "output",
        "id": "",
    }


@pytest.mark.parametrize(
    "rows, error",
    [
        ("| | backend | `output.hits` | `id` |", "line 7: the Retrieval row has no Search"),
        ("| `s` | model_api | `output` | |", "line 7: the Source must be session, backend, otel"),
        ("| `s` | file | `output` | |", "line 7: the Source must be session, backend, otel, mcp"),
        ("| `s` | backend | | `id` |", "line 7: the Results must be a dot path"),
        ("| `s` | backend | `output..hits` | |", "line 7: the Results must be a dot path"),
        ("| `s` | backend | `output` | `.id` |", "line 7: the Id must be a dot path"),
        (HELP + "\n" + HELP, "line 8: the app spec has more than 1 Retrieval row"),
        ("| `s` | backend | `output` |", "line 7: The row has 3 cells, and the header has 4."),
    ],
)
def test_a_section_that_is_not_valid_stops_the_start(rows: str, error: str) -> None:
    with pytest.raises(ConfigError, match=error):
        _read(rows)


def test_a_section_with_no_table_or_a_second_row_in_another_file_stops_the_start() -> None:
    with pytest.raises(ConfigError, match="line 1: The section has no table with the columns"):
        retrieval.read([("APP_SPEC.md", "## Retrieval\n\nThe search of the help articles.\n")])
    files = [("a.md", SECTION.format(rows=HELP)), ("b.md", SECTION.format(rows=HELP))]
    with pytest.raises(ConfigError, match=r"b\.md line 7: the app spec has more than 1 Retrieval"):
        retrieval.read(files)


def _project(root: Path, spec: str, key: bytes | None) -> None:
    (root / ".nookku").mkdir()
    config = {"entry": ["python3", "agent.py"], "spec": ["APP_SPEC.md"]}
    (root / ".nookku" / "config.json").write_text(json.dumps(config))
    if key is not None:
        spec += "\n## Answer key\n\n| File | Match |\n|---|---|\n| `keys/help.json` | exact |\n"
        (root / "keys").mkdir()
        (root / "keys" / "help.json").write_bytes(key)
    (root / "APP_SPEC.md").write_text(spec)


def test_the_bridge_records_the_row_and_refuses_a_bad_section(tmp_path: Path) -> None:
    _project(tmp_path, SECTION.format(rows=HELP), None)
    assert bridge.load_config(tmp_path).retrieval == ROW
    (tmp_path / "APP_SPEC.md").write_text(SECTION.format(rows="| `s` | file | `output` | |"))
    with pytest.raises(bridge.BridgeError, match="line 7: the Source must be"):
        bridge.load_config(tmp_path)


def test_a_key_with_a_retrieval_rule_needs_a_retrieval_row_at_the_start(tmp_path: Path) -> None:
    _project(tmp_path, "# Toy shop\n", _key({"question": QUESTION, "retrieval": RULE}))
    config = bridge.load_config(tmp_path)
    assert config.retrieval is None
    error = "'keys/help.json' has a retrieval rule, and the app spec has no Retrieval row"
    with pytest.raises(bridge.BridgeError, match=error):
        bridge.refuse_retrieval(config.answer_key, config.answer_key_data, config.retrieval)
    with pytest.raises(bridge.BridgeError, match=error):
        bridge._prepare_start(tmp_path, None, None, None, None, None)
    bridge.refuse_retrieval(config.answer_key, config.answer_key_data, ROW)


def test_a_key_with_no_retrieval_rule_starts_with_no_retrieval_row(tmp_path: Path) -> None:
    _project(tmp_path, "# Toy shop\n", _key({"question": QUESTION, "answer": "yes"}))
    config = bridge.load_config(tmp_path)
    bridge.refuse_retrieval(config.answer_key, config.answer_key_data, config.retrieval)
    bridge.refuse_retrieval(None, b"", None)


@pytest.mark.parametrize(
    "row",
    [
        {},
        [ROW],
        "help POST /search",
        {**ROW, "more": ""},
        {k: v for k, v in ROW.items() if k != "id"},
        {**ROW, "search": ""},
        {**ROW, "search": 1},
        {**ROW, "source": "Backend"},
        {**ROW, "source": "model_api"},
        {**ROW, "results": ""},
        {**ROW, "results": "output."},
        {**ROW, "id": "id..name"},
        {**ROW, "id": None},
    ],
)
def test_a_manifest_key_that_is_not_valid_gives_the_reason(row: Any) -> None:
    reason = "the key retrieval of manifest.json is not valid"
    assert retrieval.of_manifest({"retrieval": row}) == (None, reason)


def test_a_manifest_with_no_row_gives_the_reason() -> None:
    assert retrieval.of_manifest({"test": "t1"}) == (None, "manifest.json has no Retrieval row")
    assert retrieval.of_manifest({"retrieval": None}) == (None, retrieval.NO_ROW)
    assert retrieval.of_manifest({"retrieval": ROW}) == (ROW, None)


def _item(kind: str, harness: str, turn: int | None, **more: Any) -> dict[str, Any]:
    it = trace._item(harness, more.pop("session", ""), f"{harness}.jsonl", more.pop("line", 1), 5.0)
    it.update(kind=kind, turn=turn, **more)
    return it


def _search(output: Any, turn: int = 1, line: int = 1, **more: Any) -> dict[str, Any]:
    return _item(
        "http",
        "backend",
        turn,
        session="help",
        name="POST /search",
        output=output,
        line=line,
        **more,
    )


def _hits(*ids: Any) -> str:
    return json.dumps({"hits": [{"id": i} for i in ids]})


def _check(
    items: list[dict[str, Any]], rule: dict[str, Any] = RULE, row: dict[str, str] = ROW
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    exchanges = [{"type": "exchange", "input": QUESTION, "reply": "yes"}]
    found, rows = retrieval.check(row, {QUESTION: rule}, exchanges, items, succeeded)
    assert len(rows) == 1 and len(found) == (rows[0]["result"] == "fail")
    return found, rows[0]


def test_each_expected_item_in_the_first_k_results_passes() -> None:
    found, row = _check([_search(_hits("faq-1", "returns-5", "returns-2"))])
    assert found == []
    assert row == {
        "turn": 1,
        "question": QUESTION,
        "k": 5,
        "expected": 2,
        "least": 2,
        "calls": 1,
        "found": 2,
        "missing": [],
        "reason": None,
        "result": "pass",
    }


def test_an_item_after_position_k_does_not_count() -> None:
    rule = {**RULE, "k": 2}
    found, row = _check([_search(_hits("returns-2", "faq-1", "returns-5"), line=7)], rule)
    assert (row["found"], row["missing"], row["result"]) == (1, ["returns-5"], "fail")
    assert found == [
        {
            "check": "retrieval_miss",
            "turn": 1,
            "detail": f'"{QUESTION}": 1 of 2 expected items in the first 2 results of help POST '
            '/search (backend), and the key needs 2. Not found: ["returns-5"]',
            "harness": "backend",
            "session": "help",
            "source": {"file": "backend.jsonl", "line": 7},
        }
    ]


def test_a_duplicate_takes_a_position_and_an_item_counts_one_time() -> None:
    rule = {"items": ["returns-2", "returns-5"], "k": 3, "least": 2}
    _, row = _check([_search(_hits("returns-2", "returns-2", "returns-2", "returns-5"))], rule)
    assert (row["found"], row["missing"]) == (1, ["returns-5"])
    _, row = _check([_search(_hits("returns-5", "returns-2", "returns-2"))], rule)
    assert (row["found"], row["result"]) == (2, "pass")


def test_a_list_with_fewer_than_k_results_is_no_finding() -> None:
    found, row = _check([_search(_hits("returns-2"))], {**RULE, "least": 1})
    assert found == [] and (row["found"], row["missing"]) == (1, ["returns-5"])
    # An empty list is a full result with no item.
    found, row = _check([_search(_hits())], {**RULE, "least": 1})
    assert (row["found"], row["reason"], row["result"]) == (0, None, "fail")
    assert found[0]["detail"].startswith(f'"{QUESTION}": 0 of 2 expected items in the first 5')


def test_the_found_count_is_the_highest_count_and_the_first_such_call() -> None:
    one, two = _search(_hits("returns-2"), line=1), _search(_hits("returns-5"), line=2)
    found, row = _check([one, two])
    assert (row["calls"], row["found"], row["missing"]) == (2, 1, ["returns-5"])
    assert found[0]["source"]["line"] == 1
    both = _search(_hits("returns-5", "returns-2"), line=3)
    found, row = _check([one, two, both])
    assert found == [] and (row["calls"], row["found"]) == (3, 2)


def test_a_search_call_of_another_turn_or_with_another_name_does_not_count() -> None:
    other_turn = _search(_hits("returns-2", "returns-5"), turn=2)
    other_name = _item("http", "backend", 1, session="shop", name="POST /search", output=_hits())
    found, row = _check([other_turn, other_name])
    assert (row["calls"], row["found"], row["reason"]) == (0, None, "no search call in this turn")
    detail = f'"{QUESTION}": no help POST /search (backend) call in this turn'
    assert found == [{"check": "retrieval_miss", "turn": 1, "detail": detail}]


CUT = '{"hits": [{"id": "returns-2"}, {"id": "re\n(cut: the record holds the first 40 of 90 bytes)'


@pytest.mark.parametrize(
    "item, reason",
    [
        (_search(_hits("returns-2", "returns-5"), exit_code=500), "the call failed"),
        (_search(_hits("returns-2", "returns-5"), error="timed out"), "the call failed"),
        (_search(CUT), "the record holds a cut result"),
        (_search(None), "no list at output.hits"),
        (
            _search("(90 bytes that are not UTF-8: base64 in backend.jsonl)"),
            "no list at output.hits",
        ),
        (_search('{"hits": {"id": "returns-2"}}'), "no list at output.hits"),
        (_search('{"results": []}'), "no list at output.hits"),
        (_search('Results: {"hits": [{"id": "returns-2"}]}'), "no list at output.hits"),
        (_search('```json\n{"hits": [{"id": "returns-2"}]}\n```'), "no list at output.hits"),
        (_search(_hits("returns-2", None)), "result 2 has no id at id"),
        (_search(_hits(True)), "result 1 has no id at id"),
        (_search(_hits(4471.0)), "result 1 has no id at id"),
        (_search(_hits(["returns-2"])), "result 1 has no id at id"),
        (_search('{"hits": ["returns-2"]}'), "result 1 has no id at id"),
        (_search('{"hits": [{"name": "returns-2"}]}'), "result 1 has no id at id"),
    ],
)
def test_a_call_that_the_check_cannot_read_fails_closed(item: dict[str, Any], reason: str) -> None:
    found, row = _check([item], {**RULE, "least": 1})
    assert (row["found"], row["missing"], row["reason"], row["result"]) == (
        None,
        None,
        reason,
        "fail",
    )
    assert found[0]["detail"] == f'"{QUESTION}": help POST /search (backend): {reason}'
    assert found[0]["source"] == {"file": "backend.jsonl", "line": 1}


def test_an_element_after_position_k_with_no_id_does_not_stop_the_read() -> None:
    found, row = _check(
        [_search(_hits("returns-2", None))], {"items": ["returns-2"], "k": 1, "least": 1}
    )
    assert found == [] and row["found"] == 1


def test_a_call_that_passes_wins_over_a_call_that_the_check_cannot_read() -> None:
    failed = _search(_hits(), exit_code=500, line=1)
    good = _search(_hits("returns-2", "returns-5"), line=2)
    found, row = _check([failed, good])
    assert found == [] and (row["calls"], row["found"], row["reason"]) == (2, 2, None)


def test_a_low_count_and_a_call_that_the_check_cannot_read_give_the_reason() -> None:
    low = _search(_hits("returns-2"), line=1)
    failed = _search(_hits(), exit_code=500, line=2)
    found, row = _check([low, failed])
    assert (row["found"], row["missing"], row["reason"]) == (1, ["returns-5"], "the call failed")
    assert found[0]["detail"] == f'"{QUESTION}": help POST /search (backend): the call failed'
    assert found[0]["source"]["line"] == 2


def test_an_integer_id_is_its_decimal_text_and_a_string_id_is_not_json() -> None:
    rule = {"items": ["4471", "-3"], "k": 5, "least": 2}
    assert _check([_search(_hits(4471, -3))], rule)[1]["found"] == 2
    # The string "4471" is the id 4471. The check does not read the id as JSON, so the id
    # "returns-2" is a string.
    assert _check([_search(_hits("4471", "-3"))], rule)[1]["found"] == 2
    assert _check([_search(_hits("04471", "-3.0"))], rule)[1]["found"] == 0


def test_the_element_is_the_id_with_no_id_path_and_a_number_part_selects_an_index() -> None:
    row = {**ROW, "results": "output.0.ids", "id": ""}
    output = json.dumps([{"ids": ["returns-5", 7, "returns-2"]}])
    assert _check([_search(output)], row=row)[1]["found"] == 2
    not_an_id = json.dumps([{"ids": ["returns-5", {"id": "returns-2"}]}])
    got = _check([_search(not_an_id)], row=row)[1]
    assert got["reason"] == "result 2 is not an id"


def test_a_string_before_the_end_of_the_id_path_is_read_as_json() -> None:
    row = {**ROW, "id": "document.id"}
    document = json.dumps({"id": "returns-2"})
    output = json.dumps({"hits": [{"document": document}, {"document": {"id": "returns-5"}}]})
    assert _check([_search(output)], row=row)[1]["found"] == 2


def test_a_session_tool_and_an_mcp_tool_can_be_the_search_call() -> None:
    def tool(harness: str, **more: Any) -> dict[str, Any]:
        return _item("tool_call", harness, 1, session="s1", name="search_articles", **more)

    session = {**ROW, "search": "search_articles", "source": "session"}
    output = _hits("returns-2", "returns-5")
    assert _check([tool("claude-code", output=output)], row=session)[1]["found"] == 2
    full = {**ROW, "search": "mcp__articles__search_articles"}
    served = tool("codex", output=output, server="articles")
    assert _check([served], row={**full, "source": "session"})[1]["found"] == 2
    proxied = tool("mcp", output=output, server="articles")
    assert _check([proxied], row={**full, "source": "mcp"})[1]["found"] == 2
    assert _check([proxied], row={**full, "source": "session"})[1]["calls"] == 0
    # A failed tool call of a session cannot be read.
    failed = tool("claude-code", output=output, error="the tool failed")
    assert _check([failed], row=session)[1]["reason"] == "the call failed"


def test_a_span_can_be_the_search_call_with_the_results_in_an_attribute_with_no_dot() -> None:
    row = {"search": "search", "source": "otel", "results": "input.hits", "id": ""}
    attributes = {"hits": json.dumps(["returns-5", "returns-2"]), "search.query": "box"}
    span = _item("span", "otel", 1, session="t1", name="search", input=attributes)
    assert _check([span], row=row)[1]["found"] == 2
    # A dot path cannot name an attribute key with a dot, so the check fails closed.
    dotted = _item("span", "otel", 1, session="t1", name="search", input={"search.hits": "[]"})
    got = _check([dotted], row={**row, "results": "input.search.hits"})[1]
    assert got["reason"] == "no list at input.search.hits"


def test_the_finding_shows_200_characters_of_the_items_at_most() -> None:
    items = [f"article-{n:03}" for n in range(40)]
    found, _ = _check([_search(_hits())], {"items": items, "k": 5, "least": 1})
    shown = found[0]["detail"].split("Not found: ")[1]
    assert len(shown) == 203 and shown.endswith("...") and shown.startswith('["article-000", ')


def test_a_test_with_no_retrieval_rule_has_no_key_and_no_finding() -> None:
    key = {"field": "", "answers": _parse({"question": QUESTION, "answer": "yes"})}
    assert retrieval.of_trace({}, key, [], [], succeeded) is None
    assert retrieval.of_trace({}, None, [], [], succeeded) is None
    assert (
        retrieval.of_trace({}, "the test folder has no file answer_key.json", [], [], succeeded)
        is None
    )


def test_a_row_that_the_check_cannot_use_gives_one_finding_and_fails_the_verdict() -> None:
    key = {"field": "", "answers": _parse({"question": QUESTION, "retrieval": RULE})}
    found = retrieval.of_trace({"retrieval": {**ROW, "source": "file"}}, key, [], [], succeeded)
    detail = "the retrieval cannot be used: the key retrieval of manifest.json is not valid"
    assert found == ([{"check": "retrieval_miss", "turn": None, "detail": detail}], None)
    counts = {c: 0 for c in trace.CHECKS} | {"retrieval_miss": 1}
    report = json.dumps({"counts": counts, "findings": found[0], "retrieval": None}).encode()
    # The verdict fails with no limit of the class, so the test cannot pass with no check.
    manifest = {"test": "t1", "verdict": {"limits": {}, "unread": []}}
    result = verdict.compute("t1", manifest, [], report)
    assert (result["verdict"], result["problems"]) == ("fail", [detail])
    # A finding of a turn is a count. It fails the verdict only with a limit.
    turn = [{"check": "retrieval_miss", "turn": 1, "detail": f'"{QUESTION}": the call failed'}]
    report = json.dumps({"counts": counts, "findings": turn}).encode()
    assert verdict.compute("t1", manifest, [], report)["verdict"] == "pass"
    limited = {"test": "t1", "verdict": {"limits": {"retrieval_miss": 0}, "unread": []}}
    assert verdict.compute("t1", limited, [], report)["verdict"] == "fail"


CASES = sorted(p for p in (ROOT / "conformance" / "trace").iterdir() if p.is_dir())


def _has_rule(case: Path) -> bool:
    copy = case / "answer_key.json"
    if not copy.is_file():
        return False
    try:
        answers = json.loads(copy.read_bytes())["answers"]
    except (ValueError, KeyError, TypeError):
        return False
    return any(isinstance(a, dict) and "retrieval" in a for a in answers)


def test_each_trace_case_with_no_retrieval_rule_has_no_key_and_no_finding() -> None:
    # A key file with no retrieval rule gives the same findings as before: the expected file
    # of each such case has only the new count, and it is 0.
    with_rule = [c.name for c in CASES if _has_rule(c)]
    assert with_rule == ["retrieval", "retrieval_no_row", "retrieval_unreadable"]
    with_key = 0
    for case in CASES:
        # A case of a trace that cannot be built has no expected findings.
        if case.name in with_rule or not (case / "expect_findings.json").is_file():
            continue
        report = json.loads((case / "expect_findings.json").read_text(encoding="utf-8"))
        assert "retrieval" not in report, case.name
        assert report["counts"]["retrieval_miss"] == 0, case.name
        assert all(f["check"] != "retrieval_miss" for f in report["findings"]), case.name
        with_key += "answers" in report
    assert with_key >= 5


def test_a_question_with_only_a_retrieval_rule_that_no_turn_asked_is_missing() -> None:
    key = {"field": "", "answers": _parse({"question": QUESTION, "retrieval": RULE})}
    asked = [{"type": "exchange", "input": QUESTION, "reply": "yes"}]
    assert trace.answers_not_in_key(asked, key) == []
    assert trace.answer_results(asked, key) == []
    found = trace.answers_not_in_key([{"type": "exchange", "input": "Hello", "reply": "Hi"}], key)
    assert [(f["check"], f["detail"]) for f in found] == [
        ("answer_key_missing", f'"{QUESTION}": no turn asked it')
    ]


def test_each_earlier_gate_case_has_no_retrieval_text() -> None:
    # A gate file with no retrieval rule gives the same result as before: the files of each
    # earlier gate case do not name the check, and the gate tests compare their results.
    cases = sorted(p for p in (ROOT / "conformance" / "gate").iterdir() if p.is_dir())
    assert "retrieval_limit" in [c.name for c in cases]
    for case in cases:
        if case.name == "retrieval_limit":
            continue
        for file in case.iterdir():
            assert "retrieval" not in file.read_text(encoding="utf-8"), (case.name, file.name)
