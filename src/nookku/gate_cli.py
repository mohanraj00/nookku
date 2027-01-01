"""The gate run and verify commands (SPEC.md section 7.15)."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any

from nookku import bridge, gate_compare_cli, gate_release_cli, gate_trust, gate_write, seal


def add_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser], tests_help: str) -> None:
    top = sub.add_parser("gate", help="run a declared set of scripted tests, or verify a result")
    kinds = top.add_subparsers(dest="gate_command", metavar="COMMAND", required=True)
    run = kinds.add_parser("run", help="run each test of a gate file and write one result")
    run.add_argument("file", type=Path, help="the gate file (SPEC.md section 7.15)")
    run.add_argument("--subject", required=True, help="the digest of the tested thing")
    run.add_argument(
        "--variant",
        action="append",
        default=[],
        metavar="NAME=DIGEST",
        help="the digest of a fault variant of the gate file",
    )
    run.add_argument(
        "--previous-cases",
        metavar="SHA256",
        help="the SHA-256 of the earlier gate file that the required cases name",
    )
    run.add_argument("--plan", metavar="SHA256", help="the digest of the fixed plan of the run")
    run.add_argument("--retry-reason", metavar="TEXT", help="why the plan runs a later attempt")
    run.add_argument("--entry-account", help="the dedicated Linux account for the entry")
    run.add_argument("--entry-pod", action="store_true", help="run each entry in its own pod")
    verify = kinds.add_parser("verify", help="check a gate result against its seal")
    verify.add_argument("gate", nargs="?", help="a gate id or folder (default: the newest)")
    verify.add_argument("--entry-trust", choices=["untrusted"], help="require the entry mode")
    verify.add_argument(
        "--no-entry-supplied", action="store_true", help="require empty entry-supplied lists"
    )
    plan = kinds.add_parser("plan", help="fix the plan of gate runs before the first run")
    plan.add_argument("file", type=Path, help="the plan file (SPEC.md section 7.21)")
    plan.add_argument("--subject", required=True, help="the digest of the tested thing")
    plan.add_argument("--previous", metavar="SHA256", help="the digest of the earlier plan")
    plan.add_argument("--reason", metavar="TEXT", help="why the plan changed")
    gate_release_cli.add_parser(kinds)
    gate_compare_cli.add_parser(kinds)
    for cmd in (run, verify, plan):
        cmd.add_argument("--root", type=Path, default=Path.cwd())
        cmd.add_argument("--json", action="store_true", help="print the result as JSON")
        cmd.add_argument("--tests-dir", metavar="PATH", help=tests_help)


def _digests(given: list[str]) -> dict[str, str]:
    """The digest of each `--variant NAME=DIGEST`. Raise GateError."""
    from nookku import gate

    out: dict[str, str] = {}
    for text in given:
        name, equals, digest = text.partition("=")
        if not equals:
            raise gate.GateError(f"--variant must have the form NAME=DIGEST: {text}")
        if name in out:
            raise gate.GateError(f"--variant names {name} 2 times")
        out[name] = digest
    return out


@contextmanager
def _ended_by_signal() -> Iterator[None]:
    """End the current test before SIGTERM or SIGINT ends the gate run (SPEC.md section 7.15, "A
    stop of the gate"). The run then has no result."""
    got: list[int] = []

    gate_write.SEALING.clear()

    def stop(sig: int, _: object) -> None:
        if gate_write.SEALING.is_set():
            # The run is complete. It prints its result and exits with the code of the result.
            return
        # A second signal must not stop the end of the test.
        for each in (signal.SIGTERM, signal.SIGINT):
            signal.signal(each, signal.SIG_IGN)
        got.append(sig)
        raise KeyboardInterrupt

    if threading.current_thread() is not threading.main_thread():
        # Only the main thread can set a handler.
        yield
        return
    old = {each: signal.signal(each, stop) for each in (signal.SIGTERM, signal.SIGINT)}
    try:
        yield
    except KeyboardInterrupt:
        if not got:
            raise
        print("nookku: the gate run stopped. It has no result.", file=sys.stderr, flush=True)
        signal.signal(got[0], signal.SIG_DFL)
        os.kill(os.getpid(), got[0])
    finally:
        for each, handler in old.items():
            signal.signal(each, handler)


def command(
    args: argparse.Namespace, tests_dir_error: Callable[[argparse.Namespace], str | None]
) -> int:
    """nookku gate run and nookku gate verify (SPEC.md section 7.15). The exit code uses only
    a result that `verify` accepts."""
    from nookku import gate

    if args.gate_command == "release":
        return gate_release_cli.command(args)
    if args.gate_command == "compare":
        return gate_compare_cli.command(args)

    def say(text: str, data: dict[str, Any]) -> None:
        print(json.dumps(data) if args.json else text)

    required = getattr(args, "entry_trust", None)
    strict = getattr(args, "no_entry_supplied", False)
    if strict and required is None:
        usage = "--no-entry-supplied requires --entry-trust untrusted."
        say(f"nookku: {usage}", {"error": usage})
        return 2
    error = tests_dir_error(args)
    if error is not None:
        say(f"nookku: {error}", {"error": error})
        return 2
    root = args.root.resolve()
    if args.gate_command == "plan":
        return _plan(args, root, say)
    if args.gate_command == "run":
        path = args.file if args.file.is_absolute() else Path.cwd() / args.file
        try:
            if args.entry_pod and args.entry_account is not None:
                raise gate.GateError(
                    "no test started: give --entry-account or --entry-pod, not the 2 options"
                )
            more: dict[str, Any] = {}
            if args.variant:
                more["variants"] = _digests(args.variant)
            if args.previous_cases is not None:
                more["previous"] = args.previous_cases
            if args.entry_pod:
                from nookku import gate_pod

                more["pod"] = gate_pod.starter()
            elif args.entry_account is not None:
                more["entry_account"] = args.entry_account
            if args.retry_reason is not None and args.plan is None:
                raise gate.GateError("no test started: --retry-reason needs --plan")
            run = gate.run
            if args.plan is not None:
                from nookku import gate_attempts

                run = partial(gate_attempts.run, sha=args.plan, reason=args.retry_reason)
            with _ended_by_signal():
                folder, lines = run(root, path, args.subject, **more)
                return _show(args, folder, lines, say)
        except seal.WriteError as e:
            print(f"nookku: {e}", file=sys.stderr)
            if args.json:
                say(str(e), {"error": str(e)})
            return 1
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
    return _show(args, folder, [], say)


def _plan(args: argparse.Namespace, root: Path, say: Callable[[str, dict[str, Any]], None]) -> int:
    """nookku gate plan (SPEC.md section 7.21). It runs no test."""
    from nookku import gate, gate_attempts

    path = args.file if args.file.is_absolute() else Path.cwd() / args.file
    try:
        sha, plan = gate_attempts.fix(root, path, args.subject, args.previous, args.reason)
    except (gate.GateError, bridge.BridgeError) as e:
        say(f"nookku: {e}", {"error": str(e)})
        return 2
    lines = [f"Plan {sha}: {gate_attempts.plan_path(root, sha)}"]
    for row in plan["gates"]:
        groups = [
            f"{g['test']} runs {g['runs']} times, at most {g['most_failures']} can fail"
            for g in row["groups"]
        ]
        lines.append(f"Gate file {row['path']}: {'; '.join(groups) or 'each test runs 1 time'}.")
    after = ", ".join(plan["retry"]["after"]) or "no outcome"
    lines.append(f"Attempts: at most {plan['retry']['attempts']}, a later one after {after}.")
    say("\n".join(lines), {"plan": sha, "value": plan})
    return 0


def _show(
    args: argparse.Namespace,
    folder: Path,
    lines: list[str],
    say: Callable[[str, dict[str, Any]], None],
) -> int:
    """Verify a gate folder, print its result and return the exit code."""
    from nookku import gate

    required = getattr(args, "entry_trust", None)
    strict = getattr(args, "no_entry_supplied", False)
    covered: list[str] = []
    report, why = gate.verify(folder, required, covered)
    head = [*lines, f"Gate {folder.name}: {folder}"]
    if report is None:
        text = f"The gate result cannot be used. {why}"
        say("\n".join([*head, f"FAIL: {text}"]), {"gate": str(folder), "error": text})
        return 1 if args.gate_command == "run" else 2
    if strict and (supplied := gate_trust.supplied_lines(report)):
        text = " ".join(supplied)
        say("\n".join([*head, *supplied]), {"gate": str(folder), "error": text})
        return 2
    say("\n".join([*head, *gate.summary(report, covered)]), {"gate": str(folder), "result": report})
    if report["verdict"] == gate.INCONCLUSIVE:
        return gate.INCONCLUSIVE_EXIT
    return 0 if report["verdict"] == gate.PASS else 1
