"""The Codex hook gate (SPEC.md section 7.8): each refused state, with fake hooks/list data."""

from __future__ import annotations

import hashlib
import json
import shlex
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

from nookku import bridge, codex_gate, kit, state
from nookku.cli import main

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "plugins" / "nookku" / "hooks" / "nookku-hook.sh"
TOY_SHOP = ROOT / "examples" / "toy-shop" / "agent.py"
EVENT_NAMES = {"UserPromptSubmit": "userPromptSubmit", "PreToolUse": "preToolUse"}


def test_the_script_hash_is_the_hash_of_the_plugin_script() -> None:
    digest = hashlib.sha256(SCRIPT.read_bytes()).hexdigest()
    assert digest == codex_gate.PLUGIN_SCRIPT_SHA256


def plugin_hooks(tmp_path: Path, **change: Any) -> list[dict[str, Any]]:
    """The 2 plugin hooks as hooks/list gives them, with a copy of the plugin script."""
    cache = tmp_path / "cache" / "nookku" / "nookku" / "0.4.0"
    (cache / "hooks").mkdir(parents=True, exist_ok=True)
    shutil.copy(SCRIPT, cache / "hooks" / "nookku-hook.sh")
    hooks = []
    for event, (matcher, timeout) in kit.HOOK_EVENTS.items():
        script = cache / "hooks" / "nookku-hook.sh"
        hook = {
            "eventName": EVENT_NAMES[event],
            "source": "plugin",
            "pluginId": "nookku@nookku",
            "matcher": matcher.get("matcher"),
            "timeoutSec": timeout,
            "command": f'sh "{script}" {event}',
            "sourcePath": str(cache / "hooks" / "hooks.json"),
            "enabled": True,
            "trustStatus": "trusted",
            "currentHash": f"sha256:{event}",
        }
        hooks.append({**hook, **change.get(event, {})})
    return hooks


def project_hooks(root: Path, write: bool = True, **change: Any) -> list[dict[str, Any]]:
    """The 2 project hooks of nookku init codex as hooks/list gives them."""
    command = kit.hook_command(root, "codex")
    if write:
        kit.init(root, "codex", {})
    return [
        {
            "eventName": EVENT_NAMES[event],
            "source": "project",
            "pluginId": None,
            "matcher": matcher.get("matcher"),
            "timeoutSec": timeout,
            "command": command,
            "enabled": True,
            "trustStatus": "trusted",
            **change.get(event, {}),
        }
        for event, (matcher, timeout) in kit.HOOK_EVENTS.items()
    ]


OTHER = {
    "eventName": "preToolUse",
    "source": "user",
    "command": "other",
    "trustStatus": "untrusted",
}


def test_with_no_nookku_hook_the_gate_passes(tmp_path: Path) -> None:
    assert codex_gate.problems([OTHER], tmp_path) == []


def test_trusted_plugin_hooks_pass(tmp_path: Path) -> None:
    assert codex_gate.problems([*plugin_hooks(tmp_path), OTHER], tmp_path) == []


def test_trusted_project_hooks_pass(tmp_path: Path) -> None:
    assert codex_gate.problems(project_hooks(tmp_path), tmp_path) == []


def test_a_missing_plugin_hook_is_refused(tmp_path: Path) -> None:
    hooks = [h for h in plugin_hooks(tmp_path) if h["eventName"] == "userPromptSubmit"]
    assert codex_gate.problems(hooks, tmp_path) == ["the plugin hook PreToolUse is missing."]


def test_project_hooks_that_codex_does_not_list_are_missing(tmp_path: Path) -> None:
    project_hooks(tmp_path)
    found = codex_gate.problems([], tmp_path)
    assert len(found) == 2 and all("is missing. Codex lists the project hooks" in p for p in found)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"enabled": False}, "the plugin hook PreToolUse is disabled."),
        ({"trustStatus": "untrusted"}, "the plugin hook PreToolUse is untrusted, not trusted."),
        ({"trustStatus": "modified"}, "the plugin hook PreToolUse is modified, not trusted."),
        ({"timeoutSec": 31}, "the plugin hook PreToolUse is modified: its matcher or its timeout"),
        ({"matcher": "Bash"}, "the plugin hook PreToolUse is modified: its matcher or its timeout"),
        ({"command": "sh other.sh"}, "the plugin hook PreToolUse is modified: its command is not"),
        ({"async": True}, "the plugin hook PreToolUse is modified: its key async is not false"),
        ({"async": None}, "the plugin hook PreToolUse is modified: its key async is not false"),
        ({"async": "false"}, "the plugin hook PreToolUse is modified: its key async is not false"),
    ],
)
def test_each_refused_state_of_a_plugin_hook(tmp_path: Path, change: dict, reason: str) -> None:
    found = codex_gate.problems(plugin_hooks(tmp_path, PreToolUse=change), tmp_path)
    assert len(found) == 1 and found[0].startswith(reason)


