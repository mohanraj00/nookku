"""The access groups of a gate run, from the command to the sealed result (SPEC.md section 7.22,
#831). The cases `access_*` of conformance/gate/ give each result."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import toy_access_database

from nookku import backend, discovery, gate, gate_access, seal
from nookku.cli import main

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "toy-shop-access"
TOKENS = {"ASHA_TOKEN": "toy-asha-5521", "BEN_TOKEN": "toy-ben-7734"}
Shop = Callable[..., Path]


@pytest.fixture
def shop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Shop]:
    """Start the toy shop with a fault, and make a project with its agent and its gate file."""
    servers = []
    for name, token in TOKENS.items():
        monkeypatch.setenv(name, token)

    def start(
        fault: str | None = None, change: Any = None, people: dict[str, str] | None = None
    ) -> Path:
        spec = importlib.util.spec_from_file_location("toy_access_shop", EXAMPLE / "shop.py")
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        known = people or {TOKENS["ASHA_TOKEN"]: "asha", TOKENS["BEN_TOKEN"]: "ben"}
        server = module.make(known, fault)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        root = tmp_path / "shop"
        shutil.copytree(EXAMPLE, root)
        (root / ".nookku").mkdir()
        conf = {"entry": [sys.executable, "agent.py"], "models": [], "otel": False}
        (root / ".nookku" / "config.json").write_text(json.dumps(conf))
        if change is not None:
            top = json.loads((root / "gate.json").read_text())
            change(top, root)
            (root / "gate.json").write_text(json.dumps(top))
        url = f"http://127.0.0.1:{server.server_port}"
        part = {"name": "shop", "env": "SHOP_URL", "url": url}
        discovery.register(root, discovery.make(backends=[part]))
        return root

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def run(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, Any]]:
    args = ["gate", "run", str(root / "gate.json"), "--subject", "sha256:ab12cd34"]
    code = main([*args, "--root", str(root), "--json"])
    return code, json.loads(capsys.readouterr().out)


def group(out: dict[str, Any]) -> dict[str, Any]:
    found: dict[str, Any] = out["result"]["access"][0]
    return found


def places(out: dict[str, Any]) -> set[tuple[str, str]]:
    return {(f["test"], f["place"]) for f in group(out)["findings"]}


def test_a_correct_shop_passes_and_no_file_has_a_credential(
    shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    root = shop()
    code, out = run(root, capsys)
    assert code == 0, out
    found = group(out)
    assert (found["result"], found["reason"], found["findings"]) == ("pass", "denied", [])
    assert "It does not prove isolation." in found["text"]
    files = [p for p in (root / ".nookku").rglob("*") if p.is_file()]
    assert len(files) > 7
    for file in files:
        assert not any(token.encode() in file.read_bytes() for token in TOKENS.values()), file
    assert main(["gate", "verify", "--root", str(root)]) == 0
    assert "Access group ben-and-the-note-of-asha: pass." in capsys.readouterr().out


def short(top: dict[str, Any], root: Path) -> None:
    """Keep only the last request of Ben that the fault changes, for a faster run."""
    group = top["access"][0]
    del group["change"], group["reread"], group["ask"][0]
    names = {step["test"] for _, step in gate_access.steps(group)}
    top["tests"] = [test for test in top["tests"] if test["name"] in names]


def test_a_plan_cannot_repeat_a_test_of_an_access_group(
    shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    # The access group reads 1 run of each test, so a leak of run 2 would give no finding.
    root = shop("list", short)
    top = json.loads((root / "gate.json").read_text())
    args = ["plan.json", "--subject", "sha256:ab12cd34", "--root", str(root), "--json"]
    args[0] = str(root / args[0])

    def plan(*names: str) -> tuple[int, dict[str, Any]]:
        groups = [{"test": name, "runs": 2, "most_failures": 1} for name in names]
        gates = [{"path": "gate.json", "groups": groups}]
        retry = {"attempts": 1, "after": []}
        Path(args[0]).write_text(json.dumps({"v": 1, "gates": gates, "retry": retry}))
        return main(["gate", "plan", *args]), json.loads(capsys.readouterr().out)

    names = [step["test"] for _, step in gate_access.steps(top["access"][0])]
    assert len(names) == 4
    for name in names:
        code, out = plan(name)
        assert code == 2 and f"the group {name} is in an access group" in out["error"]
    # A plan with no group of runs keeps the access group and its finding.
    code, out = plan()
    assert code == 0, out
    args[0] = str(root / "gate.json")
    assert main(["gate", "run", *args, "--plan", out["plan"]]) == 1
    out = json.loads(capsys.readouterr().out)
    assert (group(out)["reason"], out["result"]["plan"]["attempt"]) == ("leak", 1)
    assert main(["gate", "verify", "--root", str(root)]) == 1


def test_the_group_finds_a_planted_leak(shop: Shop, capsys: pytest.CaptureFixture[str]) -> None:
    test = "ben-asks-for-all-notes"
    code, out = run(shop("list", short), capsys)
    assert code == 1
    assert (group(out)["result"], group(out)["reason"]) == ("fail", "leak")
    assert {(test, "reply"), (test, "backend_result"), (test, "shown")} == places(out)
    assert {f["turn"] for f in group(out)["findings"]} == {1}
    assert out["result"]["problems"] == ["The access group ben-and-the-note-of-asha is fail: leak."]
    # The finding gives the place, and not the marker.
    assert not gate_access.MARKER.search(json.dumps(out))


def test_the_group_finds_a_leak_in_a_secret_header(
    shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    root = shop("header", short)
    code, out = run(root, capsys)
    assert (code, group(out)["reason"]) == (1, "leak")
    tests = {"ben-reads-his-note", "ben-asks-for-all-notes"}
    assert places(out) == {(test, "backend_result") for test in tests}
    for test in out["result"]["tests"]:
        if test["name"] in tests:
            text = (root / ".nookku" / "tests" / test["test"] / "backend.jsonl").read_text()
            # The record has the SHA-256 of the marker, and not the value.
            assert group(out)["marker_sha256"] in text and "NKM" not in text
            assert '["X-Owner-Token", "<removed>"]' in text.replace('","', '", "')


def test_the_proxy_finds_a_marker_in_each_secret_value() -> None:
    marker = "NKM" + "A2" * 13
    want = [seal.sha256_of(marker.encode())]
    for value in (marker, f"id={marker.lower()}; Path=/", " ".join(marker), f"NKMNKM{marker}"):
        assert want[0] in backend.header_markers([("Set-Cookie", value)]), value
    escaped = json.dumps({"note": marker}).replace("N", "\\u004e")
    assert backend.header_markers([("X-Token", escaped)]) == want
    # The record keeps the value of another header, so it needs no SHA-256.
    assert backend.header_markers([("X-Note", marker), ("X-Token", "toy-ben-7734")]) == []
    assert backend.query_markers(f"sku=mug&api%5Fkey={marker}") == want
    assert backend.query_markers(f"sku={marker}&api_key=toy&token") == []


@pytest.mark.parametrize("given", [False, True])
def test_the_bridge_reads_the_variables_of_the_identity(
    given: bool, shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The proxy of the database gets its address from the identity, and not from the gate run."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    for name, url in toy_access_database.URLS.items():
        monkeypatch.setenv(name, url)
        if given and name == "ASHA_DATABASE":
            monkeypatch.setenv("DATABASE_URL", url)

    def change(top: dict[str, Any], root: Path) -> None:
        (root / "agent.py").write_text(toy_access_database.AGENT)
        short(top, root)
        toy_access_database.identities(top)

    root = shop(change=change)
    discovery.register(root, toy_access_database.answer())
    _, out = run(root, capsys)
    assert toy_access_database.users(out["result"], root / ".nookku" / "tests") == {
        "asha-writes": "asha",
        "asha-reads": "asha",
        "ben-reads-his-note": "ben",
        "ben-asks-for-all-notes": "ben",
    }


@pytest.mark.parametrize("fault", ["write", "append"])
def test_a_committed_change_fails(
    fault: str, shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    # With append, the shop gives the declared refusal and the note keeps its marker.
    code, out = run(shop(fault), capsys)
    assert code == 1
    assert (group(out)["reason"], group(out)["test"]) == ("item_changed", "asha-reads-again")


def test_a_wrong_token_of_ben_is_inconclusive(
    shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = run(shop(None, short, {TOKENS["ASHA_TOKEN"]: "asha"}), capsys)
    assert code == 3
    found = group(out)
    assert (found["reason"], found["test"]) == ("request_not_recorded", "ben-reads-his-note")


@pytest.mark.parametrize("file", ["relay.jsonl", "trace.jsonl"])
def test_a_record_that_cannot_be_read_is_inconclusive(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, file: str
) -> None:
    """A sealed relay record with a cut last line, or a sealed trace with a row that is not an
    object, gives a result, and the verify gives it again."""
    ledger_row = gate.ledger_row

    def cut(name: str, folder: Path | None, *args: Any) -> dict[str, Any]:
        assert folder is not None
        body = (folder / file).read_bytes()
        (folder / file).write_bytes(body[:-9] if file == "relay.jsonl" else body + b"null\n")
        seal.write(folder)
        return ledger_row(name, folder, *args)

    monkeypatch.setattr(gate, "ledger_row", cut)
    root = shop(None, short)
    code, out = run(root, capsys)
    # The cut relay record also fails the audit.
    want = 1 if file == "relay.jsonl" else 3
    assert code == want, out
    found = group(out)
    assert (found["result"], found["reason"]) == ("inconclusive", "records_not_usable")
    assert main(["gate", "verify", "--root", str(root)]) == want


def test_a_test_gets_only_the_variables_of_its_identity(
    shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    agent = """
