"""The command `nookku differential` (SPEC.md section 7.19): `run` and `verify`.

The CLI module calls `add_parser` and `command`. The run and the compare are in
`nookku.differential`.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from nookku import bridge, differential, seal


def add_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser], tests_dir: str) -> None:
    top = sub.add_parser(
        "differential", help="run one case set on 2 subjects and compare the replies"
    )
    kinds = top.add_subparsers(dest="differential_command", metavar="COMMAND", required=True)
    run = kinds.add_parser("run", help="run the case set on subject a and b, and write a result")
    run.add_argument("--script", type=Path, required=True, help="the case set (a script file)")
    for side in differential.SIDES:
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
        cmd.add_argument("--tests-dir", metavar="PATH", help=tests_dir)


def command(
    args: argparse.Namespace, tests_dir_error: Callable[[argparse.Namespace], str | None]
) -> int:
    """nookku differential run and nookku differential verify. The exit code uses only a result
    that `verify` accepts."""

    def say(text: str, data: dict[str, Any]) -> None:
        print(json.dumps(data) if args.json else text)

    error = tests_dir_error(args)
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
        except seal.WriteError as e:
            print(f"nookku: {e}", file=sys.stderr)
            if args.json:
                say(str(e), {"error": str(e)})
            return 1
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