def test_an_async_hook_is_refused(tmp_path: Path) -> None:
    # Codex does not wait for a hook with "async": true, so the hook cannot block the prompt
    # (#643). Codex 0.169.0 gives "async": false for each other command hook.
    hooks = project_hooks(tmp_path, UserPromptSubmit={"async": True}, PreToolUse={"async": False})
    [found] = codex_gate.problems(hooks, tmp_path)
    assert found == (
        "the project hook UserPromptSubmit is modified: its key async is not false, and Codex "
        "does not wait for an async hook."
    )
    listed = [{**hook, "async": False} for hook in project_hooks(tmp_path)]
    assert codex_gate.problems(listed, tmp_path) == []


def test_a_changed_plugin_script_is_modified(tmp_path: Path) -> None:
    hooks = plugin_hooks(tmp_path)
    script = Path(hooks[0]["sourcePath"]).parent / "nookku-hook.sh"
    script.write_text(script.read_text() + "echo changed\n")
    found = codex_gate.problems(hooks, tmp_path)
    assert len(found) == 2 and all("its script" in p for p in found)


@pytest.mark.parametrize(
    "command",
    [
        "nookku hook --harness codex",
        "/usr/bin/true -m nookku hook --root {root} --harness codex",
    ],
)
def test_a_project_hook_with_another_command_is_modified(tmp_path: Path, command: str) -> None:
    change = {"command": command.format(root=tmp_path)}
    hooks = project_hooks(tmp_path, UserPromptSubmit=change)
    found = codex_gate.problems(hooks, tmp_path)
    assert len(found) == 1
    assert found[0].startswith("the project hook UserPromptSubmit is modified: its command")


def test_the_plugin_and_the_project_hooks_together_are_refused(tmp_path: Path) -> None:
    hooks = [*plugin_hooks(tmp_path), *project_hooks(tmp_path)]
    found = codex_gate.problems(hooks, tmp_path)
    assert len(found) == 1 and "two times" in found[0]


def fake_codex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    """A codex command that runs a Python body. The body reads the requests of stdin."""
    folder = tmp_path / "bin"
    folder.mkdir(exist_ok=True)
    fake = folder / "codex"
    script = folder / "codex.py"
    script.write_text(f"import json, sys, time\n{body}\n")
    fake.write_text(f'#!/bin/sh\nexec {shlex.join([sys.executable, str(script)])} "$@"\n')
    fake.chmod(0o755)
    monkeypatch.setenv("NOOKKU_CODEX", str(fake))


def answer_with(hooks: list[dict[str, Any]], warnings: list[str] | None = None) -> str:
    result = json.dumps({"data": [{"hooks": hooks, "warnings": warnings or [], "errors": []}]})
    return (
        f"result = json.loads({result!r})\n"
        "for line in sys.stdin:\n"
        "    m = json.loads(line)\n"
        "    if m.get('id') == 2:\n"
        "        print(json.dumps({'id': 2, 'result': result}), flush=True)\n"
    )


def test_check_reads_hooks_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hooks = plugin_hooks(tmp_path, UserPromptSubmit={"trustStatus": "untrusted"})
    fake_codex(tmp_path, monkeypatch, answer_with(hooks))
    result = codex_gate.check(tmp_path)
    assert result["codex"] is True
    assert result["problems"] == ["the plugin hook UserPromptSubmit is untrusted, not trusted."]
    assert [h["trust"] for h in result["hooks"]] == ["untrusted", "trusted"]
    assert {h["script_sha256"] for h in result["hooks"]} == {codex_gate.PLUGIN_SCRIPT_SHA256}


