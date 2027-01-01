"""Compare gate runs of a toy catalogue agent with a budget (SPEC.md section 7.25, #872).

The proof uses `examples/toy-shop-catalogue/` and no model. It runs the gate one time for each
version of the agent: 2 tests, `lookup` and `reserve`, with 200 messages each. `v1` is the
baseline. Then it compares each other version with the baseline:

- `v2` has no fault. The comparison must pass.
- `slow` has a slower lookup. The comparison must fail for the time of `lookup` only.
- `wrong` gives a wrong price and is fast. The comparison must fail for its wrong replies, and for
  the time of `lookup`, because a failed attempt counts as slower than each limit.
- `cut` loses some service streams after the status 200 and asks again. Each reply is correct.
  The comparison must fail for the failed calls.

It also compares `v2` with a budget for another environment, and with a budget that needs more
attempts. Both must be inconclusive.

It writes proofs/operation-budgets/: results.json, each comparison folder, and the records of each
gate run and each test in records.tar.gz.

usage: python scripts/proof_operation_budgets.py
"""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src")]

from nookku import __version__, discovery, gate_environment, policy  # noqa: E402
from nookku.cli import main as nookku  # noqa: E402

EXAMPLE = ROOT / "examples" / "toy-shop-catalogue"
OUT = ROOT / "proofs" / "operation-budgets"
BASELINE = "v1"
# The exit code, the verdict of each operation, and the reasons that each comparison must have.
EXPECTED: dict[str, tuple[int, dict[str, str], set[str]]] = {
    "v2": (0, {"lookup": "pass", "reserve": "pass"}, set()),
    "slow": (1, {"lookup": "fail", "reserve": "pass"}, {"over_limit"}),
    "wrong": (
        1,
        {"lookup": "fail", "reserve": "pass"},
        {"candidate_failed", "failures", "over_limit"},
    ),
    "cut": (1, {"lookup": "fail", "reserve": "fail"}, {"failed_calls"}),
    "other-environment": (
        3,
        {"lookup": "inconclusive", "reserve": "inconclusive"},
        {"other_environment"},
    ),
    "more-attempts": (
        3,
        {"lookup": "inconclusive", "reserve": "inconclusive"},
        {"few_attempts"},
    ),
}


def module(name: str) -> Any:
    """A module of the example."""
    spec = importlib.util.spec_from_file_location(name, EXAMPLE / f"{name}.py")
    assert spec is not None and spec.loader is not None
    found = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(found)
    return found


