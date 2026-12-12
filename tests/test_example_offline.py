"""The example of an agent whose model and content reads run in one process
(examples/toy-shop-offline/, ADR 0004, #808). One script and one answer key test each build. The
tests assert the results of the default config, also the false findings, and the results with
the tool spans of the app as citation evidence (#819). They need no model and no login."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any

import pytest

from nookku import bridge, contract
from nookku.cli import main

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "toy-shop-offline"
CHECKS = ("citation_not_read", "citation_out_of_scope", "citation_missing", "answer_key_mismatch")

pytestmark = [
    pytest.mark.real_discovery,
    pytest.mark.skipif(not EXAMPLE.exists(), reason="the sdist has no examples folder"),
]

# The seeded faults of the model. Each one changes the answer to the question about Pune.
FAULT = """

_correct = complete


def complete(messages):
    if "Pune" not in messages[0]["content"]:
        return _correct(messages)
    reply = {"kind": "answer", "answer": "We ship to Chennai and Pune.", "source": SOURCE}
    return {"role": "assistant", "content": json.dumps(reply)}
"""
# The correct reply, but the model asks for no article, so the agent reads none.
NOT_READ = "articles/shipping#cities"
NO_SOURCE = ""
OUT_OF_SCOPE = "blog/shipping"


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    """A copy of the example, with its config and its SQLite file."""
    root = tmp_path / "shop"
    shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns("__pycache__", "*.db"))
    (root / ".nookku").mkdir()
    shutil.copy(root / "config.json", root / ".nookku" / "config.json")
    subprocess.run([sys.executable, "articles.py"], cwd=root, check=True)
    return root


def seed(root: Path, source: str) -> None:
    model = root / "toy_model.py"
    model.write_text(model.read_text(encoding="utf-8") + FAULT.replace("SOURCE", repr(source)))


@contextmanager
def services(root: Path) -> Iterator[int]:
    """The port of the 2 toy services of the hosted build."""
    code = "import services; s = services.Services(0); print(s.server_port, flush=True)"
    argv = [sys.executable, "-c", f"{code}; s.serve_forever()"]
    with subprocess.Popen(argv, cwd=root, stdout=subprocess.PIPE, text=True) as server:
        try:
            assert server.stdout is not None
            yield int(server.stdout.readline())
        finally:
            server.kill()


def command(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    capsys.readouterr()
    code = main([*argv])
    out = capsys.readouterr()
    return code, out.out + out.err


def app_evidence(root: Path) -> None:
    """Set the config key citation_evidence to `app` (SPEC.md section 8.6)."""
    path = root / ".nookku" / "config.json"
    config = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**config, "citation_evidence": "app"}), encoding="utf-8")


def run(
    root: Path, build: str, capsys: pytest.CaptureFixture[str], shown: list[str] | None = None
) -> tuple[int, Path]:
    """The exit code of `nookku run --verdict` for a build, and the test folder. `shown` gets
    the output of the command."""
    with services(root) if build == "hosted" else nullcontext(0) as port:
        answer = (root / "egress" / f"{build}.json").read_text(encoding="utf-8")
        egress = root / "egress.json"
        egress.write_text(answer.replace(":9320", f":{port}"), encoding="utf-8")
        code, text = command(capsys, "register", "--root", str(root), "--file", str(egress))
        assert code == 0, text
        script = ["--script", str(root / "script.jsonl"), "--entry", build]
        code, text = command(
            capsys, "run", *script, "--root", str(root), "--verdict", "--no-evaluate"
        )
    folder = bridge.latest_test(root)
    assert folder is not None, text
    if shown is not None:
        shown.append(text)
    return code, folder


def load(folder: Path, name: str) -> Any:
    return json.loads((folder / name).read_text(encoding="utf-8"))


def rows(folder: Path, name: str) -> list[dict[str, Any]]:
    return [json.loads(x) for x in (folder / name).read_text(encoding="utf-8").split("\n") if x]


def replies(folder: Path) -> list[Any]:
    return [json.loads(r["reply"]) for r in rows(folder, "tap.jsonl") if r["type"] == "exchange"]


REPLIES = [
    {
        "kind": "answer",
        "answer": "Send a photo in 14 days. We send a new item for free.",
        "source": "articles/returns#damaged",
    },
    {
        "kind": "answer",
        "answer": "We ship to Chennai and Pune.",
        "source": "articles/shipping#cities",
    },
    {
        "kind": "answer",
        "answer": "Delivery takes 3 to 5 days.",
        "source": "articles/shipping#time",
    },
    {"kind": "handoff", "answer": "A person of the shop will answer this question."},
]


@pytest.mark.parametrize(
    "build, not_read",
    # A read in the process of the app gives no tool result, so each correct citation of the
    # builds offline and offline-spans gives a false finding.
    [("hosted", 0), ("offline", 3), ("offline-spans", 3), ("offline-mcp", 0)],
)
def test_each_build_gives_the_same_replies_and_only_citation_not_read_differs(
    shop: Path, build: str, not_read: int, capsys: pytest.CaptureFixture[str]
) -> None:
    code, folder = run(shop, build, capsys)
    assert replies(folder) == REPLIES
    counts = load(folder, "findings.json")["counts"]
    assert {c: n for c, n in counts.items() if n} == (
        {"citation_not_read": not_read} if not_read else {}
    )
    assert [a["result"] for a in load(folder, "findings.json")["answers"]] == ["match"] * 3
    assert code == (1 if not_read else 0)
    # The default config has no evidence of the app: no list, and no key in the verdict.
    assert "citations" not in load(folder, "findings.json")
    assert "citation_evidence" not in load(folder, "verdict.json")
    assert "citation_evidence" not in load(folder, "manifest.json")["trace"]


def test_the_tool_spans_resolve_each_citation_with_app_evidence(
    shop: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app_evidence(shop)
    shown: list[str] = []
    code, folder = run(shop, "offline-spans", capsys, shown)
    assert replies(folder) == REPLIES
    findings = load(folder, "findings.json")
    assert not any(findings["counts"].values())
    assert findings["citations"] == [
        {
            "turn": turn,
            "locator": REPLIES[turn - 1]["source"],
            "evidence": "app",
            # Each turn has 2 spans: the tool span, then the database span.
            "source": {"file": "otel.jsonl", "line": 2 * turn - 1},
            "name": "find_article",
        }
        for turn in (1, 2, 3)
    ]
    assert "citation_not_read" not in findings["no_source"]
    assert load(folder, "manifest.json")["trace"]["citation_evidence"] == "app"
    verdict = load(folder, "verdict.json")
    assert verdict["verdict"] == "pass" and verdict["limits"]["citation_not_read"] == 0
    assert verdict["citation_evidence"] == {"app_only": 3}
    assert code == 0
    assert "Citation evidence: 3 locators have only app evidence." in shown[0]


@pytest.mark.parametrize(
    "build, expected, evidence",
    [
        # The model asks for no article in turn 2, so the agent sends no tool span there.
        ("offline-spans", (1, 0, 0, 0), ["app", None, "app"]),
        # A build with no span gets nothing from the key: each citation still gives a finding.
        ("offline", (3, 0, 0, 0), [None, None, None]),
        # A record resolves each read of this build, so no locator has only app evidence.
        ("offline-mcp", (1, 0, 0, 0), ["record", None, "record"]),
    ],
)
def test_app_evidence_finds_the_citation_that_the_agent_did_not_read(
    shop: Path,
    build: str,
    expected: tuple[int, ...],
    evidence: list[str | None],
    capsys: pytest.CaptureFixture[str],
) -> None:
    app_evidence(shop)
    seed(shop, NOT_READ)
    code, folder = run(shop, build, capsys)
    findings = load(folder, "findings.json")
    assert tuple(findings["counts"][c] for c in CHECKS) == expected
    assert [r["evidence"] for r in findings["citations"]] == evidence
    found = [f for f in findings["findings"] if f["check"] == "citation_not_read"]
    assert (2, f'"{NOT_READ}": no tool result and no tool span of this turn contains it') in [
        (f["turn"], f["detail"]) for f in found
    ]
    verdict = load(folder, "verdict.json")
    assert verdict["verdict"] == "fail" and code == 1
    assert verdict["citation_evidence"] == {"app_only": evidence.count("app")}


@pytest.mark.parametrize(
    "build, source, expected",
    [
        ("hosted", NOT_READ, (1, 0, 0, 0)),
        ("offline-mcp", NOT_READ, (1, 0, 0, 0)),
        # The count of the correct agent is also 3: the check cannot tell the 2 agents apart.
        ("offline", NOT_READ, (3, 0, 0, 0)),
        ("offline-spans", NOT_READ, (3, 0, 0, 0)),
        ("hosted", NO_SOURCE, (0, 0, 1, 1)),
        ("offline", NO_SOURCE, (2, 0, 1, 1)),
        ("hosted", OUT_OF_SCOPE, (1, 1, 0, 1)),
        ("offline", OUT_OF_SCOPE, (3, 1, 0, 1)),
    ],
)
def test_the_checks_of_the_reply_find_a_seeded_fault_in_each_build(
    shop: Path,
    build: str,
    source: str,
    expected: tuple[int, ...],
    capsys: pytest.CaptureFixture[str],
) -> None:
    seed(shop, source)
    code, folder = run(shop, build, capsys)
    counts = load(folder, "findings.json")["counts"]
    assert tuple(counts[c] for c in CHECKS) == expected
    assert code == 1


def test_a_span_holds_the_result_but_gives_no_output(
    shop: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, folder = run(shop, "offline-spans", capsys)
    items = rows(folder, "trace.jsonl")
    assert [(i["turn"], i["kind"], i["name"]) for i in items] == [
        (turn, kind, name)
        for turn in (1, 2, 3)
        for kind, name in (
            ("span", "execute_tool find_article"),
            ("span", "SELECT"),
            ("query", "SELECT"),
        )
    ]
    assert "articles/returns#damaged" in items[0]["input"]["gen_ai.tool.call.result"]
    assert [i["output"] for i in items] == [None] * 9


@pytest.mark.parametrize("build, found", [("hosted", 1), ("offline", 0)])
def test_the_model_reply_check_passes_silently_with_no_model_record(
    shop: Path, build: str, found: int, capsys: pytest.CaptureFixture[str]
) -> None:
    # The seeded fault: the agent changes the text of the model before it sends the reply.
    agent = shop / "agent.py"
    text = agent.read_text(encoding="utf-8")
    old = 'return str(answer["content"])'
    assert old in text
    agent.write_text(text.replace(old, f'{old}.replace("3 to 5", "1 to 2")'), encoding="utf-8")
    _, folder = run(shop, build, capsys)
    assert "1 to 2 days" in replies(folder)[2]["answer"]
    findings = load(folder, "findings.json")
    assert findings["counts"]["reply_not_from_model"] == found
    # The files that say it: findings.json has no record of a proxy, and performance.json gives the
    # reason why the model calls are not known.
    records = [k for k in ("backend", "model_api", "mcp", "database") if findings[k] is not None]
    assert records == (["backend", "model_api"] if build == "hosted" else [])
    # The list names each check that had no source to read (SPEC.md section 8.6).
    silent = ("reply_not_from_model", "citation_not_read", "tool_error", "model_api_error")
    assert [c in findings["no_source"] for c in silent] == [build == "offline"] * 4
    assert "turn_without_model" in findings["no_source"]
    unknown = "the test has no model session and no model_api.jsonl"
    assert load(folder, "performance.json")["unknown"] == (unknown if build == "offline" else None)


def test_a_recorded_replay_plays_nothing_for_an_agent_in_one_process(
    shop: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, base = run(shop, "offline", capsys)
    script = ["replay", str(shop / "script.jsonl"), "--root", str(shop), "--recorded"]
    _, text = command(capsys, *script, "--base", base.name, "--entry", "offline")
    folder = bridge.latest_test(shop)
    assert folder is not None and folder != base, text
    assert sorted(load(folder, "manifest.json")["replay"]["files"]) == ["relay.jsonl", "tap.jsonl"]
    counts = load(folder, "findings.json")["counts"]
    assert (counts["replay_changed"], counts["replay_miss"]) == (0, 0)


def test_a_recorded_replay_refuses_the_stdio_mcp_build(
    shop: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, base = run(shop, "offline-mcp", capsys)
    script = ["replay", str(shop / "script.jsonl"), "--root", str(shop), "--recorded"]
    code, text = command(capsys, *script, "--base", base.name, "--entry", "offline-mcp")
    assert code != 0 and "articles" in text
    assert bridge.latest_test(shop) == base


# An audit hook that stops the process at the first socket or the first child process.
GUARD = """
import os, runpy, sys
def stop(event, args):
    if event.startswith(("socket.", "subprocess.", "os.fork", "os.posix_spawn", "os.exec")):
        os.write(2, event.encode())
        os._exit(9)
sys.addaudithook(stop)
sys.path.insert(0, "")
sys.argv = ["agent.py", sys.argv[1]]
runpy.run_path("agent.py", run_name="__main__")
"""


@pytest.mark.parametrize("build, stopped", [("offline", False), ("hosted", True)])
def test_the_offline_build_opens_no_socket_and_starts_no_process(
    shop: Path, build: str, stopped: bool
) -> None:
    said = [json.loads(x)["said"] for x in (shop / "script.jsonl").open(encoding="utf-8")]
    lines = [contract.request(f"m-{n}", "t-1", text, []) for n, text in enumerate(said)]
    p = subprocess.run(
        [sys.executable, "-c", GUARD, build],
        input=b"\n".join(lines) + b"\n",
        capture_output=True,
        cwd=shop,
        env={"OPENAI_BASE_URL": "http://127.0.0.1:9", "ARTICLES_URL": "http://127.0.0.1:9"},
        timeout=60,
    )
    assert (p.returncode == 9) == stopped, p.stderr
    if not stopped:
        out = [contract.parse_reply(x, f"m-{n}") for n, x in enumerate(p.stdout.splitlines())]
        assert [json.loads(reply or "") for reply, _ in out] == REPLIES
