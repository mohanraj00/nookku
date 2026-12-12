"""The hand-written cases of the pod runner (SPEC.md section 7.15, "A run with the pod runner"):
the check of a created pod, the frames of the connection, the project copy and the file stream."""

from __future__ import annotations

import copy
import io
import json
import os
import tarfile
from pathlib import Path
from typing import Any

import pytest

from nookku import pod_copy, pod_frames, pod_spec
from nookku.pod_frames import FrameError
from nookku.runner_account import AccountError, _read_files

FOLDER = Path(__file__).resolve().parent.parent / "conformance" / "gate_entry_trust"


def _given(name: str) -> Any:
    return json.loads((FOLDER / name).read_text("utf-8"))


SPEC = _given("pod_spec.json")
FRAMES = _given("pod_frames.json")
COPY = _given("pod_copy.json")
FILES = _given("pod_files.json")


def _ids(cases: list[dict[str, Any]]) -> list[str]:
    return [case.get("name") or case["path"] for case in cases]


def _changed(case: dict[str, Any]) -> dict[str, Any]:
    """The 2 objects of pod_spec.json after the changes of a case (conformance/gate_entry_trust/
    README.md)."""
    values = {name: copy.deepcopy(SPEC[name]) for name in ("request", "pod")}
    for change in case["changes"]:
        path = change["path"]
        if not path:
            values[change["in"]] = copy.deepcopy(change["value"])
            continue
        at = values[change["in"]]
        for key in path[:-1]:
            at = at[key]
        last = path[-1]
        if change.get("remove"):
            del at[last]
        elif isinstance(at, list) and last == len(at):
            at.append(copy.deepcopy(change["value"]))
        else:
            at[last] = copy.deepcopy(change["value"])
    return values


@pytest.mark.parametrize("case", SPEC["cases"], ids=_ids(SPEC["cases"]))
def test_the_check_of_a_created_pod_gives_the_reason_of_each_case(case: dict[str, Any]) -> None:
    values = _changed(case)
    assert pod_spec.problem(values["request"], values["pod"]) == case["expect"]


def test_the_cases_of_a_created_pod_cover_each_reason_and_each_permitted_key() -> None:
    found = {case["expect"] for case in SPEC["cases"] if case["expect"]}
    fixed = {
        pod_spec.NOT_REQUEST,
        pod_spec.NOT_CREATED,
        pod_spec.OTHER_POD,
        pod_spec.OTHER_MARKS,
        pod_spec.OTHER_OWNERS,
    }
    assert fixed <= found
    assert any(reason.startswith(pod_spec.OTHER_SPEC) for reason in found - fixed)
    assert all(reason.startswith(pod_spec.OTHER_SPEC) for reason in found - fixed)
    assert pod_spec.problem(SPEC["request"], SPEC["pod"]) is None
    for key in pod_spec.ADDED_SPEC:
        request, pod = copy.deepcopy(SPEC["request"]), copy.deepcopy(SPEC["pod"])
        request["spec"].pop(key, None)
        ruled = key in ("serviceAccountName", "serviceAccount", "tolerations")
        pod["spec"][key] = "toy"
        # A key with a value rule refuses a value that is not permitted.
        assert (pod_spec.problem(request, pod) is None) is not ruled, key
        pod["spec"][key] = [] if key == "tolerations" else "default"
        assert pod_spec.problem(request, pod) is None, key
    for key in pod_spec.ADDED_CONTAINER:
        for part in ("containers", "initContainers"):
            request, pod = copy.deepcopy(SPEC["request"]), copy.deepcopy(SPEC["pod"])
            request["spec"][part][0].pop(key, None)
            pod["spec"][part][0][key] = "toy"
            assert pod_spec.problem(request, pod) is None, key


@pytest.mark.parametrize("case", FRAMES["headers"], ids=_ids(FRAMES["headers"]))
def test_a_frame_header_gives_its_kind_and_size_or_its_reason(case: dict[str, Any]) -> None:
    data = bytes.fromhex(case["hex"])
    if isinstance(case["expect"], str):
        with pytest.raises(FrameError) as error:
            pod_frames.header(data, case["sender"])
        assert str(error.value) == case["expect"]
        return
    kind, size = pod_frames.header(data, case["sender"])
    assert {"kind": kind.decode("ascii"), "size": size} == case["expect"]
    assert pod_frames.frame(kind, b"\0" * size)[: pod_frames.HEADER] == data


