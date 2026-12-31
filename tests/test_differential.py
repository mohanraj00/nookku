from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from nookku import answer_key, commands, differential, script, seal
from nookku.cli import main

# A unit converter. Its argument maps each message to the JSON text of the value, so the reply
# keeps each digit, for example 12.70 and 12.7001.
ROOT = Path(__file__).resolve().parent.parent
CONVERTER = """
import json, sys
values = json.loads(sys.argv[1])
for raw in sys.stdin.buffer:
    request = json.loads(raw)
    reply = '{"unit": "cm", "value": ' + values[request["message"]] + '}'
    sys.stdout.write(json.dumps({"v": 1, "id": request["id"], "reply": reply}) + "\\n")
    sys.stdout.flush()
"""
CASES = ["5 inches in cm?", "10 inches in cm?"]
HOSTED = {"5 inches in cm?": "12.70", "10 inches in cm?": "25.4"}
DIGEST_A, DIGEST_B = "sha256:aa11", "sha256:bb22"


def _project(tmp_path: Path, offline: dict[str, str], missing: bool = False) -> Path:
    """A project with the entries hosted and offline, and the case set cases.jsonl. With
    `missing`, the program of the offline entry does not exist."""
    root = tmp_path / "converter"
    (root / ".nookku").mkdir(parents=True)
    agent = root / "agent.py"
    agent.write_text(CONVERTER)
    program = str(root / "no-such-program") if missing else sys.executable
    conf = {
        "entry": [sys.executable, str(agent), json.dumps(HOSTED)],
        "entries": {
            "hosted": [sys.executable, str(agent), json.dumps(HOSTED)],
            "offline": [program, str(agent), json.dumps(offline)],
        },
        "models": [],
    }
    (root / ".nookku" / "config.json").write_text(json.dumps(conf))
    (root / "cases.jsonl").write_text("".join(json.dumps({"said": c}) + "\n" for c in CASES))
    return root


def _run_args(root: Path, *rule: str, entry_b: str = "offline") -> list[str]:
    return [
        "differential",
        "run",
        "--script",
        str(root / "cases.jsonl"),
        "--entry-a",
        "hosted",
        "--subject-a",
        DIGEST_A,
        "--entry-b",
        entry_b,
        "--subject-b",
        DIGEST_B,
        *rule,
        "--root",
        str(root),
        "--json",
    ]


def _run(
    root: Path, capsys: pytest.CaptureFixture[str], *rule: str, entry_b: str = "offline"
) -> tuple[int, dict]:
    code = main(_run_args(root, *rule, entry_b=entry_b))
    return code, json.loads(capsys.readouterr().out)


