"""The second-account checks of a gate run (SPEC.md section 7.15)."""

import os
import shutil
import stat
import subprocess
from pathlib import Path
from typing import Any

from nookku import (
    bridge,
    claude_gate,
    codex_gate,
    gate_trust,
    mcp_proxy,
    replay,
    seal,
    state,
    testkey,
)
from nookku.config import read_config
from nookku.gate_file import FILE_KEYS, GateError
from nookku.runner_account import AccountError, AccountRunner


def check_recorded_stdio(tests_dir: Path, tests: list[dict[str, Any]]) -> None:
    """A recorded replay still has no stdio player."""
    for test in tests:
        want = test["replay"]
        if not want or not want["recorded"]:
            continue
        old = tests_dir / want["base"]
        try:
            if not gate_trust.proven(replay.held_manifest(old), gate_trust.ACCOUNT):
                continue
            servers = replay.held_egress(old)["answer"]["mcp_servers"]
        except replay.ReplayError:
            continue  # The test reports a base that it cannot use.
        wrapped = mcp_proxy.stdio_servers(servers)
        if wrapped:
            name = wrapped[0]["name"]
            raise GateError(f"the replay has no player for the stdio MCP server {name}")


def _pointer(path: Path, prefix: str = "") -> Path:
    if not stat.S_ISREG(path.stat().st_mode):
        raise GateError(f"invalid Git pointer {path}")
    value = path.read_text().removesuffix("\n").removesuffix("\r")
    name = value.removeprefix(prefix)
    if not value.startswith(prefix) or not name.strip() or any(c in name for c in "\r\n\0"):
        raise GateError(f"invalid Git pointer {path}")
    target = path.parent / name
    if not stat.S_ISDIR(target.stat().st_mode):
        raise GateError(f"the Git pointer {path} does not name a folder")
    return target


def _git_paths(root: Path) -> list[Path]:
    """Find the Git metadata, including a checkout above the project."""
    for folder in (root, *root.parents):
        pointer = folder / ".git"
        try:
            pointer.lstat()
        except FileNotFoundError:
            continue
        break
    else:
        return []
    try:
        mode = pointer.stat().st_mode
        gitdir = pointer if stat.S_ISDIR(mode) else _pointer(pointer, "gitdir: ")
        commondir = gitdir / "commondir"
        try:
            commondir.lstat()
        except FileNotFoundError:
            common = gitdir
        else:
            common = _pointer(commondir)
        git = shutil.which("git")
        if git is None:
            raise GateError("cannot check the Git paths without the git command")
        env = {
            name: value
            for name, value in os.environ.items()
            if name not in {"GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_CONFIG"}
        }
        argv = [git, "-C", str(folder), "--git-dir", str(gitdir), "--work-tree", str(folder)]
        found = subprocess.run(
            [*argv, "rev-parse", "--absolute-git-dir"],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=10,
            env=env,
        )
        if found.returncode != 0 or not found.stdout.strip() or found.stderr:
            raise GateError(f"Git cannot use the metadata at {pointer}")
        hooks = subprocess.run(
            [*argv, "config", "--null", "--path", "--get", "core.hooksPath"],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=10,
            env=env,
        )
        paths = [pointer, gitdir, common]
        if hooks.returncode == 1 and not hooks.stdout and not hooks.stderr:
            return paths
        value = hooks.stdout.removesuffix(b"\0")
        if hooks.returncode or hooks.stderr or not value or b"\0" in value or value == hooks.stdout:
            raise GateError("Git gave no clear core.hooksPath")
        return [*paths, folder / os.fsdecode(value)]
    except GateError:
        raise
    except (OSError, ValueError, subprocess.SubprocessError):
        raise GateError(f"cannot read the Git paths at {pointer}") from None


def _git_objects(git: list[Path]) -> list[Path]:
    """The Git folders that can hold a copy of an answer key, for example from a commit."""
    if not git:
        return []
    gitdir, common = git[1:3]
    objects = common / "objects"
    try:
        borrowed = (objects / "info" / "alternates").read_bytes().strip()
    except FileNotFoundError:
        borrowed = b""
    if borrowed:
        raise GateError(
            f"the Git folder {common} borrows objects from another folder, which can hold an "
            "answer key. Use a clone with its own objects"
        )
    return [gitdir, common, objects]


