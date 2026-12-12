"""The citation evidence of a tool span of the app, and the checks with no source (SPEC.md
section 8.6, #819)."""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from nookku import check_keys, citations, no_source, trace, verdict
from nookku.config import ConfigError, check

ROOT = Path(__file__).resolve().parent.parent
TRACE = ROOT / "conformance" / "trace"
REPLY = json.dumps({"reply": "We ship to Chennai and Pune.", "sources": ["kb:articles/shipping"]})


def span(turn: int | None, result: Any = "articles/shipping", **more: Any) -> dict[str, Any]:
    """A tool span item of the toy shop, as the reader of otel.jsonl gives it."""
    attrs = {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "find_article"}
    if result is not None:
        attrs["gen_ai.tool.call.result"] = result
    attrs.update(more.pop("attrs", {}))
    return {
        "turn": turn,
        "harness": "otel",
        "kind": "span",
        "name": "execute_tool find_article",
        "input": attrs,
        "output": None,
        "error": None,
        "exit_code": None,
        "harness_internal": False,
        "source": {"file": "otel.jsonl", "line": 1},
        **more,
    }


def not_read(items: list[dict[str, Any]], app: bool = True, prefix: str = "kb:") -> list[str]:
    found = citations.citations_not_read([{"reply": REPLY}], items, "sources", prefix, app)
    return [f["detail"] for f in found]


def test_a_tool_span_of_the_turn_resolves_a_locator_only_with_app_evidence() -> None:
    items = [span(1)]
    assert not_read(items) == []
    # The default value is `record`: the span resolves nothing, and the detail is the old text.
    assert not_read(items, app=False) == [
        '"kb:articles/shipping": no tool result of this turn contains it'
    ]
    assert citations.citations_not_read([{"reply": REPLY}], items, "sources", "kb:") != []
    # The prefix comes off before the match with a span also.
    assert not_read(items, prefix="") == [
        '"kb:articles/shipping": no tool result and no tool span of this turn contains it'
    ]


@pytest.mark.parametrize(
    "item",
    [
        # A span of another turn, and a span of no turn.
        span(2),
        span(None),
        # A failed span: an error.type with any value, and the status code 2.
        span(1, attrs={"error.type": "timeout"}),
        span(1, attrs={"error.type": ""}),
        span(1, attrs={"error.type": None}),
        span(1, error="status error"),
        # Not a tool span of the app.
        span(1, attrs={"gen_ai.operation.name": "chat"}),
        span(1, attrs={"gen_ai.operation.name": ["execute_tool"]}),
        span(1, harness="claude-code"),
        span(1, harness="openinference"),
        span(1, kind="log"),
        span(1, input=None),
        # No result text.
        span(1, None),
        span(1, "articles/returns"),
        # The locator is only in the name or in the arguments of the call.
        span(1, "", attrs={"gen_ai.tool.call.arguments": '{"id": "articles/shipping"}'}),
        span(1, "", name="articles/shipping"),
    ],
)
def test_a_span_that_is_not_evidence_resolves_no_locator(item: dict[str, Any]) -> None:
    assert not_read([item]) == [
        '"kb:articles/shipping": no tool result and no tool span of this turn contains it'
    ]


@pytest.mark.parametrize(
    "result,text",
    [
        ({"id": "articles/shipping", "n": 1}, '{"id":"articles/shipping","n":1}'),
        (["articles/shipping", True, None], '["articles/shipping",true,null]'),
        ({"city": "Zürich"}, '{"city":"Zürich"}'),
        (7, "7"),
        (False, "false"),
        ("plain", "plain"),
    ],
)
def test_a_result_that_is_not_a_string_is_its_json_text(result: Any, text: str) -> None:
    assert citations.span_result(span(1, result)) == text