def test_2_subjects_that_agree_pass(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _project(tmp_path, HOSTED)
    code, out = _run(root, capsys, "--field", "value", "--match", "number", "--tolerance", "0")
    assert code == 0, out
    result = out["result"]
    assert result["verdict"] == "pass"
    assert result["mismatches"] == [] and result["problems"] == []
    # The verdict names the digest of each subject and of the case set.
    assert [(s["side"], s["entry"], s["subject"]) for s in result["subjects"]] == [
        ("a", "hosted", DIGEST_A),
        ("b", "offline", DIGEST_B),
    ]
    data = (root / "cases.jsonl").read_bytes()
    assert result["case_set"] == {"sha256": seal.sha256_of(data), "cases": 2}
    assert result["rule"] == {"field": "value", "match": "number", "tolerance": "0"}
    folder = Path(out["differential"])
    assert folder.parent == root / ".nookku" / differential.FOLDER
    assert json.loads((folder / differential.RESULT).read_text()) == result
    sealed = json.loads((folder / seal.SEAL).read_text())["files"]
    assert {differential.RUN, differential.RESULT, "script.jsonl"} <= set(sealed)
    assert all(isinstance(s["test"], str) for s in result["subjects"])


def test_differential_run_reports_a_link_in_the_result_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _project(tmp_path, HOSTED)

    def run_script(*args, **kwargs):
        [folder] = differential.folder_of(root).iterdir()
        link = folder / "run-link.json"
        if not link.is_symlink():
            link.symlink_to(differential.RUN)
        return 1, [], None

    monkeypatch.setattr(differential.bridge, "run_script", run_script)
    assert main(_run_args(root, "--match", "exact")) == 1
    out, err = capsys.readouterr()
    error = (
        "Cannot seal the differential result. run-link.json is a symbolic link. "
        "Use a regular file or folder"
    )
    assert err == f"nookku: {error}\n"
    assert json.loads(out) == {"error": error}
    [folder] = differential.folder_of(root).iterdir()
    assert not (folder / seal.SEAL).exists()
    assert not seal.copy_path(folder.name).exists()


def test_one_mismatch_is_a_finding_with_both_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _project(tmp_path, {**HOSTED, "5 inches in cm?": "12.7001"})
    code, out = _run(root, capsys, "--field", "value", "--match", "number", "--tolerance", "0")
    assert code == 1, out
    result = out["result"]
    assert result["verdict"] == "fail"
    assert result["problems"] == []
    assert result["mismatches"] == [
        {"turn": 1, "said": "5 inches in cm?", "field": "value", "a": "12.70", "b": "12.7001"}
    ]


def test_a_mismatch_inside_the_tolerance_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _project(tmp_path, {**HOSTED, "5 inches in cm?": "12.7001"})
    code, out = _run(root, capsys, "--field", "value", "--match", "number", "--tolerance", "0.001")
    assert code == 0, out
    assert out["result"]["verdict"] == "pass"
    assert out["result"]["mismatches"] == []


def test_the_full_reply_with_exact_gives_a_mismatch_for_other_bytes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _project(tmp_path, {**HOSTED, "10 inches in cm?": "25.40"})
    code, out = _run(root, capsys, "--match", "exact")
    assert code == 1, out
    [mismatch] = out["result"]["mismatches"]
    assert mismatch["turn"] == 2 and mismatch["field"] == ""
    assert mismatch["a"] == json.dumps('{"unit": "cm", "value": 25.4}')
    assert mismatch["b"] == json.dumps('{"unit": "cm", "value": 25.40}')


@pytest.mark.parametrize("missing", [True, False])
def test_a_subject_that_does_not_start_fails_the_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], missing: bool
) -> None:
    """A program that does not exist, or an entry name that the config does not have."""
    root = _project(tmp_path, HOSTED, missing=missing)
    entry_b = "offline" if missing else "no-such-entry"
    rule = ("--field", "value", "--match", "number", "--tolerance", "0")
    code, out = _run(root, capsys, *rule, entry_b=entry_b)
    assert code == 1, out
    result = out["result"]
    assert result["verdict"] == "fail"
    assert result["subjects"][0]["test"] is not None
    assert result["subjects"][1]["test"] is None
    assert len(result["problems"]) == 1
    assert result["problems"][0].startswith("subject b did not start: ")
    assert result["mismatches"] == []


