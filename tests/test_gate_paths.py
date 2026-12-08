"""Check refusals for Git metadata before the gate starts."""

import subprocess
from pathlib import Path

import pytest

from nookku import gate_account


@pytest.mark.parametrize("kind", ["invalid", "missing_git", "git_error"])
def test_git_paths_refuse_an_unclear_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    pointer = tmp_path / ".git"
    if kind == "invalid":
        pointer.write_text("stock")
    else:
        subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
        if kind == "missing_git":
            monkeypatch.setenv("PATH", str(tmp_path))
        else:
            (pointer / "config").write_text("stock")
    with pytest.raises(gate_account.GateError, match=r"Git|gitdir"):
        gate_account._git_paths(tmp_path)
