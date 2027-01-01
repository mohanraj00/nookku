"""The command `nookku gate compare` (SPEC.md section 7.25): compare 2 gate runs with a budget.

`nookku gate compare FILE --baseline ID --candidate ID` writes a comparison. `nookku gate compare
verify [COMPARISON]` checks one. The CLI module calls `add_parser` and `command`. The checks are
in `nookku.gate_compare`.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from nookku import gate, gate_compare

VERIFY = "verify"


def add_parser(kinds: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    cmd = kinds.add_parser(
        "compare",
        help="compare the operations of 2 gate runs with a budget, or verify a comparison",
        usage="%(prog)s FILE --baseline ID --candidate ID | %(prog)s verify [COMPARISON]",
    )
    cmd.add_argument("target", metavar="FILE", help="the budget file, or the word verify")
    cmd.add_argument("comparison", nargs="?", help="with verify: a comparison ID or folder")
    cmd.add_argument("--baseline", metavar="ID", help="the gate ID of the baseline")
    cmd.add_argument("--candidate", metavar="ID", help="the gate ID of the candidate")
    cmd.add_argument("--root", type=Path, default=Path.cwd())
    cmd.add_argument("--json", action="store_true", help="print the comparison as JSON")


def _problem(args: argparse.Namespace) -> str | None:
    """Why the arguments do not fit together, or None."""
    named = [k for k in gate_compare.SIDES if getattr(args, k) is not None]
    if args.target == VERIFY:
        return f"verify takes no --{named[0]}" if named else None
    if args.comparison is not None:
        return f"one budget file only, not {args.comparison}"
    if len(named) != len(gate_compare.SIDES):
        return "name one gate run with --baseline and one with --candidate"
    return None


def command(args: argparse.Namespace) -> int:
    """nookku gate compare and nookku gate compare verify. The exit code uses only a comparison
    that `verify` accepts."""

    def say(text: str, data: dict[str, Any]) -> None:
        print(json.dumps(data) if args.json else text)

    def stop(text: str) -> int:
        say(f"nookku: {text}", {"error": text})
        return 2

    root = args.root.resolve()
    problem = _problem(args)
    if problem is not None:
        return stop(problem)
    if args.target == VERIFY:
        found = gate_compare.find(root, args.comparison)
        if found is None:
            name = args.comparison
            return stop("no comparison" + ("" if name is None else f" {name}"))
        folder = found
    else:
        try:
            path = Path.cwd() / args.target
            folder = gate_compare.run(root, path, args.baseline, args.candidate)
        except gate.GateError as e:
            return stop(str(e))
    result, why = gate_compare.verify(root, folder)
    head = f"Comparison {folder.name}: {folder}"
    if result is None:
        text = f"The comparison cannot be used. {why}"
        say(f"{head}\nFAIL: {text}", {"gate": str(folder), "error": text})
        return 2 if args.target == VERIFY else 1
    say("\n".join([head, *gate_compare.summary(result)]), {"gate": str(folder), "result": result})
    if result["verdict"] == gate.INCONCLUSIVE:
        return gate.INCONCLUSIVE_EXIT
    return 0 if result["verdict"] == gate.PASS else 1
