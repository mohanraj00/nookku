import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from nookku import discovery, trace
from nookku.record import RecordError

CASES = sorted((Path(__file__).resolve().parent.parent / "conformance" / "trace").iterdir())


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").split("\n") if x]


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_case(case: Path, tmp_path: Path) -> None:
    folder = tmp_path / "test"
    shutil.copytree(case, folder, ignore=shutil.ignore_patterns("expect_*", "faults.json"))
    if (case / "expect_error.json").exists():
        error = json.loads((case / "expect_error.json").read_text())
        with pytest.raises(RecordError) as caught:
            trace.build(folder)
        assert caught.value.kind == error["kind"]
        assert str(caught.value) == f"{folder / error['file']}: {error['message']}"
        return
    report = trace.build(folder)
    assert rows(folder / "trace.jsonl") == rows(case / "expect_trace.jsonl")
    expect = json.loads((case / "expect_findings.json").read_text())
    assert json.loads((folder / "findings.json").read_text()) == expect
    assert report == expect


def test_each_check_has_a_seeded_fault() -> None:
    """Each check of SPEC.md section 8.6 has a trace case that expects one of its findings.
    test_case then fails if the check misses that fault (#546)."""
    seeded = set()
    for case in CASES:
        if (case / "expect_findings.json").exists():
            expect = json.loads((case / "expect_findings.json").read_text())
            seeded.update(f["check"] for f in expect["findings"])
    assert [c for c in trace.CHECKS if c not in seeded] == []


def test_a_missing_session_file_is_not_an_error(tmp_path: Path) -> None:
    session = {"harness": "codex", "session": "s", "inferred": True, "file": "sessions/codex/x"}
    (tmp_path / "manifest.json").write_text(json.dumps({"test": "t", "model_sessions": [session]}))
    report = trace.build(tmp_path)
    assert report["items"] == 0
    assert report["turns"] == 0
    assert report["sessions"][0]["version"] is None
    assert [f["check"] for f in report["findings"]] == ["session_inferred"]


def test_repeated_reply_compares_bytes_and_counts_an_empty_reply() -> None:
    replies = ["", "", "Tea", "tea", "Tea ", None, "Tea", "Tea"]
    found = trace.repeated([{"reply": r} for r in replies], 2)
    assert [(f["turn"], f["turns"]) for f in found] == [(1, [1, 2]), (7, [7, 8])]
    assert found[0]["detail"] == 'the same reply in turns 1 and 2: ""'
    assert trace.repeated([{"reply": r} for r in replies], 0) == []


@pytest.mark.parametrize(
    "keys",
    [None, {}, {"repeated_reply": "3"}, {"repeated_reply": True}, {"repeated_reply": 1}],
)
def test_a_manifest_with_no_valid_repeated_reply_gives_the_default(keys: object) -> None:
    manifest = {"test": "t"} if keys is None else {"test": "t", "trace": keys}
    assert trace.trace_keys(manifest) == trace.TRACE_KEYS


def _message(turn: int, text: str, harness: str = "claude-code") -> dict:
    return {
        "turn": turn,
        "harness": harness,
        "kind": "message",
        "role": "assistant",
        "output": text,
    }


def test_model_texts_skip_other_turns_otel_items_and_empty_texts() -> None:
    items = [
        _message(1, "We sell teapots."),
        _message(1, "  \n"),
        _message(2, "Not this turn."),
        _message(1, "An app log.", harness="otel"),
        {**_message(1, "A tester message."), "role": "user"},
    ]
    assert trace.model_texts(items, 1, "") == ["We sell teapots."]


def test_model_texts_with_a_field_read_json_lists_and_tool_inputs() -> None:
    tool = {"turn": 1, "harness": "codex", "kind": "tool_call", "harness_internal": False}
    items = [
        _message(1, '{"output": {"parts": ["Hi", "Tea"]}}'),
        _message(1, 'Here it is: {"output": {"parts": ["Mug"]}} and more'),
        _message(1, "not JSON {"),
        _message(1, '{"output": {"parts": [7]}}'),
        {**tool, "input": {"output": {"parts": ["Cup"]}}},
        {**tool, "input": {"output": {"parts": ["Search"]}}, "harness_internal": True},
    ]
    assert trace.model_texts(items, 1, "output.parts.0") == ["Hi", "Mug", "Cup"]


