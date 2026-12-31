"""The differential run: one case set on 2 subjects and one sealed result (SPEC.md section 7.19).

`run` sends each message of a script to subject a and then to subject b, as `nookku run
--script` does, and writes one folder: the case set copy, the ledger (run.json), the result
(result.json) and a seal. The caller gives the digest of each subject, and Nookku does not
interpret it. The compare uses the match rules of the answer key (SPEC.md section 7.17), with no
model. `verify` reads each file one time, checks it against the copy of the seal, and computes
the result again from the sealed records, so a replay gives the same verdict.
"""

from __future__ import annotations

import datetime
import secrets
import shutil
from decimal import Decimal
from pathlib import Path
from typing import Any

from nookku import answer_key, bridge, discovery, replay, script, seal, state
from nookku.adapters import AdapterError, pick
from nookku.gate import subject_problem
from nookku.record import RecordError, json_text, loads, turns
from nookku.structured import structured
from nookku.structured_input import Input, input_of, text_of
from nookku.verdict import FAIL as FAIL
from nookku.verdict import MANIFEST
from nookku.verdict import PASS as PASS

FOLDER = "differentials"
PREFIX = "differential-"
RUN = "run.json"
RESULT = "result.json"
VERSION = 1
SIDES = ("a", "b")
RELAY, TAP = "relay.jsonl", "tap.jsonl"
# The files of a test folder that the compare reads. The ledger pins each one.
PINNED = (MANIFEST, RELAY, TAP, *script.COPIES.values())


class DifferentialError(ValueError):
    """The arguments are not valid, so the run runs no test and writes no folder."""


def rule_of(field: str | None, match: str, tolerance: str | None) -> dict[str, Any]:
    """The rule of a run, with the rules of the Field, Match and Tolerance cells of the answer
    key (SPEC.md section 7.17). Raise DifferentialError if it is not valid."""
    field = field or ""
    if field and not all(field.split(".")):
        raise DifferentialError(f"the field {field!r} has an empty part")
    match = match.lower()
    if match not in answer_key.MATCHES:
        raise DifferentialError(f"the match must be exact or number, not {match!r}")
    if match == "number" and (tolerance is None or not answer_key.TOLERANCE.fullmatch(tolerance)):
        raise DifferentialError("the match number needs a --tolerance such as 0.5")
    if match == "exact" and tolerance is not None:
        raise DifferentialError("the match exact must not have a --tolerance")
    return {"field": field, "match": match, "tolerance": tolerance}


def folder_of(root: Path) -> Path:
    return state.state(root) / FOLDER


def _new_folder(root: Path) -> Path:
    parent = folder_of(root)
    parent.mkdir(parents=True, exist_ok=True)
    stamp = PREFIX + datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    # The seal copy is $NOOKKU_HOME/seals/<id>.json, and other projects can share NOOKKU_HOME.
    for _ in range(100):
        folder = parent / f"{stamp}-{secrets.token_hex(4)}"
        if seal.copy_path(folder.name).exists():
            continue
        try:
            folder.mkdir()
        except FileExistsError:
            continue
        return folder
    raise DifferentialError(f"cannot make a new differential folder in {parent}")


def _put(path: Path, data: bytes) -> None:
    """Write the bytes to the path. Remove a file, a symlink or a folder there first, so the
    write follows no symlink. A subject can write to the result folder."""
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)
    path.write_bytes(data)


def subject_row(
    side: str, entry: str, subject: str, folder: Path | None, error: str | None
) -> dict[str, Any]:
    """The ledger row of a subject: its test id and the SHA-256 of each file that the compare
    reads, from the copy of the test seal."""
    row: dict[str, Any] = {
        "side": side,
        "entry": entry,
        "subject": subject,
        "test": None if folder is None else folder.name,
        "error": error,
        "files": {},
    }
    if folder is not None:
        copy = seal.copy_files(folder.name) or {}
        row["files"] = {n: copy[n] for n in PINNED if isinstance(copy.get(n), str)}
    return row