def test_a_hooks_file_of_nookku_that_codex_cannot_parse_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Codex 0.162.0 lists no hook of a plugin hooks file that it cannot parse, and gives only a
    # warning (proofs/spikes/codex-plugin.json).
    parse = "failed to parse plugin hooks config /c/plugins/cache/m/nookku/0.4.0/hooks/hooks.json"
    other = "failed to parse plugin hooks config /c/plugins/cache/m/other/1.0/hooks/hooks.json"
    fake_codex(tmp_path, monkeypatch, answer_with([OTHER], [parse, other]))
    result = codex_gate.check(tmp_path)
    assert result["problems"] == [f"Codex cannot use a hooks file of nookku: {parse}"]


def test_with_no_codex_command_the_gate_does_not_run(tmp_path: Path) -> None:
    assert codex_gate.check(tmp_path) == {"codex": False, "hooks": [], "problems": []}


def test_a_codex_that_stops_at_once_cannot_run_a_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_codex(tmp_path, monkeypatch, "sys.exit(1)")
    result = codex_gate.check(tmp_path)
    assert result["codex"] is False and result["problems"] == []


def test_a_codex_that_stops_in_a_project_with_codex_hooks_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # #902: the gate passed with no message, and the hooks were not trusted.
    kit.init(tmp_path, "codex", {"entry": [sys.executable, str(TOY_SHOP)]})
    fake_codex(tmp_path, monkeypatch, "sys.exit(3)")
    problem = (
        "cannot read the hooks of Codex: codex app-server stopped with exit code 3. Run codex in "
        "a shell to see its error."
    )
    assert codex_gate.check(tmp_path) == {"codex": True, "hooks": [], "problems": [problem]}
    with pytest.raises(bridge.BridgeError, match="stopped with exit code 3"):
        bridge.start(tmp_path)
    assert state.latest_test(tmp_path) is None
    assert main(["mode", "on", "--root", str(tmp_path)]) == 1
    assert problem in capsys.readouterr().out
    assert not kit.is_on(tmp_path)


def test_a_codex_that_stops_gives_a_warning_in_another_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    kit.init(tmp_path, "plugin", {})
    fake_codex(tmp_path, monkeypatch, "sys.exit(3)")
    assert main(["mode", "on", "--root", str(tmp_path)]) == 0
    assert kit.is_on(tmp_path)
    err = capsys.readouterr().err
    assert err.count("I did not check the Codex hooks of nookku: codex app-server stopped") == 1


def test_start_gives_the_warning_of_a_codex_that_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    kit.init(tmp_path, "plugin", {"entry": [sys.executable, str(TOY_SHOP)]})
    fake_codex(tmp_path, monkeypatch, "sys.exit(3)")
    bridge.start(tmp_path)
    bridge.end(tmp_path)
    assert "I did not check the Codex hooks of nookku" in capsys.readouterr().err


@pytest.mark.parametrize("home", ["codex-home", "./codex-home", "../codex-home", "~/.codex"])
@pytest.mark.parametrize("form", ["codex", "plugin"])
def test_a_relative_codex_home_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    form: str,
    home: str,
) -> None:
    # #902: Codex reads the path from its own working folder, so the gate can read another home.
    root = tmp_path / "project"
    (root / "codex-home").mkdir(parents=True)
    kit.init(root, form, {"entry": [sys.executable, str(TOY_SHOP)]})
    # Also with trusted hooks in the home that the gate finds.
    fake_codex(tmp_path, monkeypatch, answer_with(project_hooks(root, write=False)))
    monkeypatch.setenv("CODEX_HOME", home)
    with pytest.raises(bridge.BridgeError, match="CODEX_HOME is a relative path"):
        bridge.start(root)
    assert state.latest_test(root) is None
    assert main(["mode", "on", "--root", str(root)]) == 1
    out = capsys.readouterr().out
    assert f"CODEX_HOME is a relative path: {home}. " in out
    assert 'CODEX_HOME="$PWD/codex-home"' in out
    assert out.startswith("nookku: the Codex hooks of nookku cannot be checked, so nookku refuses")
    # The fix is the path, not the trust step.
    assert "/hooks" not in out
    assert not kit.is_on(root)