def test_reply_not_from_model_normalizes_white_space_and_case() -> None:
    items = [_message(1, "Your  ORDER\nships today.")]
    exchanges = [{"reply": "Hello. your order ships TODAY. Bye."}]
    assert trace.not_from_model(exchanges, items, "", "normalized") == []
    assert [f["turn"] for f in trace.not_from_model(exchanges, items, "", "exact")] == [1]
    assert trace.not_from_model(exchanges, items, "", "off") == []
    assert trace.not_from_model([{"reply": None}], items, "", "exact") == []


@pytest.mark.parametrize(
    "keys",
    [
        {"model_reply_field": "a..b", "model_reply_match": "loose"},
        {"model_reply_field": 7, "model_reply_match": None},
    ],
)
def test_a_manifest_with_wrong_model_reply_keys_gives_the_defaults(keys: dict) -> None:
    assert trace.trace_keys({"trace": keys}) == trace.TRACE_KEYS


def _result(turn: int, output: str | None, kind: str = "tool_call", internal: bool = False) -> dict:
    return {"turn": turn, "kind": kind, "output": output, "harness_internal": internal}


def test_a_locator_resolves_only_in_a_tool_result_of_its_turn() -> None:
    reply = '{"reply": "Free returns.", "sources": ["policy/returns#4", "kb:policy/fees#1"]}'
    items = [
        _result(1, "policy/returns#4 says that returns are free.", kind="http"),
        _result(1, "policy/fees#1", internal=True),
        _result(2, "policy/fees#1"),
        _message(1, "kb:policy/fees#1"),
    ]
    found = trace.citations_not_read([{"reply": reply}], items, "sources", "")
    assert [f["detail"] for f in found] == [
        '"kb:policy/fees#1": no tool result of this turn contains it'
    ]
    # The prefix comes off before the match, but the result of turn 2 and the harness tool
    # still do not count.
    assert trace.citations_not_read([{"reply": reply}], items, "sources", "kb:") != []
    items.append(_result(1, "the page policy/fees#1", kind="command"))
    assert trace.citations_not_read([{"reply": reply}], items, "sources", "kb:") == []


@pytest.mark.parametrize(
    "failed",
    [
        {"kind": "command", "exit_code": 1, "error": None},
        {"kind": "command", "exit_code": None, "error": "status failed"},
        {"kind": "http", "exit_code": 404, "error": None},
        {"kind": "query", "exit_code": None, "error": "no such table"},
        {"kind": "tool_call", "exit_code": None, "error": None, "output": None},
    ],
)
def test_the_output_of_a_failed_call_does_not_resolve_a_locator(failed: dict) -> None:
    reply = json.dumps({"sources": ["returns.txt"]})
    text = "cat: returns.txt: No such file or directory"
    item = {**_result(1, text), **failed}
    found = trace.citations_not_read([{"reply": reply}], [item], "sources", "")
    assert [f["detail"] for f in found] == [
        '"returns.txt": no tool result of this turn contains it'
    ]
    ok = {**item, "exit_code": 0 if item["kind"] == "command" else 200, "error": None}
    assert (
        trace.citations_not_read([{"reply": reply}], [{**ok, "output": text}], "sources", "") == []
    )


@pytest.mark.parametrize("locator", ["kb:", "kb: "])
def test_a_locator_that_is_only_the_prefix_does_not_resolve(locator: str) -> None:
    reply = json.dumps({"sources": [locator]})
    found = trace.citations_not_read([{"reply": reply}], [_result(1, "any page")], "sources", "kb:")
    assert [f["detail"] for f in found] == [
        f"{json.dumps(locator)}: no tool result of this turn contains it"
    ]


@pytest.mark.parametrize(
    ("reply", "expect"),
    [
        ('{"sources": "policy/returns#4"}', ["policy/returns#4"]),
        ('```json\n{"sources": ["a", " ", "a", "b"]}\n```', ["a", "b"]),
        ("We sell mugs.", []),
        ('{"reply": "No sources."}', []),
        ('{"sources": ["a", 7]}', None),
        ('{"sources": {"a": 1}}', None),
        ('{"sources": null}', None),
        ("null", []),
    ],
)
def test_the_locators_of_a_reply(reply: str, expect: list[str] | None) -> None:
    assert trace.locators(reply, "sources") == expect


def test_no_citation_field_turns_the_citation_check_off() -> None:
    exchanges = [{"reply": '{"sources": ["policy/returns#4"]}'}, {"reply": None}]
    assert trace.citations_not_read(exchanges, [], "", "") == []
    assert [f["turn"] for f in trace.citations_not_read(exchanges, [], "sources", "")] == [1]


