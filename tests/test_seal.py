import json
import os
import shutil
from pathlib import Path

import pytest

from nookku import seal
from nookku.cli import main

CASES = sorted((Path(__file__).resolve().parent.parent / "conformance" / "seal").iterdir())
TEST = "20261006-120000-se01"


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_conformance(case: Path) -> None:
    expect = json.loads((case / "expect_verify.json").read_text())
    assert seal.verify(case / "test" / TEST, case / "home") == expect


def folder(tmp_path: Path) -> Path:
    """A copy of the intact case, as a test folder of a project."""
    f = tmp_path / ".nookku" / "tests" / TEST
    shutil.copytree(CASES[0].parent / "intact" / "test" / TEST, f)
    (f / "seal.json").unlink()
    return f


def test_write_seals_the_folder_and_writes_the_copy(tmp_path: Path, seal_home: Path) -> None:
    f = folder(tmp_path)
    assert seal.write(f) is None
    result = seal.verify(f)
    assert result["intact"] and result["copy"] == "same"
    assert "report.md" not in json.loads((f / "seal.json").read_text())["files"]
    assert (seal_home / "seals" / f"{TEST}.json").exists()


@pytest.mark.parametrize("target_is_directory", [False, True])
def test_the_seal_refuses_a_symbolic_link(tmp_path: Path, target_is_directory: bool) -> None:
    f = folder(tmp_path)
    target = tmp_path / "outside"
    if target_is_directory:
        target.mkdir()
    else:
        target.write_text("order 5120")
    (f / "app-state").symlink_to(target, target_is_directory=target_is_directory)

    with pytest.raises(OSError, match="app-state is a symbolic link"):
        seal.write(f)
    assert not (f / seal.SEAL).exists()
    assert not seal.copy_path(TEST).exists()
    result = seal.verify(f)
    assert not result["intact"] and "app-state" in result["error"]
    assert "app-state is a symbolic link" in seal.summary(result)


@pytest.mark.parametrize("target_is_directory", [False, True])
def test_verify_refuses_a_retargeted_link_after_a_1_0_0_seal(
    tmp_path: Path, capsys: pytest.CaptureFixture, target_is_directory: bool
) -> None:
    legacy = CASES[0].parent / "intact"
    f = folder(tmp_path)
    shutil.copyfile(legacy / "test" / TEST / seal.SEAL, f / seal.SEAL)
    copy = seal.copy_path(TEST)
    copy.parent.mkdir()
    shutil.copyfile(legacy / "home" / "seals" / copy.name, copy)
    args = ["verify", TEST, "--root", str(tmp_path), "--json"]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["intact"]

    member = f / ("sessions" if target_is_directory else "tap.jsonl")
    first, second = tmp_path / "first", tmp_path / "second"
    member.rename(first)
    if target_is_directory:
        shutil.copytree(first, second)
    else:
        shutil.copyfile(first, second)
    member.symlink_to(first, target_is_directory=target_is_directory)
    assert main(args) == 2
    assert member.name in json.loads(capsys.readouterr().out)["error"]
    member.unlink()
    member.symlink_to(second, target_is_directory=target_is_directory)
    assert main(args) == 2
    result = json.loads(capsys.readouterr().out)
    assert not result["intact"] and "symbolic link" in result["error"]
    assert main(["trace", TEST, "--root", str(tmp_path)]) == 2
    assert f"{member.name} is a symbolic link" in capsys.readouterr().err


def test_the_seal_refuses_a_special_file(tmp_path: Path) -> None:
    f = folder(tmp_path)
    assert seal.write(f) is None
    os.mkfifo(f / "orders")
    with pytest.raises(OSError, match="orders is not a regular file"):
        seal.write(f)
    result = seal.verify(f)
    assert not result["intact"] and "orders" in result["error"]


def test_the_seal_checks_the_type_of_the_open_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = folder(tmp_path)
    member = f / "tap.jsonl"
    real_open = os.open

    def swap(path, flags, mode=0o777, *, dir_fd=None):
        if path == member.name or path == member:
            member.unlink()
            os.mkfifo(member)
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "open", swap)
    with pytest.raises(OSError, match=r"tap\.jsonl is not a regular file"):
        seal.write(f)