@pytest.mark.parametrize("home", [None, "", "full"])
def test_a_full_or_an_absent_codex_home_runs_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, home: str | None
) -> None:
    if home is None:
        monkeypatch.delenv("CODEX_HOME")
    else:
        monkeypatch.setenv("CODEX_HOME", str(tmp_path) if home else "")
    hooks = project_hooks(tmp_path)
    fake_codex(tmp_path, monkeypatch, answer_with(hooks))
    result = codex_gate.check(tmp_path)
    assert result["problems"] == [] and len(result["hooks"]) == 2


def test_a_relative_codex_home_with_no_codex_command_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEX_HOME", "codex-home")
    assert codex_gate.check(tmp_path) == {"codex": False, "hooks": [], "problems": []}


def test_a_codex_that_does_not_answer_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_codex(tmp_path, monkeypatch, "time.sleep(30)")
    monkeypatch.setattr(codex_gate, "TIMEOUT", 0.5)
    result = codex_gate.check(tmp_path)
    assert result["problems"] == [
        "cannot read the hooks of Codex: codex app-server gave no hooks/list answer in 0.5 s"
    ]


def test_start_refuses_a_test_with_an_untrusted_hook(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    kit.init(root, "plugin", {"entry": [sys.executable, str(TOY_SHOP)]})
    hooks = plugin_hooks(tmp_path, PreToolUse={"trustStatus": "untrusted"})
    fake_codex(tmp_path, monkeypatch, answer_with(hooks))
    with pytest.raises(bridge.BridgeError, match="PreToolUse is untrusted"):
        bridge.start(root)
    # The start writes a sealed refusal record, not a test (#628).
    assert state.latest_test(root) is None
    assert main(["mode", "on", "--root", str(root)]) == 1
    assert "the Codex hooks of nookku are not ready" in capsys.readouterr().out
    assert not kit.is_on(root)


def test_mode_on_with_no_entry_refuses_an_untrusted_hook(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    kit.init(root, "plugin", {})
    hooks = plugin_hooks(tmp_path, UserPromptSubmit={"enabled": False})
    fake_codex(tmp_path, monkeypatch, answer_with(hooks))
    assert main(["mode", "on", "--root", str(root)]) == 1
    out = capsys.readouterr().out
    assert "- the plugin hook UserPromptSubmit is disabled." in out
    assert not kit.is_on(root)
    fake_codex(tmp_path, monkeypatch, answer_with(plugin_hooks(tmp_path)))
    assert main(["mode", "on", "--root", str(root)]) == 0
    assert kit.is_on(root)


@pytest.mark.parametrize("was_on", [False, True])
def test_the_refusal_says_that_relay_mode_does_not_change(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    was_on: bool,
) -> None:
    # #395: the refusal does not change the mode file, so it must not say that the mode is off.
    root = tmp_path / "project"
    root.mkdir()
    kit.init(root, "plugin", {})
    kit.set_mode(root, was_on)
    fake_codex(
        tmp_path,
        monkeypatch,
        answer_with(plugin_hooks(tmp_path, PreToolUse={"trustStatus": "untrusted"})),
    )
    assert main(["mode", "on", "--root", str(root)]) == 1
    out = capsys.readouterr().out
    assert out.startswith(
        "nookku: the Codex hooks of nookku are not ready, so nookku refuses the test and does "
        "not change relay mode. "
    )
    assert "stays off" not in out
    assert kit.is_on(root) is was_on


def gate(hooks: list[dict[str, Any]], problems: list[str] | None = None) -> dict[str, Any]:
    return {"codex": True, "hooks": hooks, "problems": problems or []}


@pytest.mark.parametrize(
    ("start", "end", "changed"),
    [
        (gate([{"hash": "a"}]), gate([{"hash": "a"}]), None),
        (gate([{"hash": "a"}]), gate([{"hash": "b"}]), "the hooks at the end differ"),
        (gate([]), gate([], ["the plugin hook X is missing."]), "the plugin hook X is missing."),
        ({"codex": False, "hooks": [], "problems": []}, gate([{"hash": "b"}]), None),
        (None, gate([]), None),
    ],
)
def test_the_end_text_names_hooks_that_changed_during_the_test(
    start: Any, end: Any, changed: str | None
) -> None:
    manifest = {"codex_gate": {"start": start, "end": end}}
    found = bridge.gate_changed(manifest)
    assert (found is None) if changed is None else (found is not None and found.startswith(changed))