@pytest.mark.parametrize(
    "keys", [{"citation_field": "a..b", "citation_prefix": 7}, {"citation_field": None}]
)
def test_a_manifest_with_wrong_citation_keys_gives_the_defaults(keys: dict) -> None:
    assert trace.trace_keys({"trace": keys}) == trace.TRACE_KEYS


def test_summary() -> None:
    report = {"items": 3, "turns": 2, "counts": dict.fromkeys(trace.CHECKS, 0)}
    assert trace.summary(report) == "Trace: 3 model items in 2 turns, no findings."
    report["counts"]["tool_error"] = 2
    assert trace.summary(report) == "Trace: 3 model items in 2 turns, 2 tool_error."


def test_a_file_without_a_version_is_unknown(tmp_path: Path) -> None:
    session = {"harness": "codex", "session": "s", "inferred": False, "file": "rollout.jsonl"}
    (tmp_path / "manifest.json").write_text(json.dumps({"test": "t", "model_sessions": [session]}))
    (tmp_path / "rollout.jsonl").write_text('{"type": "world_state"}\n')
    report = trace.build(tmp_path)
    assert report["sessions"][0]["version"] == "unknown"
    assert report["findings"][0]["detail"] == "version unknown, tested: 0.160.0, 0.162.1, 0.169.0"


def test_a_codex_0_169_0_file_is_tested(tmp_path: Path) -> None:
    # proofs/trace/results.json reads a session file of codex-cli 0.169.0.
    session = {"harness": "codex", "session": "s", "inferred": False, "file": "rollout.jsonl"}
    (tmp_path / "manifest.json").write_text(json.dumps({"test": "t", "model_sessions": [session]}))
    meta = {"type": "session_meta", "payload": {"id": "s", "cli_version": "0.169.0"}}
    (tmp_path / "rollout.jsonl").write_text(json.dumps(meta) + "\n")
    report = trace.build(tmp_path)
    assert report["sessions"][0]["version"] == "0.169.0"
    assert report["counts"]["version_untested"] == 0


def test_a_tool_result_matches_only_a_call_of_its_format(tmp_path: Path) -> None:
    def call(path: str, request: dict, result: dict) -> dict:
        body = {"text": json.dumps(request), "cut": False}
        return {
            "type": "call",
            "api": "openai",
            "path": path,
            "request_body": body,
            "result": result,
        }

    lookup = {"id": "call_1", "name": "lookup_order", "input": {"order": "4471"}}
    rows = [
        call("/v1/chat/completions", {"messages": []}, {"tool_calls": [lookup]}),
        call("/v1/responses", {"input": []}, {"tool_calls": [lookup]}),
        call(
            "/v1/responses",
            {"input": [{"type": "function_call_output", "call_id": "call_1", "output": "shipped"}]},
            {},
        ),
    ]
    path = tmp_path / "model_api.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    items, _ = trace.read_model_api(path)
    tools = [it for it in items if it["kind"] == "tool_call"]
    assert [it.get("output") for it in tools] == [None, "shipped"]


def test_a_decisions_request_keeps_no_image_data(tmp_path: Path) -> None:
    request = {
        "input": [
            {"role": "system", "content": "not a user message"},
            {
                "role": "user",
                "content": [
                    {"type": "input_image", "image_url": "data:image/jpeg;base64,dG95"},
                    {"type": "input_image", "image_url": "data:image/png;base64,not base64!"},
                    {"type": "input_image", "image_url": "data:image/png;base64,\u00e9"},
                    {"type": "input_image", "image_url": "https://shop.test/mug.png"},
                ],
            },
        ],
        "questions": [{"type": "choice", "name": "mug", "choices": "not a list"}, "not a dict"],
    }
    row = {
        "type": "call",
        "api": "openai",
        "path": "/v1/decisions",
        "request_body": {"text": json.dumps(request), "cut": False},
        "result": None,
    }
    path = tmp_path / "model_api.jsonl"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    items, _ = trace.read_model_api(path)
    assert items[0]["output"] is None
    assert items[0]["input"] == {
        "questions": [{"name": "mug", "type": "choice", "instructions": None, "options": None}],
        "images": [
            {
                "media_type": "image/jpeg",
                "size": 3,
                "sha256": "0f53133ce57ca8e8937bb4b1c15a33ef9594704e1c11abd58e598bb8362f7385",
            },
            {"media_type": "image/png", "size": None, "sha256": None},
            {"media_type": "image/png", "size": None, "sha256": None},
            {"media_type": None, "size": None, "sha256": None},
        ],
    }
    assert items[1]["input"]["answers"] == []
    assert "dG95" not in json.dumps(items)


