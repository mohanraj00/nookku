import fcntl
import io
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import egress_folder
import pytest
from toy_agent import ToyAgent, shop_reply

from nookku import bridge, cli, kit, state
from nookku.adapters import make
from nookku.audit import audit
from nookku.config import FILE as CONFIG_FILE
from nookku.record import (
    BlockedCall,
    RecordError,
    Turn,
    Writer,
    read_relay,
    read_rows,
    read_tap,
)
from nookku.tap import Tap, start_in_thread

ROOT = Path(__file__).resolve().parent.parent


def test_the_deny_pattern_matches_each_case_of_the_table() -> None:
    tables = json.loads((ROOT / "tests" / "tables.json").read_text("utf-8"))
    rows = tables["deny_cases"]
    assert rows
    pattern = kit.deny_pattern(tables["deny_urls"])
    assert pattern is not None
    for command, denied in rows:
        assert (command, bool(pattern.search(command))) == (command, denied)


# The prompt that ends a test and starts the evaluation, and the end with no evaluation
# (SPEC.md section 9.1).
EVALUATION_END = "To end the test and start the evaluation, type the prompt nookku end"


def test_the_start_text_names_the_prompt_that_starts_the_evaluation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cur = {"test": "t-1", "dir": egress_folder.folder(tmp_path / "t-1")}
    monkeypatch.setattr(bridge, "start", lambda root, session=None: cur)
    # A valid config with no evaluate key: the evaluation is on (#119 reads it with read_config).
    (tmp_path / kit.STATE_DIR).mkdir()
    (tmp_path / kit.STATE_DIR / "config.json").write_text("{}", "utf-8")
    text = kit.start_test(tmp_path)
    assert text.startswith("nookku: test t-1 started. Relay mode is on")
    assert f"{EVALUATION_END}. " in text
    assert text.endswith(
        f"To end the test with no evaluation, run nookku end in a shell.\n{egress_folder.NO_EGRESS}"
    )
    assert kit.is_on(tmp_path)


def test_the_start_text_does_not_name_the_evaluation_if_it_is_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cur = {"test": "t-1", "dir": egress_folder.folder(tmp_path / "t-1")}
    monkeypatch.setattr(bridge, "start", lambda root, session=None: cur)
    (tmp_path / kit.STATE_DIR).mkdir()
    (tmp_path / kit.STATE_DIR / "config.json").write_text('{"evaluate": false}', "utf-8")
    text = kit.start_test(tmp_path)
    assert text == (
        "nookku: test t-1 started. Relay mode is on: each message goes to the entry. "
        "To end the test, type the prompt nookku end, or run nookku end in a shell.\n"
        + egress_folder.NO_EGRESS
    )
    assert "evaluation" not in text
    assert kit.is_on(tmp_path)


def test_the_blocked_call_detail_keeps_300_code_points(tmp_path: Path) -> None:
    rows = json.loads((ROOT / "tests" / "tables.json").read_text("utf-8"))["detail_cases"]
    assert rows
    path = tmp_path / "relay.jsonl"
    for pad, tail, cut in rows:
        detail = kit.blocked_detail("x" * pad + tail)
        assert [pad, tail, detail] == [pad, tail, "x" * pad + cut]
        row = {"v": "0.2", "type": "blocked_call", "ts": 1.0, "harness": "claude-code"}
        row.update(tool="Bash", detail=detail)
        path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
        assert read_rows("relay", path) == [(1, row)]


TRICKY = "Hi, I want to return order #4471.  \n\nÜnïcödé € ₹\t| a | b |\n"


@pytest.fixture
def setup(tmp_path):
    agent = ToyAgent()
    tap = Tap(("127.0.0.1", 0), agent.url, tmp_path / "tap.jsonl", make("json"))
    start_in_thread(tap)
    root = tmp_path / "project"
    url = f"http://127.0.0.1:{tap.server_address[1]}/"
    kit.init(root, "codex", dict(tap_url=url, agent_url=agent.url))
    yield root, tmp_path / "tap.jsonl", agent
    tap.shutdown()
    agent.shutdown()


def prompt(text, session="s1"):
    return {"hook_event_name": "UserPromptSubmit", "prompt": text, "session_id": session}


def record(root):
    return root / ".nookku" / "relay.jsonl"


