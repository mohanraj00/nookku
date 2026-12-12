"""The checks of a gate run with the pod runner (SPEC.md section 7.15, "A run with the pod
runner"), and the choice between the checks of the 2 runners."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from nookku import bridge, gate_account, mcp_proxy, pod_client, seal, testkey
from nookku.gate_file import GateError
from nookku.runner_pod import EntryRunner, PodError, PodRunner, PodStarter


def starter() -> PodStarter:
    """The pod starter of a run of `nookku gate run --entry-pod`: the client of the variables
    of the bridge. Raise GateError if the bridge cannot use a pod starter, so no test starts."""
    try:
        return pod_client.from_environment(os.environ)
    except pod_client.ClientError as error:
        raise GateError(f"no test started: {error}") from None


def _inside(root: Path, path: Path) -> list[str]:
    """The path from the project folder, if the path is in the project folder."""
    try:
        return [path.resolve().relative_to(root.resolve()).as_posix()]
    except (OSError, ValueError, RuntimeError):
        return []


def _prepare(
    runner: PodRunner,
    root: Path,
    gate_file: Path,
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
    # The copy of the project for the entry has no answer key, no record of a test and no
    # private folder of Nookku: the paths that the account runner keeps from the entry account.
    private = [
        name
        for path in (tests_dir, seal.home(), seal.old_home(), testkey.folder(os.environ))
        for name in _inside(root, path)
    ]
    keys: list[str] = []
    for entry in dict.fromkeys(test["entry"] for test in tests):
        config = bridge.load_config(root, entry, read_key=False)
        named = config.policy.get("answer_keys")
        keys += [key for key in named if isinstance(key, str)] if isinstance(named, list) else []
        if config.answer_key is not None:
            file = config.answer_key["file"]
            keys += [file, *_inside(root, root / file)]
    # The token of the pod starter gives the right to make a pod, so the entry does not get it.
    token_file = os.environ.get(pod_client.TOKEN_FILE)
    keys += _inside(root, Path(token_file)) if token_file else []
    # The key of a test with `answers` is relative to the folder of the gate file.
    for test in tests:
        if test.get("answers"):
            keys += _inside(root, gate_file.parent / test["answers"]["file"])
    keys = list(dict.fromkeys(keys))
    variables = gate_account.entry_variables(root)
    try:
        runner.project(root, list(dict.fromkeys(private + keys)), keys)
        # The probe is the last check: it is the only one that makes a pod.
        runner.probe()
    except PodError as error:
        raise GateError(str(error)) from None
    return variables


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
        return _prepare(runner, root, gate_file, tests_dir, tests, egress)
    return gate_account.prepare(runner, root, gate_file, tests_dir, tests)


def read_proof(runner: EntryRunner, path: Path) -> str | None:
    """The reason why the gate cannot read a proof file, if any. The entry of a pod cannot
    write a file of the Workspace container, so the pod runner has no reason."""
    return None if isinstance(runner, PodRunner) else gate_account.read_proof(runner, path)