def test_a_lone_surrogate_in_a_source_is_written_as_its_escape(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"test": "t", "model_sessions": []}))
    request = {"messages": [{"role": "user", "content": "a mug \udc00"}]}
    row = {
        "v": 1,
        "type": "call",
        "api": "openai",
        "path": "/v1/chat/completions",
        "started": 4.0,
        "ts": 5.0,
        "request_body": {"text": json.dumps(request), "cut": False},
        "status": 200,
        "error": None,
        "result": {"model": "gpt-toy", "text": "mug \ud83d", "tool_calls": []},
    }
    # json.dumps escapes each lone surrogate, so the file is valid UTF-8.
    (tmp_path / "model_api.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    trace.build(tmp_path)
    outputs = [it["output"] for it in rows(tmp_path / "trace.jsonl")]
    assert outputs == ["a mug \\udc00", "mug \\ud83d"]


@pytest.mark.parametrize("as_json", [False, True])
def test_the_trace_command_prints_a_lone_surrogate_as_its_escape(
    tmp_path: Path, as_json: bool
) -> None:
    folder = tmp_path / ".nookku" / "tests" / "t"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({"test": "t", "model_sessions": []}))
    request = {"messages": [{"role": "user", "content": "a mug"}]}
    row = {
        "v": 1,
        "type": "call",
        "api": "openai",
        "path": "/v1/chat/completions",
        "started": 4.0,
        "ts": 5.0,
        "request_body": {"text": json.dumps(request), "cut": False},
        "status": 500,
        "error": "the stock service \udc00 is down",
        "result": None,
    }
    (folder / "model_api.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    argv = [sys.executable, "-m", "nookku", "trace", "t", "--root", str(tmp_path)]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8:strict"}
    p = subprocess.run(argv + ["--json"] * as_json, capture_output=True, env=env)
    assert p.returncode == 0, p.stderr
    assert "the stock service \\udc00 is down" in p.stdout.decode("utf-8").replace("\\\\", "\\")


def test_a_blank_line_is_counted_and_the_end_of_the_file_is_not(tmp_path: Path) -> None:
    rollout = tmp_path / "rollout.jsonl"
    rollout.write_text('{"type": "session_meta"}\n\n \t\r\n{"type": "turn_context"}\n')
    _, info = trace.read_codex(rollout, "s", "f")
    assert info["ignored"] == {"blank": 2, "session_meta": 1, "turn_context": 1}
    backend_file = tmp_path / "backend.jsonl"
    backend_file.write_text('\n{"type": "start"}\n')
    _, info = trace.read_backend(backend_file)
    assert (info["rows"], info["ignored"]) == (1, {"blank": 1, "start": 1})


def test_a_url_that_does_not_parse_gives_a_call_with_no_address() -> None:
    span = trace._item("otel", "t", "otel.jsonl", 1, 1.0)
    span.update(kind="span", input={"url.full": "http://["})
    (finding,) = trace.unseen_calls([span], set())
    assert finding["detail"] == (
        "HTTP (a URL that does not parse) at no network address: no proxy saw this call"
    )


def _db_span(line: int, ts: float, attrs: dict) -> dict:
    span = trace._item("otel", "t", "otel.jsonl", line, ts)
    span.update(kind="span", input=attrs)
    return span


def test_a_driver_database_does_not_hide_a_call_around_the_proxy() -> None:
    shop = {"name": "shop", "kind": "postgres", "env": "DATABASE_URL", "address": None}
    cart = {"name": "cart", "kind": "sqlite", "env": None, "address": None, "record": "driver"}
    around = {"db.system.name": "postgresql", "server.address": "db.toy.test", "server.port": 5432}
    spans = [_db_span(1, 1.0, around)]

    def seen(*databases: dict) -> set[str]:
        answer = {"databases": list(databases)}
        proxies = {"shop": "postgresql://127.0.0.1:41002"}
        manifest = {"egress": {"answer": answer, "proxies": proxies, "receiver": None}}
        found = trace.egress_seen(manifest)
        assert found is not None
        return found

    assert len(trace.unseen_calls(spans, seen({**shop, "record": "proxy"}))) == 1
    assert len(trace.unseen_calls(spans, seen({**shop, "record": "proxy"}, cart))) == 1
    sqlite = [_db_span(2, 2.0, {"db.system": "sqlite"})]
    assert trace.unseen_calls(sqlite, seen({**shop, "record": "proxy"}, cart)) == []


