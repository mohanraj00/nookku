"""The checks of a gate run with the pod runner (SPEC.md section 7.15, "A run with the pod
runner"), and the choice between the checks of the 2 runners."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from nookku import bridge, db_proxy, discovery, gate_account, mcp_proxy, seal, testkey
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


def _reach(answer: dict[str, Any]) -> str | None:
    """The first part of the egress answer that a proxy or the OTLP receiver of the test must
    record, or None. The proxies and the receiver listen on the loopback address of the bridge,
    and an entry in another pod cannot connect to that address."""
    found = [f"the backend {part['name']}" for part in answer["backends"]]
    found += [f"the model API {part['api']}" for part in answer["model_apis"]]
    found += [
        f"the HTTP MCP server {part['name']}"
        for part in answer["mcp_servers"]
        if part["transport"] == "http" and part["env"] is not None
    ]
    found += [
        f"the database {part['name']}"
        for part in answer["databases"]
        if part["kind"] in db_proxy.KINDS and part["env"] is not None and part["record"] == "proxy"
    ]
    found += [f"the database {name} with a driver trace" for name in discovery.drivers(answer)]
    found += [f"the part {name} with a driver trace" for name in discovery.clients(answer)]
    return found[0] if found else None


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
    part = _reach(egress["answer"])
    if part is not None:
        raise GateError(
            f"the pod runner cannot record {part}: an entry pod cannot connect to the proxies "
            "and the OTLP receiver of the test in this version of Nookku"
        )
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
        if config.otel:
            raise GateError(
                f"the pod runner cannot use the OTLP receiver of the entry {entry}: an entry pod "
                'cannot connect to it in this version of Nookku. Set "otel": false in the config '
                "of the entry"
            )
        named = config.policy.get("answer_keys")
        keys += [key for key in named if isinstance(key, str)] if isinstance(named, list) else []
        if config.answer_key is not None:
            file = config.answer_key["file"]
            keys += [file, *_inside(root, root / file)]
    # The key of a test with `answers` is relative to the folder of the gate file.
    for test in tests:
        if test.get("answers"):
            keys += _inside(root, gate_file.parent / test["answers"]["file"])
    keys = list(dict.fromkeys(keys))
    try:
        runner.project(root, list(dict.fromkeys(private + keys)), keys)
    except PodError as error:
        raise GateError(str(error)) from None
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
        return _prepare(runner, root, gate_file, tests_dir, tests, egress)
    return gate_account.prepare(runner, root, gate_file, tests_dir, tests)


def read_proof(runner: EntryRunner, path: Path) -> str | None:
    """The reason why the gate cannot read a proof file, if any. The entry of a pod cannot
    write a file of the Workspace container, so the pod runner has no reason."""
    return None if isinstance(runner, PodRunner) else gate_account.read_proof(runner, path)
