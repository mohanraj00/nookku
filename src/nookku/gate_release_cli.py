"""The command `nookku gate release` (SPEC.md section 7.20): write and verify a release record.

`nookku gate release FILE --gate ID ...` writes a record. `nookku gate release verify [RECORD]`
checks one. The CLI module calls `add_parser` and `command`. The checks are in
`nookku.gate_release`.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from nookku import gate, gate_release

VERIFY = "verify"


def add_parser(kinds: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    cmd = kinds.add_parser(
        "release",
        help="write one sealed release record for named gate results, or verify a record",
        usage="%(prog)s FILE --gate ID [--gate ID ...] [--plan SHA256] | %(prog)s verify [RECORD]",
    )
    cmd.add_argument("target", metavar="FILE", help="the release file, or the word verify")
    cmd.add_argument("record", nargs="?", help="with verify: a record ID or folder")
    cmd.add_argument(
        "--gate", action="append", default=[], metavar="ID", help="a gate ID (one or more times)"
    )
    cmd.add_argument(
        "--plan", metavar="SHA256", help="the digest of the fixed plan that selects the results"
    )
    cmd.add_argument("--root", type=Path, default=Path.cwd())
    cmd.add_argument("--json", action="store_true", help="print the record as JSON")


def command(args: argparse.Namespace) -> int:
    """nookku gate release and nookku gate release verify. The exit code uses only a record
    that `verify` accepts."""

    def say(text: str, data: dict[str, Any]) -> None:
        print(json.dumps(data) if args.json else text)

    root = args.root.resolve()
    if args.target == VERIFY:
        if args.gate or args.plan is not None:
            option = "--gate" if args.gate else "--plan"
            say(f"nookku: verify takes no {option}", {"error": f"verify takes no {option}"})
            return 2
        found = gate_release.find(root, args.record)
        if found is None:
            name = args.record
            text = "no release record" + ("" if name is None else f" {name}")
            say(f"nookku: {text}", {"error": text})
            return 2
        folder = found
    else:
        if args.record is not None:
            text = f"one release file only, not {args.record}"
            say(f"nookku: {text}", {"error": text})
            return 2
        path = Path(args.target)
        path = path if path.is_absolute() else Path.cwd() / path
        try:
            folder = gate_release.run(root, path, list(args.gate), args.plan)
        except gate.GateError as e:
            say(f"nookku: {e}", {"error": str(e)})
            return 2
    report, why = gate_release.verify(root, folder)
    head = f"Release record {folder.name}: {folder}"
    if report is None:
        text = f"The release record cannot be used. {why}"
        say(f"{head}\nFAIL: {text}", {"gate": str(folder), "error": text})
        return 2 if args.target == VERIFY else 1
    say("\n".join([head, *gate_release.summary(report)]), {"gate": str(folder), "result": report})
    if report["verdict"] == gate.INCONCLUSIVE:
        return gate.INCONCLUSIVE_EXIT
    return 0 if report["verdict"] == gate.PASS else 1
