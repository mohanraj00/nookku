"""The second-account checks of a gate run (SPEC.md section 7.15)."""

import os
from pathlib import Path
from typing import Any

from nookku import bridge, discovery, seal, state
from nookku.config import read_config
from nookku.gate_file import GateError
from nookku.runner_account import AccountError, AccountRunner


def check_egress(egress: dict[str, Any]) -> None:
    answer = discovery.parse(egress["answer"])
    for server in answer["mcp_servers"]:
        if server["transport"] == "stdio" and server["env"] is not None:
            raise GateError(
                f"the untrusted mode cannot record the stdio MCP server {server['name']}. "
                "Use an HTTP MCP server, or run the trusted mode"
            )


def _git_trees(root: Path) -> tuple[Path, ...]:
    """Include Git metadata outside a linked worktree."""
    pointer = root / ".git"
    if not pointer.is_file():
        return ()
    line = pointer.read_text()
    target = line.removeprefix("gitdir: ").strip()
    if not line.startswith("gitdir: ") or not target or "\0" in target:
        raise GateError("the .git file has no valid gitdir")
    gitdir = root / target
    common = gitdir / "commondir"
    if common.is_file():
        target = common.read_text().strip()
        if not target or "\0" in target:
            raise GateError("the Git commondir file has no valid path")
        return gitdir, gitdir / target
    return (gitdir,)


def prepare(
    runner: AccountRunner,
    root: Path,
    base: Path,
    tests_dir: Path,
    tests: list[dict[str, Any]],
    egress: dict[str, Any],
) -> dict[str, str]:
    """Check the trust boundary before the run makes any gate folder."""
    runner.check_idle()
    check_egress(egress)
    config = bridge.load_config(root, tests[0]["entry"])
    keys = () if config.answer_key is None else (root / config.answer_key["file"],)
    private = (*keys, state.state(root), tests_dir, seal.home())
    runner.check_paths(private=private)
    try:
        trees = (base, *private, *(_git_trees(root)), bridge.claude_home(), bridge.codex_home())
    except (OSError, UnicodeError):
        raise GateError("cannot read the Git paths of the checkout") from None
    runner.check_runtime(root, trees=trees)
    requested = read_config(root).get("entry_env", [])
    env = {}
    for name in requested:
        if name not in os.environ:
            raise GateError(f"the variable {name} of entry_env is not set")
        env[name] = os.environ[name]
    return env


def read_proof(runner: AccountRunner, path: Path) -> str | None:
    """Give the reason why the gate cannot read the proof, if any."""
    try:
        runner.check_paths(protected=(path,))
    except AccountError as error:
        return f"{path}: {error}"
    return None