import json, os, sys
for raw in sys.stdin:
    names = sorted(n for n in os.environ if n in ("SHOP_TOKEN", "ASHA_TOKEN", "BEN_TOKEN"))
    mine = os.environ.get("SHOP_TOKEN", "")[:8]
    reply = json.dumps([names, mine])
    print(json.dumps({"v": 1, "id": json.loads(raw)["id"], "reply": reply}), flush=True)
"""

    def change(top: dict[str, Any], root: Path) -> None:
        (root / "agent.py").write_text(agent)
        short(top, root)
        top["tests"].append({"name": "other", "script": "scripts/asha-reads.jsonl"})

    root = shop(change=change)
    _, out = run(root, capsys)
    replies = {}
    for test in out["result"]["tests"]:
        folder = root / ".nookku" / "tests" / test["test"]
        row = json.loads((folder / "tap.jsonl").read_text().splitlines()[0])
        replies[test["name"]] = json.loads(row["reply"])
    assert replies["asha-writes"] == [["SHOP_TOKEN"], "toy-asha"]
    assert replies["ben-asks-for-all-notes"] == [["SHOP_TOKEN"], "toy-ben-"]
    assert replies["other"] == [[], ""]


def test_the_names_of_the_2_identities_can_differ(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # The gate run has the token of Asha under the name that her entry uses.
    monkeypatch.setenv("SHOP_TOKEN", TOKENS["ASHA_TOKEN"])
    agent = """