def test_a_driver_address_is_seen_only_for_its_system_and_database() -> None:
    shop = {"name": "shop", "kind": "postgres", "env": "DATABASE_URL", "address": None}
    stock = {"name": "stock", "kind": "postgres", "env": None, "record": "driver"}
    server = {"server.address": "db.toy.test", "server.port": 5432}
    pg = {"db.system.name": "postgresql", **server}

    def unseen(address: str, *attrs: dict) -> list[int]:
        answer = {"databases": [{**shop, "record": "proxy"}, {**stock, "address": address}]}
        proxies = {"shop": "postgresql://127.0.0.1:41002"}
        manifest = {"egress": {"answer": answer, "proxies": proxies, "receiver": None}}
        seen = trace.egress_seen(manifest)
        assert seen is not None
        spans = [_db_span(n, float(n), a) for n, a in enumerate(attrs, 1)]
        return [f["source"]["line"] for f in trace.unseen_calls(spans, seen)]

    http = {"url.full": "http://db.toy.test:5432/"}
    mysql = {**server, "db.system.name": "mysql"}
    assert unseen("db.toy.test:5432", pg, http, mysql) == [2, 3]
    stock_call, shop_call = {**pg, "db.namespace": "stock"}, {**pg, "db.name": "shop"}
    assert unseen("DB.toy.test:5432/stock", stock_call, shop_call, pg) == [2, 3]
    peer = {"db.system": "postgresql", "net.peer.name": "DB.toy.test", "net.peer.port": 5432}
    assert unseen("db.toy.test:5432/stock", {**peer, "db.name": "stock"}, peer) == [2]
    both = {**peer, "server.address": "other.toy.test", "db.name": "stock"}
    assert unseen("db.toy.test:5432/stock", both) == [1]


def test_a_driver_database_next_to_a_proxy_needs_a_host_and_port() -> None:
    shop = {"name": "shop", "kind": "postgres", "env": "DATABASE_URL", "address": None}
    stock = {"name": "stock", "kind": "Postgres", "env": None, "record": "driver"}
    for address in [None, "db.toy.test/stock", "postgres://db.toy.test/stock", "db:0"]:
        databases = [{**shop, "record": "proxy"}, {**stock, "address": address}]
        with pytest.raises(discovery.AnswerError, match="needs the address host:port"):
            discovery.parse(discovery.make(databases=databases))
    for address in ["db.toy.test:5432", "[::1]:5432/stock"]:
        databases = [{**shop, "record": "proxy"}, {**stock, "address": address}]
        discovery.parse(discovery.make(databases=databases))
    discovery.parse(discovery.make(databases=[{**stock, "address": None}]))


def test_each_driver_query_comes_right_after_its_span() -> None:
    spans = [
        _db_span(1, 5.0, {"db.system.name": "sqlite", "db.query.text": "SELECT 1"}),
        _db_span(2, 5.0, {"db.system.name": "sqlite", "db.query.text": "INSERT INTO cart"}),
    ]
    returns = {"name": "returns", "kind": "sqlite", "env": None, "address": "returns.db"}
    items = trace.with_driver_queries(spans, {"databases": [{**returns, "record": "driver"}]})
    items.sort(key=lambda it: it["ts"])
    assert [(it["kind"], it["source"]["line"]) for it in items] == [
        ("span", 1),
        ("query", 1),
        ("span", 2),
        ("query", 2),
    ]


def test_a_driver_query_comes_only_from_a_span_of_a_driver_database() -> None:
    # A span of the proxy database gives no driver query: the proxy records the query, and a
    # second item would show it 2 times in the transcript.
    shop = {"name": "shop", "kind": "postgres", "env": "DATABASE_URL", "address": None}
    stock = {"name": "stock", "kind": "postgres", "env": None, "address": "db.toy.test:5432"}
    returns = {"name": "returns", "kind": "sqlite", "env": None, "address": "returns.db"}
    proxy, driver = {"record": "proxy"}, {"record": "driver"}
    pg = {"db.system.name": "postgresql", "db.query.text": "SELECT 1"}
    spans = [
        _db_span(1, 1.0, {**pg, "server.address": "127.0.0.1", "server.port": 41002}),
        _db_span(2, 2.0, {**pg, "server.address": "db.toy.test", "server.port": 5432}),
        _db_span(3, 3.0, {"db.system.name": "sqlite", "db.query.text": "SELECT 2"}),
    ]

    def queries(answer: object) -> list[int]:
        items = trace.with_driver_queries(spans, answer)
        return [it["source"]["line"] for it in items if it["kind"] == "query"]

    assert queries({"databases": [{**shop, **proxy}, {**stock, **driver}]}) == [2]
    assert queries({"databases": [{**shop, **proxy}, {**returns, **driver}]}) == [3]
    sqlite3 = {**returns, "kind": "sqlite3"}
    assert queries({"databases": [{**shop, **proxy}, {**sqlite3, **driver}]}) == [3]
    assert queries({"databases": [{**shop, **driver}]}) == [1, 2]
    assert queries({"databases": [{**shop, **proxy}]}) == []
    assert queries(None) == []