def test_a_tool_result_comes_before_a_tool_span_in_the_evidence() -> None:
    result = {
        **span(1),
        "harness": "mcp",
        "kind": "tool_call",
        "name": "read_article",
        "input": {},
        "output": "articles/shipping: We ship to Chennai and Pune.",
        "source": {"file": "mcp.jsonl", "line": 4, "result_line": 5},
    }
    reply = json.dumps({"sources": ["articles/shipping", "articles/shipping", "articles/gifts"]})
    rows = citations.citation_evidence([{"reply": reply}], [span(1), result], "sources", "")
    assert rows == [
        {
            "turn": 1,
            "locator": "articles/shipping",
            "evidence": "record",
            "source": {"file": "mcp.jsonl", "line": 4, "result_line": 5},
            "name": "read_article",
        },
        {
            "turn": 1,
            "locator": "articles/gifts",
            "evidence": None,
            "source": None,
            "name": None,
        },
    ]
    rows = citations.citation_evidence([{"reply": reply}], [span(1)], "sources", "")
    assert [(r["evidence"], r["source"], r["name"]) for r in rows] == [
        ("app", {"file": "otel.jsonl", "line": 1}, "find_article"),
        (None, None, None),
    ]
    # A tool name that is not a string gives no name.
    unnamed = span(1, attrs={"gen_ai.tool.name": 7})
    assert (
        citations.citation_evidence([{"reply": reply}], [unnamed], "sources", "")[0]["name"] is None
    )


@pytest.mark.parametrize("reply", ['{"sources": 7}', '{"sources": null}', "no JSON", None])
def test_a_reply_with_no_locator_has_no_evidence_row(reply: Any) -> None:
    assert citations.citation_evidence([{"reply": reply}], [span(1)], "sources", "") == []
    assert citations.citation_evidence([{"reply": REPLY}], [span(1)], "", "") == []


def build(case: str, tmp_path: Path) -> dict[str, Any]:
    folder = tmp_path / case
    shutil.copytree(TRACE / case, folder, ignore=shutil.ignore_patterns("expect_*", "faults.json"))
    return trace.build(folder)


def test_app_evidence_removes_no_finding_of_another_check(tmp_path: Path) -> None:
    """The 2 cases have the same records. With `app`, only citation_not_read findings go away."""
    app = build("citation_evidence_app", tmp_path)
    default = build("citation_evidence_default", tmp_path)

    def others(report: dict[str, Any]) -> list[dict[str, Any]]:
        return [f for f in report["findings"] if f["check"] != "citation_not_read"]

    assert others(app) == others(default) != []
    assert app["counts"]["citation_not_read"] == 3
    assert default["counts"]["citation_not_read"] == 5
    counts = {**app["counts"], "citation_not_read": 5}
    assert counts == default["counts"]
    # Only a test with the evidence of the app has the list.
    assert "citations" not in default
    assert [r["evidence"] for r in app["citations"]] == ["record", "app", "app", None, None, None]
    # Each row with no evidence has its finding.
    missing = [(r["turn"], r["locator"]) for r in app["citations"] if r["evidence"] is None]
    found = [f for f in app["findings"] if f["check"] == "citation_not_read"]
    assert [(f["turn"], json.loads(f["detail"].split(": no tool")[0])) for f in found] == missing


def test_the_config_key_has_2_values(tmp_path: Path) -> None:
    base = {"entry": ["agent"], "citation_field": "sources"}
    for value in ("record", "app"):
        check({**base, "citation_evidence": value})
    for value in ("span", "App", "", None, True, ["app"]):
        with pytest.raises(ConfigError, match='\'citation_evidence\' must be "record" or "app"'):
            check({**base, "citation_evidence": value})
    with pytest.raises(ConfigError, match="'citation_evidence' is \"app\", but 'citation_field'"):
        check({"entry": ["agent"], "citation_evidence": "app"})


def test_the_manifest_records_the_key_only_for_app() -> None:
    assert "citation_evidence" not in check_keys.recorded_keys({})
    assert "citation_evidence" not in check_keys.recorded_keys({"citation_evidence": "record"})
    recorded = check_keys.recorded_keys({"citation_evidence": "app"})
    assert recorded["citation_evidence"] == "app"
    assert check_keys.trace_keys({})["citation_evidence"] == "record"
    assert check_keys.trace_keys({"trace": recorded})["citation_evidence"] == "app"
    # Each other value is `record`, the value with the most findings.
    for value in ("App", "span", True, 1, None, ["app"]):
        keys = check_keys.trace_keys({"trace": {"citation_evidence": value}})
        assert keys["citation_evidence"] == "record"