def _payload(case: dict[str, Any]) -> bytes:
    return bytes.fromhex(case["hex"]) if "hex" in case else case["payload"].encode("utf-8")


@pytest.mark.parametrize("case", FRAMES["hellos"], ids=_ids(FRAMES["hellos"]))
def test_a_hello_gives_its_reason(case: dict[str, Any]) -> None:
    found = pod_frames.hello_problem(_payload(case), case["role"], case["token"])
    assert found == case["expect"]


def test_the_hello_of_the_runner_is_valid_and_the_token_compare_is_constant_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = pod_frames.hello("entry", "toy-shop-token-1")
    assert len(payload) <= pod_frames.SMALL
    compared: list[tuple[bytes, bytes]] = []

    def compare(one: bytes, two: bytes) -> bool:
        compared.append((one, two))
        return one == two

    monkeypatch.setattr(pod_frames.hmac, "compare_digest", compare)
    assert pod_frames.hello_problem(payload, "entry", "toy-shop-token-1") is None
    assert pod_frames.hello_problem(payload, "entry", "toy-shop-token-2") == pod_frames.WRONG_TOKEN
    assert compared == [
        (b"toy-shop-token-1", b"toy-shop-token-1"),
        (b"toy-shop-token-1", b"toy-shop-token-2"),
    ]


@pytest.mark.parametrize("case", FRAMES["exits"], ids=_ids(FRAMES["exits"]))
def test_an_exit_object_gives_its_code_or_its_reason(case: dict[str, Any]) -> None:
    if isinstance(case["expect"], str):
        with pytest.raises(FrameError) as error:
            pod_frames.exit_code(_payload(case))
        assert str(error.value) == case["expect"]
    else:
        assert pod_frames.exit_code(_payload(case)) == case["expect"]


@pytest.mark.parametrize("case", FRAMES["starts"], ids=_ids(FRAMES["starts"]))
def test_a_start_object_is_valid_or_not(case: dict[str, Any]) -> None:
    if not case["expect"]:
        with pytest.raises(FrameError):
            pod_frames.start(case["argv"], case["cwd"], case["env"])
        return
    payload = pod_frames.start(case["argv"], case["cwd"], case["env"])
    assert json.loads(payload) == {key: case[key] for key in ("argv", "cwd", "env")}


@pytest.mark.parametrize("case", FRAMES["orders"], ids=_ids(FRAMES["orders"]))
def test_the_frames_of_an_entry_come_in_an_order_or_give_a_reason(case: dict[str, Any]) -> None:
    order = pod_frames.Order()
    found = None
    for kind in case["frames"]:
        if kind == "G":
            order.asked()
            continue
        found = order.problem(kind.encode())
        if found is not None:
            break
    assert found == case["expect"]


def test_a_start_object_above_the_frame_limit_is_not_valid() -> None:
    with pytest.raises(FrameError):
        pod_frames.start(["python3", "agent.py"], ".", {"SHOP_TEXT": "m" * pod_frames.DATA})


@pytest.mark.parametrize("case", COPY["cases"], ids=_ids(COPY["cases"]))
def test_a_path_is_in_the_project_copy_or_not(case: dict[str, Any]) -> None:
    assert pod_copy.in_copy(case["path"], COPY["private"]) is case["copied"]


def test_a_project_above_a_limit_of_the_copy_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("agent.py", "stock.json", "prices.json"):
        (tmp_path / name).write_text("toy shop")
    assert [name for name, _ in pod_copy.members(tmp_path, [])] == [
        "agent.py",
        "prices.json",
        "stock.json",
    ]
    monkeypatch.setattr(pod_copy, "PATHS", 2)
    with pytest.raises(pod_copy.CopyError, match="above the limit"):
        pod_copy.members(tmp_path, [])
    monkeypatch.setattr(pod_copy, "PATHS", 3)
    monkeypatch.setattr(pod_copy, "BYTES", 23)
    with pytest.raises(pod_copy.CopyError, match="above the limit"):
        pod_copy.write(tmp_path, [], io.BytesIO())