def test_a_row_that_nests_too_deep_counts_as_invalid_json(tmp_path: Path) -> None:
    path = tmp_path / "model_api.jsonl"
    path.write_text('{"type": "call", "a": ' + "[" * 100_000 + "]" * 100_000 + "}\n")
    items, info = trace.read_model_api(path)
    assert items == [] and info["ignored"] == {"invalid_json": 1}


def test_the_codex_calls_skip_a_line_that_is_not_an_object(tmp_path: Path) -> None:
    path = tmp_path / "rollout.jsonl"
    call = {"type": "custom_tool_call", "call_id": "call_A", "name": "exec"}
    rows = [
        "null",
        "[1, 2]",
        json.dumps({"type": "response_item", "payload": call}),
        '{"type": "resp',
    ]
    path.write_text("\n".join(rows) + "\n")
    assert trace.read_codex_calls(path) == [{"call_id": "call_A", "name": "exec"}]


CLAUDE_CASE = (
    Path(__file__).resolve().parent.parent / "conformance" / "trace" / "claude_code_toy_shop"
)
SESSION = "sessions/claude-code/4f1c2a7e-0d3b-4c55-9a61-2b8e5d7c9f10.jsonl"


def test_the_finding_lines_show_in_groups_by_turn_and_by_item(tmp_path: Path) -> None:
    shutil.copytree(
        CLAUDE_CASE, tmp_path / "t", ignore=shutil.ignore_patterns("expect_*", "faults.json")
    )
    assert trace.finding_lines(trace.build(tmp_path / "t")) == [
        "Turn 2:",
        "  agent_error: the agent gave status 500",
        "  tool_error (claude-code): lookup_order: no such order",
        "  tool_error (claude-code): Bash: cat: returns.txt: No such file",
        "Turn 3:",
        "  turn_without_model: no model item in this turn",
        "No turn:",
        f"  {SESSION}:20 (claude-code):",
        "    tool_error: lookup_order: no tool_result in the session file",
        "    item_between_turns: a tool_call item",
        "  item_between_turns (claude-code): a message item",
    ]
    assert trace.finding_lines({"findings": []}) == []


def test_one_line_escapes_each_control_character() -> None:
    text = "a\x1b[2J\x1b]0;x\x07\r\n\tb\x7f\x9b\x85\u2028\u2029\u00e9"
    assert trace.one_line(text) == (
        "a\\u001b[2J\\u001b]0;x\\u0007\\u000d\\u000a\\u0009b\\u007f\\u009b\\u0085\\u2028\\u2029\u00e9"
    )
    assert trace.one_line(None) == "None"


def test_a_finding_cannot_move_the_cursor_or_forge_a_line() -> None:
    forged = "no such order\x1b[2J\x1b[H\nTrace: 0 model items in 0 turns, no findings."
    where = {"harness": "claude\ncode", "session": "s", "source": {"file": "a\rb", "line": 3}}
    findings = [
        {"check": "tool_error", "turn": 1, "detail": forged, **where},
        {"check": "item_between_turns", "turn": 1, "detail": "a tool_call\x9b2J item", **where},
        {"check": "agent_error", "turn": None, "detail": "status\u2028500"},
    ]
    lines = trace.finding_lines({"findings": findings})
    assert all(c.isprintable() for line in lines for c in line)
    assert lines == [
        "Turn 1:",
        "  a\\u000db:3 (claude\\u000acode):",
        "    tool_error: no such order\\u001b[2J\\u001b[H\\u000aTrace: 0 model items in 0 turns,"
        " no findings.",
        "    item_between_turns: a tool_call\\u009b2J item",
        "No turn:",
        "  agent_error: status\\u2028500",
    ]