def manifest(app: bool = True) -> dict[str, Any]:
    keys = {"citation_field": "sources", **({"citation_evidence": "app"} if app else {})}
    limits = {"limits": {"citation_not_read": 0}, "unread": []}
    return {"test": "t-shop", "verdict": limits, "trace": keys}


def findings(rows: Any = None, **more: Any) -> bytes:
    report: dict[str, Any] = {"counts": dict.fromkeys(trace.CHECKS, 0), **more}
    if rows is not None:
        report["citations"] = rows
    return json.dumps(report).encode()


def test_the_verdict_gives_the_count_of_locators_with_only_app_evidence() -> None:
    rows = [{"evidence": e} for e in ("app", "record", None, "app", "app")]
    report = verdict.compute("t-shop", manifest(), [], findings(rows))
    assert report["verdict"] == "pass" and report["problems"] == []
    assert report["citation_evidence"] == {"app_only": 3}
    line = "Verdict: pass (1 limit). Citation evidence: 3 locators have only app evidence."
    assert verdict.summary(report) == line
    one = verdict.compute("t-shop", manifest(), [], findings(rows[:2]))
    assert verdict.summary(one) == (
        "Verdict: pass (1 limit). Citation evidence: 1 locator has only app evidence."
    )
    # No locator has only app evidence: the key gives 0, and the line is the old line.
    none = verdict.compute("t-shop", manifest(), [], findings(rows[1:3]))
    assert none["citation_evidence"] == {"app_only": 0}
    assert verdict.summary(none) == "Verdict: pass (1 limit)."
    # A fail also gives the count.
    counts = {**dict.fromkeys(trace.CHECKS, 0), "citation_not_read": 1}
    failed = verdict.compute("t-shop", manifest(), [], findings(rows, counts=counts))
    assert verdict.summary(failed) == (
        "Verdict: fail. citation_not_read: 1, the limit is 0. "
        "Citation evidence: 3 locators have only app evidence."
    )


def test_the_default_verdict_has_no_citation_evidence_key() -> None:
    rows = [{"evidence": "app"}]
    report = verdict.compute("t-shop", manifest(app=False), [], findings(rows))
    assert list(report) == ["v", "test", "verdict", "limits", "classes", "problems"]
    assert verdict.summary(report) == "Verdict: pass (1 limit)."


@pytest.mark.parametrize(
    "rows",
    [
        None,
        {},
        "app",
        [{"evidence": "app"}, "app"],
        [{"evidence": "span"}],
        [{"evidence": True}],
        [{"evidence": ["app"]}],
        [{"locator": "articles/shipping"}],
    ],
)
def test_a_findings_file_with_no_valid_citations_list_fails_the_verdict(rows: Any) -> None:
    report = verdict.compute("t-shop", manifest(), [], findings(rows))
    assert report["verdict"] == "fail"
    assert report["citation_evidence"] == {"app_only": None}
    assert report["problems"] == ["findings.json has no valid citations list."]
    assert verdict.summary(report) == "Verdict: fail. findings.json has no valid citations list."


def report_of(**more: Any) -> dict[str, Any]:
    base = dict.fromkeys(("otel", "backend", "model_api", "mcp", "database"))
    return {"sessions": [], **base, **more}


def session(harness: str, items: int, version: str | None = "1.0.0") -> dict[str, Any]:
    return {"harness": harness, "items": items, "version": version}


ALL = [
    "reply_not_from_model",
    "citation_not_read",
    "tool_error",
    "command_failed",
    "backend_error",
    "model_api_error",
    "questions_lost",
    "database_error",
    "proxy_call_without_span",
    "unseen_call",
    "model_error",
    "turn_without_model",
    "call_cut",
]
EGRESS = {"egress": {"proxies": {}}}


