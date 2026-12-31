"""The check of the conformance cases finds each difference from the Git index."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CASE = "conformance/cases/agent_error_is_a_note/expect.json"


def git(folder: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True)


def check(repo: Path) -> subprocess.CompletedProcess[str]:
    build = [sys.executable, "conformance/build.py", "--check"]
    return subprocess.run(build, cwd=repo, capture_output=True, text=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A Git repo with a copy of the conformance folder in its index."""
    shutil.copytree(ROOT / "conformance", tmp_path / "conformance", symlinks=True)
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", "conformance")
    return tmp_path


def test_the_committed_cases_are_up_to_date(repo: Path) -> None:
    result = check(repo)
    assert (result.returncode, result.stderr) == (0, "")


def test_a_changed_a_removed_and_a_new_case_each_fail(repo: Path) -> None:
    folder = repo / "conformance"
    # The index has other bytes than the script writes.
    changed = repo / CASE
    changed.write_text("{}\n")
    git(repo, "add", "conformance")
    result = check(repo)
    assert result.returncode == 1
    assert result.stderr.splitlines()[1:] == [f"M {CASE}"]

    # The index has a case that the script does not write.
    git(repo, "add", "conformance")
    old = folder / "cases" / "old_case" / "expect.json"
    old.parent.mkdir()
    old.write_text("{}\n")
    git(repo, "add", "conformance")
    result = check(repo)
    assert result.returncode == 1
    assert result.stderr.splitlines()[1:] == ["D conformance/cases/old_case/expect.json"]

    # The script writes a case that the index does not have.
    git(repo, "add", "conformance")
    git(repo, "rm", "-q", "--cached", CASE)
    result = check(repo)
    assert result.returncode == 1
    assert result.stderr.splitlines()[1:] == [f"? {CASE}"]


def test_an_unknown_argument_writes_no_case(repo: Path) -> None:
    changed = repo / CASE
    changed.write_text("{}\n")
    build = [sys.executable, "conformance/build.py", "--chek"]
    result = subprocess.run(build, cwd=repo, capture_output=True, text=True)
    assert result.returncode == 1
    assert changed.read_text() == "{}\n"
