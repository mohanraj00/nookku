"""The example of the retrieval check (examples/toy-shop-search/, docs/how-to/
check-the-retrieval.md, #807): 2 builds of a toy shop agent with one script and one answer
key. The search call is a tool of a stdio MCP server, so the test reads a real record of the
MCP proxy. The tests need no model and no login."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from nookku import bridge, gate
from nookku.cli import main

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "toy-shop-search"
SUBJECT = "sha256:ab12cd34"
SEARCH = "mcp__articles__search_articles (mcp)"

pytestmark = [
    pytest.mark.real_discovery,
    pytest.mark.skipif(not EXAMPLE.exists(), reason="the sdist has no examples folder"),
]


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    """A copy of the example, with its config."""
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


def run(root: Path, build: str, capsys: pytest.CaptureFixture[str]) -> tuple[int, Path]:
    """The exit code of `nookku run --verdict` for a build, and the test folder."""
    register(root, capsys)
    script = ["--script", str(root / "script.jsonl"), "--entry", build]
    code, text = command(capsys, "run", *script, "--root", str(root), "--verdict", "--no-evaluate")
    folder = bridge.latest_test(root)
    assert folder is not None, text
    return code, folder


def load(folder: Path, name: str) -> Any:
    return json.loads((folder / name).read_text(encoding="utf-8"))


def row(turn: int, question: str, expected: int, least: int, found: int, *missing: str) -> dict:
    return {
        "turn": turn,
        "question": question,
        "k": 3,
        "expected": expected,
        "least": least,
        "calls": 1,
        "found": found,
        "missing": list(missing),
        "reason": None,
        "result": "pass" if found >= least else "fail",
    }


BOX, PUNE, TEAPOT = (
    "Can I return an opened box?",
    "Do you ship to Pune?",
    "How long is the warranty of a teapot?",
)
# The retrieval rows of each build. The recall at 3 is 5 of 5 for the build `hosted`, and 3 of
# 5 for the build `offline`.
ROWS = {
    "hosted": [row(1, BOX, 2, 2, 2), row(2, PUNE, 1, 1, 1), row(3, TEAPOT, 2, 1, 2)],
    "offline": [
        row(1, BOX, 2, 2, 1, "returns-5"),
        row(2, PUNE, 1, 1, 1),
        row(3, TEAPOT, 2, 1, 1, "warranty-3"),
    ],
}
MISS = (
    f'"{BOX}": 1 of 2 expected items in the first 3 results of {SEARCH}, and the key needs 2. '
    'Not found: ["returns-5"]'
)


@pytest.mark.parametrize("build, code", [("hosted", 0), ("offline", 1)])
def test_each_build_gets_its_retrieval_rows_from_the_record_of_the_mcp_proxy(
    shop: Path, build: str, code: int, capsys: pytest.CaptureFixture[str]
) -> None:
    got, folder = run(shop, build, capsys)
    report = load(folder, "findings.json")
    assert report["retrieval"] == ROWS[build]
    assert load(folder, "manifest.json")["retrieval"] == {
        "search": "mcp__articles__search_articles",
        "source": "mcp",
        "results": "output.hits",
        "id": "id",
    }
    found = [(f["turn"], f["detail"]) for f in report["findings"]]
    assert found == ([] if build == "hosted" else [(1, MISS)])
    assert {c: n for c, n in report["counts"].items() if n} == (
        {} if build == "hosted" else {"retrieval_miss": 1}
    )
    # Only the question about Pune has an answer, so only that turn has an answers row.
    assert [(a["turn"], a["result"]) for a in report["answers"]] == [(2, "match")]
    recall = (
        sum(r["found"] for r in report["retrieval"]),
        sum(r["expected"] for r in report["retrieval"]),
    )
    assert recall == ((5, 5) if build == "hosted" else (3, 5))
    assert got == code


def test_the_gate_fails_for_the_offline_build_and_the_verify_computes_the_same_result(
    shop: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    register(shop, capsys)
    argv = ["gate", "run", str(shop / "gate.json"), "--subject", SUBJECT, "--root", str(shop)]
    capsys.readouterr()
    code = main([*argv, "--json"])
    out = json.loads(capsys.readouterr().out)
    assert code == 1, out
    result = out["result"]
    assert [(t["name"], t["verdict"]) for t in result["tests"]] == [
        ("hosted", "pass"),
        ("offline", "fail"),
    ]
    limits = {c["check"]: c["text"] for c in result["tests"][1]["checks"]}["limits"]
    assert limits == "retrieval_miss: 1, the limit is 0."
    total = result["totals"][0]
    assert (total["check"], total["count"], total["verdict"]) == ("retrieval_miss", 1, "fail")
    folder = shop / ".nookku" / "gates" / out["gate"]
    again, problem = gate.verify(folder)
    assert problem is None and again == result
    # The seal covers findings.json, so a changed count of a test breaks the verify.
    test = shop / ".nookku" / "tests" / result["tests"][1]["test"]
    report = load(test, "findings.json")
    report["counts"]["retrieval_miss"] = 0
    (test / "findings.json").write_text(json.dumps(report), encoding="utf-8")
    changed, problem = gate.verify(folder)
    assert changed is None and problem is not None
    assert "Seal: BROKEN. changed: findings.json." in problem


def test_a_key_with_a_retrieval_rule_and_no_retrieval_row_does_not_start(
    shop: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    spec = shop / "APP_SPEC.md"
    text = spec.read_text(encoding="utf-8")
    start, end = text.index("## Retrieval"), text.index("## Verdict")
    spec.write_text(text[:start] + text[end:], encoding="utf-8")
    register(shop, capsys)
    code, out = command(
        capsys, "run", "--script", str(shop / "script.jsonl"), "--root", str(shop), "--verdict"
    )
    assert code == 1
    assert "'keys/answers.json' has a retrieval rule, and the app spec has no Retrieval row" in out
    assert bridge.latest_test(shop) is None
