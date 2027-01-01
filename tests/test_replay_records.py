"""The compared app records of a replay (SPEC.md section 7.23). The example is the toy shop of
examples/toy-shop-records/, with no model and no login."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from nookku import bridge, gate, replay_records
from nookku.cli import main
from nookku.config import ConfigError

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "toy-shop-records"
PLANTED = 'receipt (otel): item 1: total: "24.50" in the base test {}, "25.50" in this test'

needs_example = pytest.mark.skipif(not EXAMPLE.exists(), reason="the sdist has no examples folder")


@pytest.fixture
def shop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-home"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    root = tmp_path / "shop"
    shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns("__pycache__"))
    (root / ".nookku").mkdir()
    shutil.copy(root / "config.json", root / ".nookku" / "config.json")
    return root


def command(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    capsys.readouterr()
    code = main([*argv])
    out = capsys.readouterr()
    return code, out.out + out.err


def register(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, text = command(
        capsys, "register", "--root", str(root), "--file", str(root / "egress.json")
    )
    assert code == 0, text


def base_test(root: Path, capsys: pytest.CaptureFixture[str]) -> Path:
    register(root, capsys)
    script = ["--script", str(root / "order.jsonl"), "--root", str(root), "--no-evaluate"]
    code, text = command(capsys, "run", *script)
    assert code == 0, text
    folder = bridge.latest_test(root)
    assert folder is not None
    return folder


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


@needs_example
@pytest.mark.real_discovery
def test_a_replay_finds_the_changed_receipt_behind_an_equal_reply(
    shop: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = base_test(shop, capsys)
    planted = PLANTED.format(base.name)
    found = [{"check": "replay_record_changed", "turn": 3, "detail": planted}]
    script = ["replay", str(shop / "order.jsonl"), "--root", str(shop), "--base", base.name]
    # The recorded replay: a default limit of 0 fails the verdict of v2, and v1 passes.
    for entry, want in (("v1", []), ("v2", found)):
        code, text = command(capsys, *script, "--recorded", "--verdict", "--entry", entry)
        folder = bridge.latest_test(shop)
        assert folder is not None and folder != base
        assert code == (1 if want else 0), text
        assert f"Compared records: {len(want)} findings." in text
        findings = load(folder / "findings.json")
        assert findings["counts"]["replay_changed"] == 0
        assert [f for f in findings["findings"] if f["check"] in replay_records.CHECKS] == want
        manifest = load(folder / "manifest.json")
        assert "trace.jsonl" in manifest["replay"]["files"]
        assert manifest["verdict"]["limits"] == dict.fromkeys(
            ("replay_changed", "replay_miss", *replay_records.CHECKS), 0
        )
    # A live replay reports the same change. As for a changed reply, its exit code stays 0.
    register(shop, capsys)
    code, text = command(capsys, *script, "--entry", "v2", "--json", "--no-evaluate")
    out = json.loads(text)
    assert code == 0 and out["diff"]["changed"] == 0
    assert out["records"] == found
    assert f"Turn 3: replay_record_changed: {planted}" in out["report"]


@needs_example
@pytest.mark.real_discovery
@pytest.mark.parametrize("recorded", [False, True])
def test_a_gate_compares_the_receipts(
    shop: Path, capsys: pytest.CaptureFixture[str], recorded: bool
) -> None:
    base = base_test(shop, capsys)
    given = load(shop / "gate.json")
    replay = {"base": base.name, "changed": 0, "recorded": recorded}
    given["tests"] = [
        {**given["tests"][0], "name": entry, "entry": entry, "replay": replay}
        for entry in ("v1", "v2")
    ]
    (shop / "gate.json").write_text(json.dumps(given))
    register(shop, capsys)
    run = ["--root", str(shop), "--subject", "sha256:ab12cd34", "--json"]
    code, text = command(capsys, "gate", "run", str(shop / "gate.json"), *run)
    out = json.loads(text)
    assert code == 1, text
    good, bad = out["result"]["tests"]
    assert good["verdict"] == "pass", good
    last = {"check": "changed_records", "verdict": "fail", "text": None}
    last["text"] = f"replay_record_changed: 1, the limit is 0: turn 3: {PLANTED.format(base.name)}."
    assert bad["checks"][-1] == last
    failed = [c["check"] for c in bad["checks"] if c["verdict"] == "fail"]
    assert failed == (["verdict", "changed_records"] if recorded else ["changed_records"])
    folder = shop / ".nookku" / "gates" / out["gate"]
    row = load(folder / gate.RUN)["tests"][0]
    assert row["replay"]["records"] is True
    assert "trace.jsonl" in row["replay"]["files"] and "trace.jsonl" in row["files"]
    assert gate.verify(folder)[1] is None


def spec(*rows: str) -> list[tuple[str, str]]:
    table = "\n".join(["| Source | Name | Fields |", "|---|---|---|", *rows])
    return [("APP_SPEC.md", f"## Compared records\n\n{table}\n")]


def test_the_section_gives_the_rows_of_the_manifest() -> None:
    rows = replay_records.read(
        spec(
            "| OTel | `receipt` | `step, order.total` |",
            "| backend | `shop POST /orders` | `input.body.total` |",
        )
    )
    assert rows == [
        {"source": "otel", "name": "receipt", "fields": ["step", "order.total"]},
        {"source": "backend", "name": "shop POST /orders", "fields": ["input.body.total"]},
    ]
    assert replay_records.of_manifest({"compared_records": rows}) == rows
    assert replay_records.read([("APP_SPEC.md", "# A spec\n")]) == []


@pytest.mark.parametrize(
    "rows, problem",
    [
        ((), "The table of the section has no rows."),
        (("| session | `mug` | `input` |",), "the Source must be backend, otel, mcp, model_api"),
        (("| otel | | `step` |",), "the Compared records row has no Name"),
        (("| otel | `receipt` | |",), "the Fields must be dot paths"),
        (("| otel | `receipt` | `step,,total` |",), "the Fields must be dot paths"),
        (("| otel | `receipt` | `step, step` |",), "the Fields name one path 2 times"),
        (("| backend | `shop GET /a` | `total` |",), "the field total must start with input,"),
        (
            ("| otel | `receipt` | `step` |", "| otel | `receipt` | `total` |"),
            "the record has an earlier Compared records row",
        ),
        (
            tuple(f"| otel | `r{n}` | `step` |" for n in range(201)),
            "the app spec has more than 200 Compared records rows",
        ),
    ],
)
def test_a_row_that_is_not_valid_stops_the_start(rows: tuple[str, ...], problem: str) -> None:
    with pytest.raises(ConfigError, match=r"APP_SPEC\.md line [0-9]+: ") as e:
        replay_records.read(spec(*rows))
    assert problem in str(e.value)


def span(turn: int | None, attributes: dict[str, Any]) -> str:
    keys = ("role", "server", "output", "error", "exit_code")
    it = {"turn": turn, "harness": "otel", "kind": "span", "name": "receipt", "input": attributes}
    it["session"] = "4bf9"
    return json.dumps({**dict.fromkeys(keys), **it}) + "\n"


def found(fields: list[str], old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    rows = [{"source": "otel", "name": "receipt", "fields": fields}]
    sides = span(1, old).encode(), span(1, new).encode()
    return [f["detail"] for f in replay_records.of_bytes(rows, "t-base", *sides)]


@pytest.mark.parametrize(
    "fields, old, new, count",
    [
        (["order.total"], {"order.total": 1}, {"order.total": 1.0}, 0),
        (["order.total"], {"order.total": 1}, {"order.total": True}, 1),
        (["order.total"], {"order.total": 1}, {"order.total": "1"}, 1),
        (["order.total"], {"order": '{"total": 0.1}'}, {"order": '{"total": 0.10}'}, 0),
        # No digit is lost: these 2 numbers are the same float.
        (
            ["order.total"],
            {"order": '{"total": 0.1}'},
            {"order": '{"total": 0.10000000000000000001}'},
            1,
        ),
        (["lines"], {"lines": [1, {"a": None}]}, {"lines": [1, {"a": None}]}, 0),
        (["lines"], {"lines": [1, {"a": None}]}, {"lines": [1, {"a": 0}]}, 1),
        (["lines.1"], {"lines": [1, 2]}, {"lines": [1]}, 1),
        # A null is a value. A field that is not there is not a value.
        (["note"], {"note": None}, {"note": None}, 0),
        (["note"], {"note": None}, {}, 1),
        (["input.step"], {"step": "a"}, {"step": "b"}, 1),
        (["step"], {"step": "a", "note": "x"}, {"step": "a", "note": "y"}, 0),
    ],
)
def test_the_compare_of_a_field(
    fields: list[str], old: dict[str, Any], new: dict[str, Any], count: int
) -> None:
    assert len(found(fields, old, new)) == count


def test_a_field_of_one_item_only_is_shown_as_no_value() -> None:
    assert found(["note"], {"note": "gift"}, {}) == [
        'receipt (otel): item 1: note: "gift" in the base test t-base, no value in this test'
    ]
    long = found(["note"], {"note": "a" * 500}, {"note": "b"})[0]
    assert '"' + "a" * 199 + "... in the base test" in long


@pytest.mark.parametrize("data", [None, b"{}\n", b"[1]\n", b"\xff\n", b"{\n"])
def test_a_trace_that_cannot_be_read_gives_a_finding(data: bytes | None) -> None:
    rows = [{"source": "otel", "name": "receipt", "fields": ["step"]}]
    good = span(1, {"step": "a"}).encode()
    for sides in ((data, good), (good, data)):
        out = replay_records.of_bytes(rows, "t-base", *sides)
        assert [(f["check"], f["turn"]) for f in out] == [("replay_record_changed", None)]
        assert "cannot be compared" in out[0]["detail"]


@pytest.mark.parametrize(
    "key, value",
    [
        ("turn", []),
        ("turn", "1"),
        ("turn", True),
        ("turn", 1.5),
        ("harness", []),
        ("session", None),
        ("kind", {}),
        ("role", 1),
        ("server", {}),
        ("name", []),
        ("output", {}),
        ("error", 1),
        ("exit_code", "0"),
    ],
)
def test_an_item_with_a_field_of_another_type_gives_a_finding(key: str, value: Any) -> None:
    rows = [{"source": "otel", "name": "receipt", "fields": ["step"]}]
    good = span(1, {"step": "a"})
    bad = good + json.dumps({**json.loads(good), key: value}) + "\n"
    for sides, name in (((bad, good), "the base test t-base"), ((good, bad), "this test")):
        out = replay_records.of_bytes(rows, "t-base", *(side.encode() for side in sides))
        text = f"the records of {name} cannot be compared: trace.jsonl line 2 is not a trace item"
        assert out == [{"check": "replay_record_changed", "turn": None, "detail": text}]


def test_a_manifest_with_no_key_has_no_rows_and_null_is_not_valid() -> None:
    assert replay_records.of_manifest({}) == []
    assert replay_records.of_manifest({"compared_records": None}) is None
    assert replay_records.of_bytes([], "t-base", None, None) == []