def run(
    root: Path,
    script_path: Path,
    subjects: list[tuple[str, str]],
    rule: dict[str, Any],
) -> tuple[Path, list[str]]:
    """Run the case set on each subject, (entry, digest) of a and then of b, write the result
    folder, and return it with the lines of each test. Raise DifferentialError if an argument is
    not valid or no egress answer exists. Then no test runs and no folder is written. Raise
    seal.WriteError if the result cannot be sealed."""
    for side, (_, subject) in zip(SIDES, subjects, strict=True):
        problem = subject_problem(subject)
        if problem:
            raise DifferentialError(f"subject {side}: {problem}")
    try:
        data = script_path.read_bytes()
        form = script.parse(data)[1]
    except OSError as e:
        raise DifferentialError(f"cannot read the script {script_path}: {e}") from None
    except script.ScriptError as e:
        raise DifferentialError(f"the script {script_path}: {e}") from None
    egress = discovery.pending(root)
    if egress is None:
        raise DifferentialError(discovery.no_answer())
    tests_dir = state.tests_dir(root).absolute()
    folder = _new_folder(root)
    copy = folder / script.COPIES[form]
    rows, lines = [], []
    try:
        for side, (entry, subject) in zip(SIDES, subjects, strict=True):
            # A subject can write to the folder, so each subject starts from the bytes that the
            # run read, not from a file that the other subject could change.
            _put(copy, data)
            try:
                _, out, test_folder = bridge.run_script(root, copy, entry, egress)
            except bridge.BridgeError as e:
                rows.append(subject_row(side, entry, subject, None, str(e)))
                lines.append(f"Subject {side}: did not start. {e}")
                continue
            rows.append(subject_row(side, entry, subject, test_folder, None))
            lines += [f"Subject {side}: {line}" for line in out]
    finally:
        # The run used the answer for each test. The next run needs a new answer.
        discovery.take(root)
    _put(copy, data)
    ledger = {
        "v": VERSION,
        "differential": folder.name,
        "tests_dir": str(tests_dir),
        "case_set": {"file": copy.name, "sha256": script.sha256(data)},
        "rule": rule,
        "subjects": rows,
    }
    _put(folder / RUN, (json_text(ledger, indent=1) + "\n").encode("utf-8"))
    result = compute(folder.name, data, ledger, read_evidence(ledger))
    _put(folder / RESULT, (json_text(result, indent=1) + "\n").encode("utf-8"))
    try:
        seal.write(folder)
    except OSError as e:
        raise seal.WriteError(f"Cannot seal the differential result. {e}") from e
    return folder, lines


def _bytes(path: Path) -> bytes | None:
    try:
        return None if path.is_symlink() else path.read_bytes()
    except OSError:
        return None