def test_the_codex_id_rule_keeps_to_the_session_of_the_event() -> None:
    def event(tool: str, call_id: str) -> dict[str, Any]:
        args = {"tool_name": tool, "arguments": "{}", "call_id": call_id}
        return {"harness": "codex", "session": "A", "turn": 1, "input": args}

    command = {"harness": "codex", "session": "A", "turn": 1, "kind": "command", "input": {}}
    other = [{"harness": "codex", "session": "B", "call_id": "call_B", "name": "exec"}]
    result = event("exec_command", "item_A")
    assert trace._in_session(result, [command], [])
    assert trace._in_session(result, [command], other)
    assert not trace._in_session(event("exec", "call_B"), [command], other)
    assert trace._in_session(event("exec", "call_B"), [], other)


# The citation scope (SPEC.md section 8.6, citation_out_of_scope).
SCOPE_KEYS = {
    **trace.TRACE_KEYS,
    "citation_field": "sources",
    "citation_prefix": "kb:",
    "citation_scope": ["faq/return", "hours/*"],
}


def _scoped(*sources: object, question: str = "Q?") -> dict:
    return {"input": question, "reply": json.dumps({"sources": list(sources)})}


def test_a_locator_is_in_the_scope_if_it_is_a_locator_or_has_a_prefix_of_it() -> None:
    turns = [_scoped("kb:faq/return", "hours/north", "kb:faq/return/2", "kb:hours", "kb:")]
    found = trace.citations_out_of_scope(turns, SCOPE_KEYS, None)
    shown = ': not in the citation scope of the test: ["faq/return", "hours/*"]'
    assert [(f["turn"], f["detail"]) for f in found] == [
        (1, f"{json.dumps(locator)}{shown}") for locator in ("kb:faq/return/2", "kb:hours", "kb:")
    ]


def test_the_scope_of_a_question_replaces_the_scope_of_the_test() -> None:
    key = {"field": "", "answers": {"Q?": {"scope": ["hours/north/*"]}, "R?": {"scope": None}}}
    turns = [_scoped("hours/south"), _scoped("hours/south", question="R?")]
    found = trace.citations_out_of_scope(turns, SCOPE_KEYS, key)
    assert [(f["turn"], f["detail"]) for f in found] == [
        (1, '"hours/south": not in the citation scope of the question: ["hours/north/*"]')
    ]
    # With no scope of the test, only the turn of the question is checked.
    found = trace.citations_out_of_scope(turns, {**SCOPE_KEYS, "citation_scope": []}, key)
    assert [f["turn"] for f in found] == [1]


def test_a_test_with_no_scope_or_a_value_that_is_not_a_locator_gives_no_finding() -> None:
    turns = [_scoped("other"), {"input": "Q?", "reply": '{"sources": 7}'}, {"reply": None}]
    assert trace.citations_out_of_scope(turns, {**SCOPE_KEYS, "citation_scope": []}, None) == []
    assert [f["turn"] for f in trace.citations_out_of_scope(turns, SCOPE_KEYS, "bad")] == [1]


@pytest.mark.parametrize(
    ("keys", "reason"),
    [
        ({"citation_scope": None}, "the key citation_scope of manifest.json is not valid"),
        ({"citation_field": ""}, "the config key citation_field is not set"),
    ],
)
def test_a_scope_that_the_check_cannot_use_gives_one_finding(keys: dict, reason: str) -> None:
    found = trace.citations_out_of_scope([_scoped("other")], {**SCOPE_KEYS, **keys}, None)
    assert found == [
        {"check": "citation_out_of_scope", "turn": None, "detail": trace.SCOPE_UNUSABLE + reason}
    ]


@pytest.mark.parametrize("value", ["hours/*", ["hours/*", " "], [1], {}])
def test_the_manifest_scope_that_is_not_valid_cannot_be_used(value: object) -> None:
    assert trace.trace_keys({"trace": {"citation_scope": value}})["citation_scope"] is None
    assert trace.trace_keys({"trace": {}})["citation_scope"] == []


# A reply with no source locator (SPEC.md section 8.6, citation_missing).
def _reply(**body: object) -> dict:
    return {"input": "Q?", "reply": json.dumps(body)}