def test_init_writes_hooks_once_and_keeps_other_hooks(tmp_path):
    target = tmp_path / ".claude" / "settings.local.json"
    target.parent.mkdir()
    other = {"type": "command", "command": "echo hi"}
    target.write_text(json.dumps({"model": "x", "hooks": {"PreToolUse": [{"hooks": [other]}]}}))
    kit.init(tmp_path, "claude-code", {})
    kit.init(tmp_path, "claude-code", {})
    settings = json.loads(target.read_text())
    assert settings["model"] == "x"
    assert len(settings["hooks"]["UserPromptSubmit"]) == 1
    assert settings["hooks"]["PreToolUse"][0]["hooks"] == [other]
    assert len(settings["hooks"]["PreToolUse"]) == 2
    assert (
        "--harness claude-code" in settings["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
    )
    assert not kit.is_on(tmp_path)


@pytest.mark.parametrize("old", ["python -m nookku hook", "python -m verbatim_relay hook"])
def test_init_replaces_an_old_hook_and_keeps_the_other_hook_in_its_group(tmp_path, old):
    target = tmp_path / ".codex" / "hooks.json"
    target.parent.mkdir()
    ours = {"type": "command", "command": f"{old} --harness codex"}
    other = {"type": "command", "command": "echo hi"}
    stop = [{"hooks": [other]}]
    hooks = {"UserPromptSubmit": [{"hooks": [ours, other]}], "Stop": stop}
    target.write_text(json.dumps({"hooks": hooks}))
    kit.init(tmp_path, "codex", {})
    settings = json.loads(target.read_text())
    groups = settings["hooks"]["UserPromptSubmit"]
    assert groups[0] == {"hooks": [other]}
    assert [h["command"] for g in groups[1:] for h in g["hooks"]] == [
        kit.hook_command(tmp_path, "codex")
    ]
    assert settings["hooks"]["Stop"] == stop


@pytest.mark.parametrize("harness", ["claude-code", "codex"])
def test_remove_restores_a_file_with_other_hooks_and_keys(tmp_path, harness):
    target = kit.hook_file(tmp_path, harness)
    assert target is not None
    target.parent.mkdir()
    other = {"type": "command", "command": "echo hi"}
    before = {
        "permissions": {"allow": ["Bash(pytest:*)"]},
        "hooks": {"PreToolUse": [{"matcher": ".*", "hooks": [other]}], "Stop": []},
    }
    target.write_text(json.dumps(before))
    kit.init(tmp_path, harness, {})
    done = kit.remove(tmp_path, harness)
    assert (done.path, done.count) == (target, 2)
    assert json.loads(target.read_text()) == before
    assert (tmp_path / ".nookku" / "config.json").exists()


@pytest.mark.parametrize("harness", ["claude-code", "codex"])
@pytest.mark.parametrize("before", [None, {}, {"hooks": {}}])
def test_remove_keeps_a_file_with_no_other_key(tmp_path, harness, before):
    target = kit.hook_file(tmp_path, harness)
    assert target is not None
    if before is not None:
        target.parent.mkdir()
        target.write_text(json.dumps(before))
    kit.init(tmp_path, harness, {})
    done = kit.remove(tmp_path, harness)
    assert (done.path, done.count) == (target, 2)
    # The file stays, because a file that existed before init can be empty.
    assert json.loads(target.read_text()) == {}


def test_remove_keeps_another_hook_in_the_group_and_removes_old_hooks(tmp_path):
    target = tmp_path / ".codex" / "hooks.json"
    target.parent.mkdir()
    old = {"type": "command", "command": "python -m verbatim_relay hook --harness codex"}
    ours = {"type": "command", "command": "python -m nookku hook --harness codex"}
    other = {"type": "command", "command": "echo hi"}
    hooks = {"UserPromptSubmit": [{"hooks": [ours, other]}], "PreToolUse": [{"hooks": [old]}]}
    target.write_text(json.dumps({"hooks": hooks}))
    assert kit.remove(tmp_path, "codex").count == 2
    assert json.loads(target.read_text()) == {"hooks": {"UserPromptSubmit": [{"hooks": [other]}]}}


@pytest.mark.parametrize("text", [None, '{"hooks": {"Stop": [{"hooks": []}]}}', "{}"])
def test_remove_changes_nothing_in_a_file_with_no_hook_of_nookku(tmp_path, text):
    target = tmp_path / ".claude" / "settings.local.json"
    if text is not None:
        target.parent.mkdir()
        target.write_text(text)
    done = kit.remove(tmp_path, "claude-code")
    assert done.count == 0
    assert (target.read_text() if target.exists() else None) == text


def test_remove_keeps_the_file_if_the_write_fails(tmp_path, monkeypatch):
    kit.init(tmp_path, "codex", {})
    target = tmp_path / ".codex" / "hooks.json"
    text = target.read_text()

    def full(self, data, encoding=None):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_text", full)
    with pytest.raises(ValueError, match="cannot write"):
        kit.remove(tmp_path, "codex")
    monkeypatch.undo()
    assert target.read_text() == text
    assert not (tmp_path / ".codex" / "hooks.json.tmp").exists()


@pytest.mark.parametrize(
    "text",
    [
        "{",
        "[]",
        '{"hooks": []}',
        '{"hooks": null}',
        '{"hooks": {"Stop": {}}}',
        '{"hooks": {"Stop": ["wrong"], "PreToolUse": [{"hooks": [{"command": "nookku hook"}]}]}}',
        '{"hooks": {"PreToolUse": [{"hooks": [{"command": "nookku hook"}, "wrong"]}]}}',
    ],
)
def test_remove_changes_nothing_in_a_file_that_it_cannot_read(tmp_path, text):
    target = tmp_path / ".claude" / "settings.local.json"
    target.parent.mkdir()
    target.write_text(text)
    with pytest.raises(ValueError, match="cannot read"):
        kit.remove(tmp_path, "claude-code")
    assert target.read_text() == text


def test_relay_mode_off_does_nothing(setup):
    root, _, agent = setup
    assert kit.handle(prompt("hi"), root, "codex") is None
    assert agent.received == []


def test_relay_mode_on_relays_exact_bytes_and_blocks_the_prompt(setup):
    root, tap_rec, _ = setup
    kit.set_mode(root, True)
    answer = kit.handle(prompt(TRICKY), root, "codex")
    assert answer["decision"] == "block"
    # The block reason shows the reply byte for byte (ADR 0001: reply display).
    assert answer["reason"] == shop_reply(TRICKY)
    [turn] = read_relay(record(root))
    assert turn == Turn(1, TRICKY, shop_reply(TRICKY), True, "s1", "codex")
    row = json.loads(record(root).read_text())
    assert (row["ok"], row["session"], row["harness"]) == (True, "s1", "codex")
    assert read_tap(tap_rec)[0].input == TRICKY
    assert audit(tap_rec, record(root)).exit == 0


def test_a_held_relay_record_lock_still_blocks_the_prompt(setup, monkeypatch):
    root, _, _ = setup
    kit.set_mode(root, True)
    monkeypatch.setattr(Writer, "lock_wait", 0.2)
    path = record(root)
    # Another process holds the lock of the relay record past the wait of the writer.
    held = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    fcntl.flock(held, fcntl.LOCK_EX)
    try:
        out = io.StringIO()
        start = time.monotonic()
        assert kit.run_hook(root, "codex", io.StringIO(json.dumps(prompt("hi"))), out) == 0
        assert time.monotonic() - start < 30
    finally:
        os.close(held)
    answer = json.loads(out.getvalue())
    assert answer["decision"] == "block"
    assert "TimeoutError" in answer["reason"] and "Nothing reached the model" in answer["reason"]
    assert read_relay(path) == []


def test_an_unreachable_tap_still_blocks_and_is_recorded(tmp_path):
    kit.init(tmp_path, "codex", dict(tap_url="http://127.0.0.1:9/"))
    kit.set_mode(tmp_path, True)
    assert kit.handle(prompt("hi"), tmp_path, "codex")["decision"] == "block"
    row = json.loads(record(tmp_path).read_text())
    assert row["ok"] is False and row["shown"].startswith("nookku: cannot reach the tap")


def test_a_broken_config_blocks_in_relay_mode(tmp_path):
    kit.set_mode(tmp_path, True)
    (tmp_path / ".nookku" / "config.json").write_text('{"tap": 1}')
    assert "config is broken" in kit.handle(prompt("hi"), tmp_path, "codex")["reason"]


def test_a_prompt_with_a_lone_surrogate_is_refused_and_not_recorded(setup):
    root, tap_rec, agent = setup
    kit.set_mode(root, True)
    # The harness sends the prompt as JSON, which can escape a lone surrogate.
    event = '{"hook_event_name": "UserPromptSubmit", "prompt": "a \\ud83d\\ude00 mug \\ud83d"}'
    out = io.StringIO()
    assert kit.run_hook(root, "codex", io.StringIO(event), out) == 0
    answer = json.loads(out.getvalue())
    assert answer == {
        "decision": "block",
        "reason": "nookku: nothing was sent. "
        "The message has a lone surrogate U+D83D at character 8.",
    }
    assert agent.received == []
    assert not record(root).exists()
    assert not tap_rec.exists()


REFUSED_REPLY = "nookku: cannot read the reply: the agent reply has a lone surrogate"


def test_a_reply_with_a_lone_surrogate_is_refused_and_the_turn_is_valid(setup):
    # With no tap that follows SPEC.md, a reply can have a lone surrogate (#93).
    root, _, agent = setup
    kit.init(root, "codex", dict(tap_url=f"{agent.url}/cut"))
    kit.set_mode(root, True)
    answer = kit.handle(prompt("Is my mug shipped?"), root, "codex")
    reason = f"{REFUSED_REPLY} U+D83D at character 21."
    assert answer == {"decision": "block", "reason": reason}
    [turn] = read_relay(record(root))
    assert isinstance(turn, Turn)
    assert (turn.said, turn.shown, turn.ok) == ("Is my mug shipped?", reason, False)


def entry_test(
    root: Path, monkeypatch: pytest.MonkeyPatch, ended: float | None = None
) -> tuple[dict[str, Any], Path]:
    """A running test of an entry, in relay mode, with no bridge process."""
    folder = root / ".nookku" / "tests" / "t-1"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({"test": "t-1", "ended": ended}))
    cur = {"test": "t-1", "dir": str(folder), "tap_url": ""}
    monkeypatch.setattr(kit.state, "current", lambda root: cur)
    monkeypatch.setattr(kit, "is_on", lambda root: True)
    return cur, folder