def read_evidence(ledger: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """For each test of the ledger: True if its seal is intact with a same copy, the files of the
    copy of its seal, and the bytes of each pinned file, read one time."""
    out: dict[str, dict[str, Any]] = {}
    tests_dir = Path(str(ledger.get("tests_dir")))
    for row in ledger.get("subjects") or []:
        test = row.get("test") if isinstance(row, dict) else None
        if not isinstance(test, str) or not state.is_test_id(test):
            continue
        folder = tests_dir / test
        result = seal.verify(folder)
        files = row.get("files") if isinstance(row.get("files"), dict) else {}
        # Only the names of the evidence: run.json cannot make the process read another file.
        data = {n: _bytes(folder / n) for n in files if n in PINNED}
        out[test] = {
            "sealed": result["intact"] and result["copy"] == "same",
            "copy": seal.copy_files(test) or {},
            "files": data,
        }
    return out


def _json(data: bytes | None) -> Any:
    if data is None:
        return None
    try:
        return loads(data.decode("utf-8"))
    except ValueError:
        return None


def _ledger_problem(name: str, ledger: Any) -> str | None:
    """Why run.json cannot be used, or None."""
    if not isinstance(ledger, dict) or ledger.get("v") != VERSION:
        return "run.json does not name this differential run."
    if ledger.get("differential") != name:
        return "run.json does not name this differential run."
    case_set, rule = ledger.get("case_set"), ledger.get("rule")
    if not isinstance(case_set, dict) or not isinstance(case_set.get("sha256"), str):
        return "run.json is not valid: it has no case set."
    if case_set.get("file") not in script.COPIES.values():
        return "run.json is not valid: it has no case set."
    if not isinstance(rule, dict) or set(rule) != {"field", "match", "tolerance"}:
        return "run.json is not valid: it has no rule."
    try:
        if not isinstance(rule["field"], str) or not isinstance(rule["match"], str):
            raise DifferentialError("the field and the match must be strings")
        if rule["tolerance"] is not None and not isinstance(rule["tolerance"], str):
            raise DifferentialError("the tolerance must be a string")
        if rule_of(rule["field"], rule["match"], rule["tolerance"]) != rule:
            raise DifferentialError("the rule is not in its canonical form")
    except DifferentialError as e:
        return f"run.json is not valid: {e}"
    rows = ledger.get("subjects")
    if not isinstance(rows, list) or [
        r.get("side") if isinstance(r, dict) else None for r in rows
    ] != list(SIDES):
        return "run.json is not valid: it does not have the subjects a and b."
    for row in rows:
        subject = row.get("subject")
        if not isinstance(subject, str) or subject_problem(subject) is not None:
            return f"run.json is not valid: subject {row['side']} has no valid digest."
        if not isinstance(row.get("entry"), str) or not isinstance(row.get("files"), dict):
            return f"run.json is not valid: subject {row['side']} has no entry or no files."
    return None


def value_of(reply: str | None, field: str) -> Any:
    """The value of a reply: the value at the field in the JSON of the reply, or the full reply
    with no field (SPEC.md section 7.17). None for no value."""
    if reply is None or not field:
        return reply
    try:
        return pick(structured(reply, exact=True), field)
    except AdapterError:
        return None


def _replies(
    side: str, row: dict[str, Any], record: dict[str, Any] | None, data: bytes, cases: list[Input]
) -> tuple[list[str | None] | None, list[str]]:
    """The reply of each case for a subject, or None and the problems of its evidence."""
    test = row.get("test")
    if not isinstance(test, str):
        return None, [f"subject {side} did not start: {row.get('error')}"]
    if record is None or not record["sealed"]:
        return None, [f"the seal of the test of subject {side} is not intact with a copy."]
    pinned, copy, files = row["files"], record["copy"], record["files"]
    want = [MANIFEST, RELAY, TAP, *(n for n in script.COPIES.values() if n in pinned)]
    for name in want:
        body = files.get(name)
        sha = pinned.get(name)
        if sha is None or copy.get(name) != sha or body is None or seal.sha256_of(body) != sha:
            return None, [f"{name} of subject {side} is not the file of the run."]
    manifest = _json(files[MANIFEST])
    found = manifest.get("script") if isinstance(manifest, dict) else None
    copies = [n for n in script.COPIES.values() if n in pinned]
    sha = script.sha256(data)
    if (
        not isinstance(found, dict)
        or found.get("sha256") != sha
        or len(copies) != 1
        or pinned[copies[0]] != sha
    ):
        return None, [f"the test of subject {side} did not run the case set."]
    try:
        found_turns = replay.replies(Path(test), relay=files[RELAY], tap_data=files[TAP])
        said = [
            input_of(t.said, t.structured_input)
            for t in turns(Path(test) / RELAY, data=files[RELAY])
        ]
    except RecordError as e:
        return None, [f"the records of subject {side} are not valid: {e}"]
    if said != cases[: len(said)]:
        return None, [f"the turns of subject {side} are not the cases of the case set."]
    return [r for _, r in found_turns] + [None] * (len(cases) - len(said)), []


def compute(
    name: str, data: bytes, ledger: Any, evidence: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    """The result of a differential run from the case set bytes, the ledger and the evidence of
    each test (read_evidence)."""
    problem = _ledger_problem(name, ledger)
    try:
        cases = script.inputs(data)
    except script.ScriptError:
        cases = []
        problem = problem or "the case set copy is not a valid script."
    if problem is None and ledger["case_set"]["sha256"] != script.sha256(data):
        problem = "run.json is not valid: it does not pin the case set copy."
    result: dict[str, Any] = {
        "v": VERSION,
        "differential": name,
        "verdict": FAIL,
        "case_set": {"sha256": script.sha256(data), "cases": len(cases)},
        "rule": ledger.get("rule") if isinstance(ledger, dict) else None,
        "subjects": [],
        "mismatches": [],
        "problems": [],
    }
    if problem is not None:
        result["problems"] = [problem]
        return result
    rule = ledger["rule"]
    tolerance = None if rule["tolerance"] is None else Decimal(rule["tolerance"])
    replies: list[list[str | None]] = []
    for row in ledger["subjects"]:
        side = row["side"]
        result["subjects"].append({k: row.get(k) for k in ("side", "entry", "subject", "test")})
        found, problems = _replies(side, row, evidence.get(str(row.get("test"))), data, cases)
        result["problems"] += problems
        if found is not None:
            replies.append(found)
    if len(replies) == len(SIDES):
        for n, said in enumerate(cases):
            a = value_of(replies[0][n], rule["field"])
            b = value_of(replies[1][n], rule["field"])
            if answer_key.agree(a, b, rule["match"], tolerance):
                continue
            result["mismatches"].append(
                {
                    "turn": n + 1,
                    "said": _cut(text_of(said)),
                    "field": rule["field"],
                    "a": None if a is None else answer_key.shown(a),
                    "b": None if b is None else answer_key.shown(b),
                }
            )
    if not result["problems"] and not result["mismatches"]:
        result["verdict"] = PASS
    return result


def _cut(text: str) -> str:
    return text if len(text) <= answer_key.SHOWN else text[: answer_key.SHOWN] + "..."


def verify(folder: Path) -> tuple[dict[str, Any] | None, str | None]:
    """The result of a differential folder that a process can use, or None and the reason.

    The seal of the folder must be intact with a same copy. The process reads each file of the
    folder one time, and its SHA-256 must be the SHA-256 in the copy of the seal. The result
    that the process computes again from these bytes and the pinned files of each test must be
    result.json."""
    found = seal.verify(folder)
    if not found["intact"] or found["copy"] != "same":
        why = seal.summary(found)
        return None, f"The seal of the differential run is not intact with a copy. {why}"
    files = seal.copy_files(folder.name) or {}
    data: dict[str, bytes] = {}
    for name, sha in sorted(files.items()):
        body = _bytes(folder / name)
        if body is None:
            return None, f"{name} cannot be read."
        if seal.sha256_of(body) != sha:
            return None, f"{name} is not the file of the seal."
        data[name] = body
    for name in (RUN, RESULT):
        if name not in data:
            return None, f"The copy of the seal does not cover {name}."
    ledger = _json(data[RUN])
    case_set = ledger.get("case_set") if isinstance(ledger, dict) else None
    copy = case_set.get("file") if isinstance(case_set, dict) else None
    if copy not in script.COPIES.values() or copy not in data:
        return None, "The copy of the seal does not cover the case set copy."
    report = compute(folder.name, data[copy], ledger, read_evidence(ledger))
    if _json(data[RESULT]) != report:
        why = f"{RESULT} is not the result of the sealed files and the test folders."
        return None, " ".join([why, *(f"The new result has: {p}" for p in report["problems"][:3])])
    return report, None


def find(root: Path, name: str | None) -> Path | None:
    """The folder of an id or a path, else the newest differential folder."""
    if name is not None:
        path = Path(name)
        if path.is_dir():
            return path
        found = folder_of(root) / name
        return found if state.is_test_id(name) and found.is_dir() else None
    top = folder_of(root)
    folders = [p for p in top.iterdir() if p.is_dir()] if top.is_dir() else []
    return max(folders, key=lambda p: (p.stat().st_mtime_ns, p.name)) if folders else None


def summary(report: dict[str, Any]) -> list[str]:
    """The lines of a result: each subject, each mismatch, each problem and the verdict."""
    lines = [
        f"Subject {s['side']}: entry {s['entry']}, digest {s['subject']}, test {s['test']}"
        for s in report["subjects"]
    ]
    rule = report["rule"] or {}
    field = rule.get("field") or "the full reply"
    for m in report["mismatches"]:
        a = "no value" if m["a"] is None else m["a"]
        b = "no value" if m["b"] is None else m["b"]
        lines.append(f"Mismatch, turn {m['turn']}, {field}: a gives {a}, and b gives {b}")
    lines += [f"Problem: {p}" for p in report["problems"]]
    digests = ", ".join(f"{s['side']} {s['subject']}" for s in report["subjects"])
    lines.append(
        f"Differential verdict: {report['verdict']}. Mismatches: {len(report['mismatches'])}. "
        f"Subjects: {digests or 'none'}. Case set: sha256 {report['case_set']['sha256']}"
    )
    return lines
