"""The command `nookku persona` (SPEC.md section 7.24): `run` and `verify`.

The CLI module calls `add_parser` and `command`. The run and the report are in
`nookku.persona_group`.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from nookku import bridge, persona_group, seal


def add_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser], tests_dir: str) -> None:
    top = sub.add_parser("persona", help="run a group of persona files and count the proved goals")
    kinds = top.add_subparsers(dest="persona_command", metavar="COMMAND", required=True)
    run = kinds.add_parser("run", help="run each persona with its repeats, and write a report")
    run.add_argument("group", type=Path, help="the group file")
    run.add_argument("--subject", required=True, help="the digest of the tested version")
    run.add_argument("--entry", help="the entry name (default: the entry of the config)")
    verify = kinds.add_parser("verify", help="check a persona report against its seal")
    verify.add_argument("report", nargs="?", help="an id or folder (default: the newest)")
    for cmd in (run, verify):
        cmd.add_argument("--root", type=Path, default=Path.cwd())
        cmd.add_argument("--json", action="store_true", help="print the report as JSON")
        cmd.add_argument("--tests-dir", metavar="PATH", help=tests_dir)


def command(
    args: argparse.Namespace, tests_dir_error: Callable[[argparse.Namespace], str | None]
) -> int:
    """nookku persona run and nookku persona verify. A report that `verify` accepts exits with 0
    for each proved part, because it is no verdict."""

    def say(text: str, data: dict[str, Any]) -> None:
        print(json.dumps(data) if args.json else text)

    error = tests_dir_error(args)
    if error is not None:
        say(f"nookku: {error}", {"error": error})
        return 2
    root = args.root.resolve()
    runs = args.persona_command == "run"
    if runs:
        path = args.group if args.group.is_absolute() else Path.cwd() / args.group

        def progress(text: str) -> None:
            print(text, file=sys.stderr, flush=True)

        try:
            folder = persona_group.run(root, path, args.subject, args.entry, progress)
        except seal.WriteError as e:
            say(f"nookku: {e}", {"error": str(e)})
            return 1
        except (persona_group.GroupError, bridge.BridgeError) as e:
            say(f"nookku: {e}", {"error": str(e)})
            return 2
    else:
        found = persona_group.find(root, args.report)
        if found is None:
            text = "no persona report" + ("" if args.report is None else f" {args.report}")
            say(f"nookku: {text}", {"error": text})
            return 2
        folder = found
    report, why = persona_group.verify(folder)
    head = f"Persona report {folder.name}: {folder}"
    if report is None:
        text = f"The persona report cannot be used. {why}"
        say(f"{head}\nFAIL: {text}", {"persona_run": str(folder), "error": text})
        return 1 if runs else 2
    body = "\n".join([head, *persona_group.summary(report)])
    say(body, {"persona_run": str(folder), "result": report})
    return 0
