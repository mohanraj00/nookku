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


def test_borrowed_git_objects_refuse_an_answer_key(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    common = tmp_path / ".git"
    git = gate_account._git_paths(tmp_path)
    assert gate_account._git_objects(git) == [common, common, common / "objects"]
    (common / "objects" / "info" / "alternates").write_text("/shop/objects\n")
    with pytest.raises(gate_account.GateError, match="borrows objects"):
        gate_account._git_objects(git)
    assert gate_account._git_objects([]) == []