def test_an_entry_reply_with_a_lone_surrogate_is_refused_and_the_turn_is_valid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, folder = entry_test(tmp_path, monkeypatch)
    monkeypatch.setattr(kit.state, "send", lambda cur, said: ("Your mug ships \ud83d", True))
    answer = kit._relay_test(tmp_path, "Is my mug shipped?", "codex", "s1")
    reason = f"{REFUSED_REPLY} U+D83D at character 15."
    assert answer == {"decision": "block", "reason": reason}
    [turn] = read_relay(folder / "relay.jsonl")
    assert isinstance(turn, Turn) and (turn.shown, turn.ok) == (reason, False)


def test_the_hook_relay_sends_with_the_send_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The end of a test takes this lock before it stops the tap (SPEC.md section 5).
    import fcntl

    _, folder = entry_test(tmp_path, monkeypatch)
    held = []

    def send(cur: dict[str, Any], said: str) -> tuple[str, bool]:
        fd = os.open(tmp_path / ".nookku" / "send.lock", os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            held.append(True)
        finally:
            os.close(fd)
        return "Your mug ships today.", True

    monkeypatch.setattr(kit.state, "send", send)
    answer = kit._relay_test(tmp_path, "Is my mug shipped?", "codex", None)
    assert answer == {"decision": "block", "reason": "Your mug ships today."}
    assert held == [True]
    [turn] = read_relay(folder / "relay.jsonl")
    assert isinstance(turn, Turn) and turn.ok is True


@pytest.mark.parametrize("closed_by", ["ended", "audit.json", "seal.json", "mode off"])
def test_the_hook_relay_sends_nothing_to_a_test_that_ended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, closed_by: str
) -> None:
    _, folder = entry_test(tmp_path, monkeypatch, 1.0 if closed_by == "ended" else None)
    if closed_by.endswith(".json"):
        (folder / closed_by).write_text("{}")
    if closed_by == "mode off":
        monkeypatch.setattr(kit, "is_on", lambda root: False)
    sent = []
    monkeypatch.setattr(kit.state, "send", lambda cur, said: sent.append(said) or ("Hi.", True))
    answer = kit._relay_test(tmp_path, "Is my mug shipped?", "codex", None)
    assert answer == {"decision": "block", "reason": kit.TEST_ENDED}
    assert sent == []
    assert not (folder / "relay.jsonl").exists()


def test_the_hook_relay_writes_no_row_if_the_test_ends_during_the_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, folder = entry_test(tmp_path, monkeypatch)

    def send(cur: dict[str, Any], said: str) -> tuple[str, bool]:
        (folder / "manifest.json").write_text(json.dumps({"test": "t-1", "ended": 2.0}))
        return "nookku: cannot reach the tap", False

    monkeypatch.setattr(kit.state, "send", send)
    answer = kit._relay_test(tmp_path, "Is my mug shipped?", "codex", None)
    assert answer["decision"] == "block"
    assert answer["reason"].startswith(kit.TEST_ENDED)
    assert not (folder / "relay.jsonl").exists()


def test_the_closed_rule_fails_closed(tmp_path: Path) -> None:
    folder = tmp_path / "t-1"
    folder.mkdir()
    assert state.closed(folder)  # no manifest
    (folder / "manifest.json").write_text("[1]")
    assert state.closed(folder)  # not a JSON object
    (folder / "manifest.json").write_text(json.dumps({"ended": None}))
    assert not state.closed(folder)


@pytest.mark.parametrize(
    ("shown", "ok", "out"),
    [
        ("Your mug ships today.", True, ("Your mug ships today.", True)),
        ("nookku: HTTP 502: mug \ud83d", False, ("nookku: HTTP 502: mug \\ud83d", False)),
        ("nookku: HTTP 502: mug \U0001f600", False, ("nookku: HTTP 502: mug \U0001f600", False)),
    ],
)
def test_checked_keeps_a_reply_and_escapes_an_error(shown, ok, out):
    assert kit.checked(shown, ok) == out


CONTROL_CASES = sorted((ROOT / "conformance" / "control").glob("*.json"))


@pytest.mark.parametrize("harness", ["claude-code", "codex"])
@pytest.mark.parametrize("case", CONTROL_CASES, ids=[c.stem for c in CONTROL_CASES])
def test_a_message_near_a_control_prompt_is_refused_and_not_recorded(setup, case, harness):
    root, tap_rec, agent = setup
    data = json.loads(case.read_text("utf-8"))
    if "policy_text" in data:
        (root / ".nookku" / "policy.json").write_text(data["policy_text"])
    kit.set_mode(root, True)
    answer = kit.handle(prompt(data["prompt"]), root, harness)
    assert answer["decision"] == "block"
    if data["refused"]:
        assert answer["reason"] == kit.NEAR_CONTROL_REASON
        assert agent.received == []
        assert not record(root).exists()
        assert not tap_rec.exists()
    else:
        assert answer["reason"] == shop_reply(data["prompt"])
        assert [t.said for t in read_relay(record(root))] == [data["prompt"]]


