"""The checks of a gate run with the pod runner (SPEC.md section 7.15, "A run with the pod
runner"), and the choice between the checks of the 2 runners."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from nookku import bridge, gate_account, mcp_proxy
from nookku.gate_file import GateError
from nookku.runner_pod import EntryRunner, PodError, PodRunner, PodStarter

# The variable with the address of the pod starter.
STARTER = "NOOKKU_POD_STARTER"


def starter() -> PodStarter:
    """The pod starter of a run of `nookku gate run --entry-pod`. This version of Nookku has no
    client for a pod starter, so each call raises GateError and no test starts."""
    if not os.environ.get(STARTER):
        raise GateError(
            f"no test started: the pod runner needs a pod starter. Set {STARTER} to its address"
        )
    raise GateError("no test started: this version of Nookku has no client for a pod starter")


def _inside(root: Path, path: Path) -> list[str]:
    """The path from the project folder, if the path is in the project folder."""
    try:
        return [path.resolve().relative_to(root.resolve()).as_posix()]
    except (OSError, ValueError, RuntimeError):
        return []


def _prepare(
    runner: PodRunner,
    root: Path,
    tests_dir: Path,
    tests: list[dict[str, Any]],
    egress: dict[str, Any],
) -> dict[str, str]:
    try:
        runner.check_idle()
    except PodError as error:
        raise GateError(str(error)) from None
    wrapped = mcp_proxy.stdio_servers(egress["answer"]["mcp_servers"])
    if wrapped:
        raise GateError(f"the pod runner cannot run the stdio MCP server {wrapped[0]['name']}")
    # The copy of the project for the entry has no answer key and no record of a test.
    private = _inside(root, tests_dir)
    for entry in dict.fromkeys(test["entry"] for test in tests):
        config = bridge.load_config(root, entry)
        keys = config.policy.get("answer_keys")
        private += keys if isinstance(keys, list) else []
        if config.answer_key is not None:
            file = config.answer_key["file"]
            private += [file, *_inside(root, root / file)]
    runner.project(root, list(dict.fromkeys(private)))
    return gate_account.entry_variables(root)


def prepare(
    runner: EntryRunner,
    root: Path,
    gate_file: Path,
    tests_dir: Path,
    tests: list[dict[str, Any]],
    egress: dict[str, Any],
) -> dict[str, str]:
    """Check the trust boundary of the runner before the run makes any gate folder. Return the
    variables of `entry_env`."""
    if isinstance(runner, PodRunner):
        return _prepare(runner, root, tests_dir, tests, egress)
    return gate_account.prepare(runner, root, gate_file, tests_dir, tests)


def read_proof(runner: EntryRunner, path: Path) -> str | None:
    """The reason why the gate cannot read a proof file, if any. The entry of a pod cannot
    write a file of the Workspace container, so the pod runner has no reason."""
    return None if isinstance(runner, PodRunner) else gate_account.read_proof(runner, path)