def _names(root: Path, private: list[str]) -> list[str]:
    out = io.BytesIO()
    pod_copy.write(root, private, out)
    out.seek(0)
    with tarfile.open(fileobj=out) as tar:
        names = tar.getnames()
    assert names == [name for name, _ in pod_copy.members(root, private)]
    return names


def test_a_second_name_of_an_answer_key_is_not_in_the_copy(tmp_path: Path) -> None:
    for folder in ("keys", "data", "more", "other"):
        (tmp_path / folder).mkdir()
    (tmp_path / "agent.py").write_text("toy shop")
    # The answer key path is a link to a file at another path of the project.
    (tmp_path / "data" / "returns.json").write_text('{"refund": "30 days"}')
    (tmp_path / "answers.json").symlink_to("data/returns.json")
    # A folder of answer keys has a link to a folder, a link with no target and a loop.
    (tmp_path / "more" / "prices.json").write_text('{"mug": 4}')
    (tmp_path / "keys" / "more").symlink_to("../more")
    (tmp_path / "keys" / "none").symlink_to("../no-file")
    (tmp_path / "keys" / "loop").symlink_to("../keys")
    # A hard link to an answer key.
    os.link(tmp_path / "more" / "prices.json", tmp_path / "other" / "list.json")
    assert _names(tmp_path, ["answers.json", "keys"]) == ["agent.py", "data", "more", "other"]
    assert _names(tmp_path, []) == [
        "agent.py",
        "answers.json",
        "data",
        "data/returns.json",
        "keys",
        "keys/loop",
        "keys/more",
        "keys/none",
        "more",
        "more/prices.json",
        "other",
        "other/list.json",
    ]


def test_a_file_name_with_a_backslash_is_not_a_way_into_the_copy(tmp_path: Path) -> None:
    (tmp_path / "agent.py").write_text("toy shop")
    (tmp_path / "keys\\returns.json").write_text('{"refund": "30 days"}')
    assert _names(tmp_path, ["keys"]) == ["agent.py"]


def test_the_reason_of_a_failed_copy_names_no_file_of_the_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "toy-shop-secret-name.json").write_text("{}")
    files = pod_copy.members(tmp_path, [])

    def changed(root: Path, private: Any, keys: Any) -> Any:
        # The file of the list is another file at the time of the open. The 2 files exist at the
        # same time, because Linux can give the inode number of a deleted file to a new file.
        (tmp_path / "new").write_text("{}")
        (tmp_path / "new").replace(tmp_path / "toy-shop-secret-name.json")
        return files

    monkeypatch.setattr(pod_copy, "_members", changed)
    with pytest.raises(pod_copy.CopyError) as error:
        pod_copy.write(tmp_path, [], io.BytesIO())
    assert "secret-name" not in str(error.value)
    monkeypatch.undo()
    (tmp_path / "toy-shop-secret-name.json").unlink()
    monkeypatch.setattr(pod_copy, "_members", lambda root, private, keys: files)
    with pytest.raises(pod_copy.CopyError) as error:
        pod_copy.write(tmp_path, [], io.BytesIO())
    assert "secret-name" not in str(error.value) and "cannot copy" in str(error.value)


def _stream(case: dict[str, Any]) -> bytes:
    data = b""
    for frame in case["frames"]:
        header = frame["header"]
        size = frame.get("data", header.get("size") if isinstance(header, dict) else 0)
        data += json.dumps(header).encode("utf-8") + b"\n" + b"\0" * size
    data += b'{"end": true}\n' if case["end"] else b""
    return data + b"\0" * case.get("after", 0)


@pytest.mark.parametrize("case", FILES["cases"], ids=_ids(FILES["cases"]))
def test_the_bridge_copies_the_files_of_a_stream_or_refuses_it(
    case: dict[str, Any], tmp_path: Path
) -> None:
    folder = tmp_path / "files"
    folder.mkdir()
    source = io.BytesIO(_stream(case))
    if case["expect"] is None:
        with pytest.raises(AccountError):
            _read_files(source, folder)
        return
    assert _read_files(source, folder) == case["expect"]
    found = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
    assert found == sorted(case["expect"])
    assert all(not path.is_symlink() for path in folder.rglob("*"))
