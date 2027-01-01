"""The contract of the gate result for a rollout controller (#713).

The pin is conformance/compat/gate_result_v1.json, and docs/reference/gate-result.md shows it. If
a field, a type, a verdict value or an exit code changes in one place only, a test here fails.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import pytest
from test_finding_record import _valid
from test_gate import CASES

from nookku import gate, seal
from nookku.cli import main

ROOT = Path(__file__).resolve().parent.parent
PIN: dict[str, Any] = json.loads(
    (ROOT / "conformance" / "compat" / "gate_result_v1.json").read_text("utf-8")
)
FIELDS: dict[str, dict[str, Any]] = PIN["fields"]
SCHEMA_TEXT = (ROOT / "src" / "nookku" / "gate_result.schema.json").read_text("utf-8")
SCHEMA: dict[str, Any] = json.loads(SCHEMA_TEXT)
COPY_TEXT = (ROOT / "src" / "nookku" / "gate_seal_copy.schema.json").read_text("utf-8")
COPY_SCHEMA: dict[str, Any] = json.loads(COPY_TEXT)
OUTPUT_TEXT = (ROOT / "src" / "nookku" / "gate_verify_output.schema.json").read_text("utf-8")
OUTPUT_SCHEMA: dict[str, Any] = json.loads(OUTPUT_TEXT)
PAGE = (ROOT / "docs" / "reference" / "gate-result.md").read_text("utf-8")
HOW_TO = (ROOT / "docs" / "how-to" / "gate-a-rollout.md").read_text("utf-8")
COMMAND = (ROOT / "docs" / "reference" / "commands" / "gate.md").read_text("utf-8")
FIX = (
    "Change conformance/compat/gate_result_v1.json, the 3 schemas and "
    "docs/reference/gate-result.md together, with the change rule of that page (#713)."
)
SHA = "ab" * 32
# One value of each type name of the pin.
SAMPLES: dict[str, Any] = {"integer": 7, "string": SHA, "null": None, "list": [], "object": {}}


def _result(case: Path) -> dict[str, Any]:
    """The expected result.json of a gate case, with the SHA-256 of its gate file."""
    result: dict[str, Any] = json.loads((case / "expect_result.json").read_text("utf-8"))
    result["gate_sha256"] = seal.sha256_of((case / "gate.json").read_bytes())
    return result


RESULTS = {case.name: _result(case) for case in CASES}


def _table(text: str, head: str) -> list[list[str]]:
    """The cells of each row of the Markdown table that starts with the line `head`."""
    lines = text[text.index(head) :].split("\n")[2:]
    rows = []
    for line in lines:
        if not line.startswith("|"):
            break
        rows.append([cell.strip() for cell in line.strip("|").split("|")])
    return rows


def _shown(spec: dict[str, Any]) -> str:
    """The type of a field as a docs table shows it."""
    return f"{spec['type']} of {spec['items']}s" if "items" in spec else str(spec["type"])


def _is(value: Any, name: str) -> bool:
    kinds = {
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "string": lambda v: isinstance(v, str),
        "null": lambda v: v is None,
        "list": lambda v: isinstance(v, list),
        "object": lambda v: isinstance(v, dict),
    }
    return any(kinds[kind](value) for kind in name.split(" or "))


def _problems(result: dict[str, Any]) -> list[str]:
    """Each difference of a result.json from the pin of version 1."""
    out = [f"unknown field {k}" for k in result if k not in FIELDS]
    for name, spec in FIELDS.items():
        if name not in result:
            if spec["required"]:
                out.append(f"no field {name}")
            continue
        value = result[name]
        if not _is(value, spec["type"]):
            out.append(f"{name} is not {spec['type']}")
            continue
        if "values" in spec and value not in spec["values"]:
            out.append(f"{name} is {value!r}")
        if "items" in spec and not all(_is(item, spec["items"]) for item in value):
            out.append(f"an item of {name} is not {spec['items']}")
    for reason in result.get("reasons") or []:
        keys = set(reason) if isinstance(reason, dict) else set()
        form = next((form for form in PIN["reasons"] if set(form) == keys), None)
        if form is None or not all(_is(reason[k], t) for k, t in form.items()):
            out.append(f"a reason is {reason!r}")
    return out


def test_the_code_writes_the_pinned_version_and_verdict_values() -> None:
    assert gate.RESULT_VERSION == PIN["v"] == FIELDS["v"]["values"][0], FIX
    assert {gate.PASS, gate.FAIL, gate.INCONCLUSIVE} == set(FIELDS["verdict"]["values"]), FIX
    assert all(FIELDS[name]["required"] for name in PIN["controller"])


@pytest.mark.parametrize("name", sorted(RESULTS))
def test_each_expected_result_keeps_version_1(name: str) -> None:
    assert _problems(RESULTS[name]) == [], FIX
    assert _valid(RESULTS[name], SCHEMA), FIX


def test_the_cases_use_each_pinned_field_value_and_reason_form() -> None:
    results = list(RESULTS.values())
    assert {key for r in results for key in r} == set(FIELDS)
    assert {r["verdict"] for r in results} == set(FIELDS["verdict"]["values"])
    forms = {frozenset(reason) for r in results for reason in r["reasons"]}
    assert forms == {frozenset(form) for form in PIN["reasons"]}


def test_the_schema_names_each_pinned_field() -> None:
    assert list(SCHEMA["properties"]) == list(FIELDS), FIX
    assert SCHEMA["required"] == [f for f, spec in FIELDS.items() if spec["required"]], FIX
    assert SCHEMA["properties"]["v"] == {"const": PIN["v"]}, FIX
    assert SCHEMA["properties"]["verdict"] == {"enum": FIELDS["verdict"]["values"]}, FIX
    # No object of a schema refuses a field that it does not name.
    assert '"additionalProperties": false' not in SCHEMA_TEXT + COPY_TEXT + OUTPUT_TEXT


@pytest.mark.parametrize("name", list(FIELDS))
def test_the_schema_gives_each_field_its_pinned_type(name: str) -> None:
    spec, schema = FIELDS[name], SCHEMA["properties"][name]
    for kind, sample in SAMPLES.items():
        value = spec["values"][0] if "values" in spec and _is(spec["values"][0], kind) else sample
        assert _valid(value, schema) == (kind in spec["type"].split(" or ")), (name, kind, FIX)
    if "items" in spec:
        wrong = next(v for k, v in SAMPLES.items() if k != spec["items"])
        assert not _valid([wrong], schema), (name, FIX)


def test_the_schema_accepts_only_the_pinned_forms_of_a_reason() -> None:
    schema = SCHEMA["properties"]["reasons"]
    for form in PIN["reasons"]:
        reason = {key: "refund" for key in form}
        assert _valid([reason], schema), FIX
        for key in form:
            assert not _valid([{k: v for k, v in reason.items() if k != key}], schema), FIX
            assert not _valid([reason | {key: 1}], schema), FIX


@pytest.mark.parametrize(
    ("change", "valid"),
    [
        # A reader ignores a field that it does not know. The pin does not: it is a change.
        ({"extra": 1}, True),
        ({"v": 2}, False),
        ({"verdict": "unknown"}, False),
        ({"subject": 1}, False),
        ({"problems": [1]}, False),
        ({"reasons": [{"test": "refund"}]}, False),
    ],
)
def test_a_change_of_a_field_breaks_the_pin(change: dict[str, Any], valid: bool) -> None:
    result = RESULTS["pass"] | change
    assert _problems(result)
    assert _valid(result, SCHEMA) == valid


@pytest.mark.parametrize("name", [f for f, spec in FIELDS.items() if spec["required"]])
def test_a_missing_field_breaks_the_pin(name: str) -> None:
    result = {k: v for k, v in RESULTS["pass"].items() if k != name}
    assert _problems(result) == [f"no field {name}"]
    assert not _valid(result, SCHEMA)


def test_the_page_shows_the_pinned_fields_and_types() -> None:
    head = "| Field | Type | Value |"
    read = [row[:2] for row in _table(PAGE, head)]
    assert read == [[f"`{f}`", _shown(FIELDS[f])] for f in PIN["controller"]], FIX
    more = [row[:2] for row in _table(PAGE, "| Field | Type | In the result |")]
    other = [f for f in FIELDS if f not in PIN["controller"]]
    assert more == [[f"`{f}`", _shown(FIELDS[f])] for f in other], FIX
    for field in other:
        row = next(r for r in _table(PAGE, "| Field | Type | In the result |") if field in r[0])
        assert row[2].startswith("Always." if FIELDS[field]["required"] else "Only if "), FIX
    copy = [[f"`{f}`", spec["type"]] for f, spec in PIN["seal_copy"].items() if "[" in f]
    assert [row[:2] for row in _table(PAGE[PAGE.index("## The field of the copy") :], head)] == copy


def test_the_how_to_page_shows_the_pinned_fields_and_types() -> None:
    read = {row[0]: row[1] for row in _table(HOW_TO, "| Field | Type | Use |")}
    assert read == {f"`{f}`": _shown(FIELDS[f]) for f in PIN["controller"]}, FIX


def test_the_spec_names_each_pinned_field() -> None:
    spec = (ROOT / "SPEC.md").read_text("utf-8")
    table = _table(spec[spec.index("**`result.json`.**") :], "| Field | Type | Meaning |")
    assert [row[0] for row in table] == [f"`{f}`" for f in FIELDS], FIX
    for row in table:
        assert row[1].split(" of ")[0] == FIELDS[row[0].strip("`")]["type"], FIX


def test_the_seal_of_a_gate_folder_has_the_pinned_copy_fields(tmp_path: Path) -> None:
    folder = tmp_path / "gate-case"
    folder.mkdir()
    data = json.dumps(RESULTS["pass"]).encode()
    (folder / gate.RESULT).write_bytes(data)
    seal.write(folder)
    copy = json.loads(seal.copy_path(folder.name).read_text("utf-8"))
    assert _valid(copy, COPY_SCHEMA), FIX
    assert copy["files"][gate.RESULT] == seal.sha256_of(data)
    for name, spec in PIN["seal_copy"].items():
        assert spec["required"] and name.split("[")[0] in COPY_SCHEMA["required"], FIX
    for wrong in ({}, {"files": []}, {"files": {}}, {"files": {gate.RESULT: SHA.upper()}}):
        assert not _valid(wrong, COPY_SCHEMA)


def _exit_code(
    command: str, outcome: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *more: str
) -> int:
    """The exit code of `nookku gate <command>` for an outcome, with no test run."""
    folder = tmp_path / "gate-case"
    folder.mkdir(exist_ok=True)
    verdicts = {r["verdict"]: r for r in RESULTS.values()}
    report = (verdicts.get(outcome), None if outcome in verdicts else "It changed.")

    def run(root: Path, path: Path, subject: str) -> tuple[Path, list[str]]:
        if outcome == "not valid":
            raise gate.GateError("the gate file version must be 1")
        return folder, []

    monkeypatch.setattr(gate, "run", run)
    monkeypatch.setattr(gate, "find", lambda *_: None if outcome == "no gate folder" else folder)
    monkeypatch.setattr(gate, "verify", lambda *_: report)
    argv = ["run", "gate.json", "--subject", "sha256:ab12"] if command == "run" else ["verify"]
    return main(["gate", *argv, "--root", str(tmp_path), *more])


@pytest.mark.parametrize(
    ("command", "outcome"),
    [(command, outcome) for command, codes in PIN["exit_codes"].items() for outcome in codes],
)
def test_each_outcome_of_a_gate_command_has_its_pinned_exit_code(
    command: str, outcome: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code = _exit_code(command, outcome, tmp_path, monkeypatch)
    assert code == PIN["exit_codes"][command][outcome], FIX


def test_the_pages_show_the_pinned_exit_codes() -> None:
    codes = {command: sorted(set(found.values())) for command, found in PIN["exit_codes"].items()}
    assert set(codes) == {"run", "verify"}
    assert PIN["exit_codes"]["run"]["inconclusive"] == gate.INCONCLUSIVE_EXIT
    shown: dict[str, list[int]] = {}
    command = ""
    for row in _table(COMMAND, "| Command | Exit code | Meaning |"):
        command = row[0].strip("`") or command
        shown.setdefault(command, []).append(int(row[1]))
    assert {command: sorted(found) for command, found in shown.items()} == codes, FIX
    head = "| Code | `nookku gate run` | `nookku gate verify` |"
    assert [int(row[0]) for row in _table(PAGE, head)] == codes["run"] == codes["verify"], FIX
    # The how-to page gives each exit code of `nookku gate verify`.
    line = next(line for line in HOW_TO.split("\n") if "nookku gate verify <gate id>" in line)
    assert sorted(int(n) for n in re.findall(r"with (\d)\b", line)) == codes["verify"], FIX


def _steps(text: str, start: str, end: str) -> list[str]:
    """The text of each numbered step between 2 headings of a page."""
    return re.findall(r"^\d\. (.+)$", text[text.index(start) : text.index(end)], re.M)


def test_the_pages_give_the_pinned_rule_of_the_controller() -> None:
    rule: list[str] = PIN["rule"]
    assert _steps(PAGE, "## The rule of the controller", "## The exit codes") == rule, FIX
    how_to = _steps(HOW_TO, "## The rule of the controller", "## The example")
    assert len(how_to) == len(rule), FIX
    assert all(step.startswith(pinned) for step, pinned in zip(how_to, rule, strict=True)), FIX
    assert "`v` is the integer 1" in rule[0]
    assert "A version 1 controller stops the rollout if `v` is not 1." in PAGE, FIX
    place = (
        "The seal and its copy show a change to the gate folder after the seal. "
        "They do not show a change by the tested code before the seal. "
        "The copy shows a later change only if the tested code and the later steps cannot write "
        "the place of the copy."
    )
    assert place in PAGE and place in HOW_TO, FIX
    assert "The gate trusts the tested code" in PAGE and "## The trust model" in PAGE, FIX


def _is_form(found: dict[str, Any], form: dict[str, Any]) -> bool:
    keys: dict[str, str] = form["keys"]
    known = keys | form.get("optional", {})
    return set(keys) <= set(found) <= set(known) and all(_is(found[k], known[k]) for k in found)


@pytest.mark.parametrize("outcome", list(PIN["exit_codes"]["verify"]))
def test_the_json_output_of_verify_has_a_pinned_form(
    outcome: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = _exit_code("verify", outcome, tmp_path, monkeypatch, "--json")
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    found = json.loads(lines[0])
    assert _valid(found, OUTPUT_SCHEMA), FIX
    name = "result" if "result" in found else "error"
    form = PIN["verify_json"][name]
    assert _is_form(found, form), FIX
    assert code in form["exit_codes"] and code == PIN["exit_codes"]["verify"][outcome], FIX
    assert ("gate" in found) == (outcome != "no gate folder")
    if "gate" in found:
        assert found["gate"] == str(tmp_path / "gate-case")
    if name == "result":
        assert found["result"]["verdict"] == outcome and _valid(found["result"], SCHEMA)


def test_the_json_output_for_a_tests_folder_that_is_not_valid_has_only_the_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["gate", "verify", "--root", str(tmp_path), "--tests-dir", "not-absolute", "--json"]
    assert main(argv) in PIN["verify_json"]["error"]["exit_codes"]
    found = json.loads(capsys.readouterr().out)
    assert set(found) == {"error"} and _valid(found, OUTPUT_SCHEMA)


def test_the_schema_of_the_json_output_accepts_only_the_2_forms() -> None:
    forms: dict[str, Any] = PIN["verify_json"]
    names = ("result", "error")
    samples = {name: {k: SAMPLES[t] for k, t in forms[name]["keys"].items()} for name in names}
    for name, sample in samples.items():
        assert OUTPUT_SCHEMA["oneOf"][names.index(name)]["required"] == list(sample), FIX
        assert _valid(sample, OUTPUT_SCHEMA) and _valid(sample | {"extra": 1}, OUTPUT_SCHEMA), FIX
        for key in sample:
            assert not _valid({k: v for k, v in sample.items() if k != key}, OUTPUT_SCHEMA), FIX
            assert not _valid(sample | {key: 1}, OUTPUT_SCHEMA), FIX
    assert _valid(samples["error"] | {"gate": SHA}, OUTPUT_SCHEMA)
    assert not _valid(samples["error"] | {"gate": 1}, OUTPUT_SCHEMA)
    # An object never has `result` and `error` together, with `gate` and with no `gate` (#738).
    both = samples["result"] | samples["error"]
    assert not _valid(both, OUTPUT_SCHEMA), FIX
    assert not _valid({k: v for k, v in both.items() if k != "gate"}, OUTPUT_SCHEMA), FIX
    assert not _valid(both | {"extra": 1}, OUTPUT_SCHEMA), FIX
    table = _table(PAGE, "| Form | Key | Type | Value | Exit code |")
    assert [row[1:3] for row in table] == [
        [f"`{key}`", kind]
        for name in samples
        for key, kind in (forms[name]["keys"] | forms[name].get("optional", {})).items()
    ], FIX


def test_verify_with_no_gate_id_reads_the_newest_gate_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    command: str = PIN["verify_json"]["command"]
    assert f"```bash\n{command}\n```" in PAGE and f"`{command}`" in HOW_TO, FIX
    top = gate.folder_of(tmp_path.resolve())
    # The newest folder is not the last name in the order of the names.
    for age, name in enumerate(("gate-b", "gate-a")):
        (top / name).mkdir(parents=True)
        os.utime(top / name, ns=(10**18 + age, 10**18 + age))
    monkeypatch.setattr(gate, "verify", lambda *_: (RESULTS["pass"], None))
    argv = [str(tmp_path) if word == "<dir>" else word for word in command.split()[1:]]
    assert main(argv) == 0
    assert json.loads(capsys.readouterr().out)["gate"] == str(top / "gate-a")