@pytest.mark.parametrize(
    "report,given,keys,gone",
    [
        (report_of(), {}, {}, []),
        # A check that is off is not in the list.
        (report_of(), {}, {"citation_field": ""}, ["citation_not_read"]),
        (report_of(), {}, {"model_reply_match": "off"}, ["reply_not_from_model"]),
        # A session with no item is not a source.
        (report_of(sessions=[session("claude-code", 0, None)]), {}, {}, []),
        (
            report_of(sessions=[session("claude-code", 3)]),
            {},
            {},
            [
                "reply_not_from_model",
                "citation_not_read",
                "tool_error",
                "command_failed",
                "turn_without_model",
                "call_cut",
            ],
        ),
        # The trace reads the errors of a Codex session file. Its items give no result line.
        (
            report_of(sessions=[session("codex", 2)]),
            {},
            {},
            [
                "reply_not_from_model",
                "citation_not_read",
                "tool_error",
                "command_failed",
                "model_error",
                "turn_without_model",
            ],
        ),
        (report_of(sessions=[session("codex", 0, "unknown")]), {}, {}, ["model_error"]),
        (report_of(backend={}), {}, {}, ["citation_not_read", "backend_error", "call_cut"]),
        (
            report_of(model_api={}),
            {},
            {},
            [
                "reply_not_from_model",
                "citation_not_read",
                "tool_error",
                "model_api_error",
                "questions_lost",
            ],
        ),
        (
            report_of(gateway={}),
            {},
            {},
            [
                "reply_not_from_model",
                "citation_not_read",
                "tool_error",
                "model_api_error",
                "questions_lost",
            ],
        ),
        (report_of(mcp={}), {}, {}, ["citation_not_read", "tool_error", "call_cut"]),
        (report_of(database={}), {}, {}, ["citation_not_read", "database_error", "call_cut"]),
        # A span is a source of the citation check only with the evidence of the app.
        (report_of(otel={}), {}, {}, ["database_error"]),
        (
            report_of(otel={}),
            {},
            {"citation_evidence": "app"},
            ["citation_not_read", "database_error"],
        ),
        # The coverage check needs the spans and the egress answer of the manifest.
        (report_of(otel={}), EGRESS, {}, ["database_error", "unseen_call"]),
        (report_of(), EGRESS, {}, []),
        (report_of(openinference={}), {}, {}, ["proxy_call_without_span"]),
    ],
)
def test_the_checks_with_no_source(
    report: dict[str, Any], given: dict[str, Any], keys: dict[str, Any], gone: list[str]
) -> None:
    keys = check_keys.trace_keys({"trace": {"citation_field": "sources", **keys}})
    assert no_source.of_report(report, given, keys) == [c for c in ALL if c not in gone]


def test_the_list_has_the_order_of_the_checks_and_changes_no_count(tmp_path: Path) -> None:
    order = [c for c in trace.CHECKS if c in ALL]
    assert order == ALL
    report = build("no_source", tmp_path)
    assert report["no_source"] == ALL
    # A check of the list can have findings, and the list changes no count.
    assert report["counts"]["citation_not_read"] == 1
    assert sum(report["counts"].values()) == len(report["findings"]) == 1


def test_the_entry_moves_the_span_of_another_clock_into_its_turn(tmp_path: Path) -> None:
    """The clock rule for an app on another host (docs/how-to/connect-your-agent.md): the entry
    adds the time when it sent the message, minus the time when the app got it, to each span."""
    folder = tmp_path / "shop"
    case = TRACE / "citation_evidence_app"
    shutil.copytree(case, folder, ignore=shutil.ignore_patterns("expect_*", "faults.json"))
    path = folder / "otel.jsonl"
    spans = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    tap = [json.loads(x) for x in (folder / "tap.jsonl").read_text(encoding="utf-8").splitlines()]
    sent = [r for r in tap if r["type"] == "exchange"][1]["started"]
    # The clock of the app is 1 hour behind, and the message takes 0.1 seconds to the app.
    behind, travel = 3600.0, 0.1
    got = sent - behind + travel
    spans[1]["start"] -= behind
    spans[1]["end"] -= behind

    def evidence() -> Any:
        path.write_text("".join(json.dumps(s) + "\n" for s in spans), encoding="utf-8")
        report = trace.build(folder)
        return next(r["evidence"] for r in report["citations"] if r["turn"] == 2)

    assert evidence() is None
    spans[1]["start"] += sent - got
    spans[1]["end"] += sent - got
    assert evidence() == "app"