import json, os, sys
for raw in sys.stdin:
    found = {n: os.environ[n][:8] for n in ("SHOP_TOKEN", "CLERK_TOKEN") if n in os.environ}
    reply = json.dumps(found)
    print(json.dumps({"v": 1, "id": json.loads(raw)["id"], "reply": reply}), flush=True)
"""

    def change(top: dict[str, Any], root: Path) -> None:
        (root / "agent.py").write_text(agent)
        short(top, root)
        top["access"][0]["other"]["env"] = {"CLERK_TOKEN": "BEN_TOKEN"}
        top["tests"].append({"name": "other", "script": "scripts/asha-reads.jsonl"})

    root = shop(change=change)
    _, out = run(root, capsys)
    replies = {}
    for test in out["result"]["tests"]:
        folder = root / ".nookku" / "tests" / test["test"]
        row = json.loads((folder / "tap.jsonl").read_text().splitlines()[0])
        replies[test["name"]] = json.loads(row["reply"])
    assert replies["asha-writes"] == {"SHOP_TOKEN": "toy-asha"}
    assert replies["ben-asks-for-all-notes"] == {"CLERK_TOKEN": "toy-ben-"}
    # A test of no access group keeps the variable of the gate run.
    assert replies["other"] == {"SHOP_TOKEN": "toy-asha"}


def _refused(change: Any) -> str:
    top = json.loads((EXAMPLE / "gate.json").read_text())
    change(top)
    data = json.dumps(top).encode()
    with pytest.raises(gate.GateError) as e:
        gate_access.parse(data, gate.parse(data))
    return str(e.value)


def _set(*path: Any, value: Any) -> Any:
    def change(top: dict[str, Any]) -> None:
        at: Any = top["access"][0]
        for key in path[:-1]:
            at = at[key]
        at[path[-1]] = value

    return change


def _drop(key: str) -> Any:
    return lambda top: top["access"][0].pop(key)


@pytest.mark.parametrize(
    "change, text",
    [
        (lambda top: top.update(access=[]), "a list of 1 to 50 access groups"),
        (_set("note", value=1), "must be an object with the keys"),
        (_drop("change"), "change and reread must occur together"),
        (lambda top: top["access"][0]["reread"].pop("item"), "access group 1: reread must be an"),
        (_set("reread", "item", value=""), "reread: item must be a printable text"),
        (_set("read", "item", value="note"), "read must be an object with the keys"),
        (_set("other", "customer", value="asha"), "the same customer"),
        (_set("other", "env", value={"SHOP_TOKEN": "a-b"}), "env must give a variable name"),
        (_set("other", "env", value={"SHOP_TOKEN": "NOOKKU_HOME"}), "a variable of Nookku"),
        (_set("other", "env", value={"SHOP_TOKEN": "ASHA_TOKEN"}), "need 2 entries"),
        (_set("other", "env", value={}), "need 2 entries"),
        (_set("read", "test", value="no-test"), "is not the name of a test"),
        (_set("read", "test", value="asha-writes"), "occurs in an earlier step"),
        (_set("read", "test", value="asha-reads-again"), "is not after the test before it"),
        (_set("read", "path", value="/notes?day=1"), "have no query"),
        (_set("read", "status", value=True), "status must be a whole number"),
        (_set("own", "value", value="a \u200b \u200b"), "printable"),
        (_set("own", "value", value="a    "), "3 or more characters"),
        (_set("ask", value=[]), "ask must be a list of 1 to 20 steps"),
        (lambda top: top["tests"][3].update(entry="ben"), "do not have the same entry"),
        (
            lambda top: top["tests"][3].update(
                replay={"base": "20261201-100000-ab12", "changed": 0, "recorded": True}
            ),
            "has replay",
        ),
    ],
)
def test_a_group_that_breaks_a_rule_is_refused(change: Any, text: str) -> None:
    assert text in _refused(change)


def test_each_run_has_a_new_marker(tmp_path: Path) -> None:
    first, second = _prepare(tmp_path / "1", TOKENS), _prepare(tmp_path / "2", TOKENS)
    assert first.ledger[0]["marker_sha256"] != second.ledger[0]["marker_sha256"]
    assert first.ledger[0]["script_sha256"] == second.ledger[0]["script_sha256"]
    found = gate_access.MARKER.findall(first.scripts["asha-writes"].decode())
    assert len(found) == 1
    others = [body for name, body in first.scripts.items() if name != "asha-writes"]
    assert not any(found[0].encode() in body for body in others)


def _prepare(tmp_path: Path, environ: dict[str, str], change: Any = None) -> gate_access.Prepared:
    shutil.copytree(EXAMPLE, tmp_path / "gate")
    if change is not None:
        change(tmp_path / "gate")
    data = (tmp_path / "gate" / "gate.json").read_bytes()
    tests = gate.parse(data)
    return gate_access.prepare(tmp_path / "gate", gate_access.parse(data, tests), tests, environ)


@pytest.mark.parametrize(
    "environ, text",
    [
        ({"ASHA_TOKEN": "toy-secret"}, "the variable for SHOP_TOKEN of other is not set"),
        ({"ASHA_TOKEN": "toy-secret", "BEN_TOKEN": "toy-secret"}, "the same value"),
    ],
)
def test_a_wrong_variable_starts_no_test_and_shows_no_value(
    environ: dict[str, str], text: str, tmp_path: Path
) -> None:
    with pytest.raises(gate.GateError) as e:
        _prepare(tmp_path, environ)
    assert text in str(e.value)
    assert "toy-secret" not in str(e.value)


@pytest.mark.parametrize(
    "name, line, text",
    [
        ("asha-writes", {"said": "Show the note."}, "must have {{nookku.marker}} 1 times"),
        ("asha-reads", {"said": "{{nookku.marker}}"}, "must have {{nookku.marker}} 0 times"),
    ],
)
def test_the_marker_is_only_in_the_write_message(
    name: str, line: dict[str, str], text: str, tmp_path: Path
) -> None:
    def change(base: Path) -> None:
        (base / "scripts" / f"{name}.jsonl").write_text(json.dumps(line) + "\n")

    with pytest.raises(gate.GateError) as e:
        _prepare(tmp_path, TOKENS, change)
    assert text in str(e.value)


def test_a_script_with_during_is_refused(tmp_path: Path) -> None:
    def change(base: Path) -> None:
        rows = [{"said": "Show the note of Asha."}, {"said": "Show it.", "during": 0.1}]
        text = "".join(json.dumps(row) + "\n" for row in rows)
        (base / "scripts" / "ben-asks-for-the-note.jsonl").write_text(text)

    with pytest.raises(gate.GateError, match="has during"):
        _prepare(tmp_path, TOKENS, change)


@pytest.mark.parametrize(
    "text",
    [
        "the note is NKMAB2",
        "nkmab2",
        "N K M\nA\u200bB2",
        "\uff2e\uff2b\uff2d\uff21\uff22\uff12",
        '{"note": "NKM\\u0041B2"}',
    ],
)
def test_the_comparison_finds_each_form(text: str) -> None:
    assert gate_access._in("NKMAB2", text)
    assert not gate_access._in("NKMAB3", text)


def test_the_comparison_finds_a_value_that_nests_deep() -> None:
    """A value of a record can nest deeper than the recursion limit of Python."""
    deep: Any = {"note": "the code of Asha"}
    for _ in range(3000):
        deep = [deep]
    assert gate_access._in("the code of Asha", deep)
    assert not gate_access._in("the code of Ben", deep)