@pytest.mark.parametrize("harness", ["claude-code", "codex"])
@pytest.mark.parametrize("case", CONTROL_CASES, ids=[c.stem for c in CONTROL_CASES])
def test_a_prompt_near_a_control_prompt_is_blocked_with_relay_mode_off(setup, case, harness):
    root, tap_rec, agent = setup
    data = json.loads(case.read_text("utf-8"))
    if "policy_text" in data:
        (root / ".nookku" / "policy.json").write_text(data["policy_text"])
    kit.set_mode(root, False)
    answer = kit.handle(prompt(data["prompt"]), root, harness)
    if data["mode_off_hint"] is None:
        assert answer is None
    else:
        reason = kit.NEAR_CONTROL_OFF_REASON.format(control=data["mode_off_hint"])
        assert answer == {"decision": "block", "reason": reason}
    assert agent.received == []
    assert not record(root).exists()
    assert not tap_rec.exists()


def test_a_typo_of_nookku_end_after_the_end_names_the_prompt_to_type(setup):
    # Gate 1 of v0.5.1 (#401): after "End test" on the chat page, relay mode is off.
    root, _, _ = setup
    kit.set_mode(root, False)
    answer = kit.handle(prompt("nooku end"), root, "claude-code")
    assert answer == {
        "decision": "block",
        "reason": "nookku: did you mean the prompt nookku end? Nothing was sent to the model.",
    }
    assert kit.handle(prompt("tell me about nookku"), root, "claude-code") is None
    (root / ".nookku" / "policy.json").write_text('{"control_distance": 0}\n')
    assert kit.handle(prompt("nooku end"), root, "claude-code") is None


@pytest.mark.parametrize("on", [True, False])
def test_a_crash_blocks_only_in_relay_mode(tmp_path, on):
    kit.set_mode(tmp_path, on)
    out = io.StringIO()
    assert kit.run_hook(tmp_path, "codex", io.StringIO("not json"), out) == 0
    assert ('"decision": "block"' in out.getvalue()) is on


def test_a_bad_line_in_the_relay_record_is_an_error_and_blocks(setup):
    root, _, agent = setup
    kit.set_mode(root, True)
    kit.handle(prompt("first"), root, "codex")
    line = record(root).read_text(encoding="utf-8")
    # One byte of the said text changes, and its hash stays.
    record(root).write_text(line.replace("first", "firsT", 1), encoding="utf-8")
    with pytest.raises(RecordError, match=r"relay\.jsonl: line 1: field said_sha256"):
        kit.history(record(root), "s1")
    record(root).write_text(line + "{not json\n", encoding="utf-8")
    with pytest.raises(RecordError, match=r"relay\.jsonl: line 2: not JSON"):
        kit.history(record(root), "s1")
    out = io.StringIO()
    kit.run_hook(root, "codex", io.StringIO(json.dumps(prompt("second"))), out)
    answer = json.loads(out.getvalue())
    assert answer["decision"] == "block"
    assert "relay.jsonl: line 2: not JSON" in answer["reason"]
    assert len(agent.received) == 1
    assert kit.history(root / "no-such.jsonl", "s1") == []


@pytest.mark.parametrize(
    "tool, tool_input, denied",
    [
        ("Bash", {"command": "curl -s http://localhost:{port}/ -d x"}, True),
        ("shell", {"command": ["curl", "http://127.0.0.1:{port}"]}, True),
        ("mcp__fetch__get", {"url": "http://[::1]:{port}/"}, True),
        ("Write", {"file_path": "a.py", "content": "http://127.0.0.1:{port}/"}, False),
        ("Bash", {"command": "curl http://127.0.0.1:{port}9/"}, False),
        ("Bash", {"command": "ls"}, False),
    ],
)
def test_pre_tool_use(setup, tool, tool_input, denied):
    root, _, _ = setup
    port = kit.Config.load(root).tap_url.rsplit(":", 1)[1].strip("/")
    event = {
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": json.loads(json.dumps(tool_input).replace("{port}", port)),
    }
    answer = kit.handle(event, root, "codex")
    assert (answer is not None) is denied
    rows = read_relay(record(root)) if record(root).exists() else []
    assert rows == [BlockedCall(1, tool, rows[0].detail)] if denied else rows == []
    if denied:
        assert answer["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_a_blocked_call_with_a_lone_surrogate_is_still_denied(setup):
    root, _, _ = setup
    port = kit.Config.load(root).tap_url.rsplit(":", 1)[1].strip("/")
    event = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": f"curl http://127.0.0.1:{port}/", "note": "mug \ud83d"},
    }
    answer = kit.handle(event, root, "codex")
    assert answer is not None
    assert answer["hookSpecificOutput"]["permissionDecision"] == "deny"
    rows = read_relay(record(root))
    assert rows == [BlockedCall(1, "Bash", rows[0].detail)]
    assert "\\ud83d" in rows[0].detail


def test_the_agent_url_is_denied_too(setup):
    root, _, agent = setup
    event = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": f"curl {agent.url}/"},
    }
    assert kit.handle(event, root, "codex") is not None


def pre(tool_input, tool="Bash"):
    return {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input}


def running_test(root):
    """A running test with the entry in its manifest. The pid of this process is alive."""
    folder = root / ".nookku" / "tests" / "20261007-090000-ab12"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({"entry": ["python", "shop/entry.py"]}))
    cur = {"test": folder.name, "pid": os.getpid(), "dir": str(folder), "tap_url": ""}
    cur["pid_start"] = bridge.process_start(os.getpid())
    (root / ".nookku" / "current.json").write_text(json.dumps(cur))
    return folder


@pytest.mark.parametrize("config", ["not json", '{"tap": 1}', "[[]]"])
def test_a_broken_config_still_denies_test_files_and_the_entry(tmp_path, config):
    folder = running_test(tmp_path)
    (tmp_path / ".nookku" / "config.json").write_text(config)
    for command in ("cat .nookku/tests/x/tap.jsonl", "cd shop && python entry.py"):
        answer = kit.handle(pre({"command": command}), tmp_path, "codex")
        assert answer["hookSpecificOutput"]["permissionDecision"] == "deny"
    reason = kit.handle(pre({"command": "python entry.py"}), tmp_path, "codex")
    assert reason["hookSpecificOutput"]["permissionDecisionReason"] == kit.ENTRY_REASON
    assert kit.handle(pre({"command": "ls"}), tmp_path, "codex") is None
    assert [r.tool for r in read_relay(folder / "relay.jsonl")] == ["Bash"] * 3