def _required_file(path: Path) -> Path:
    if not stat.S_ISREG(path.stat().st_mode):
        raise GateError(f"the gate input {path} is not a regular file")
    with path.open("rb") as file:
        file.read(1)
    return path


def _target(path: Path) -> Path:
    try:
        return path.resolve(strict=True)
    except FileNotFoundError:
        return path.resolve()


def trusted_paths(
    runner: AccountRunner,
    root: Path,
    gate_file: Path,
    tests_dir: Path,
    tests: list[dict[str, Any]],
) -> list[tuple[str, Path]]:
    """The trusted gate inputs and outputs, with their access checks (SPEC.md section 7.15)."""
    base = gate_file.parent
    state_dir = state.state(root)
    git = _git_paths(root)
    key_folder = testkey.folder(os.environ)
    private = [
        state_dir,
        tests_dir,
        state_dir / "gates",
        seal.home(),
        seal.old_home(),
        key_folder / "key",
        *runner.private_paths(),
    ]
    protected = [_required_file(gate_file)]
    trees = [
        base,
        bridge.claude_home(),
        bridge.codex_home(),
        key_folder,
        *git,
    ]
    for plugin in claude_gate.enabled_plugins(root):
        trees.extend(claude_gate._installs(plugin, root) or ())
    for folder in git[:3]:
        if folder.name == ".git" and folder.is_dir():
            protected.append(folder.parent / ".claude" / "settings.local.json")
    for command in ("git", "claude", "codex", codex_gate.command(), "ps"):
        executable = shutil.which(command)
        if executable is not None:
            protected.append(Path(executable))
    keys: list[Path] = []
    for entry in dict.fromkeys(test["entry"] for test in tests):
        config = bridge.load_config(root, entry, read_key=False)
        keys.extend(root / key for key in config.policy.get("answer_keys", []))
        if config.answer_key is not None:
            keys.append(root / config.answer_key["file"])
        protected.extend(root / spec["path"] for spec in config.spec)
    # The key of a test with `answers` is a private path, as each path of answer_keys.
    keys.extend(base / test["answers"]["file"] for test in tests if test.get("answers"))
    if keys:
        private.extend([*keys, *_git_objects(git)])
    for test in tests:
        protected.extend(
            _required_file(base / test[key]) for key in FILE_KEYS if test[key] is not None
        )
        if test["replay"] is not None:
            trees.append(tests_dir / test["replay"]["base"])
    paths = [
        (role, item)
        for role, items in (("private", private), ("write", protected), ("tree", trees))
        for path in items
        for item in (path, _target(path))
    ]
    return list(dict.fromkeys([*paths, *runner.runtime_paths(root)]))


def prepare(
    runner: AccountRunner,
    root: Path,
    gate_file: Path,
    tests_dir: Path,
    tests: list[dict[str, Any]],
) -> dict[str, str]:
    """Check the trust boundary before the run makes any gate folder."""
    runner.check_idle()
    try:
        paths = trusted_paths(runner, root, gate_file, tests_dir, tests)
    except GateError:
        raise
    except (OSError, ValueError, RuntimeError) as error:
        raise GateError(f"cannot check a trusted path: {error}") from None
    runner.check_runtime(root, paths=paths)
    for entry in dict.fromkeys(test["entry"] for test in tests):
        bridge.load_config(root, entry)
    env = entry_variables(root)
    check_recorded_stdio(tests_dir, tests)
    return env


def entry_variables(root: Path) -> dict[str, str]:
    """The variables that the config key `entry_env` names, with their values."""
    env = {}
    for name in read_config(root).get("entry_env", []):
        if name not in os.environ:
            raise GateError(f"the variable {name} of entry_env is not set")
        env[name] = os.environ[name]
    return env


def read_proof(runner: AccountRunner, path: Path) -> str | None:
    """Give the reason why the gate cannot read the proof, if any."""
    try:
        runner.check_paths(protected=(path, _target(path)))
    except (AccountError, OSError, ValueError) as error:
        return f"{path}: {error}"
    return None