def test_verify_gives_the_same_verdict_again(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _project(tmp_path, {**HOSTED, "5 inches in cm?": "12.7001"})
    code, out = _run(root, capsys, "--field", "value", "--match", "number", "--tolerance", "0")
    assert code == 1
    first = out["result"]
    # The replay computes the compare again from the sealed records, with no subject.
    assert main(["differential", "verify", "--root", str(root), "--json"]) == 1
    again = json.loads(capsys.readouterr().out)
    assert again["result"] == first
    # A second run of the same subjects gives the same verdict and the same mismatches.
    code, out = _run(root, capsys, "--field", "value", "--match", "number", "--tolerance", "0")
    assert code == 1
    assert out["result"]["mismatches"] == first["mismatches"]
    assert out["result"]["case_set"] == first["case_set"]


def test_a_changed_record_cannot_be_used(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _project(tmp_path, HOSTED)
    code, out = _run(root, capsys, "--field", "value", "--match", "number", "--tolerance", "0")
    assert code == 0
    folder = Path(out["differential"])
    result = json.loads((folder / differential.RESULT).read_text())
    result["verdict"] = "fail"
    (folder / differential.RESULT).write_text(json.dumps(result))
    assert main(["differential", "verify", str(folder), "--root", str(root)]) == 2
    assert "cannot be used" in capsys.readouterr().out


def test_a_changed_tap_record_of_a_subject_fails_the_verify(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _project(tmp_path, HOSTED)
    code, out = _run(root, capsys, "--field", "value", "--match", "number", "--tolerance", "0")
    assert code == 0
    test = out["result"]["subjects"][1]["test"]
    tap = root / ".nookku" / "tests" / test / "tap.jsonl"
    tap.write_text(tap.read_text().replace("25.4", "99.9"))
    assert main(["differential", "verify", "--root", str(root)]) == 2
    assert "is not intact" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("rule", "error"),
    [
        (("--match", "number"), "needs a --tolerance"),
        (("--match", "exact", "--tolerance", "0"), "must not have a --tolerance"),
        (("--match", "fuzzy"), "must be exact or number"),
        (("--match", "number", "--tolerance", "-1"), "needs a --tolerance"),
        (("--field", "a..b", "--match", "exact"), "has an empty part"),
    ],
)
def test_a_rule_that_is_not_valid_runs_no_test(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], rule: tuple[str, ...], error: str
) -> None:
    root = _project(tmp_path, HOSTED)
    code, out = _run(root, capsys, *rule)
    assert code == 2
    assert error in out["error"]
    assert not (root / ".nookku" / differential.FOLDER).exists()


def test_a_subject_digest_that_is_not_valid_runs_no_test(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _project(tmp_path, HOSTED)
    argv = ["differential", "run", "--script", str(root / "cases.jsonl")]
    argv += ["--entry-a", "hosted", "--subject-a", "", "--entry-b", "offline"]
    argv += ["--subject-b", DIGEST_B, "--match", "exact", "--root", str(root)]
    assert main(argv) == 2
    assert "subject a" in capsys.readouterr().out
    assert not (root / ".nookku" / differential.FOLDER).exists()


@pytest.mark.parametrize(
    ("a", "b", "match", "tolerance", "agree"),
    [
        ("x", "x", "exact", None, True),
        ("x", "y", "exact", None, False),
        (12, 12, "exact", None, False),
        (None, None, "exact", None, False),
        (None, None, "number", "0", False),
        ("12.70", 12.7, "number", "0", True),
        (True, 1, "number", "1", False),
        (5, " 5.4 ", "number", "0.5", True),
        (5, "5.6", "number", "0.5", False),
    ],
)
def test_agree_uses_the_match_rules_of_the_answer_key(
    a: object, b: object, match: str, tolerance: str | None, agree: bool
) -> None:
    from decimal import Decimal

    limit = None if tolerance is None else Decimal(tolerance)
    assert answer_key.agree(a, b, match, limit) is agree
    assert answer_key.agree(b, a, match, limit) is agree


@pytest.mark.parametrize(
    ("command", "denied"),
    [
        ("nookku differential run --script cases.jsonl --entry-a a", True),
        ("nookku differential verify", False),
        ("nookku differential verify --json", False),
    ],
)
def test_the_relay_denies_a_differential_run_of_the_model(command: str, denied: bool) -> None:
    assert (commands.drive(command) is not None) == denied


@pytest.mark.parametrize("text", [False, True])
def test_a_subject_must_get_each_case_with_its_input_type(text: bool) -> None:
    case = ROOT / "conformance" / "cases" / "structured_clean"
    data = (case / "script.jsonl").read_bytes()
    files = {name: (case / name).read_bytes() for name in ("relay.jsonl", "tap.jsonl")}
    if text:  # the same bytes, but as a text message
        rows = [json.loads(line) for line in files["relay.jsonl"].splitlines()]
        del rows[0]["structured_input"]
        rows[0]["v"] = "0.2"
        files["relay.jsonl"] = "".join(json.dumps(r) + "\n" for r in rows).encode()
    files["script.jsonl"] = data
    sha = seal.sha256_of(data)
    files["manifest.json"] = json.dumps({"script": {"sha256": sha}}).encode()
    pins = {name: seal.sha256_of(body) for name, body in files.items()}
    record = {"sealed": True, "copy": pins, "files": files}
    row = {"test": "test-1", "files": pins}
    replies, problems = differential._replies("a", row, record, data, script.inputs(data))
    if text:
        assert replies is None
        assert problems == ["the turns of subject a are not the cases of the case set."]
    else:
        assert (replies, problems) == (["Order ready.", '{"total":24}'], [])