@pytest.mark.parametrize(
    "bad", [{"evaluate": "no"}, {"models": "claude"}, {"otel": 0}, {"tpa_url": "x"}]
)
def test_a_wrong_value_of_another_key_keeps_the_url_deny(tmp_path, bad):
    # The one reader refuses the file (#121), but the guard keeps the URLs that it can read.
    tap, agent = "http://127.0.0.1:8811/", "http://127.0.0.1:9011/"
    (tmp_path / ".nookku").mkdir()
    config = {"tap_url": tap, "agent_url": agent, **bad}
    (tmp_path / ".nookku" / "config.json").write_text(json.dumps(config))
    for url in (tap, agent):
        answer = kit.handle(pre({"command": f"curl {url}"}), tmp_path, "codex")
        assert answer["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert kit.handle(pre({"command": "ls"}), tmp_path, "codex") is None
    assert len(read_relay(tmp_path / ".nookku" / "relay.jsonl")) == 2


@pytest.mark.parametrize("config", ["[]", "not json"])
@pytest.mark.parametrize("with_test", [False, True])
def test_a_config_that_is_not_an_object_denies_the_default_tap(tmp_path, config, with_test):
    # A broken file gives the default values, not fewer denies (#294).
    (tmp_path / ".nookku").mkdir()
    folder = running_test(tmp_path) if with_test else None
    (tmp_path / ".nookku" / "config.json").write_text(config)
    answer = kit.handle(pre({"command": "curl http://127.0.0.1:8800/"}), tmp_path, "codex")
    assert answer["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert kit.handle(pre({"command": "ls"}), tmp_path, "codex") is None
    log = folder / "relay.jsonl" if folder else tmp_path / ".nookku" / "relay.jsonl"
    assert [r.tool for r in read_relay(log)] == ["Bash"]


def test_no_config_file_does_not_deny_the_default_tap(tmp_path):
    (tmp_path / ".nookku").mkdir()
    assert kit.handle(pre({"command": "curl http://127.0.0.1:8800/"}), tmp_path, "codex") is None


def test_a_failed_deny_path_denies_with_relay_mode_off(tmp_path, monkeypatch):
    def fail(*_):
        raise RuntimeError("disk gone")

    monkeypatch.setattr(kit.state, "current", fail)
    event = json.dumps(pre({"command": "ls"}))
    out = io.StringIO()
    # With no state folder, no deny applies, so the call goes on.
    assert kit.run_hook(tmp_path, "codex", io.StringIO(event), out) == 0
    assert out.getvalue() == ""
    kit.set_mode(tmp_path, False)
    assert kit.run_hook(tmp_path, "codex", io.StringIO(event), out) == 0
    answer = json.loads(out.getvalue())["hookSpecificOutput"]
    assert answer["permissionDecision"] == "deny"
    assert "RuntimeError: disk gone" in answer["permissionDecisionReason"]


def test_openai_history_is_per_session(tmp_path):
    agent = ToyAgent()
    tap = Tap(("127.0.0.1", 0), agent.url, tmp_path / "tap.jsonl", make("openai"))
    start_in_thread(tap)
    url = f"http://127.0.0.1:{tap.server_address[1]}/v1/chat/completions"
    root = tmp_path / "p"
    kit.init(root, "codex", dict(tap_url=url, adapter="openai", openai_model="toy"))
    kit.set_mode(root, True)
    for text, session in (("first", "a"), ("second", "a"), ("other", "b")):
        kit.handle(prompt(text, session), root, "codex")
    tap.shutdown()
    agent.shutdown()
    bodies = [json.loads(r["body"]) for r in agent.received]
    assert [m["content"] for m in bodies[1]["messages"]] == ["first", shop_reply("first"), "second"]
    assert [m["content"] for m in bodies[2]["messages"]] == ["other"]
    assert bodies[0]["model"] == "toy"
    assert audit(tmp_path / "tap.jsonl", record(root)).exit == 0


@pytest.mark.parametrize("openai_stream", [True, False])
def test_openai_stream_asks_an_agent_that_streams_only_on_request(tmp_path, openai_stream):
    agent = ToyAgent(stream="on_request")
    tap = Tap(("127.0.0.1", 0), agent.url, tmp_path / "tap.jsonl", make("openai"))
    start_in_thread(tap)
    url = f"http://127.0.0.1:{tap.server_address[1]}/v1/chat/completions"
    root = tmp_path / "p"
    config = dict(tap_url=url, adapter="openai", openai_stream=openai_stream)
    kit.init(root, "codex", config)
    kit.set_mode(root, True)
    for text in (TRICKY, "second"):
        assert kit.handle(prompt(text), root, "codex")["decision"] == "block"
    tap.shutdown()
    agent.shutdown()
    bodies = [json.loads(r["body"]) for r in agent.received]
    assert [b["stream"] for b in bodies] == [openai_stream, openai_stream]
    rows = [json.loads(x) for x in (tmp_path / "tap.jsonl").read_text().split("\n") if x]
    assert ["stream" in r for r in rows if r["type"] == "exchange"] == [
        openai_stream,
        openai_stream,
    ]
    shown = [(t.ok, t.shown) for t in read_relay(record(root)) if isinstance(t, Turn)]
    assert shown == [(True, shop_reply(TRICKY)), (True, shop_reply("second"))]
    assert audit(tmp_path / "tap.jsonl", record(root)).exit == 0


def test_openai_stream_must_be_a_boolean(tmp_path):
    kit.init(tmp_path, "codex", dict(adapter="openai"))
    path = tmp_path / ".nookku" / "config.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "openai_stream": "true"}))
    with pytest.raises(ValueError, match="'openai_stream' must be true or false"):
        kit.Config.load(tmp_path)


def test_a_new_config_has_the_default_check_message(tmp_path):
    kit.init(tmp_path, "codex", {})
    conf = json.loads((tmp_path / ".nookku" / "config.json").read_text())
    assert conf["check_message"] == "Hello from nookku check. What can you help me with?"


@pytest.mark.parametrize("value", ["", "  \n", 7, None, ["hello"]])
def test_check_message_must_be_a_string_with_text(tmp_path, value):
    kit.init(tmp_path, "codex", {})
    path = tmp_path / ".nookku" / "config.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "check_message": value}))
    with pytest.raises(ValueError, match="'check_message' must be a string with text"):
        kit.Config.load(tmp_path)


def test_a_new_config_has_the_default_repeated_reply(tmp_path):
    kit.init(tmp_path, "codex", {})
    conf = json.loads((tmp_path / ".nookku" / "config.json").read_text())
    assert conf["repeated_reply"] == 2


@pytest.mark.parametrize("value", [1, -1, True, False, 2.0, "2", None, [2]])
def test_repeated_reply_must_be_0_or_a_count_of_2_or_more(tmp_path, value):
    kit.init(tmp_path, "codex", {})
    path = tmp_path / ".nookku" / "config.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "repeated_reply": value}))
    with pytest.raises(ValueError, match="'repeated_reply' must be 0 \\(off\\) or a whole number"):
        kit.Config.load(tmp_path)


@pytest.mark.parametrize("value", [0, 2, 5])
def test_repeated_reply_takes_0_and_each_count_of_2_or_more(tmp_path, value):
    kit.init(tmp_path, "codex", {"repeated_reply": value})
    assert kit.Config.load(tmp_path).repeated_reply == value


def test_a_new_config_has_the_default_model_reply_keys(tmp_path):
    kit.init(tmp_path, "codex", {})
    conf = json.loads((tmp_path / ".nookku" / "config.json").read_text())
    assert (conf["model_reply_field"], conf["model_reply_match"]) == ("", "normalized")


@pytest.mark.parametrize("value", [".reply", "output..text", "reply.", 7, None, ["reply"]])
def test_model_reply_field_must_be_empty_or_a_dot_path(tmp_path, value):
    kit.init(tmp_path, "codex", {})
    path = tmp_path / ".nookku" / "config.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "model_reply_field": value}))
    with pytest.raises(ValueError, match="'model_reply_field' must be empty or a dot path"):
        kit.Config.load(tmp_path)


@pytest.mark.parametrize(
    ("key", "value", "error"),
    [
        ("citation_field", "a..b", "'citation_field' must be empty or a dot path"),
        ("citation_field", ["sources"], "'citation_field' must be empty or a dot path"),
        ("citation_prefix", 7, "'citation_prefix'"),
        ("citation_scope", "faq/*", "'citation_scope' must be a list of locators"),
        ("citation_scope", ["faq/*", ""], "'citation_scope' must be a list of locators"),
        ("citation_scope", [7], "'citation_scope' must be a list of locators"),
        (
            "citation_required",
            ["kind"],
            "'citation_required' must be an object of 20 dot paths or fewer",
        ),
        (
            "citation_required",
            {"kind": None},
            "'citation_required' must be an object of 20 dot paths or fewer",
        ),
        (
            "citation_required",
            {"kind": ["answer"]},
            "'citation_required' must be an object of 20 dot paths or fewer",
        ),
        (
            "citation_required",
            {"a..b": "answer"},
            "'citation_required' must be an object of 20 dot paths or fewer",
        ),
        (
            "citation_required",
            {"": "answer"},
            "'citation_required' must be an object of 20 dot paths or fewer",
        ),
        (
            "citation_required",
            {f"k{n}": 1 for n in range(21)},
            "'citation_required' must be an object of 20 dot paths or fewer",
        ),
        ("citation_required_json", "true", "'citation_required_json' must be true or false"),
        ("citation_required_json", 1, "'citation_required_json' must be true or false"),
        ("citation_required_json", None, "'citation_required_json' must be true or false"),
        # A new file has an empty citation_field.
        (
            "citation_required_json",
            True,
            "'citation_required_json' is true, but 'citation_field' is empty",
        ),
    ],
)
def test_the_citation_keys_have_a_type(tmp_path, key, value, error):
    kit.init(tmp_path, "codex", {})
    path = tmp_path / ".nookku" / "config.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), key: value}))
    with pytest.raises(ValueError, match=error):
        kit.Config.load(tmp_path)


def test_the_json_key_of_the_citations_needs_the_field(tmp_path):
    kit.init(tmp_path, "codex", {})
    path = tmp_path / ".nookku" / "config.json"
    data = {"citation_field": "sources", "citation_required_json": True}
    path.write_text(json.dumps({**json.loads(path.read_text()), **data}))
    assert kit.Config.load(tmp_path).citation_required_json is True
    # An init that empties the field is refused and keeps the file.
    before = path.read_bytes()
    with pytest.raises(ValueError, match="'citation_required_json' is true, but"):
        kit.init(tmp_path, "codex", {"citation_field": ""})
    assert path.read_bytes() == before


@pytest.mark.parametrize("value", ["Exact", "normal", "", None, True])
def test_model_reply_match_must_be_exact_normalized_or_off(tmp_path, value):
    kit.init(tmp_path, "codex", {})
    path = tmp_path / ".nookku" / "config.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "model_reply_match": value}))
    with pytest.raises(ValueError, match="'model_reply_match' must be exact, normalized or off"):
        kit.Config.load(tmp_path)


def test_check_message_must_have_no_lone_surrogate(tmp_path):
    kit.init(tmp_path, "codex", {})
    path = tmp_path / ".nookku" / "config.json"
    text = path.read_text().replace("What can you help me with?", "\\ud83d")
    path.write_text(text)
    with pytest.raises(ValueError, match=r"'check_message' has a lone surrogate U\+D83D"):
        kit.Config.load(tmp_path)


@pytest.mark.parametrize("path", ["/v1/chat/completions", "/v1/cut/chat/completions"])
def test_a_streamed_reply_is_shown_only_when_complete(tmp_path, path):
    agent = ToyAgent(stream=True)
    tap = Tap(("127.0.0.1", 0), agent.url, tmp_path / "tap.jsonl", make("openai"))
    start_in_thread(tap)
    root = tmp_path / "p"
    url = f"http://127.0.0.1:{tap.server_address[1]}{path}"
    kit.init(root, "codex", dict(tap_url=url, adapter="openai"))
    kit.set_mode(root, True)
    assert kit.handle(prompt(TRICKY), root, "codex")["decision"] == "block"
    tap.shutdown()
    agent.shutdown()
    row = json.loads(record(root).read_text())
    report = audit(tmp_path / "tap.jsonl", record(root))
    if "cut" in path:
        assert row["ok"] is False
        assert row["shown"] == (
            "nookku: cannot read the reply: the stream ended before data: [DONE]"
        )
        assert [n.kind for n in report.notes] == ["agent_error"] and report.exit == 0
    else:
        assert (row["ok"], row["shown"]) == (True, shop_reply(TRICKY))
        assert report.exit == 0 and report.notes == []


def test_view_prints_each_turn_exactly(setup):
    root, _, _ = setup
    kit.set_mode(root, True)
    kit.handle(prompt(TRICKY), root, "codex")
    out = io.StringIO()
    kit.view(record(root), follow=False, out=out)
    assert out.getvalue() == (
        f"──── tester, turn 1 ────\n{TRICKY}\n──── agent ────\n{shop_reply(TRICKY)}\n"
    )


class _StopView(Exception):
    pass


def _follow(monkeypatch, steps):
    """Run each step in place of a poll sleep of the view. After the last step, stop the view."""
    todo = list(steps)

    def sleep(_: float) -> None:
        if not todo:
            raise _StopView
        todo.pop(0)()

    monkeypatch.setattr(kit.time, "sleep", sleep)


@pytest.mark.parametrize("tests", [False, True], ids=["view", "view_tests"])
def test_the_view_shows_a_bad_line_once_and_then_follows_again(setup, monkeypatch, tests):
    root, _, _ = setup
    kit.set_mode(root, True)
    kit.handle(prompt("Refund policy?"), root, "codex")
    kit.handle(prompt("Where is order #4471?"), root, "codex")
    first, second = record(root).read_text().splitlines(keepends=True)
    if tests:
        path = root / ".nookku" / "tests" / "20261007-080000-aaaa" / "relay.jsonl"
        path.parent.mkdir(parents=True)
    else:
        path = record(root)
    path.write_text(first)
    shown_at_error = []

    def bad_line() -> None:
        with path.open("a") as f:
            f.write("not json\n")

    _follow(
        monkeypatch,
        [
            bad_line,
            lambda: shown_at_error.append(out.getvalue()),  # the record does not change
            lambda: path.write_text(first + second),
        ],
    )
    out, err = io.StringIO(), io.StringIO()
    with pytest.raises(_StopView):
        if tests:
            kit.view_tests(root, True, out, poll=0, err=err)
        else:
            kit.view(path, True, out, poll=0, err=err)
    assert err.getvalue() == (
        f"nookku: the record is invalid: {path}: line 2: not JSON (Expecting value). "
        "Do not trust this record. The view shows the next turns when the record changes "
        "and is valid.\n"
    )
    assert "turn 1" in shown_at_error[0] and "turn 2" not in shown_at_error[0]
    assert "──── tester, turn 2 ────\nWhere is order #4471?\n" in out.getvalue()


def test_the_view_follows_the_record_of_a_config_that_comes_later(setup, monkeypatch):
    """The view starts with no config. Then the tester writes a config with no entry and another
    record, and later breaks the config. The view follows the new record and shows the config
    error one time (#312)."""
    root, _, _ = setup
    kit.set_mode(root, True)
    kit.handle(prompt("Refund policy?"), root, "codex")
    config = root / ".nookku" / "config.json"
    data = json.loads(config.read_text())
    assert not data.get("entry")
    config.unlink()
    other = root / "other.jsonl"
    other.write_text(record(root).read_text())
    record(root).unlink()
    _follow(
        monkeypatch,
        [
            lambda: config.write_text(json.dumps({**data, "record": "other.jsonl"})),
            lambda: config.write_text("not json"),
            lambda: None,  # the config does not change, so the view does not show the error again
        ],
    )
    out, err = io.StringIO(), io.StringIO()
    with pytest.raises(_StopView):
        kit.view_until_entry(root, record(root), True, out, poll=0, err=err)
    assert out.getvalue() == (
        f"════ record {other} ════\n"
        f"──── tester, turn 1 ────\nRefund policy?\n──── agent ────\n"
        f"{shop_reply('Refund policy?')}\n"
    )
    assert err.getvalue().count("nookku: cannot read .nookku/config.json: ") == 1
    assert err.getvalue().endswith(". The view reads the config again when it changes.\n")


def test_the_view_without_follow_stops_at_a_bad_line(setup, capsys):
    root, _, _ = setup
    record(root).write_text("not json\n")
    with pytest.raises(RecordError, match="line 1"):
        kit.view(record(root), follow=False, out=io.StringIO())
    assert cli.main(["view", "--root", str(root), "--no-follow"]) == 2
    assert (
        capsys.readouterr().err == f"nookku: {record(root)}: line 1: not JSON (Expecting value)\n"
    )


def test_the_installed_hook_command_runs(setup):
    root, _, _ = setup
    kit.set_mode(root, True)
    command = json.loads((root / ".codex" / "hooks.json").read_text())
    line = command["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
    p = subprocess.run(
        line,
        shell=True,
        input=json.dumps(prompt(TRICKY)),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert json.loads(p.stdout) == {"decision": "block", "reason": shop_reply(TRICKY)}
    assert read_relay(record(root))[0].said == TRICKY
    assert sys.executable in line


@pytest.mark.parametrize("source", ["env", "cwd"])
def test_a_hook_with_no_root_finds_the_project(setup, monkeypatch, source):
    root, _, _ = setup
    kit.set_mode(root, True)
    event = prompt(TRICKY)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    if source == "env":
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    else:
        event["cwd"] = str(root)
    out = io.StringIO()
    assert kit.run_hook(None, "claude-code", io.StringIO(json.dumps(event)), out) == 0
    assert json.loads(out.getvalue())["reason"] == shop_reply(TRICKY)
    assert json.loads(record(root).read_text())["harness"] == "claude-code"


def test_a_codex_hook_ignores_the_project_variable_of_claude_code(setup, monkeypatch, tmp_path):
    root, _, _ = setup
    kit.set_mode(root, True)
    other = tmp_path / "claude-project"
    other.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(other))
    event = {**prompt(TRICKY), "cwd": str(root)}
    out = io.StringIO()
    assert kit.run_hook(None, "codex", io.StringIO(json.dumps(event)), out) == 0
    assert json.loads(out.getvalue())["reason"] == shop_reply(TRICKY)


@pytest.mark.parametrize(
    "args",
    [[], ["--harness"], ["--harness", "other"], ["--harness", "codex", "--x", "1"]],
)
def test_wrong_hook_arguments_exit_2(args, capsys):
    from nookku.__main__ import main

    assert main(["hook", *args]) == 2
    assert "usage: nookku hook" in capsys.readouterr().err


def test_transcript_prints_the_latest_session(setup):
    root, _, _ = setup
    kit.set_mode(root, True)
    for text, session in (("old one", "a"), (TRICKY, "b"), ("second", "b")):
        kit.handle(prompt(text, session), root, "codex")
    out = io.StringIO()
    kit.transcript(record(root), every_session=False, out=out)
    text = out.getvalue()
    assert "2 turns" in text and "old one" not in text
    assert f"──── tester, turn 1 ────\n{TRICKY}\n" in text
    out = io.StringIO()
    kit.transcript(record(root), every_session=True, out=out)
    assert "3 turns" in out.getvalue()


def test_the_model_may_run_the_transcript_command(setup):
    root, _, _ = setup
    event = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "nookku transcript"},
    }
    assert kit.handle(event, root, "codex") is None


@pytest.mark.parametrize(
    "event",
    [
        {"hook_event_name": "UserPromptSubmit", "prompt": "nookku status"},
        {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"}},
    ],
)
def test_with_no_state_folder_the_hook_gives_no_answer(tmp_path: Path, event: dict) -> None:
    # The plugin runs the hook in each project.
    out = io.StringIO()
    assert kit.run_hook(tmp_path, "claude-code", io.StringIO(json.dumps(event)), out) == 0
    assert out.getvalue() == ""
    assert not (tmp_path / kit.STATE_DIR).exists()


@pytest.mark.parametrize(
    "value, error",
    [
        (["python3"], "'entries' must be an object"),
        ({"re play": ["python3"]}, "the entry name 're play' must be"),
        ({"-x": ["python3"]}, "the entry name '-x' must be"),
        ({"replay": []}, "the entry 'replay' must be a list of strings"),
        ({"replay": "python3 replay.py"}, "the entry 'replay' must be a list of strings"),
    ],
)
def test_entries_must_name_argument_vectors(tmp_path, value, error):
    kit.init(tmp_path, "codex", {})
    path = tmp_path / ".nookku" / "config.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "entries": value}))
    with pytest.raises(ValueError, match=re.escape(error)):
        kit.Config.load(tmp_path)


def test_the_transcript_shows_a_scripted_turn_as_script():
    text = kit.render_turn(Turn(1, "Hi", "Hello", True, None, "script"), 1)
    assert text.startswith("──── script, turn 1 ────\nHi\n")
    assert kit.render_turn(Turn(1, "Hi", "Hello", True), 1).startswith("──── tester, turn 1")


@pytest.mark.parametrize("tests", [False, True], ids=["view", "view_tests"])
def test_the_view_shows_a_new_turn_after_the_record_gets_shorter(setup, monkeypatch, tests):
    """A person removes a line of the record during follow mode (#113). The record then has as
    many turns as the view showed, with a new turn at the end. The view must show the new turn."""
    root, _, _ = setup
    kit.set_mode(root, True)
    for text in ("Refund policy?", "Where is order #4471?", "Do you sell tea?"):
        kit.handle(prompt(text), root, "codex")
    first, second, third = record(root).read_text().splitlines(keepends=True)
    if tests:
        path = root / ".nookku" / "tests" / "20261007-080000-aaaa" / "relay.jsonl"
        path.parent.mkdir(parents=True)
    else:
        path = record(root)
    path.write_text(first + second)
    # One write removes the second turn and adds the third, so the count of turns stays at 2.
    _follow(monkeypatch, [lambda: path.write_text(first + third)])
    out = io.StringIO()
    with pytest.raises(_StopView):
        if tests:
            kit.view_tests(root, True, out, poll=0, err=io.StringIO())
        else:
            kit.view(path, True, out, poll=0, err=io.StringIO())
    text = out.getvalue()
    assert text.count(kit.RECORD_CHANGED) == 1
    after = text.split(kit.RECORD_CHANGED)[-1]
    assert after == (
        f"──── tester, turn 1 ────\nRefund policy?\n──── agent ────\n"
        f"{shop_reply('Refund policy?')}\n"
        f"──── tester, turn 2 ────\nDo you sell tea?\n──── agent ────\n"
        f"{shop_reply('Do you sell tea?')}\n"
    )


RUNNING = {"test": "20261007-080000-aaaa", "tap_url": "http://127.0.0.1:8811/"}


@pytest.mark.parametrize(
    "on, running, text",
    [
        (False, False, "relay mode is off. No test runs."),
        (True, False, "relay mode is on. No test runs."),
        (True, True, "relay mode is on. Test 20261007-080000-aaaa runs on http://127.0.0.1:8811/."),
    ],
)
def test_both_relays_give_one_status_text(setup, monkeypatch, capsys, on, running, text):
    """The project hooks answer the prompt nookku status. The plugin shows `nookku status` and the
    status line from `nookku status --json`. All give the same text (#117)."""
    root, _, _ = setup
    kit.set_mode(root, on)
    monkeypatch.setattr(kit.state, "current", lambda _root: RUNNING if running else None)
    monkeypatch.setattr(bridge, "current", lambda _root: RUNNING if running else None)
    answer = kit.handle(prompt("nookku status"), root, "claude-code")
    assert answer is not None and answer["reason"] == f"nookku: {text}"
    assert cli.main(["status", "--root", str(root)]) == 0
    assert capsys.readouterr().out == f"{text}\n"
    assert cli.main(["status", "--root", str(root), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["text"] == (text if on else None)


def test_each_form_of_the_status_names_a_stopped_test(setup, capsys):
    """The CLI, the prompt nookku status, the status line and `nookku status --json` name the
    test that stopped with no end, with the same data (#396)."""
    root, _, _ = setup
    kit.set_mode(root, True)
    folder = bridge.state(root) / "tests" / "20261007-080000-aaaa"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({"started": time.time() - 60}))
    text = (
        "relay mode is on. No test runs.\n"
        f"Test {folder.name} stopped with no end. Folder: {folder}\n"
        "To write its audit and its seal, run: nookku end"
    )
    answer = kit.handle(prompt("nookku status"), root, "claude-code")
    assert answer is not None and answer["reason"] == f"nookku: {text}"
    assert cli.main(["status", "--root", str(root)]) == 0
    assert capsys.readouterr().out == f"{text}\n"
    assert cli.main(["status", "--root", str(root), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["text"] == text.replace("\n", " ")
    assert data["stopped"] == {"test": folder.name, "folder": str(folder)}
    # After the end, no form names the test.
    (folder / "manifest.json").write_text(json.dumps({"started": 1.0, "ended": 2.0}))
    assert kit.status(root) == "nookku: relay mode is on. No test runs."
    assert cli.main(["status", "--root", str(root), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["stopped"] is None


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("{", "nookku: cannot read .nookku/config.json: Expecting property name"),
        ('{"colour": 1}', "nookku: .nookku/config.json has unknown keys: ['colour']."),
    ],
)
def test_the_view_gives_the_config_error_one_time(tmp_path, capsys, text, error):
    (tmp_path / kit.STATE_DIR).mkdir()
    (tmp_path / CONFIG_FILE).write_text(text)
    assert cli.main(["view", "--root", str(tmp_path), "--no-follow"]) == 2
    err = capsys.readouterr().err
    assert err.startswith(error)
    assert err.count("cannot read") <= 1


@pytest.mark.parametrize("value", [0, -1, True, 2.0, "2", None])
def test_record_limit_must_be_a_count_of_1_or_more(tmp_path, value):
    kit.init(tmp_path, "codex", {})
    path = tmp_path / ".nookku" / "config.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "record_limit": value}))
    with pytest.raises(ValueError, match="'record_limit' must be a whole number of bytes"):
        kit.Config.load(tmp_path)


@pytest.mark.parametrize("value", [0, -1, True, 2.0, "2", "other", None])
def test_body_limit_must_be_a_count_of_1_or_more(tmp_path, value):
    kit.init(tmp_path, "codex", {})
    path = tmp_path / ".nookku" / "config.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "body_limit": value}))
    with pytest.raises(ValueError, match="'body_limit' must be a whole number of bytes"):
        kit.Config.load(tmp_path)
