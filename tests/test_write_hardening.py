"""The write hardening of the gate folder, the tap record and the adapters (#743)."""

from __future__ import annotations

import fcntl
import json
import os
import threading
import time
from pathlib import Path

import pytest

from nookku import gate, gate_write, record
from nookku.adapters import AdapterError, JsonAdapter, OpenAIAdapter, StreamError

DEEP = 20_000


def test_a_replace_changes_a_symlink_and_not_its_target(tmp_path: Path) -> None:
    target = tmp_path / "outside.txt"
    target.write_text("keep")
    folder = tmp_path / "gate"
    folder.mkdir()
    (folder / "result.json").symlink_to(target)
    gate_write.replace(folder / "result.json", b"new")
    assert target.read_text() == "keep"
    assert not (folder / "result.json").is_symlink()
    assert (folder / "result.json").read_bytes() == b"new"
    assert sorted(p.name for p in folder.iterdir()) == ["result.json"]


def test_a_replace_removes_a_folder_at_the_name(tmp_path: Path) -> None:
    folder = tmp_path / "gate"
    (folder / "run.json" / "inner").mkdir(parents=True)
    gate_write.replace(folder / "run.json", b"{}")
    assert (folder / "run.json").read_bytes() == b"{}"


def test_a_replace_refuses_a_symlink_at_the_folder(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "gate").symlink_to(real)
    with pytest.raises(OSError):
        gate_write.replace(tmp_path / "gate" / "run.json", b"{}")
    assert list(real.iterdir()) == []


def test_the_restore_follows_no_symlink_in_the_gate_folder(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep").write_text("keep")
    folder = tmp_path / "gate"
    folder.mkdir()
    # A tested entry puts symlinks at each name that the restore writes again.
    (folder / gate.GATE_FILE).symlink_to(outside / "keep")
    (folder / gate.INPUTS).symlink_to(outside)
    (folder / gate.PROOFS).mkdir()
    (folder / gate.PROOFS / "link").symlink_to(outside)
    gate._restore(folder, b"{}", {"t1": {"script.jsonl": b"x"}}, ["t1", "t2"], {1: b"p"})
    assert (outside / "keep").read_text() == "keep"
    assert sorted(p.name for p in outside.iterdir()) == ["keep"]
    assert (folder / gate.GATE_FILE).read_bytes() == b"{}"
    assert not (folder / gate.INPUTS).is_symlink()
    assert (folder / gate.INPUTS / "t1" / "script.jsonl").read_bytes() == b"x"
    assert list((folder / gate.INPUTS / "t2").iterdir()) == []
    assert sorted(p.name for p in (folder / gate.PROOFS).iterdir()) == ["1"]


def test_the_writer_refuses_a_symlink_at_the_record(tmp_path: Path) -> None:
    target = tmp_path / "outside.jsonl"
    target.write_text("")
    (tmp_path / "tap.jsonl").symlink_to(target)
    with pytest.raises(OSError):
        record.Writer(tmp_path / "tap.jsonl").append({"type": "note"})
    assert target.read_text() == ""


def test_a_failed_append_leaves_no_part_of_the_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "tap.jsonl"
    writer = record.Writer(path)
    writer.append({"type": "note", "n": 1})
    before = path.read_bytes()
    real = os.write

    def half(fd: int, data: memoryview) -> int:
        if len(data) > 4:
            return real(fd, data[: len(data) // 2])
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(record.os, "write", half)
    with pytest.raises(OSError):
        writer.append({"type": "note", "n": 2})
    monkeypatch.undo()
    assert path.read_bytes() == before
    writer.append({"type": "note", "n": 3})
    assert path.read_bytes().count(b"\n") == 2


def test_the_attachment_write_refuses_a_symlink_at_the_folder(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "tap.attachments").symlink_to(outside)
    with pytest.raises(OSError):
        record.write_attachment(tmp_path / "tap.jsonl", "image/png", b"png")
    assert list(outside.iterdir()) == []


def test_the_attachment_read_refuses_a_symlink_at_the_folder(tmp_path: Path) -> None:
    folder = tmp_path / "real"
    folder.mkdir()
    att = record.write_attachment(folder / "tap.jsonl", "image/png", b"png")
    (tmp_path / "tap.attachments").symlink_to(folder / "tap.attachments")
    path = record.attachment_path(tmp_path / "tap.jsonl", att["sha256"])
    with pytest.raises(record.AttachmentFileError, match="folder"):
        record.read_attachment(path, att["bytes"])
    assert (
        record.read_attachment(record.attachment_path(folder / "tap.jsonl", att["sha256"]), 3)
        == b"png"
    )


def test_deep_json_is_an_adapter_error_and_not_a_recursion_error() -> None:
    deep = b'{"text": ' + b"[" * DEEP + b"]" * DEEP + b"}"
    with pytest.raises(AdapterError, match="not UTF-8 JSON"):
        JsonAdapter().message(deep)
    with pytest.raises(AdapterError, match="not UTF-8 JSON"):
        JsonAdapter().reply(deep)
    chunk = b'data: {"choices": ' + b"[" * DEEP + b"]" * DEEP + b"}\n\n"
    with pytest.raises(StreamError, match="not JSON"):
        OpenAIAdapter(stream=True).stream_reply(chunk)


def _hold_lock(path: Path) -> int:
    """Take the lock of the record from a second descriptor, as another process does."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def test_a_held_record_lock_ends_the_append_within_the_wait(tmp_path: Path) -> None:
    path = tmp_path / "relay.jsonl"
    held = _hold_lock(path)
    try:
        writer = record.Writer(path)
        writer.lock_wait = 0.2
        start = time.monotonic()
        with pytest.raises(TimeoutError, match="holds the lock"):
            writer.append({"type": "turn", "said": "hi"})
        assert time.monotonic() - start < 2
        assert path.read_bytes() == b""
    finally:
        os.close(held)
    writer.append({"type": "turn", "said": "hi"})
    assert path.read_bytes().count(b"\n") == 1


def test_an_append_waits_for_a_short_lock(tmp_path: Path) -> None:
    path = tmp_path / "relay.jsonl"
    held = _hold_lock(path)
    threading.Timer(0.1, os.close, (held,)).start()
    record.Writer(path).append({"type": "turn", "said": "hi"})
    assert path.read_bytes().count(b"\n") == 1


def test_the_lock_wait_ends_before_each_hook_deadline() -> None:
    hooks = json.loads(
        (Path(__file__).resolve().parents[1] / "plugins/nookku/hooks/hooks.json").read_text()
    )["hooks"]
    deadlines = [
        h["timeout"] for event in hooks.values() for entry in event for h in entry["hooks"]
    ]
    assert deadlines and record.Writer.lock_wait * 4 <= min(deadlines)