def test_verify_finds_the_copy_of_a_test_that_verbatim_relay_sealed(
    tmp_path: Path, seal_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = tmp_path / "old-home"
    monkeypatch.setenv("NOOKKU_HOME", str(old))
    f = folder(tmp_path)
    assert seal.write(f) is None
    monkeypatch.setenv("NOOKKU_HOME", str(seal_home))
    monkeypatch.setenv("VERBATIM_RELAY_HOME", str(old))
    assert seal.verify(f)["copy"] == "same"
    assert seal.verify(f)["intact"]
    assert not (seal_home / "seals" / f"{TEST}.json").exists()


def test_a_new_seal_goes_to_the_new_home(tmp_path: Path, seal_home: Path) -> None:
    assert seal.copy_path(TEST) == seal_home / "seals" / f"{TEST}.json"


def test_a_seal_with_no_copy_says_so(tmp_path: Path) -> None:
    f = folder(tmp_path)
    blocked = tmp_path / "not-a-folder"
    blocked.write_text("")
    assert seal.write(f, blocked) is not None
    assert json.loads((f / "seal.json").read_text())["copy"] is False
    assert seal.verify(f, blocked)["copy"] == "none"
    assert seal.summary(seal.verify(f, blocked)).startswith("Seal: intact (no copy")


def test_update_puts_the_new_hashes_in_both_seals(tmp_path: Path) -> None:
    f = folder(tmp_path)
    seal.write(f)
    (f / "trace.jsonl").write_text('{"rebuilt": true}\n')
    assert seal.verify(f)["changed"] == ["trace.jsonl"]
    seal.update(f, ["trace.jsonl", "findings.json"])
    assert seal.verify(f)["intact"]


def test_the_summary_names_each_broken_part() -> None:
    result = {
        "sealed": False,
        "intact": False,
        "changed": ["trace.jsonl"],
        "missing": [],
        "added": ["x"],
        "copy": "different",
    }
    assert seal.summary(result) == (
        "Seal: BROKEN. seal.json is missing; changed: trace.jsonl; new: x; "
        "the copy of the seal is different. Do not trust these records."
    )


def test_cli_verify_and_the_trace_rebuild(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    f = folder(tmp_path)
    seal.write(f)
    assert main(["verify", "--root", str(tmp_path)]) == 0
    # The output names the test, also when the command takes the latest test.
    assert capsys.readouterr().out.startswith(f"Test {TEST}. Seal: intact.")
    (f / "tap.jsonl").write_text('{"changed": true}\n')
    assert main(["verify", TEST, "--root", str(tmp_path), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["changed"] == ["tap.jsonl"]
    # A changed source stops the rebuild of the trace, so the trace does not hide the change.
    assert main(["trace", TEST, "--root", str(tmp_path)]) == 2
    assert "the trace was not rebuilt" in capsys.readouterr().err


def test_the_test_argument_can_be_the_path_of_the_test_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    f = folder(tmp_path)
    seal.write(f)
    assert main(["verify", str(f), "--root", str(tmp_path)]) == 0
    # The records of this case are not valid for a trace, so the trace stops after it finds the
    # test folder.
    main(["trace", str(f), "--root", str(tmp_path)])
    assert "the trace was not rebuilt" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["verify", "trace"])
@pytest.mark.parametrize("arg", ["../other", "20261006-000000-none", "~no-such-user/x"])
def test_a_wrong_test_argument_names_the_expected_argument(
    tmp_path: Path, command: str, arg: str, capsys: pytest.CaptureFixture
) -> None:
    seal.write(folder(tmp_path))
    assert main([command, arg, "--root", str(tmp_path)]) == 2
    assert "A test id is the name of a folder in the tests folder" in capsys.readouterr().err


def test_transcript_takes_the_path_of_the_test_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    f = folder(tmp_path)
    assert main(["transcript", "--trace", "--test", str(f), "--root", str(tmp_path)]) == 0
    assert main(["transcript", "--test", str(tmp_path), "--root", str(tmp_path)]) == 2
    assert "is not a test id or a test folder" in capsys.readouterr().err