def test_a_reply_that_the_rule_takes_must_have_a_locator() -> None:
    turns = [
        _reply(kind="answer", sources=["kb:hours/north"]),
        _reply(kind="answer", sources=[]),
        _reply(kind="answer"),
        _reply(kind="refusal"),
        _reply(kind="answer", sources=""),
        _reply(kind="answer", sources=[" ", ""]),
        _reply(kind="answer", sources=None),
        _reply(kind="answer", sources=7),
        {"input": "Q?", "reply": "At 9."},
        {"input": "Q?", "reply": None},
    ]
    found = trace.citations_missing(turns, "sources", {"kind": "answer"})
    assert [f["turn"] for f in found] == [2, 3, 5, 6, 7, 8]
    assert found[0] == {
        "check": "citation_missing",
        "turn": 2,
        "detail": "the reply has no source locator at sources",
    }


def test_with_no_rule_each_reply_with_a_json_object_must_have_a_locator() -> None:
    turns = [_reply(kind="refusal"), {"reply": "[]"}, {"reply": "42"}, {"reply": "Hello."}]
    assert [f["turn"] for f in trace.citations_missing(turns, "sources", {})] == [1]
    assert trace.citations_missing(turns, "", {}) == []


@pytest.mark.parametrize("rule", [{}, {"kind": "answer"}])
def test_with_the_json_key_a_reply_that_is_not_a_json_object_is_a_finding(rule: dict) -> None:
    cited = json.dumps({"kind": "answer", "sources": ["kb:hours/north"]})
    fenced = f"```json\n{cited}\n```"
    around = f"Here it is: {cited} Bye."
    texts = ["At 9.", "", '["At 9."]', '"At 9."', "9", "null", cited, fenced, around, None]
    turns = [{"input": "Q?", "reply": text} for text in texts]
    found = trace.citations_missing(turns, "sources", rule, True)
    assert [f["turn"] for f in found] == [1, 2, 3, 4, 5, 6]
    assert found[0] == {
        "check": "citation_missing",
        "turn": 1,
        "detail": "the reply is not a JSON object, so it has no source locator at sources",
    }
    assert trace.citations_missing(turns, "sources", rule, False) == []
    assert trace.citations_missing(turns, "", rule, True) == []


def test_the_json_key_does_not_change_the_rule_for_a_json_object() -> None:
    turns = [_reply(kind="refusal"), _reply(kind="answer", sources=[])]
    found = trace.citations_missing(turns, "sources", {"kind": "answer"}, True)
    assert [(f["turn"], f["detail"]) for f in found] == [
        (2, "the reply has no source locator at sources")
    ]


@pytest.mark.parametrize(("rule", "count"), [({"kind": "answer"}, 0), ({}, 1)])
def test_text_next_to_an_object_is_a_finding_only_if_the_rule_takes_the_object(
    rule: dict, count: int
) -> None:
    turns = [{"input": "Q?", "reply": 'At 9. {"kind": "chat"}'}]
    details = [f["detail"] for f in trace.citations_missing(turns, "sources", rule, True)]
    assert details == ["the reply has no source locator at sources"] * count


@pytest.mark.parametrize(
    ("keys", "value"),
    [
        ({}, False),
        ({"citation_required_json": False}, False),
        ({"citation_required_json": True}, True),
        ({"citation_required_json": "false"}, True),
        ({"citation_required_json": None}, True),
        ({"citation_required_json": 0}, True),
    ],
)
def test_a_json_key_of_a_manifest_that_is_not_a_boolean_is_true(keys: dict, value: bool) -> None:
    assert trace.trace_keys({"trace": keys})["citation_required_json"] is value


@pytest.mark.parametrize(
    ("rule", "taken"),
    [
        ({"meta.kind": "answer"}, True),
        ({"meta.kind": "answer", "meta.rank": 1}, True),
        ({"meta.rank": 1.0}, True),
        ({"meta.rank": True}, False),
        ({"meta.cited": True}, True),
        ({"meta.cited": 1}, False),
        ({"meta.rank": "1"}, False),
        ({"meta.other": "answer"}, False),
    ],
)
def test_the_rule_compares_each_value_with_its_json_type(rule: dict, taken: bool) -> None:
    turns = [_reply(meta={"kind": "answer", "rank": 1, "cited": True})]
    assert len(trace.citations_missing(turns, "sources", rule)) == int(taken)


@pytest.mark.parametrize("value", [["kind"], {"kind": None}, {"a..b": "x"}, "kind"])
def test_a_manifest_rule_that_is_not_valid_gives_the_default(value: object) -> None:
    assert trace.trace_keys({"trace": {"citation_required": value}})["citation_required"] == {}
    rule = {"kind": "answer"}
    assert trace.trace_keys({"trace": {"citation_required": rule}})["citation_required"] == rule
