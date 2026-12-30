"""The verdict of a test: pass or fail for each finding class of the trace (SPEC.md 7.14).

At the start of a test, the bridge reads the `Verdict` table of the app spec into the manifest.
At the end, `build` compares the counts of findings.json with these limits and writes
verdict.json. A program, for example a CI job, reads one result from it. It needs no model.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from nookku import answer_key, app_spec, entry_exit, gate_trust, issues, retrieval, seal
from nookku.answer_check import KEY_UNUSABLE
from nookku.check_keys import trace_keys
from nookku.citations import SCOPE_UNUSABLE
from nookku.record import RecordError, json_text, loads, read_manifest
from nookku.trace import CHECKS, one_line

FILE = "verdict.json"
FINDINGS = "findings.json"
MANIFEST = "manifest.json"
ADJUDICATIONS = answer_key.ADJUDICATIONS
EVALUATION = issues.FILE
MISMATCH = "answer_key_mismatch"
# The key of verdict.json for a test with the citation evidence of the app, and the problem of
# a findings.json with no valid list of that evidence (SPEC.md section 8.6).
CITATION_EVIDENCE = "citation_evidence"
NO_CITATIONS = f"{FINDINGS} has no valid citations list."
VERSION = 1
SECTION = "verdict"
COLUMNS = ("finding", "most")
# The largest limit: 9 digits, as the turn number of a trace point.
MOST = 999_999_999
NUMBER = re.compile(r"[0-9]{1,9}")
PASS, FAIL = "pass", "fail"


def read(files: list[tuple[str, str]]) -> dict[str, Any]:
    """The limits of the `Verdict` sections of the spec files, and a record of each part of a
    section that is not a limit. `files` holds the path and the text of each file, in the order
    of the config. The sections and the tables follow the rules of the trace points
    (app_spec.read), with the columns Finding and Most."""
    reader = _LimitReader()
    for path, text in files:
        reader.file(path, text)
    return {"limits": reader.limits, "unread": reader.records()}


class _LimitReader(app_spec.Reader):
    def __init__(self) -> None:
        super().__init__(SECTION, COLUMNS, "limits")
        self.limits: dict[str, int] = {}

    def take(self, path: str, n: int, row: dict[str, str]) -> None:
        name, most = _plain(row["finding"]), _plain(row["most"])
        if not name:
            self.note(path, n, "The row has no Finding.")
        elif name not in CHECKS and name not in issues.CLASSES:
            text = "is not a finding class of the trace or an issue class of the evaluation"
            self.note(path, n, f"{json_text(name)} {text}.")
        elif name in self.limits:
            self.note(path, n, f"The finding {name} has a limit in an earlier row.")
        elif not NUMBER.fullmatch(most):
            self.note(path, n, f"The Most of the row is not a whole number from 0 to {MOST}.")
        else:
            self.limits[name] = int(most)


def _limited(name: Any) -> bool:
    """True if a class can have a limit: a check of the trace or an issue class (section 9.3)."""
    return name in CHECKS or name in issues.CLASSES


def _plain(cell: str) -> str:
    return cell.replace("`", "").strip()


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def limits_of(manifest: dict[str, Any]) -> tuple[dict[str, int], list[str]]:
    """The limits of the manifest key `verdict`, and a problem for each part of the app spec
    that is not a limit. A manifest with no key, from a test before the key, has no limits. A
    key that is not valid gives no limits and one problem, so the verdict fails."""
    if "verdict" not in manifest:
        return {}, []
    data = manifest["verdict"]
    limits = data.get("limits") if isinstance(data, dict) else None
    unread = data.get("unread") if isinstance(data, dict) else None
    ok = (
        isinstance(limits, dict)
        and all(_limited(k) and _is_count(v) and v <= MOST for k, v in limits.items())
        and isinstance(unread, list)
        and all(
            isinstance(r, dict)
            and isinstance(r.get("file"), str)
            and isinstance(r.get("problem"), str)
            and _is_count(r.get("line"))
            for r in unread
        )
    )
    if not ok:
        return {}, ["The key verdict of manifest.json is not valid."]
    assert isinstance(limits, dict) and isinstance(unread, list)
    problems = [f"{r['file']} line {r['line']}: {r['problem']}" for r in unread]
    return dict(limits), problems


def _counts(data: bytes | None) -> tuple[dict[str, int | None], str | None]:
    """The count of each finding class of the bytes of findings.json, or None if the file does
    not exist, and the problem if the file is not valid. A class with no valid count, for
    example a class that a later trace added, is None."""
    unknown: dict[str, int | None] = dict.fromkeys(CHECKS)
    if data is None:
        return unknown, "findings.json is missing."
    try:
        report = loads(data.decode("utf-8"))
    except ValueError:
        return unknown, "findings.json is not valid JSON."
    counts = report.get("counts") if isinstance(report, dict) else None
    if not isinstance(counts, dict):
        return unknown, "findings.json has no counts object."
    return {c: counts[c] if _is_count(counts.get(c)) else None for c in CHECKS}, None


def _key_problems(
    data: bytes | None, check: str = "answer_key_missing", start: str = KEY_UNUSABLE
) -> list[str]:
    """The reason of each `check` finding of the bytes of findings.json for a key or a scope
    that the check cannot use: its detail starts with `start` (SPEC.md sections 7.17 and 8.6).
    Such a finding fails the verdict with any limits, so a test that declares a key or a scope
    cannot pass with no check."""
    try:
        report = loads((data or b"").decode("utf-8"))
    except ValueError:
        return []
    found = report.get("findings") if isinstance(report, dict) else None
    out: list[str] = []
    for f in found if isinstance(found, list) else []:
        # A finding that is not an object is a problem of the counts, not of the key.
        if not isinstance(f, dict):
            continue
        detail = f.get("detail")
        if f.get("check") == check and isinstance(detail, str) and detail.startswith(start):
            out.append(one_line(detail))
    return out


# The problem of a new test with a thing at the path of the adjudications.
PLANTED = (
    f"{ADJUDICATIONS} is in the test folder at the end of the test. Only nookku adjudicate "
    "writes it."
)
PLANTED_EVALUATION = (
    f"{EVALUATION} is in the test folder at the end of the test. Only nookku evaluation writes it."
)
MISSING_EVALUATION = f"{EVALUATION} is missing."
UNREAD_EVALUATION = f"{EVALUATION} is not a file that the verdict can read."


def _person_file(path: Path, new: bool) -> tuple[bytes | None, bool, bool]:
    """The bytes of a file that only a person command writes after the seal, for example
    adjudications.jsonl, and whether it cannot be read and whether it is planted. At the end of
    a test (`new`), the verdict reads no such file, and a thing at the path is planted."""
    there = path.is_symlink() or path.exists()
    if new or not there:
        return None, False, new and there
    try:
        if path.is_symlink() or not path.is_file():
            raise OSError
        return path.read_bytes(), False, False
    except OSError:
        return None, True, False


def build(folder: Path, new: bool = False) -> dict[str, Any]:
    """Write verdict.json in a test folder from the manifest and findings.json, and return it.

    The verdict is `fail` if a class has more findings than its limit, if a part of a `Verdict`
    section is not a limit, or if a record that the verdict needs is not valid.

    `new` is True at the end of a test. Only `nookku adjudicate` writes adjudications.jsonl,
    after the seal, so a new test has no adjudication (SPEC.md section 7.17). The verdict of a
    new test reads no row, and a thing at the path is a problem."""
    problems: list[str] = []
    try:
        manifest = read_manifest(folder)
    except RecordError as e:
        manifest = {}
        problems.append(str(e))
    try:
        findings: bytes | None = (folder / FINDINGS).read_bytes()
    except OSError:
        findings = None
    decided, unread, planted = _person_file(folder / ADJUDICATIONS, new)
    if unread:
        # Each mismatch stays open, and the problem fails the verdict.
        decided = b""
    rows, rows_unread, rows_planted = _person_file(folder / EVALUATION, new)
    report = compute(folder.name, manifest, problems, findings, decided, rows)
    if unread:
        report["problems"].append(f"{ADJUDICATIONS} is not a file that the verdict can read.")
        report["verdict"] = FAIL
    if rows_unread:
        # The file exists, so the problem replaces the problem of a missing file.
        report["problems"] = [p for p in report["problems"] if p != MISSING_EVALUATION]
        report["problems"].append(UNREAD_EVALUATION)
        report["verdict"] = FAIL
    if planted:
        report["problems"].append(PLANTED)
        report["verdict"] = FAIL
    if rows_planted:
        report["problems"].append(PLANTED_EVALUATION)
        report["verdict"] = FAIL
    (folder / FILE).write_text(file_text(report), encoding="utf-8")
    return report


def file_text(report: dict[str, Any]) -> str:
    """The text of verdict.json for a verdict."""
    return json_text(report, indent=1) + "\n"


def compute(
    name: str,
    manifest: dict[str, Any],
    problems: list[str],
    findings: bytes | None,
    adjudications: bytes | None = None,
    evaluation: bytes | None = None,
) -> dict[str, Any]:
    """The verdict of a test from its manifest, the problems of the read of the manifest, the
    bytes of findings.json, adjudications.jsonl and evaluation.json, or None for a test folder
    with no such file. `name` is the name of the test folder.

    The verdict reads evaluation.json only for an issue class with a limit. Thus with no such
    limit, a model judgment never fails the verdict (CONSTITUTION.md, "Verdicts")."""
    problems = list(problems)
    if gate_trust.STDIO_ERROR in manifest:
        reason = manifest[gate_trust.STDIO_ERROR]
        problems.append(
            reason if isinstance(reason, str) and reason else "The stdio MCP record is invalid."
        )
    limits, unread = limits_of(manifest)
    problems += unread
    counts, problem = _counts(findings)
    if entry_exit.known(manifest) is None:
        # Nookku does not know how the entry ended, so no limit can pass (SPEC.md 7.14).
        counts[entry_exit.CHECK] = None
    if problem is not None:
        problems.append(problem)
    if manifest.get("answer_key") is not None:
        problems += _key_problems(findings)
    problems += _key_problems(findings, "citation_out_of_scope", SCOPE_UNUSABLE)
    problems += _key_problems(findings, retrieval.CHECK, retrieval.UNUSABLE)
    app_only = None
    by_app = trace_keys(manifest)["citation_evidence"] == "app"
    if by_app:
        # A pass can come from a statement of the app, so the verdict gives the count.
        app_only = _app_only(findings)
        if app_only is None:
            problems.append(NO_CITATIONS)
    counted = dict(counts)
    tally = None
    if adjudications is not None:
        # A mismatch that a person accepted does not count against the limit (SPEC.md 7.17).
        tally, unused = answer_key.tally(counts[MISMATCH], adjudications, _report(findings))
        problems += unused
        counted[MISMATCH] = tally["counted"]
    classes = []
    for check in CHECKS:
        count, after = counts[check], counted[check]
        most = limits.get(check)
        ok = most is None or (after is not None and after <= most)
        classes.append({"check": check, "count": count, "most": most, "verdict": _word(ok)})
    kinds = [c for c in issues.CLASSES if c in limits]
    rows: list[dict[str, Any]] = []
    if kinds:
        found, problem = issues.counts(evaluation)
        if problem is not None:
            problems.append(problem)
        for kind in kinds:
            got = None if found is None else found[kind]
            count = None if got is None else got["model"] + got["human"]
            most = limits[kind]
            rows.append(
                {
                    "class": kind,
                    "model": None if got is None else got["model"],
                    "human": None if got is None else got["human"],
                    "count": count,
                    "most": most,
                    "verdict": _word(count is not None and count <= most),
                }
            )
    passed = (
        not problems
        and all(c["verdict"] == PASS for c in classes)
        and all(r["verdict"] == PASS for r in rows)
    )
    test = manifest.get("test")
    report = {
        "v": VERSION,
        "test": test if isinstance(test, str) else name,
        "verdict": _word(passed),
        "limits": {c: limits[c] for c in (*CHECKS, *kinds) if c in limits},
        "classes": classes,
        "problems": problems,
    }
    if by_app:
        # Only a test with the citation evidence of the app has the key (SPEC.md section 8.6).
        report[CITATION_EVIDENCE] = {"app_only": app_only}
    if tally is not None:
        # Only a test with adjudications has the key.
        report["adjudications"] = tally
    if kinds:
        # Only a test with a limit of an issue class has the key.
        report["issues"] = rows
    return report


def _app_only(findings: bytes | None) -> int | None:
    """The count of the locators that only a tool span of the app resolved, from the list
    `citations` of findings.json (SPEC.md section 8.6, "Citation evidence"). None if the list
    is not valid."""
    report = _report(findings)
    rows = report.get("citations") if isinstance(report, dict) else None
    if not isinstance(rows, list):
        return None
    kinds = [r.get("evidence", "") if isinstance(r, dict) else "" for r in rows]
    if not all(k is None or (isinstance(k, str) and k in ("record", "app")) for k in kinds):
        return None
    return kinds.count("app")


def _report(findings: bytes | None) -> Any:
    try:
        return loads((findings or b"").decode("utf-8"))
    except ValueError:
        return None


def _word(ok: bool) -> str:
    return PASS if ok else FAIL


def load(folder: Path) -> dict[str, Any] | None:
    """The verdict.json of a test folder, or None if it is missing or not valid."""
    try:
        report = loads((folder / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ok = (
        isinstance(report, dict)
        and report.get("verdict") in (PASS, FAIL)
        and isinstance(report.get("classes"), list)
        and isinstance(report.get("problems"), list)
    )
    return report if ok else None


def checked(folder: Path, base: Path | None = None) -> tuple[dict[str, Any] | None, str | None]:
    """The verdict of a test folder that a process can use for an exit code, or None and the
    reason (SPEC.md section 7.14). Another user can write the tests folder, so the process does
    not trust verdict.json as it is. It reads manifest.json, findings.json and verdict.json one
    time each, and uses the verdict only if:

    - the seal of the folder is intact, and its copy outside the folder is the same;
    - the SHA-256 of each of the 3 files is the SHA-256 in the copy of the seal, and also of
      adjudications.jsonl and evaluation.json if the copy of the seal covers them;
    - the verdict that it computes again from these bytes is verdict.json.
    """
    result = seal.verify(folder, base)
    if not result["intact"] or result["copy"] != "same":
        return None, f"The seal is not intact with a copy. {seal.summary(result)}"
    files = seal.copy_files(folder.name, base)
    data: dict[str, bytes] = {}
    for name in (MANIFEST, FINDINGS, FILE):
        if files is None or name not in files:
            return None, f"The copy of the seal does not cover {name}."
        try:
            data[name] = (folder / name).read_bytes()
        except OSError:
            return None, f"{name} cannot be read."
        if seal.sha256_of(data[name]) != files[name]:
            return None, f"{name} is not the file of the seal."
    try:
        manifest = loads(data[MANIFEST].decode("utf-8"))
        stored = loads(data[FILE].decode("utf-8"))
    except ValueError:
        return None, f"{MANIFEST} or {FILE} is not valid JSON."
    if not isinstance(manifest, dict):
        return None, f"{MANIFEST} is not a JSON object."
    decided: bytes | None = None
    if files is not None and ADJUDICATIONS in files:
        # The seal covers the adjudications of a person (SPEC.md section 7.17).
        try:
            decided = (folder / ADJUDICATIONS).read_bytes()
        except OSError:
            return None, f"{ADJUDICATIONS} cannot be read."
        if seal.sha256_of(decided) != files[ADJUDICATIONS]:
            return None, f"{ADJUDICATIONS} is not the file of the seal."
    rows: bytes | None = None
    if files is not None and EVALUATION in files:
        # The seal covers the issue rows of the evaluation (SPEC.md section 9.4).
        try:
            rows = (folder / EVALUATION).read_bytes()
        except OSError:
            return None, f"{EVALUATION} cannot be read."
        if seal.sha256_of(rows) != files[EVALUATION]:
            return None, f"{EVALUATION} is not the file of the seal."
    report = compute(folder.name, manifest, [], data[FINDINGS], decided, rows)
    if stored != report:
        return None, f"{FILE} is not the verdict of {MANIFEST} and {FINDINGS}."
    return report, None


def summary(report: dict[str, Any] | None) -> str:
    """One line for the CLI: the verdict and each reason of a fail."""
    if report is None:
        return f"Verdict: fail. The test folder has no valid {FILE}."
    decided = _decided(report.get("adjudications"))
    by_app = _by_app(report.get(CITATION_EVIDENCE))
    if report["verdict"] == PASS:
        count = len(report.get("limits") or {})
        return f"Verdict: pass ({count} {'limit' if count == 1 else 'limits'}).{by_app}{decided}"
    tally = report.get("adjudications")
    reasons = []
    for c in report["classes"]:
        if not isinstance(c, dict) or c.get("verdict") != FAIL:
            continue
        # With adjudications, the limit of the mismatches uses the count after them.
        number: Any = c["count"]
        if isinstance(tally, dict) and c.get("check") == MISMATCH:
            number = tally.get("counted")
        text = "no valid count" if number is None else number
        reasons.append(f"{c['check']}: {text}, the limit is {c['most']}")
    for r in report.get("issues") or []:
        if isinstance(r, dict) and r.get("verdict") == FAIL:
            text = "no valid count" if r["count"] is None else r["count"]
            reasons.append(f"{r['class']}: {text} issue rows, the limit is {r['most']}")
    reasons += [str(p) for p in report["problems"]]
    # A part of the app spec can hold any text, so each reason shows on one line.
    reason = "; ".join(one_line(r).rstrip(".") for r in reasons)
    return f"Verdict: fail. {reason}.{by_app}{decided}"


def _by_app(evidence: Any) -> str:
    """The sentence of the verdict line for a test with locators that only a tool span of the
    app resolved (SPEC.md section 7.14). Empty for a count of 0 or no count."""
    count = evidence.get("app_only") if isinstance(evidence, dict) else None
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        return ""
    what = "1 locator has" if count == 1 else f"{count} locators have"
    return f" Citation evidence: {what} only app evidence."


def _decided(tally: Any) -> str:
    """The sentence of the verdict line for a test with adjudications: the count of mismatches
    before and after the adjudications, and the count of each outcome."""
    if not isinstance(tally, dict):
        return ""

    def n(key: str) -> str:
        return "no valid count" if tally.get(key) is None else str(tally[key])

    parts = ", ".join(f"{n(o)} {o}" for o in answer_key.OUTCOMES)
    return (
        f" Adjudications: {n('mismatches')} answer_key_mismatch before, {n('counted')} after "
        f"({n('open')} open, {parts})."
    )


def shown(report: dict[str, Any] | None, gate: bool) -> bool:
    """True if the CLI shows the verdict line: with `--verdict`, or if the verdict uses a limit,
    has adjudications or is not `pass`. A test with no limits and no adjudications that passes
    keeps the output of Nookku 0.5.6."""
    if gate or report is None or report["verdict"] != PASS:
        return True
    return bool(report.get("limits")) or "adjudications" in report
