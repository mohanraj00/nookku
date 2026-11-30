"""Relay a test conversation to a chat agent byte for byte, and audit that it held."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from collections.abc import Callable, Iterator, Sequence
from importlib import resources
from pathlib import Path
from typing import Any, TextIO

from nookku import (
    __version__,
    answer_key,
    bridge,
    egress_spans,
    evaluation,
    faults,
    finding_record,
    gateway,
    ingress_spans,
    issues,
    kit,
    openinference,
    performance,
    print_mode,
    seal,
    state,
    stdio,
    trace,
    verdict,
    verifier,
)
from nookku.adapters import make
from nookku.audit import audit, render
from nookku.config import FILE as CONFIG_FILE
from nookku.config import (
    OLD_STATE_DIR,
    ConfigError,
    move_old_state,
    needs_entry,
    no_entry_note,
    read_config,
    spec_hashes,
)
from nookku.config_flags import LIST_KEYS as LIST_KEYS  # the old place of the name
from nookku.config_flags import STRING_KEYS, add_string_flags
from nookku.record import RecordError, loads, read_manifest
from nookku.tap import Tap, serve

# The relays and the bridge run these commands. A tester does not run them
# (docs/reference/cli.md, "Internal commands").
INTERNAL_COMMANDS = frozenset({"hook", "mcp", "mcp-stdio", "bridge"})
# The commands that read or write a test. Each one takes --tests-dir (SPEC.md section 7).
TESTS_COMMANDS = frozenset(
    {
        "adjudicate",
        "evaluation",
        "start",
        "end",
        "status",
        "check",
        "run",
        "trace",
        "bridge",
        "mode",
        "view",
        "dashboard",
        "chat",
        "script",
        "export",
        "replay",
        "verify",
        "transcript",
        "mcp",
        "hook",
    }
)
TESTS_DIR_HELP = (
    f"the folder of the tests (default: ${state.TESTS_ENV}, else .nookku/tests in the project)"
)
# The old name of `nookku chat`. It works the same for one release, with a note on stderr (#394).
OLD_CHAT = "page"
OLD_CHAT_NOTE = (
    "nookku: the name of this command changes to nookku chat. "
    "The name nookku page goes away in a later release."
)


class _Commands(dict[str, argparse.ArgumentParser]):
    """The commands of the parser. An unknown command gives an error that lists the commands,
    and the list leaves out each internal command (#116). Each command still runs."""

    def __iter__(self) -> Iterator[str]:
        return (name for name in super().__iter__() if name not in INTERNAL_COMMANDS)


def _listen(value: str) -> tuple[str, int]:
    host, _, port = value.rpartition(":")
    if not host or not port.isdigit():
        raise argparse.ArgumentTypeError("use HOST:PORT, for example 127.0.0.1:8800")
    return host.strip("[]"), int(port)


def _register(args: argparse.Namespace) -> int:
    """nookku register: check the egress answer and keep it for the next start (SPEC.md section
    7.11). An answer that breaks the rule writes nothing."""
    from nookku import discovery

    root = args.root.resolve()
    try:
        text = args.file.read_text(encoding="utf-8") if args.file else sys.stdin.read()
        data = discovery.register(root, loads(text))
    except (OSError, UnicodeDecodeError, ValueError) as e:
        error = f"the answer is not valid, so nothing was written: {e}"
        print(json.dumps({"error": error}) if args.json else f"nookku: {error}")
        return 1
    # The answer file of the task is used once: an old file must not give the next answer.
    answer_file = discovery.path(root).with_name(discovery.ANSWER_FILE)
    if args.file and args.file.resolve() == answer_file:
        answer_file.unlink(missing_ok=True)
    if args.json:
        print(json.dumps({"registered": data["registered"], "parts": data["answer"]}))
        return 0
    print("nookku: the egress answer is registered. The next start uses these parts:")
    print("\n".join(discovery.lines(data["answer"])))
    print(
        "Show these parts to the tester. If they are correct, the tester types the prompt "
        f"nookku start in the next {discovery.FRESH // 60} minutes. If a part is wrong, run "
        "nookku register again with the correct answer."
    )
    return 0


def _git_top(root: Path) -> Path | None:
    """The top level of the git work tree of root, or None if root is not in one."""
    import subprocess  # only init needs it, and a hook event imports this module

    try:
        out = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return (
        Path(out.stdout.strip()).resolve() if out.returncode == 0 and out.stdout.strip() else None
    )


def _warn_both_on(root: Path, harness: str) -> None:
    """Warn after init if the other form of the relay is on in Claude Code (#151)."""
    from nookku import claude_gate

    if harness == "claude-code" and claude_gate.plugin_on(root):
        print(
            "nookku: warning: the nookku plugin is also on in Claude Code. Turn it off with: "
            f"{claude_gate.DISABLE}. Else nookku start refuses the test.",
            file=sys.stderr,
        )
    elif harness == "plugin" and claude_gate.project_hooks_on(root):
        print(
            "nookku: warning: .claude has the project hooks of nookku init claude-code. Remove "
            "them with: nookku init claude-code --remove. Else nookku start refuses the test.",
            file=sys.stderr,
        )


def _relay_on(root: Path) -> str | None:
    """The refusal of init --remove if a test or relay mode is on, else None. Read the mode
    file of the old state folder too, because init --remove does not move it."""
    if bridge.current(root) is not None:
        return "a test runs. End it first with: nookku end"
    old = root / OLD_STATE_DIR / "mode"
    if kit.is_on(root) or (old.is_file() and old.read_text().strip() == "on"):
        return "relay mode is on. Switch it off first: nookku mode off"
    return None


def _mode_on_refusal(root: Path) -> str | None:
    """Give the reason why `mode on` refuses to switch relay mode on, or None.

    A refusal does not change the mode file.
    """
    if not (root / CONFIG_FILE).exists():
        if kit.is_on(root):
            # Do not switch relay mode off here. If it is off, the next prompt goes to the model.
            return (
                "this project has no .nookku/config.json. Relay mode is still on, "
                "so the relay blocks each prompt. Write the config with: nookku init plugin. "
                "Or switch relay mode off with: nookku mode off"
            )
        return (
            "this project has no .nookku/config.json, so relay mode stays off. "
            "Write it with: nookku init plugin"
        )
    # A config with no entry (direct HTTP mode) follows the same rule for its keys.
    try:
        read_config(root)
    except ConfigError as e:
        return str(e)
    from nookku import claude_gate, codex_gate

    # A refusal adds a row to the refusal log of the state folder (SPEC.md section 7.8).
    found = claude_gate.problems(root)
    if found:
        claude_gate.log_refusal(root, "mode on", "claude-code", found)
        return claude_gate.refusal(found)
    gate = codex_gate.check(root)
    if gate["problems"]:
        claude_gate.log_refusal(root, "mode on", "codex", gate["problems"])
        return codex_gate.refusal(gate)
    return None


def _remove_hooks(root: Path, harness: str) -> int:
    """init --remove (#163): remove the project hooks, but not while a test or relay mode is
    on. Without the hooks, a message in relay mode would go to the model."""
    refuse = _relay_on(root)
    if refuse is None:
        try:
            done = kit.remove(root, harness)
        except ValueError as e:
            print(f"nookku: {str(e).rstrip('.')}. Nothing was changed.", file=sys.stderr)
            return 1
        # A test or relay mode can start while the file changes. Then put the hooks back.
        refuse = _relay_on(root)
        if refuse is not None and done.count:
            kit.replace_text(done.path, done.before)
    if refuse is not None:
        print(f"nookku: {refuse}. Nothing was changed.", file=sys.stderr)
        return 1
    if done.count:
        print(f"removed {done.count} hooks from {done.path}")
    else:
        print(f"{done.path} has no hook of nookku. Nothing was changed.")
    print("The state folder stays. It has the config and your tests.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nookku", description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    tap = sub.add_parser(
        "tap",
        help="run the tap proxy in front of the agent",
        usage="%(prog)s (--agent URL | --cmd -- COMMAND...) --record FILE [options]",
    )
    tap.add_argument("--agent", help="HTTP mode: the agent's base URL (http, https, ws or wss)")
    tap.add_argument(
        "--cmd", action="store_true", help="stdio mode: start the COMMAND after -- as the agent"
    )
    tap.add_argument("--log", type=Path, help="stdio mode: the agent's stderr (default app.log)")
    tap.add_argument(
        "--timeout", type=float, default=stdio.TIMEOUT, help="seconds to wait for the agent"
    )
    tap.add_argument("--record", required=True, type=Path, help="the tap record (JSONL) to append")
    tap.add_argument(
        "--listen",
        type=_listen,
        default=("127.0.0.1", 8800),
        help="HOST:PORT (default 127.0.0.1:8800)",
    )
    tap.add_argument("--adapter", choices=["json", "openai"], default="json")
    tap.add_argument("--message-field", default="text", help="json adapter: request field path")
    tap.add_argument("--reply-field", default="reply", help="json adapter: response field path")
    tap.add_argument("command_", nargs=argparse.REMAINDER, help=argparse.SUPPRESS)

    aud = sub.add_parser("audit", help="compare the relay record with the tap record")
    aud.add_argument("--tap", required=True, type=Path, help="the tap record")
    aud.add_argument("--relay", required=True, type=Path, help="the relay record")
    aud.add_argument("--json", action="store_true", help="print the report as JSON")
    aud.add_argument("--script", type=Path, help="the script of a scripted test")

    ini = sub.add_parser("init", help="write the config, and the project hooks of a harness")
    ini.add_argument(
        "harness",
        choices=["codex", "claude-code", "plugin"],
        help="plugin: write only the config, because the nookku plugin has the hooks",
    )
    ini.add_argument("--root", type=Path, default=Path.cwd(), help="the project (default: here)")
    add_string_flags(ini)
    ini.add_argument(
        "--openai-stream",
        action=argparse.BooleanOptionalAction,
        default=None,
        help='openai adapter: send "stream": true in each request, or not (--no-openai-stream)',
    )
    ini.add_argument(
        "--repeated-reply",
        type=int,
        metavar="COUNT",
        help="the config key repeated_reply: the count of consecutive turns with the same reply "
        "that gives a finding, or 0 for off (new file: 2)",
    )
    ini.add_argument("--entry", help="the entry command of a test, as one string")
    ini.add_argument(
        "--models", help="the app's model harnesses: claude-code, codex or both (comma)"
    )
    ini.add_argument("--spec", help="the files of the app spec, relative to the root (comma)")
    ini.add_argument(
        "--remove",
        action="store_true",
        help="remove the project hooks of nookku, and keep each other hook and .nookku/",
    )

    reg = sub.add_parser(
        "register", help="give the egress answer for the next start (the harness model runs it)"
    )
    reg.add_argument("--root", type=Path, default=Path.cwd())
    reg.add_argument("--file", type=Path, help="read the answer from this file, not from stdin")
    reg.add_argument("--json", action="store_true", help="print the result as JSON")

    for name, text in (
        ("start", "start a test: run the entry through the tap and switch relay mode on"),
        ("end", "end the test: switch relay mode off, stop the entry and collect its sessions"),
        ("status", "show relay mode and the running test"),
        ("check", "run a short test with one message and check the entry and its sessions"),
    ):
        cmd = sub.add_parser(name, help=text)
        cmd.add_argument("--root", type=Path, default=Path.cwd())
        cmd.add_argument("--json", action="store_true", help="print the result as JSON")
        if name == "start":
            cmd.add_argument("--tester-session", help="the tester's harness session id")
        if name == "end":
            cmd.add_argument(
                "--evaluation",
                action="store_true",
                help="print JSON with the end text and the evaluation prompt (for a relay)",
            )

    run = sub.add_parser("run", help="run a scripted test: send each message of a script file")
    source = run.add_mutually_exclusive_group(required=True)
    source.add_argument("--script", type=Path, help="the script file (JSONL or JSON)")
    source.add_argument(
        "--persona",
        type=Path,
        help="a persona file: a simulated user writes each message (not for a gate run)",
    )
    run.add_argument("--entry", help="the name of an entry in the config key entries")
    run.add_argument("--root", type=Path, default=Path.cwd())
    run.add_argument("--json", action="store_true", help="print the result as JSON")
    run.add_argument(
        "--verdict",
        action="store_true",
        help="exit with 1 if the verdict of the test is fail (for CI)",
    )
    run.add_argument(
        "--evaluate",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="print the evaluation prompt at the end (default: the config key evaluate)",
    )

    trc = sub.add_parser("trace", help="build the trace of a test again, and show its findings")
    trc.add_argument(
        "test",
        nargs="?",
        help="the test id or the path of the test folder (default: the latest test)",
    )
    trc.add_argument("--root", type=Path, default=Path.cwd())
    trc.add_argument("--json", action="store_true", help="print findings.json")
    trc.add_argument(
        "--verdict",
        action="store_true",
        help="exit with 1 if the verdict of the test is fail (for CI)",
    )
    trc.add_argument(
        "--gateway",
        metavar="SOURCE",
        help="read the model calls from the logs of a LiteLLM gateway: a file, or the URL of "
        f"the gateway with its key in {gateway.KEY_VARIABLE}",
    )
    trc.add_argument(
        "--key-alias",
        action="append",
        default=[],
        metavar="ALIAS",
        help="with --gateway: keep the calls of this key alias (one or more times)",
    )
    trc.add_argument(
        "--gateway-tag", metavar="TAG", help="with --gateway: keep only the calls with this tag"
    )
    trc.add_argument(
        "--gateway-skew",
        type=float,
        metavar="SECONDS",
        help="with --gateway: the clock of the gateway minus the clock of this computer, for "
        "example 2.5 if the gateway clock is 2.5 seconds ahead (default: 0)",
    )
    trc.add_argument(
        "--egress",
        type=Path,
        help="the Koodam egress spans of the test (koodam trace --json): copy them into the test "
        "folder as egress.jsonl and check them",
    )
    trc.add_argument(
        "--ingress",
        type=Path,
        metavar="FILE",
        help="the ingress spans of the app for the test, 1 JSON line for each request: copy them "
        "into the test folder as ingress.jsonl and count them",
    )

    trc.add_argument("--otlp-file", type=Path, metavar="FILE", help="write OTLP trace JSON")
    trc.add_argument("--otlp-endpoint", metavar="URL", help="send the trace as OTLP/HTTP protobuf")
    trc.add_argument(
        "--openinference",
        type=Path,
        metavar="FILE",
        help="read OpenInference spans from an export and compare them with the proxy records",
    )

    sub.add_parser("setup", help="print the guide that connects a test to the app")

    # An internal command has no help: argparse then leaves it out of the command list of
    # --help, and the command still runs (#299). With help=argparse.SUPPRESS, the list shows
    # "bridge  ==SUPPRESS==".
    br = sub.add_parser("bridge")
    br.add_argument("--root", type=Path, required=True)
    br.add_argument("--test", required=True)
    br.add_argument("--tester-session")
    br.add_argument("--entry-name")
    br.add_argument("--script-source")
    br.add_argument("--persona-source")
    br.add_argument("--play-base")
    br.add_argument("--check", action="store_true")

    mode = sub.add_parser("mode", help="switch relay mode on or off (with an entry: start or end)")
    mode.add_argument(
        "state",
        nargs="?",
        default="status",
        choices=["on", "off", "status", "start", "end"],
        help="start is the same as on, and end is the same as off (default: status)",
    )
    mode.add_argument("--root", type=Path, default=Path.cwd())
    mode.add_argument("--tester-session", help="the tester's harness session id")

    view = sub.add_parser("view", help="print each relayed turn (a display for a second terminal)")
    view.add_argument("--root", type=Path, default=Path.cwd())
    view.add_argument("--no-follow", action="store_true", help="print the turns so far and stop")
    view.add_argument("--record", type=Path, help="the relay record (default: from the config)")
    view.add_argument("--text", action="store_true", help="the text view (the default)")
    _chat_parser(sub)
    _script_parser(sub)
    _export_parser(sub)
    _replay_parser(sub)
    _gate_parser(sub)
    _differential_parser(sub)
    _dashboard_parser(sub)
    _adjudicate_parser(sub)
    _evaluation_parser(sub)
    finding_record.add_parser(sub, TESTS_DIR_HELP)

    ver = sub.add_parser("verify", help="check that no record of a test changed after its end")
    ver.add_argument(
        "test",
        nargs="?",
        help="the test id or the path of the test folder (default: the latest test)",
    )
    ver.add_argument("--root", type=Path, default=Path.cwd())
    ver.add_argument("--json", action="store_true")

    flt = sub.add_parser("faults", help="run each check of the trace on its seeded faults")
    flt.add_argument(
        "--cases",
        type=Path,
        default=faults.CASES,
        help="the folder of the trace cases (default: conformance/trace)",
    )
    flt.add_argument("--json", action="store_true", help="print the report as JSON")

    vfr = sub.add_parser("verifier", help="measure a verifier on a declared claim set")
    vfr_sub = vfr.add_subparsers(dest="verifier_command", metavar="COMMAND", required=True)
    vfr_run = vfr_sub.add_parser("run", help="run the verifier and write its report")
    vfr_run.add_argument("claims", type=Path, help="the claim set file (JSON)")
    vfr_run.add_argument("--entry", required=True, help="the name of the verifier in entries")
    vfr_run.add_argument("--out", type=Path, help=f"the report path (default: {verifier.FILE})")
    vfr_run.add_argument("--root", type=Path, default=Path.cwd(), help="the project folder")
    vfr_run.add_argument(
        "--timeout", type=float, default=verifier.TIMEOUT, help="the most seconds for each claim"
    )

    tr = sub.add_parser("transcript", help="print the exact conversation for the model to evaluate")
    tr.add_argument("--root", type=Path, default=Path.cwd())
    tr.add_argument("--all", action="store_true", help="all sessions, not only the latest one")
    tr.add_argument("--record", type=Path, help="the relay record (default: from the config)")
    tr.add_argument(
        "--trace", action="store_true", help="each turn as the app got it, with its model items"
    )
    tr.add_argument(
        "--test", help="the test id or the path of the test folder (default: the latest test)"
    )
    tr.add_argument("--session", help="only the turns of this harness session")
    tr.add_argument(
        "--compact",
        action="store_true",
        default=None,
        help="with --trace: show a repeated text one time (default: transcript_compact)",
    )
    tr.add_argument(
        "--no-compact", dest="compact", action="store_false", help="with --trace: show each text"
    )

    # The MCP server with the transcript and status tools. An internal command has no help.
    mcp = sub.add_parser("mcp")
    mcp.add_argument("--root", type=Path, help="the project (default: here)")

    # The wrapper of a stdio MCP server of the egress answer (SPEC.md section 7.12). The bridge
    # writes this command into the variable of the server. An internal command has no help.
    wrap = sub.add_parser("mcp-stdio")
    wrap.add_argument("--folder", type=Path, required=True)
    wrap.add_argument("--name", required=True)
    wrap.add_argument("server", nargs="+")

    pol = sub.add_parser(
        "policy", help="print the policy keys, or change one (only a person, in a shell)"
    )
    pol.add_argument("--root", type=Path, default=Path.cwd())
    pol.add_argument("action", nargs="?", choices=["set"])
    pol.add_argument("key", nargs="?")
    pol.add_argument("value", nargs="?")

    # The hook command that init installs. An internal command has no help.
    hook = sub.add_parser("hook")
    hook.add_argument("--root", type=Path, help="the project (default: from the event)")
    hook.add_argument("--harness", required=True, choices=["claude-code", "codex"])

    for name in sorted(TESTS_COMMANDS):
        sub.choices[name].add_argument("--tests-dir", metavar="PATH", help=TESTS_DIR_HELP)
    # argparse reads this list for the invalid-choice error.
    sub.choices = _Commands(sub.choices)
    # The note comes before the parse, so that `nookku page --help` and an error of the parse
    # also print it. The command name is the first word: the global flags take no value.
    words = list(sys.argv[1:] if argv is None else argv)
    if words[:1] == [OLD_CHAT]:
        print(OLD_CHAT_NOTE, file=sys.stderr, flush=True)
    args = parser.parse_args(argv)
    if args.command == "mcp-stdio":
        from nookku import mcp_proxy

        # It copies the bytes of the app and the server, so it prints nothing of its own.
        return mcp_proxy.run_stdio(args.folder, args.name, args.server)
    if args.command == "mcp" and args.root is None:
        from nookku.mcp import project_root

        # The default root also gets the move of the old state folder below.
        args.root = project_root()
    if args.command in TESTS_COMMANDS or args.command == OLD_CHAT:
        error = _tests_dir_error(args)
        if error is not None:
            print(f"nookku: {error}", file=sys.stderr)
            # Exit 2 blocks the event in a hook, so the relay fails closed.
            return 2 if args.command == "hook" else 1
    if args.command == "init" and args.remove:
        given = [k for k in (*STRING_KEYS, "entry", "models", "spec") if getattr(args, k)]
        # --no-openai-stream gives False, so check for None, not for a true value.
        given += [k for k in ("openai_stream", "repeated_reply") if getattr(args, k) is not None]
        if args.harness == "plugin" or given:
            ini.error("--remove takes the harness claude-code or codex, and no other flag")
    if args.command == "init" and args.remove:
        # Before the move of the old state folder: a refusal changes nothing.
        return _remove_hooks(args.root.resolve(), args.harness)
    if args.command == "init":
        # Check before the move of the old state folder, which can change a test folder. Check
        # the path as given too, because resolve() removes a state folder that is a symlink.
        error = kit.state_root_error(
            Path(os.path.abspath(args.root)), args.harness
        ) or kit.state_root_error(args.root.resolve(), args.harness)
        if error:
            print(f"nookku: {error}. Nothing was written.", file=sys.stderr)
            return 1
        # The root comes first, before a message of the move below, also in output with stderr
        # in the same pipe.
        print(f"Project root: {args.root.resolve()}", flush=True)
    if isinstance(getattr(args, "root", None), Path):
        error = move_old_state(args.root.resolve())
        if error:
            print(f"nookku: {error}", file=sys.stderr)
            # Exit 2 blocks the event in a hook, so the relay fails closed.
            return 2 if args.command == "hook" else 1
    if args.command == "tap":
        command = args.command_[1:] if args.command_[:1] == ["--"] else args.command_
        if args.cmd == bool(args.agent) or (args.cmd and not command):
            tap.error("give --agent URL, or --cmd -- COMMAND")
        if args.cmd:
            log = args.log or args.record.parent / "app.log"
            agent = stdio.Agent(command, Path.cwd(), log, timeout=args.timeout)
            token = os.environ.get(stdio.TOKEN_ENV) or None
            if token is not None and len(token) < stdio.TOKEN_MIN:
                tap.error(f"{stdio.TOKEN_ENV} must have {stdio.TOKEN_MIN} characters or more")
            stdio.serve(stdio.StdioTap(args.listen, agent, args.record, token))
            return 0
        adapter = make(args.adapter, args.message_field, args.reply_field)
        serve(Tap(args.listen, args.agent, args.record, adapter, timeout=args.timeout))
        return 0
    if args.command == "register":
        return _register(args)
    if args.command == "setup":
        print(resources.files("nookku").joinpath("setup.md").read_text(encoding="utf-8"))
        return 0
    if args.command == "bridge":
        return bridge.run(
            args.root,
            args.test,
            args.tester_session,
            entry_name=args.entry_name,
            script_source=args.script_source,
            check=args.check,
            persona_source=args.persona_source,
            play_base=args.play_base,
        )
    if args.command == "run":
        return _run_command(args)
    if args.command in ("chat", OLD_CHAT):
        return _chat_command(args)
    if args.command == "script":
        return _script_command(args)
    if args.command == "export":
        return _export_command(args)
    if args.command == "replay":
        return _replay_command(args)
    if args.command == "gate":
        return _gate_command(args)
    if args.command == "differential":
        return _differential_command(args)
    if args.command == "dashboard":
        return _dashboard_command(args)
    if args.command in ("start", "end", "status", "check"):
        return _test_command(args)
    if args.command == "trace":
        gate = None
        tag, skew = args.gateway_tag, args.gateway_skew
        if args.gateway is not None or args.key_alias or tag is not None or skew is not None:
            if args.gateway is None or not args.key_alias:
                print("nookku: --gateway needs --key-alias, and the opposite.", file=sys.stderr)
                return 2
            gate = (args.gateway, list(args.key_alias), tag, skew or 0.0)
        return _trace_command(
            args.root.resolve(),
            args.test,
            args.json,
            args.egress,
            gate,
            args.verdict,
            args.otlp_file,
            args.otlp_endpoint,
            args.openinference,
            args.ingress,
        )
    if args.command == "adjudicate":
        return _adjudicate_command(args)
    if args.command == "evaluation":
        return _evaluation_command(args)
    if args.command == "finding":
        return finding_record.command(args, _test_folder)
    if args.command == "verify":
        folder = _test_folder(args.root.resolve(), args.test, refusal=True)
        if folder is None:
            return 2
        result = seal.verify(folder)
        # The test id shows which test the command checked, also with no TEST argument (#160).
        # A refused start has a sealed record, not a test (SPEC.md section 7.8).
        kind = "Refusal record" if state.is_refusal(folder.name) else "Test"
        text = f"{kind} {folder.name}. {seal.summary(result)}"
        print(json.dumps(result, indent=1) if args.json else text)
        return 0 if result["intact"] else 2
    if args.command == "faults":
        try:
            result = faults.run(args.cases)
        except (OSError, ValueError) as e:
            print(f"nookku: {e}", file=sys.stderr)
            return 2
        print(json.dumps(result, indent=1) if args.json else faults.render(result))
        return 0 if result["ok"] else 1
    if args.command == "verifier":
        out = args.out or (args.claims.parent / verifier.FILE)
        try:
            if out.resolve() == args.claims.resolve():
                raise ValueError("the report path is the claim set path. Use --out for the report.")
            result = verifier.run(args.root.resolve(), args.claims, args.entry, args.timeout)
            verifier.write(out, result)
        except (OSError, ValueError) as e:
            print(f"nookku: {e}", file=sys.stderr)
            return 2
        print(f"nookku: wrote {out}")
        return 0
    if args.command == "audit":
        report = audit(args.tap, args.relay, args.script)
        if args.json:
            print(json.dumps(report.as_dict(), indent=1, ensure_ascii=False))
        else:
            print(render(report))
        return report.exit
    if args.command == "init":
        root = args.root.resolve()
        # Only the flags that the user gave change a key of an existing config.json.
        changes = {k: getattr(args, k) for k in STRING_KEYS if getattr(args, k) is not None}
        if args.entry is not None:
            changes["entry"] = shlex.split(args.entry)
        if args.models is not None:
            changes["models"] = [m.strip() for m in args.models.split(",") if m.strip()]
        if args.spec is not None:
            changes["spec"] = [p.strip() for p in args.spec.split(",") if p.strip()]
        if args.openai_stream is not None:
            # --openai-stream gives True and --no-openai-stream gives False (#120).
            changes["openai_stream"] = args.openai_stream
        if args.repeated_reply is not None:
            changes["repeated_reply"] = args.repeated_reply
        try:
            spec_hashes(root, changes.get("spec", []))
            done = kit.init(root, args.harness, changes)
        except ValueError as e:
            print(f"nookku: {str(e).rstrip('.')}. Nothing was written.", file=sys.stderr)
            return 1
        top = _git_top(root) if done.new else None
        if top is not None and top != root:
            print(
                f"nookku: warning: {root} is not the top level of its git work tree, {top}. "
                f"If {top} is the project, run: nookku init {args.harness} --root {top}",
                file=sys.stderr,
                flush=True,
            )
        conf, *hooks = done.written
        print(f"wrote {conf}")
        if done.new:
            print(f"  A new file. Keys that differ from the default: {_names(done.changed)}.")
        else:
            print(f"  Keys changed: {_names(done.changed)}. Keys kept: {_names(done.kept)}.")
        for written in hooks:
            print(f"wrote {written}")
        print(f"Relay mode is {'on' if kit.is_on(root) else 'off'}. Switch it with: nookku mode on")
        if args.harness == "plugin":
            print(
                "The nookku plugin runs the hooks. Do not also run nookku init codex or "
                "nookku init claude-code in this project, or each message is sent two times."
            )
        elif args.harness == "codex":
            print(
                "Codex runs project hooks only after you trust them. Start codex in this "
                "project and accept the hooks prompt."
            )
        else:
            print(
                "Do not also enable the nookku Claude Code plugin in this project, "
                "or each message is sent two times."
            )
        _warn_both_on(root, args.harness)
        if needs_entry(root):
            # The last line, so that the tester sees it. The exit status stays 0.
            print(no_entry_note(args.harness))
        return 0
    if args.command == "mode":
        root = args.root.resolve()
        # The /nookku command of the plugin runs `nookku mode`, with the words of its menu.
        args.state = {"start": "on", "end": "off"}.get(args.state, args.state)
        if (
            args.state == "on"
            and print_mode.VARIABLE in os.environ
            and print_mode.refused(os.environ)
        ):
            # Claude Code runs this command, out of the interactive CLI (SPEC.md section 5).
            # Each refusal of `mode on` exits with 1, so a script sees it (#248).
            print(print_mode.REASON)
            return 1
        if args.state != "status" and bridge.has_entry(root):
            session = args.tester_session
            if args.state == "off":
                print(kit.end_test(root, session))
                return 0
            started, text = kit.try_start_test(root, session)
            print(text)
            return 0 if started else 1
        if args.state == "on":
            refusal = _mode_on_refusal(root)
            if refusal is not None:
                print(kit.prefixed(refusal))
                return 1
        if args.state != "status":
            kit.set_mode(root, args.state == "on")
        print(f"Relay mode is {'on' if kit.is_on(root) else 'off'}.")
        return 0
    if args.command == "transcript":
        root = args.root.resolve()
        try:
            text = kit.transcript_text(
                root,
                kit.parse_test_arg(root, args.test) if args.test else None,
                args.trace,
                args.all,
                args.session,
                args.record,
                args.compact,
            )
        except kit.TranscriptError as e:
            print(f"nookku: {e}", file=sys.stderr)
            return 2
        print(trace.multiline(text) if args.trace else text, end="")
        return 0
    if args.command == "view":
        root = args.root.resolve()
        try:
            config = kit.Config.load_or_default(root)
        except ConfigError as e:
            print(f"nookku: {e}", file=sys.stderr)
            return 2
        follow = not args.no_follow
        try:
            if args.record:
                return kit.view(args.record, follow, sys.stdout)
            if config.entry:
                return kit.view_tests(root, follow, sys.stdout)
            # The tester can write an entry after the view starts (#312).
            return kit.view_until_entry(root, config.record_path(root), follow, sys.stdout)
        except RecordError as e:
            print(f"nookku: {e}", file=sys.stderr)
            return 2
        except KeyboardInterrupt:
            return 0
    if args.command == "mcp":
        from nookku import mcp as server

        return server.serve(args.root.resolve())
    if args.command == "policy":
        return _policy(args.root.resolve(), args.action, args.key, args.value)
    if args.command == "hook":
        root = args.root.resolve() if args.root else None
        return kit.run_hook(root, args.harness, sys.stdin, sys.stdout)
    parser.print_help(sys.stderr)
    return 2


def _tests_dir_error(args: argparse.Namespace) -> str | None:
    """Keep --tests-dir in NOOKKU_TESTS_DIR, and check the folder of the tests. Return the error,
    or None. The hook checks the folder in each event, so that a bad value fails closed there."""
    try:
        if args.tests_dir is not None:
            state.set_tests_dir(args.tests_dir)
        if args.command != "hook":
            state.tests_dir((args.root or Path.cwd()).resolve())
    except state.TestsDirError as e:
        return str(e)
    return None


def _names(keys: list[str]) -> str:
    return ", ".join(keys) if keys else "none"


def _test_folder(root: Path, test: str | None, refusal: bool = False) -> Path | None:
    """The folder of a TEST argument: a test id or the path of a test folder. With no argument,
    the latest test. If there is no such test, print an error that names the expected argument
    and return None. With `refusal`, the argument can also name a sealed refusal record."""
    try:
        folder = kit.existing_test(root, kit.parse_test_arg(root, test), refusal) if test else None
    except kit.TranscriptError as e:
        print(f"nookku: {e}", file=sys.stderr)
        return None
    folder = folder or bridge.latest_test(root)
    if folder is None or not folder.is_dir():
        print(f"nookku: no test folder. {kit.TESTS_HELP}", file=sys.stderr)
        return None
    return folder


def _trace_command(
    root: Path,
    test: str | None,
    as_json: bool,
    egress: Path | None = None,
    gate: tuple[str, list[str], str | None, float] | None = None,
    verdict_gate: bool = False,
    otlp_file: Path | None = None,
    otlp_endpoint: str | None = None,
    inference: Path | None = None,
    ingress: Path | None = None,
) -> int:
    folder = _test_folder(root, test)
    if folder is None:
        return 2
    if not (folder / "manifest.json").exists():
        print("nookku: no test folder with a manifest.", file=sys.stderr)
        return 2
    check = seal.verify(folder)
    rebuilt = ("trace.jsonl", "findings.json", performance.FILE, verdict.FILE)
    sources = [x for k in ("changed", "missing", "added") for x in check[k] if x not in rebuilt]
    # A rebuild changes only the trace files. It needs sources that agree with an intact seal.
    broken = sources or check["copy"] in ("different", "missing") or not check["sealed"]
    if (check["sealed"] or check["copy"] != "none") and broken:
        print(f"nookku: the trace was not rebuilt. {seal.summary(check)}", file=sys.stderr)
        return 2
    names = list(rebuilt)
    inferred = None
    if inference is not None:
        try:
            inferred = openinference.import_bytes(inference)
        except RecordError as e:
            print(f"nookku: the trace was not rebuilt. {e}", file=sys.stderr)
            return 2
    if egress is not None:
        # Check the spans before the copy, so a file that the trace cannot read does not go into
        # the test folder (SPEC.md section 8.8).
        try:
            data = egress.read_bytes()
            manifest = read_manifest(folder)
            keys = trace.trace_keys(manifest)
            start, end = manifest.get("started"), manifest.get("ended")
            egress_spans.parse(data, egress, start, end, keys["egress_ignore"])
        except OSError as e:
            print(f"nookku: the trace was not rebuilt. {egress}: {e.strerror}", file=sys.stderr)
            return 2
        except RecordError as e:
            print(f"nookku: the trace was not rebuilt. {e}", file=sys.stderr)
            return 2
    if ingress is not None:
        # The same check before the copy, for the ingress spans (SPEC.md section 8.12).
        try:
            spans = ingress.read_bytes()
            manifest = read_manifest(folder)
            start, end = manifest.get("started"), manifest.get("ended")
            ingress_spans.parse(spans, ingress, start, end, lambda ts: None, 0)
        except OSError as e:
            print(f"nookku: the trace was not rebuilt. {ingress}: {e.strerror}", file=sys.stderr)
            return 2
        except RecordError as e:
            print(f"nookku: the trace was not rebuilt. {e}", file=sys.stderr)
            return 2
    if gate is not None:
        # The gateway logs become a source of the trace (SPEC.md section 8.9).
        try:
            source, aliases, tag, skew = gate
            gateway.load(folder, read_manifest(folder), source, aliases, tag, skew=skew)
        except (gateway.GatewayError, RecordError) as e:
            print(f"nookku: the gateway logs were not read: {e}", file=sys.stderr)
            return 2
        names.append(gateway.FILE)
    if egress is not None:
        # The copy comes after the gateway read, so a failed read leaves no new file.
        try:
            egress_spans.copy_in(data, folder)
        except OSError as e:
            print(f"nookku: the trace was not rebuilt. {egress}: {e.strerror}", file=sys.stderr)
            return 2
        names.append(egress_spans.FILE)
    if ingress is not None:
        try:
            egress_spans.copy_in(spans, folder, ingress_spans.FILE)
        except OSError as e:
            seal.update(folder, [n for n in names if n not in rebuilt])
            print(f"nookku: the trace was not rebuilt. {ingress}: {e.strerror}", file=sys.stderr)
            return 2
        names.append(ingress_spans.FILE)
    if inferred is not None:
        try:
            egress_spans.copy_in(inferred, folder, openinference.FILE)
        except OSError as e:
            seal.update(folder, [n for n in names if n not in rebuilt])
            print(f"nookku: the trace was not rebuilt. {inference}: {e.strerror}", file=sys.stderr)
            return 2
        names.append(openinference.FILE)
    try:
        report = trace.build(folder)
    except RecordError as e:
        # The copied spans and the gateway logs passed their checks, so the seal takes them, and
        # the next rebuild does not see them as files that were added after the end.
        seal.update(folder, [n for n in names if n not in rebuilt])
        print(f"nookku: the trace was not rebuilt. {e}", file=sys.stderr)
        return 2
    try:
        performance.build(folder)
    except Exception as e:
        # The seal keeps the hash of the old file, so a changed old file shows as changed.
        print(f"nookku: {performance.FILE} was not rebuilt: {e!r}", file=sys.stderr)
        names.remove(performance.FILE)
    try:
        found: dict[str, Any] | None = verdict.build(folder)
    except Exception as e:
        # The seal keeps the hash of the old file. With --verdict, the command fails closed.
        print(f"nookku: {verdict.FILE} was not rebuilt: {e!r}", file=sys.stderr)
        names.remove(verdict.FILE)
        found = None
    seal.update(folder, names)
    code = 0
    if verdict_gate and found is not None:
        # The exit code uses only a verdict that agrees with the copy of the seal (SPEC.md
        # section 7.14), not the file as another user can leave it.
        found, why = verdict.checked(folder)
        if found is None:
            print(f"nookku: the verdict cannot be used. {why}", file=sys.stderr)
    if verdict_gate:
        code = 0 if found is not None and found["verdict"] == verdict.PASS else 1
    if as_json:
        print(json.dumps(report, indent=1, ensure_ascii=False))
    else:
        print(trace.summary(report))
        for line in trace.finding_lines(report):
            print(line)
        if verdict.shown(found, verdict_gate):
            print(verdict.summary(found))
        print(f"File: {folder / 'trace.jsonl'}")
    # The export runs after the output, so a failed export still shows the trace and the verdict.
    if otlp_file is not None or otlp_endpoint is not None:
        from nookku import genai_export

        try:
            exported = genai_export.build(folder, report)
            if otlp_file is not None:
                genai_export.write(otlp_file, folder, exported)
            if otlp_endpoint is not None:
                genai_export.send(otlp_endpoint, exported)
        except (OSError, RecordError, genai_export.ExportError) as e:
            print(f"nookku: the OTLP trace was not exported. {e}", file=sys.stderr)
            return 2
    return code


def _chat_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    page = sub.add_parser(
        "chat", aliases=[OLD_CHAT], help="serve the chat page: talk to the agent of a test"
    )
    page.add_argument("--root", type=Path, default=Path.cwd())
    page.add_argument(
        "--port", type=int, default=0, help="the port on 127.0.0.1 (default: a free port)"
    )
    # The page server that start starts (#328). Internal options: they have no help.
    page.add_argument("--auto-test", help=argparse.SUPPRESS)
    page.add_argument("--status-fd", type=int, help=argparse.SUPPRESS)
    page.add_argument("--print-url", action="store_true", help=argparse.SUPPRESS)
    page.add_argument(
        "--open",
        action="store_true",
        help="open the chat page of the running test in the browser; print no URL",
    )
    page.add_argument("--stop", action="store_true", help="stop the page server of this project")
    page.add_argument(
        "--no-idle-stop",
        action="store_true",
        help="do not stop the page after 15 minutes with no use and no test",
    )


def _chat_command(args: argparse.Namespace) -> int:
    """nookku chat: the chat page on 127.0.0.1 (SPEC.md section 5, "Chat page")."""
    from nookku import page

    if args.stop:
        from nookku import page_auto

        code, text = page_auto.stop(args.root.resolve())
        print(text, file=sys.stderr if code else sys.stdout, flush=True)
        return code
    if args.open:
        from nookku import page_open

        code, text = page_open.open_chat(args.root.resolve())
        print(text, flush=True)
        return code
    if args.auto_test is not None and args.status_fd is not None:
        from nookku import page_auto

        return page_auto.serve(args.root.resolve(), args.auto_test, args.status_fd, args.print_url)
    return page.serve(args.root.resolve(), args.port, idle_stop=not args.no_idle_stop)


def _adjudicate_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    adj = sub.add_parser(
        "adjudicate", help="record the decision of a person about an answer key mismatch"
    )
    adj.add_argument("test", help="the test id or the path of the test folder")
    adj.add_argument("--turn", type=int, required=True, help="the turn of the mismatch")
    adj.add_argument("--outcome", required=True, help="agent_wrong, key_wrong or both_acceptable")
    adj.add_argument("--reason", required=True, help="why the outcome is correct")
    adj.add_argument("--author", help="your name (default: the login name of the OS user)")
    adj.add_argument("--root", type=Path, default=Path.cwd())


class _Sealed:
    """The records of a test folder for a command of a person that writes a file after the
    seal: `nookku adjudicate` and `nookku evaluation` (SPEC.md sections 7.17 and 9.4).

    Another user can write the tests folder. Thus the command reads each record one time, uses
    only bytes that have the SHA-256 of the seal, and gives the seal the SHA-256 of the bytes
    that it wrote, not of a file that it reads again."""

    PERSON = (answer_key.ADJUDICATIONS, issues.FILE)

    def __init__(self, folder: Path) -> None:
        """Raise ValueError if the seal is not intact or a record is not the record of the seal."""
        check = seal.verify(folder)
        if not check["intact"]:
            # A person row is a decision about sealed records, so the seal must be intact first.
            raise ValueError(seal.summary(check))
        before = seal.trusted(folder)
        if before is None:
            raise ValueError("The test folder has no valid seal.")
        self.folder, self.before = folder, before
        files = before["files"]
        records = verdict.MANIFEST, verdict.FINDINGS
        self.data: dict[str, bytes | None] = {
            name: seal.sealed_bytes(folder, files, name) for name in records
        }
        for name in self.PERSON:
            path = folder / name
            if path.is_symlink():
                raise ValueError(f"{name} is a symlink.")
            if name in files:
                self.data[name] = seal.sealed_bytes(folder, files, name)
            elif path.exists():
                raise ValueError(f"{name} is not a file of the seal.")
            else:
                self.data[name] = None
        manifest = loads((self.data[verdict.MANIFEST] or b"").decode("utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError(f"{verdict.MANIFEST} is not a JSON object.")
        self.manifest: dict[str, Any] = manifest

    def write(self, name: str, data: bytes) -> tuple[dict[str, Any] | None, bool]:
        """Write the person file `name`, build the verdict again from the bytes of the seal and
        the new bytes, and update the seal and its copy. Return the verdict, or None if it was
        not written, and False if the seal was not updated. Raise OSError if the command could
        not write the file."""
        seal.replace_file(self.folder / name, data)
        self.data[name] = data
        new = {name: seal.sha256_of(data)}
        found: dict[str, Any] | None
        try:
            found = verdict.compute(
                self.folder.name,
                self.manifest,
                [],
                self.data[verdict.FINDINGS],
                self.data[answer_key.ADJUDICATIONS],
                self.data[issues.FILE],
            )
            built = verdict.file_text(found).encode("utf-8")
            seal.replace_file(self.folder / verdict.FILE, built)
            new[verdict.FILE] = seal.sha256_of(built)
        except Exception as e:
            # The seal keeps the hash of the old verdict, so the test fails closed with --verdict.
            print(f"nookku: {verdict.FILE} was not rebuilt: {e!r}", file=sys.stderr)
            found = None
        try:
            sealed = seal.change(self.folder, self.before, new)
        except OSError as e:
            print(f"nookku: the seal was not updated: {e!r}", file=sys.stderr)
            return found, False
        if not sealed:
            # The seal breaks, so no command uses the verdict of the test (section 7.14).
            text = "A sealed file of the test folder changed during the command."
            print(f"nookku: the seal was not updated. {text}", file=sys.stderr)
            return found, False
        return found, True


def _person_name(given: str | None) -> str | None:
    """The name of the person of a command: `--author`, else the login name of the OS user."""
    import getpass

    if given is not None:
        return given
    try:
        return getpass.getuser()
    except (OSError, KeyError, ImportError):
        return None


def _adjudicate_command(args: argparse.Namespace) -> int:
    """nookku adjudicate: add one row to adjudications.jsonl of a test, build the verdict again
    and update the seal (SPEC.md section 7.17). Exit 2 if the command writes no row."""
    no = "nookku: no adjudication was written."
    if args.outcome not in answer_key.OUTCOMES:
        text = "The outcome must be " + ", ".join(answer_key.OUTCOMES) + "."
        print(f"{no} {text}", file=sys.stderr)
        return 2
    folder = _test_folder(args.root.resolve(), args.test)
    if folder is None:
        return 2
    try:
        records = _Sealed(folder)
    except ValueError as e:
        print(f"{no} {e}", file=sys.stderr)
        return 2
    author = _person_name(args.author)
    if author is None:
        print(f"{no} Give your name with --author.", file=sys.stderr)
        return 2
    try:
        report = loads((records.data[verdict.FINDINGS] or b"").decode("utf-8"))
    except ValueError:
        report = None
    mismatches = answer_key.mismatches_of(report)
    if mismatches is None:
        text = "findings.json has no answers list. Build the trace again with nookku trace."
        print(f"{no} {text}", file=sys.stderr)
        return 2
    if args.turn not in mismatches:
        print(f"{no} Turn {args.turn} has no answer key mismatch.", file=sys.stderr)
        return 2
    try:
        row = answer_key.adjudication(
            args.turn, mismatches[args.turn], args.outcome, args.reason, author
        )
        old = records.data[answer_key.ADJUDICATIONS] or b""
        found, sealed = records.write(
            answer_key.ADJUDICATIONS, answer_key.with_adjudication(old, row)
        )
    except (OSError, ValueError) as e:
        print(f"{no} {e}", file=sys.stderr)
        return 2
    if not sealed:
        return 1
    print(f"Test {folder.name}, turn {args.turn}: {args.outcome}, by {author}.")
    print(verdict.summary(found))
    return 0 if found is not None else 1


def _evaluation_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    ev = sub.add_parser(
        "evaluation", help="write the issue rows of an evaluation to evaluation.json"
    )
    ev.add_argument(
        "action",
        choices=["import", "add"],
        help="import: the rows of the issue table of report.md, as model rows. "
        "add: one row of a person",
    )
    ev.add_argument("test", help="the test id or the path of the test folder")
    ev.add_argument("--class", dest="cls", help="add: the issue class (SPEC.md section 9.3)")
    ev.add_argument("--turn", type=int, help="add: the turn of the issue (default: no turn)")
    ev.add_argument("--evidence", help="add: a trace.jsonl:N line, a turn or a source line")
    ev.add_argument("--text", help="add: the issue")
    ev.add_argument("--author", help="add: your name (default: the login name of the OS user)")
    ev.add_argument("--root", type=Path, default=Path.cwd())


def _evaluation_command(args: argparse.Namespace) -> int:
    """nookku evaluation: write evaluation.json of a test, build the verdict again and update
    the seal (SPEC.md section 9.4). `import` writes the rows of the issue table of report.md as
    model rows, and `add` writes one human row. The command sets the author type, and the text
    of a row never sets it. Exit 2 if the command writes no row."""
    no = "nookku: no issue row was written."
    folder = _test_folder(args.root.resolve(), args.test)
    if folder is None:
        return 2
    try:
        records = _Sealed(folder)
        old = records.data[issues.FILE]
        record: dict[str, Any] | None = None
        if old is not None:
            record, problem = issues.read(old)
            if record is None:
                raise ValueError(f"{problem}.")
        rows = record["issues"] if record is not None else []
        report = issues.read_report(folder)
        if args.action == "import":
            if report is None:
                raise ValueError(f"The test folder has no {issues.REPORT}. Run the evaluation.")
            # The model rows of report.md replace the model rows, and the human rows stay.
            people = [r for r in rows if r["author"] == "human"]
            rows = issues.model_rows(report) + people
        else:
            name = _person_name(args.author)
            if name is None:
                raise ValueError("Give your name with --author.")
            if args.cls is None or args.evidence is None or args.text is None:
                raise ValueError("Give --class, --evidence and --text.")
            known = record["report"] if record is not None else None
            if report is not None and (known is None or seal.sha256_of(report) != known):
                raise ValueError(
                    f"{issues.REPORT} has rows that evaluation.json does not have. "
                    f"Run: nookku evaluation import {folder.name}"
                )
            rows = [*rows, issues.row(args.cls, args.turn, args.evidence, args.text, name)]
        if len(rows) > issues.MAX_ROWS:
            raise ValueError(f"evaluation.json can have {issues.MAX_ROWS} rows at most.")
        shown = None if report is None else issues.with_person_part(report, rows)
        if shown is not None and len(shown) > issues.MAX_REPORT:
            raise ValueError(
                f"The new {issues.REPORT} would have {len(shown)} bytes. "
                f"The limit is {issues.MAX_REPORT} bytes. Shorten the report and import it again."
            )
        test = records.manifest.get("test")
        data = issues.file_bytes(
            test if isinstance(test, str) else folder.name,
            None if shown is None else seal.sha256_of(shown),
            rows,
        )
        found, sealed = records.write(issues.FILE, data)
    except (OSError, ValueError) as e:
        print(f"{no} {e}", file=sys.stderr)
        return 2
    if not sealed:
        return 1
    code = 0 if found is not None else 1
    if shown is not None and shown != report:
        try:
            # report.md is not sealed. evaluation.json keeps the SHA-256 of these bytes.
            seal.replace_file(folder / issues.REPORT, shown)
        except OSError as e:
            print(f"nookku: {issues.REPORT} was not written: {e!r}", file=sys.stderr)
            code = 1
    model = sum(1 for r in rows if r["author"] == "model")
    print(
        f"Test {folder.name}: {model} model rows and {len(rows) - model} human rows "
        f"in {issues.FILE}."
    )
    print(verdict.summary(found))
    return code


def _script_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    scr = sub.add_parser("script", help="save a test as a script for nookku run --script")
    scr.add_argument("action", choices=["save"], help="save: write the said text of each turn")
    scr.add_argument(
        "test",
        nargs="?",
        help="the test id or the path of the test folder (default: the latest test)",
    )
    scr.add_argument("--root", type=Path, default=Path.cwd())


def _script_command(args: argparse.Namespace) -> int:
    """nookku script save: write a test as a script (SPEC.md section 7.10)."""
    from nookku import script_save

    root = args.root.resolve()
    folder = _test_folder(root, args.test)
    if folder is None:
        return 2
    try:
        path, count = script_save.save(root, folder.name)
    except script_save.SaveError as e:
        print(f"nookku: the script was not saved. {e}", file=sys.stderr)
        return 1
    print(f"Saved {count} messages of test {folder.name} to {path}")
    print(f"Run it with: {script_save.run_text(root, path)}")
    return 0


def _export_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    exp = sub.add_parser("export", help="write a test as one HTML file to share")
    exp.add_argument(
        "test",
        nargs="?",
        help="the test id or the path of the test folder (default: the latest test)",
    )
    exp.add_argument("--root", type=Path, default=Path.cwd())
    exp.add_argument(
        "--out", type=Path, help="the HTML file to write (default: <test id>.html here)"
    )


def _export_command(args: argparse.Namespace) -> int:
    """nookku export: write a test as one HTML file (SPEC.md section 5, "Export")."""
    from nookku import export

    root = args.root.resolve()
    folder = _test_folder(root, args.test)
    if folder is None:
        return 2
    out = args.out or Path(f"{folder.name}.html")
    try:
        path = export.write(root, folder, out)
    except export.ExportError as e:
        print(f"nookku: the export was not written. {e}", file=sys.stderr)
        return 1
    print(f"Wrote test {folder.name} to {path}")
    return 0


# After a scripted test: the lines and the JSON part that nookku replay adds to the result.
AfterRun = Callable[[Path, Path], tuple[list[str], dict[str, Any]]]


def _run_command(
    args: argparse.Namespace,
    after: AfterRun | None = None,
    egress: dict[str, Any] | None = None,
    play: Path | None = None,
) -> int:
    """nookku run --script: a scripted test (SPEC.md section 7.10). `after` gets the root and
    the test folder, and gives more lines and more JSON keys. `egress` is the recorded egress
    answer of a replay, else the test uses the pending answer (SPEC.md section 7.11). With
    `play`, the HTTP proxies answer from the records of that base test folder."""
    root = args.root.resolve()
    persona = getattr(args, "persona", None)
    given = args.script if persona is None else persona
    path = given if given.is_absolute() else Path.cwd() / given
    gate = getattr(args, "verdict", False)
    try:
        if persona is not None:
            passed, lines, folder = bridge.run_persona(root, path, args.entry, gate=gate)
        else:
            passed, lines, folder = bridge.run_script(
                root, path, args.entry, egress, gate=gate, play=play
            )
    except bridge.BridgeError as e:
        print(json.dumps({"error": str(e)}) if args.json else f"nookku: {e}")
        return 1
    more: dict[str, Any] = {}
    if after is not None:
        added, more = after(root, folder)
        lines = [*lines, *added]
    show = evaluation.enabled(root) if args.evaluate is None else args.evaluate
    prompt = evaluation.prompt(folder) if show else None
    if args.json:
        print(json.dumps({"pass": passed, "report": lines, "evaluation": prompt, **more}))
    else:
        print("\n".join(lines))
        if prompt:
            print(f"\n{prompt}")
    return 0 if passed else 1


def _replay_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    rep = sub.add_parser("replay", help="run a saved script again, and show the changed replies")
    rep.add_argument("script", type=Path, help="the script file, as nookku script save writes it")
    rep.add_argument(
        "--base", help="the test id to compare with (default: the name of the script file)"
    )
    rep.add_argument("--entry", help="the name of an entry in the config key entries")
    rep.add_argument(
        "--recorded",
        action="store_true",
        help="answer each HTTP call of the app with the recorded response of the base test",
    )
    rep.add_argument(
        "--verdict",
        action="store_true",
        help="exit with 1 if the verdict is not pass (SPEC.md section 7.14)",
    )
    rep.add_argument("--root", type=Path, default=Path.cwd())
    rep.add_argument("--json", action="store_true", help="print the result as JSON")
    rep.add_argument(
        "--evaluate",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="print the evaluation prompt at the end (default: the config key evaluate)",
    )


def _replay_command(args: argparse.Namespace) -> int:
    """nookku replay: run a script as nookku run --script does, then compare the new test with
    the source test of the script (SPEC.md section 7.10, "Replay")."""
    from nookku import replay

    root = args.root.resolve()
    try:
        old = replay.base(root, args.script, args.base)
    except replay.ReplayError as e:
        print(json.dumps({"error": str(e)}) if args.json else f"nookku: {e}")
        return 2
    if args.recorded and old is None:
        need = "--recorded needs a base test: give --base, or a script of nookku script save."
        print(json.dumps({"error": need}) if args.json else f"nookku: {need}")
        return 2
    # Color only for a person at a terminal (https://no-color.org).
    color = not args.json and sys.stdout.isatty() and "NO_COLOR" not in os.environ
    return _run_command(
        args,
        lambda root, new: replay.report(root, old, new, color),
        replay.egress(old),
        play=old if args.recorded else None,
    )


def _gate_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    top = sub.add_parser("gate", help="run a declared set of scripted tests, or verify a result")
    kinds = top.add_subparsers(dest="gate_command", metavar="COMMAND", required=True)
    run = kinds.add_parser("run", help="run each test of a gate file and write one result")
    run.add_argument("file", type=Path, help="the gate file (SPEC.md section 7.15)")
    run.add_argument("--subject", required=True, help="the digest of the tested thing")
    verify = kinds.add_parser("verify", help="check a gate result against its seal")
    verify.add_argument("gate", nargs="?", help="a gate id or folder (default: the newest)")
    for cmd in (run, verify):
        cmd.add_argument("--root", type=Path, default=Path.cwd())
        cmd.add_argument("--json", action="store_true", help="print the result as JSON")
        cmd.add_argument("--tests-dir", metavar="PATH", help=TESTS_DIR_HELP)


def _gate_command(args: argparse.Namespace) -> int:
    """nookku gate run and nookku gate verify (SPEC.md section 7.15). The exit code uses only
    a result that `verify` accepts."""
    from nookku import gate

    def say(text: str, data: dict[str, Any]) -> None:
        print(json.dumps(data) if args.json else text)

    error = _tests_dir_error(args)
    if error is not None:
        say(f"nookku: {error}", {"error": error})
        return 2
    root = args.root.resolve()
    lines: list[str] = []
    if args.gate_command == "run":
        path = args.file if args.file.is_absolute() else Path.cwd() / args.file
        try:
            folder, lines = gate.run(root, path, args.subject)
        except (gate.GateError, bridge.BridgeError) as e:
            say(f"nookku: {e}", {"error": str(e)})
            return 2
    else:
        found = gate.find(root, args.gate)
        if found is None:
            text = "no gate folder" if args.gate is None else f"no gate folder {args.gate}"
            say(f"nookku: {text}", {"error": text})
            return 2
        folder = found
    report, why = gate.verify(folder)
    head = [*lines, f"Gate {folder.name}: {folder}"]
    if report is None:
        text = f"The gate result cannot be used. {why}"
        say("\n".join([*head, f"FAIL: {text}"]), {"gate": str(folder), "error": text})
        return 1 if args.gate_command == "run" else 2
    say("\n".join([*head, *gate.summary(report)]), {"gate": str(folder), "result": report})
    if report["verdict"] == gate.INCONCLUSIVE:
        return gate.INCONCLUSIVE_EXIT
    return 0 if report["verdict"] == gate.PASS else 1


def _differential_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    top = sub.add_parser(
        "differential", help="run one case set on 2 subjects and compare the replies"
    )
    kinds = top.add_subparsers(dest="differential_command", metavar="COMMAND", required=True)
    run = kinds.add_parser("run", help="run the case set on subject a and b, and write a result")
    run.add_argument("--script", type=Path, required=True, help="the case set (a script file)")
    for side in ("a", "b"):
        run.add_argument(f"--entry-{side}", required=True, help=f"the entry name of subject {side}")
        run.add_argument(f"--subject-{side}", required=True, help=f"the digest of subject {side}")
    run.add_argument("--match", required=True, help="exact or number (SPEC.md section 7.17)")
    run.add_argument("--field", default="", help="the dot path of the value in the reply JSON")
    run.add_argument("--tolerance", help="the most difference for the match number, such as 0.5")
    verify = kinds.add_parser("verify", help="check a differential result against its seal")
    verify.add_argument("differential", nargs="?", help="an id or folder (default: the newest)")
    for cmd in (run, verify):
        cmd.add_argument("--root", type=Path, default=Path.cwd())
        cmd.add_argument("--json", action="store_true", help="print the result as JSON")
        cmd.add_argument("--tests-dir", metavar="PATH", help=TESTS_DIR_HELP)


def _differential_command(args: argparse.Namespace) -> int:
    """nookku differential run and nookku differential verify (SPEC.md section 7.19). The exit
    code uses only a result that `verify` accepts."""
    from nookku import differential

    def say(text: str, data: dict[str, Any]) -> None:
        print(json.dumps(data) if args.json else text)

    error = _tests_dir_error(args)
    if error is not None:
        say(f"nookku: {error}", {"error": error})
        return 2
    root = args.root.resolve()
    lines: list[str] = []
    if args.differential_command == "run":
        path = args.script if args.script.is_absolute() else Path.cwd() / args.script
        subjects = [(args.entry_a, args.subject_a), (args.entry_b, args.subject_b)]
        try:
            rule = differential.rule_of(args.field, args.match, args.tolerance)
            folder, lines = differential.run(root, path, subjects, rule)
        except (differential.DifferentialError, bridge.BridgeError) as e:
            say(f"nookku: {e}", {"error": str(e)})
            return 2
    else:
        found = differential.find(root, args.differential)
        if found is None:
            name = args.differential
            text = "no differential folder" + ("" if name is None else f" {name}")
            say(f"nookku: {text}", {"error": text})
            return 2
        folder = found
    report, why = differential.verify(folder)
    head = [*lines, f"Differential run {folder.name}: {folder}"]
    if report is None:
        text = f"The differential result cannot be used. {why}"
        say("\n".join([*head, f"FAIL: {text}"]), {"differential": str(folder), "error": text})
        return 1 if args.differential_command == "run" else 2
    body = "\n".join([*head, *differential.summary(report)])
    say(body, {"differential": str(folder), "result": report})
    return 0 if report["verdict"] == differential.PASS else 1


def _dashboard_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    from nookku import api

    top = sub.add_parser(
        "dashboard", help="serve the read-only API and a dashboard of the runs and gate runs"
    )
    top.add_argument("--root", type=Path, default=Path.cwd())
    top.add_argument("--host", default=api.DEFAULT_HOST, help="the address (default: 127.0.0.1)")
    top.add_argument(
        "--port", type=int, default=api.DEFAULT_PORT, help="the port, or 0 for a free port"
    )
    top.add_argument("--site", type=Path, help="the folder of the static files of a dashboard")
    top.add_argument(
        "--allow-host",
        action="append",
        default=[],
        metavar="NAME:PORT",
        help="also accept this Host header, for a server that is not on 127.0.0.1",
    )


def _dashboard_command(args: argparse.Namespace) -> int:
    """nookku dashboard: serve the read-only API (docs/reference/api.md) and the files of
    --site, until Ctrl-C."""
    from nookku import api

    error = _tests_dir_error(args)
    if error is not None:
        print(f"nookku: {error}", file=sys.stderr)
        return 2
    if args.site is not None and not (args.site / "index.html").is_file():
        print(f"nookku: {args.site} has no index.html", file=sys.stderr)
        return 2
    try:
        server = api.Server(args.root.resolve(), args.host, args.port, args.site, args.allow_host)
    except OSError as e:
        print(f"nookku: cannot listen on {args.host}:{args.port}: {e}", file=sys.stderr)
        return 2
    if args.host not in ("127.0.0.1", "::1", "localhost"):
        print(
            "nookku: the dashboard has no TLS. Each person who can reach "
            f"{server.url} can read the token and the records on the network "
            "(docs/reference/api.md).",
            file=sys.stderr,
        )
    # The token goes only to this terminal. The `open` address has it in the fragment, which a
    # browser does not send to a server.
    shown = {
        "url": server.url,
        "api": server.url + api.PREFIX[1:],
        "token": server.token,
        "open": f"{server.url}#token={server.token}",
    }
    print(json.dumps(shown), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _waiting(test: str) -> str:
    return f"Ending test {test}. Waiting up to {bridge.END_WAIT:g} s for the bridge to stop."


def _test_command(args: argparse.Namespace) -> int:
    root = args.root.resolve()
    if args.command == "start":
        try:
            cur = bridge.start(root, args.tester_session)
        except bridge.BridgeError as e:
            print(json.dumps({"error": str(e)}) if args.json else f"nookku: {e}")
            return 1
        kit.set_mode(root, True)
        if args.json:
            print(json.dumps(state.public(cur)))
        else:
            print(f"Test {cur['test']} started on {cur['tap_url']}. Relay mode is on.")
            print(kit.end_ways(root))
            print(bridge.egress_text(Path(cur["dir"])))
            if key_note := bridge.key_text(Path(cur["dir"])):
                print(key_note)
        _start_page(root, cur["test"], sys.stderr if args.json else sys.stdout)
        return 0
    if args.command == "end":
        kit.set_mode(root, False)
        running = bridge.current(root)
        if running is not None and not (args.json or args.evaluation):
            print(_waiting(running["test"]), flush=True)
        ended = bridge.end(root)
        # Only the end with the evaluation stops the chat page of the test (SPEC.md section 5).
        _end_page(root, stop=args.evaluation)
        text = bridge.summary(ended) if ended else "No test runs. Relay mode is off."
        if args.evaluation:
            folder = evaluation.pending(root)
            prompt = evaluation.prompt(folder) if folder else None
            note = evaluation.config_note(root) if folder is None else None
            if note:
                text = f"{text}\n{note}"
            print(json.dumps({"text": text, "evaluation": prompt}, ensure_ascii=False))
        elif args.json:
            print(json.dumps(ended))
        else:
            print(text)
            if ended and evaluation.pending(root):
                print("To evaluate the test, type this prompt in your harness: nookku end")
            elif note := evaluation.config_note(root):
                # Also after a test that ended before: the tester types nookku end again after
                # the fix of the file.
                print(note)
        return 0
    if args.command == "status":
        running = bridge.current(root)
        if args.json:
            on = kit.is_on(root)
            # text is the status line of the plugin, on one line, and attachments is the text
            # that refuses a prompt with an attachment. Each is null if relay mode is off.
            line = kit.status(root).removeprefix("nookku: ").replace("\n", " ") if on else None
            refuse = kit.ATTACHMENTS_REASON if on else None
            test = state.public(running) if running else None
            # stopped names the test that stopped with no end, or is null (#396).
            folder = kit.stopped(root)
            stopped = {"test": folder.name, "folder": str(folder)} if folder else None
            from nookku import page_open

            # pane is the data of the pane of the plugin (#348). It holds no secret.
            pane = page_open.pane_state(root)
            print(
                json.dumps(
                    {
                        "on": on,
                        "test": test,
                        "text": line,
                        "attachments": refuse,
                        "pane": pane,
                        "stopped": stopped,
                    }
                )
            )
        else:
            print(kit.status(root).removeprefix("nookku: "))
        return 0
    try:
        passed, lines = bridge.check(root)
    except bridge.BridgeError as e:
        print(f"nookku: {e}")
        return 1
    print(json.dumps({"pass": passed, "report": lines}) if args.json else "\n".join(lines))
    return 0 if passed else 1


def _start_page(root: Path, test: str, out: TextIO) -> None:
    """Start the chat page with the test (#328). A page that fails does not stop the test."""
    from nookku import page_auto

    text = page_auto.after_start(root, test, out)
    if text:
        print(text, file=out, flush=True)


def _end_page(root: Path, stop: bool) -> None:
    """Stop the chat page of the test if stop is True (#328, #391)."""
    from nookku import page_auto

    error = page_auto.after_end(root, stop)
    if error:
        print(error, file=sys.stderr, flush=True)


def _policy(root: Path, action: str | None, key: str | None, value: str | None) -> int:
    """Print the policy keys, or change one key (SPEC.md section 7.9)."""
    from nookku import policy

    try:
        if action is None:
            if key is not None:
                print("usage: nookku policy [set KEY VALUE]", file=sys.stderr)
                return 2
            values = policy.read(root)
        elif key is None or value is None:
            print("usage: nookku policy set KEY VALUE", file=sys.stderr)
            return 2
        else:
            values = policy.set_key(root, key, value)
            if key == "guard_reads" and values[key]:
                print(policy.READS_WARNING, file=sys.stderr)
    except (policy.PolicyError, OSError) as e:
        print(f"nookku: {e}", file=sys.stderr)
        return 1
    print(json.dumps(values, indent=1, sort_keys=True))
    return 0