def command(*args: str) -> tuple[int, dict[str, Any]]:
    """Run a nookku command with --json, and give its exit code and its JSON output."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = nookku([*args, "--json"])
    return code, json.loads(out.getvalue())


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def budget(project: Path) -> dict[str, Any]:
    """The budget of the gate owner. Its limits are values for this fixture."""
    return {
        "v": 1,
        "gate_sha256": sha(project / "gate.json"),
        "seed": module("workload").SEED,
        "environment": gate_environment.read(),
        "confidence": 0.95,
        "operations": [
            {
                "operation": name,
                "test": name,
                "script_sha256": sha(project / "scripts" / f"{name}.jsonl"),
                "answers_sha256": sha(project / "keys" / f"{name}.json"),
                "least_attempts": 200,
                "most_failures": 0,
                "most_failed_calls": 0,
                "limits": [
                    {"stage": "reply", "percentile": 95, "most_seconds": 0.5, "most_ratio": 2},
                    {"stage": "reply", "percentile": 50, "most_ratio": 1.5},
                ],
            }
            for name in ("lookup", "reserve")
        ],
    }


def run_gate(project: Path, version: str, url: str) -> dict[str, Any]:
    """Run the gate for one version of the agent."""
    config = {"entry": [sys.executable, "agent.py", version], "models": [], "otel": False}
    (project / ".nookku" / "config.json").write_text(json.dumps(config))
    part = {"name": "catalogue", "env": "CATALOGUE_URL", "url": url}
    discovery.register(project, discovery.make(backends=[part]))
    data = (project / "agent.py").read_bytes() + version.encode()
    subject = "sha256:" + hashlib.sha256(data).hexdigest()
    code, ran = command(
        "gate", "run", str(project / "gate.json"), "--subject", subject, "--root", str(project)
    )
    if "gate" not in ran:
        sys.exit(f"the gate run of {version} did not start: {ran.get('error')}")
    return {"version": version, "subject": subject, "gate": Path(ran["gate"]).name, "exit": code}


def pack(folders: dict[str, Path], out: Path) -> None:
    """Write folders to one archive that has the same bytes for the same files."""

    def clean(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info.mtime = info.uid = info.gid = 0
        info.uname = info.gname = ""
        return info

    with (
        open(out, "wb") as raw,
        gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as packed,
        tarfile.open(fileobj=packed, mode="w") as archive,
    ):
        for name, folder in folders.items():
            archive.add(folder, arcname=name, filter=clean)


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="nookku-budgets-"))
    os.environ["NOOKKU_HOME"] = str(work / "home")
    project = work / "shop"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns("__pycache__"))
    (project / ".nookku").mkdir()
    policy.set_key(project, "answer_keys", "keys")
    module("workload").write(work / "again")
    for part in ("scripts", "keys"):
        for path in sorted((work / "again" / part).iterdir()):
            if path.read_bytes() != (project / part / path.name).read_bytes():
                sys.exit(f"the seed does not give {part}/{path.name}")
    server = module("service").start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    gates = {v: run_gate(project, v, url) for v in (BASELINE, "v2", "slow", "wrong", "cut")}
    server.shutdown()

    budgets = {name: budget(project) for name in EXPECTED}
    budgets["other-environment"]["environment"]["cpus"] += 1
    for row in budgets["more-attempts"]["operations"]:
        row["least_attempts"] = 201
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    rows = []
    for name, (exit_code, operations, reasons) in EXPECTED.items():
        path = project / f"budget-{name}.json"
        path.write_text(json.dumps(budgets[name], indent=1) + "\n")
        candidate = name if name in gates else "v2"
        code, found = command(
            "gate",
            "compare",
            str(path),
            "--baseline",
            gates[BASELINE]["gate"],
            "--candidate",
            gates[candidate]["gate"],
            "--root",
            str(project),
        )
        if "result" not in found:
            sys.exit(f"the comparison {name} has no result: {found}")
        result = found["result"]
        verified, _ = command("gate", "compare", "verify", found["gate"], "--root", str(project))
        shutil.copytree(found["gate"], OUT / name)
        seen = {r["reason"] for r in result["reasons"]}
        seen |= {r["reason"] for row in result["operations"] for r in row["reasons"]}
        verdicts = {row["operation"]: row["verdict"] for row in result["operations"]}
        attempts = {
            row["operation"]: [row[side]["attempts"] for side in ("baseline", "candidate")]
            for row in result["operations"]
        }
        ok = (code, verified, verdicts, seen) == (exit_code, exit_code, operations, reasons)
        ok = ok and all(n == [200, 200] for n in attempts.values())
        rows.append(
            {
                "comparison": name,
                "candidate": candidate,
                "folder": name,
                "exit": code,
                "verify_exit": verified,
                "verdict": result["verdict"],
                "operations": verdicts,
                "reasons": sorted(seen),
                "attempts": attempts,
                "ok": ok,
            }
        )
        print(
            f"{name}: {result['verdict']}, {verdicts}, {sorted(seen)}: {'ok' if ok else 'NOT OK'}"
        )
    records = {"gates": project / ".nookku" / "gates", "seals": work / "home" / "seals"}
    pack(records | {"tests": project / ".nookku" / "tests"}, OUT / "records.tar.gz")
    passed = all(row["ok"] for row in rows)
    data = {
        "proof": "operation-budgets",
        "date": date.today().isoformat(),
        "nookku": __version__,
        "example": "examples/toy-shop-catalogue",
        "environment": gate_environment.read(),
        "gates": list(gates.values()),
        "comparisons": rows,
        "records": {"file": "records.tar.gz", "sha256": sha(OUT / "records.tar.gz")},
        "passed": passed,
    }
    (OUT / "results.json").write_text(json.dumps(data, indent=1) + "\n")
    shutil.rmtree(work)
    print("PASS" if passed else "FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
