"""The gate file of a gate run: its tests and its proof files (SPEC.md section 7.15).

`parse` gives the declared tests and `parse_proofs` gives the declared proof files. Each one
refuses a gate file that breaks a rule, so that no test runs.
"""

from __future__ import annotations

import math
import os
from typing import Any

from nookku import answer_key, state, verdict
from nookku.record import json_text, loads
from nookku.trace import CHECKS

VERSION = 1
MAX_TESTS = 200
MAX_PROOFS = 200
# The most groups and the most total limits of a gate file. These are chosen values (#757).
MAX_GROUPS = 200
MAX_TOTALS = 200
# The most fault variants of a gate file, and the most seconds of one (#859). These are chosen.
MAX_VARIANTS = 200
MAX_SECONDS = 86400
SUBJECT_MAX = 512
TOP_KEYS = {
    "v",
    "tests",
    "proofs",
    "groups",
    "totals",
    "cases",
    "variants",
    "entry_trust",
    "access",
}
VARIANT_KEYS = {"name", "entry", "expect", "timeout_seconds", "tests"}
LINK_KEYS = {"test", "question", "check", "turn"}
# The checks that a link can name. The gate limit of such a check must be 0 (SPEC.md 7.15).
LINK_CHECKS = (verdict.MISMATCH,)
# The most required cases of a gate file and the most links of one (#857). These are chosen.
MAX_CASES = 1000
MAX_CASE_LINKS = 50
MAX_CASE_TEXT = 1000
CASES_KEYS = {"list", "previous", "removed"}
CASE_KEYS = {"id", "text", "source", "checks", "must_pass"}
RETRIEVAL_CHECK = "retrieval_miss"
APPROVAL_CHECK = "action_without_approval"
CASE_CHECKS = (verdict.MISMATCH, RETRIEVAL_CHECK, APPROVAL_CHECK)
APPROVAL_KEYS = {"action", "source"}
TOTAL_KEYS = {"check", "most", "group"}
# The most keys in the field path of a bound. This is a chosen value.
MAX_FIELD = 32
PROOF_KEYS = {"path", "max_age", "bound"}
KEYS = {"name", "script", "entry", "limits", "persona", "replay", "answers"}
# The keys of the answer key of a test (#806), and the name of its copy in inputs/<test name>/.
ANSWERS_KEYS = {"file", "match", "field", "tolerance"}
ANSWERS_COPY = "answers.json"
# The keys of the replay check of a test. `recorded` is optional (#758).
REPLAY_KEYS = {"base", "changed", "recorded"}
# The declared files of a test, and their names in inputs/<test name>/. The script name gets
# the extension of its form, as the copy in the test folder (SPEC.md section 7.10).
FILE_KEYS = ("script", "persona")
# Nookku 0.6.2 and older accepted the test key answer_key (#617). The app spec declares the
# answer key (SPEC.md section 7.17), so the refusal names its section.
REMOVED_ANSWER_KEY = (
    "has the key answer_key, which this version does not know. Declare the answer key in the "
    "Answer key section of the app spec (SPEC.md section 7.17)."
)


class GateError(ValueError):
    """A gate file or a subject that breaks a rule. No test runs."""


def subject_problem(subject: str) -> str | None:
    """Why the subject is not valid, or None. It is an opaque string from the caller."""
    if not 1 <= len(subject) <= SUBJECT_MAX:
        return f"the subject must have 1 to {SUBJECT_MAX} characters"
    if any(ord(c) < 32 or ord(c) == 127 for c in subject):
        return "the subject must have no control character"
    return None


def no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise GateError(f"the key {json_text(key)} occurs 2 times in one object")
        out[key] = value
    return out


def _path(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value or "\0" in value:
        raise GateError(f"{where} must be a path that is not empty")
    if os.path.isabs(value):
        raise GateError(f"{where} must be a path relative to the folder of the gate file")
    return value


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= verdict.MOST


def read_top(data: bytes) -> dict[str, Any]:
    """The top object of the bytes of a gate file. Raise GateError."""
    try:
        top = loads(data.decode("utf-8"), object_pairs_hook=no_duplicates)
    except UnicodeDecodeError as e:
        raise GateError(f"the gate file is not UTF-8: {e}") from None
    except GateError:
        raise
    except ValueError as e:
        raise GateError(f"the gate file is not JSON: {e}") from None
    if not isinstance(top, dict) or not {"v", "tests"} <= set(top) <= TOP_KEYS:
        raise GateError(
            'the gate file must be an object with the keys "v" and "tests", and optional "proofs", '
            '"groups", "totals", "cases", "variants", "entry_trust" and "access"'
        )
    if type(top["v"]) is not int or top["v"] != VERSION:
        raise GateError(f"the gate file version must be {VERSION}")
    if "entry_trust" in top and top["entry_trust"] != "untrusted":
        raise GateError('the gate file key "entry_trust" must be "untrusted"')
    return top


def parse(data: bytes) -> list[dict[str, Any]]:
    """The declared tests of the bytes of a gate file, in order. Raise GateError."""
    top = read_top(data)
    parse_proofs(data)
    tests = top["tests"]
    if not isinstance(tests, list) or not 1 <= len(tests) <= MAX_TESTS:
        raise GateError(f'"tests" must be a list of 1 to {MAX_TESTS} tests')
    names: set[str] = set()
    out = []
    for n, test in enumerate(tests, 1):
        where = f"test {n}"
        if not isinstance(test, dict):
            raise GateError(f"{where} must be an object")
        if "answer_key" in test:
            raise GateError(f"{where} {REMOVED_ANSWER_KEY}")
        unknown = sorted(set(test) - KEYS)
        if unknown:
            raise GateError(f"{where} has a key that this version does not know: {unknown[0]}")
        name = test.get("name")
        if not isinstance(name, str) or not state.is_test_id(name):
            raise GateError(f"{where}: the name must have the form of a test id")
        # The name is a folder name in inputs/, so a name that differs from an earlier name only
        # in case is the same folder on a file system that ignores case.
        if name.casefold() in names:
            raise GateError(f"{where}: the name {name} occurs in an earlier test")
        names.add(name.casefold())
        if "script" not in test:
            raise GateError(f"{where} has no script")
        row: dict[str, Any] = {"name": name, "entry": None, "limits": {}}
        for key in FILE_KEYS:
            row[key] = _path(test[key], f"{where}: {key}") if key in test else None
        if "entry" in test:
            if not isinstance(test["entry"], str) or not test["entry"]:
                raise GateError(f"{where}: the entry must be the name of an entry")
            row["entry"] = test["entry"]
        limits = test.get("limits", {})
        if not isinstance(limits, dict):
            raise GateError(f"{where}: limits must be an object")
        for check, most in limits.items():
            if check not in CHECKS:
                raise GateError(f"{where}: {json_text(check)} is not a check of the trace")
            if not _is_count(most):
                raise GateError(f"{where}: the limit of {check} is not a whole number")
        row["limits"] = dict(limits)
        row["replay"] = _replay(test["replay"], where) if "replay" in test else None
        row["answers"] = _answers(test["answers"], where) if "answers" in test else None
        out.append(row)
    _totals(top, [row["name"] for row in out])
    _cases(top, out)
    _variants(top, out)
    return out


def parse_variants(data: bytes) -> list[dict[str, Any]]:
    """The declared fault variants of the bytes of a gate file, in order (SPEC.md section 7.15,
    #859): name, entry, expect (a link), timeout_seconds and tests, the names of its part in the
    order of the gate file. Raise GateError."""
    return _variants(read_top(data), parse(data))


def _variants(top: dict[str, Any], tests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if "variants" not in top:
        return []
    variants = top["variants"]
    if not isinstance(variants, list) or not 1 <= len(variants) <= MAX_VARIANTS:
        raise GateError(f'"variants" must be a list of 1 to {MAX_VARIANTS} fault variants')
    if "entry_trust" in top:
        raise GateError('a gate file with "variants" cannot have "entry_trust"')
    out: list[dict[str, Any]] = []
    for n, value in enumerate(variants, 1):
        where = f"variant {n}"
        if not isinstance(value, dict) or not VARIANT_KEYS - {"tests"} <= set(value) <= (
            VARIANT_KEYS
        ):
            raise GateError(
                f'{where} must be an object with the keys "name", "entry", "expect" and '
                '"timeout_seconds", and optional "tests"'
            )
        name, entry, seconds = value["name"], value["entry"], value["timeout_seconds"]
        if not isinstance(name, str) or not state.is_test_id(name):
            raise GateError(f"{where}: the name must have the form of a test id")
        if any(name.casefold() == v["name"].casefold() for v in out):
            raise GateError(f"{where}: the name {name} occurs in an earlier variant")
        if not isinstance(entry, str) or not entry:
            raise GateError(f"{where}: the entry must be the name of an entry")
        if not _is_count(seconds) or not 1 <= seconds <= MAX_SECONDS:
            raise GateError(
                f"{where}: timeout_seconds must be a whole number from 1 to {MAX_SECONDS}"
            )
        part = _part(value, tests, where)
        link = parse_link(value["expect"], part, f"{where}: expect")
        out.append(
            {
                "name": name,
                "entry": entry,
                "expect": link,
                "timeout_seconds": seconds,
                "tests": [test["name"] for test in part],
            }
        )
    return out


def _part(value: dict[str, Any], tests: list[dict[str, Any]], where: str) -> list[dict[str, Any]]:
    """The tests that a variant runs, in the order of the gate file."""
    part = tests
    if "tests" in value:
        names, known = value["tests"], [test["name"] for test in tests]
        if not isinstance(names, list) or not names:
            raise GateError(f"{where}: tests must be a list of 1 or more test names")
        for name in names:
            if not isinstance(name, str) or name not in known:
                raise GateError(f"{where}: {json_text(name)} is not the name of a test")
        if len(set(names)) != len(names):
            raise GateError(f"{where}: tests names one test 2 times")
        part = [test for test in tests if test["name"] in names]
    for test in part:
        if test["replay"] is not None:
            raise GateError(f"{where}: the test {test['name']} has replay")
        if test["entry"] != part[0]["entry"]:
            raise GateError(f"{where}: its tests do not have the same entry")
    return part


def parse_link(value: Any, tests: list[dict[str, Any]], where: str) -> dict[str, Any]:
    """A link to one checked answer of one of `tests`: test, question, check and turn or None."""
    if not isinstance(value, dict) or not LINK_KEYS - {"turn"} <= set(value) <= LINK_KEYS:
        raise GateError(
            f'{where} must be an object with the keys "test", "question" and "check", and '
            'optional "turn"'
        )
    name, question, check, turn = (value.get(k) for k in ("test", "question", "check", "turn"))
    test = next((t for t in tests if t["name"] == name), None)
    if test is None:
        raise GateError(f"{where}: {json_text(name)} is not a test of the variant")
    if not isinstance(question, str) or not question:
        raise GateError(f"{where}: the question must be a message of the script")
    if not isinstance(check, str) or check not in LINK_CHECKS:
        raise GateError(f"{where}: the check must be {' or '.join(LINK_CHECKS)}")
    if "turn" in value and not (_is_count(turn) and turn):
        raise GateError(f"{where}: the turn must be a whole number from 1")
    if test["answers"] is None or test["limits"].get(check) != 0:
        raise GateError(f"{where}: the test {name} must have answers and the limit 0 of {check}")
    return {"test": name, "question": question, "check": check, "turn": turn}


def parse_cases(data: bytes) -> dict[str, Any] | None:
    """The required cases of the bytes of a gate file (SPEC.md section 7.15, #857), or None for
    a file with no list: `list`, `previous` (a path or None) and `removed` (the reason of each
    removed id). Raise GateError."""
    return _cases(read_top(data), parse(data))


def _case_text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_CASE_TEXT:
        raise GateError(f"{where} must be a string of 1 to {MAX_CASE_TEXT} characters")
    if any(ord(c) < 32 for c in value):
        raise GateError(f"{where} must be one line")
    return value


def _case_link(value: Any, names: list[str], where: str) -> dict[str, Any]:
    """A link of a case. Its test can be absent from the gate file: the case is then uncovered."""
    keys = {"test", "question", "check"}
    if isinstance(value, dict) and value.get("check") == APPROVAL_CHECK:
        keys |= APPROVAL_KEYS
    if not isinstance(value, dict) or not keys <= set(value) <= keys | {"turn"}:
        raise GateError(
            f'{where} must be an object with the keys "test", "question" and "check", and '
            f'optional "turn". A link of {APPROVAL_CHECK} also has "action" and "source"'
        )
    if value["check"] not in CASE_CHECKS:
        raise GateError(f"{where}: the check must be one of {', '.join(CASE_CHECKS)}")
    for key in sorted(keys - {"check"}):
        if not isinstance(value[key], str) or not value[key]:
            raise GateError(f"{where}: {key} must be a string that is not empty")
    turn = value.get("turn")
    if "turn" in value and not (_is_count(turn) and turn):
        raise GateError(f"{where}: the turn must be a whole number from 1")
    name = value["test"]
    if name not in names and name.casefold() in {n.casefold() for n in names}:
        raise GateError(f"{where}: the test {json_text(name)} has another case in the gate file")
    return {**{key: value[key] for key in sorted(keys)}, "turn": turn}


def _cases(top: dict[str, Any], tests: list[dict[str, Any]]) -> dict[str, Any] | None:
    if "cases" not in top:
        return None
    cases = top["cases"]
    if not isinstance(cases, dict) or not {"list"} <= set(cases) <= CASES_KEYS:
        raise GateError(
            '"cases" must be an object with the key "list", and optional "previous" and "removed"'
        )
    if not isinstance(cases["list"], list) or len(cases["list"]) > MAX_CASES:
        raise GateError(f"the list of cases must have 0 to {MAX_CASES} cases")
    names = [test["name"] for test in tests]
    out: list[dict[str, Any]] = []
    for n, case in enumerate(cases["list"], 1):
        where = f"case {n}"
        if not isinstance(case, dict) or not CASE_KEYS - {"must_pass"} <= set(case) <= CASE_KEYS:
            raise GateError(
                f'{where} must be an object with the keys "id", "text", "source" and "checks", '
                'and optional "must_pass"'
            )
        name, links, must = case["id"], case["checks"], case.get("must_pass", False)
        if not isinstance(name, str) or not state.is_test_id(name):
            raise GateError(f"{where}: the id must have the form of a test id")
        if any(name.casefold() == c["id"].casefold() for c in out):
            raise GateError(f"{where}: the id {name} occurs in an earlier case")
        if not isinstance(must, bool):
            raise GateError(f"{where}: must_pass must be true or false")
        if not isinstance(links, list) or len(links) > MAX_CASE_LINKS:
            raise GateError(f"{where}: checks must be a list of 0 to {MAX_CASE_LINKS} links")
        checks = [_case_link(v, names, f"{where}: link {i}") for i, v in enumerate(links, 1)]
        out.append(
            {
                "id": name,
                "text": _case_text(case["text"], f"{where}: text"),
                "source": _case_text(case["source"], f"{where}: source"),
                "checks": checks,
                "must_pass": must,
            }
        )
    previous = None
    if "previous" in cases:
        previous = _path(cases["previous"], "the earlier gate file of the cases")
    return {"list": out, "previous": previous, "removed": _removed(cases, out)}


def _removed(cases: dict[str, Any], kept: list[dict[str, Any]]) -> dict[str, str]:
    rows = cases.get("removed", [])
    if "removed" in cases and "previous" not in cases:
        raise GateError('the key "removed" of the cases needs the key "previous"')
    if not isinstance(rows, list):
        raise GateError('"removed" of the cases must be a list')
    out: dict[str, str] = {}
    for n, row in enumerate(rows, 1):
        where = f"removed case {n}"
        if not isinstance(row, dict) or set(row) != {"id", "reason"}:
            raise GateError(f'{where} must be an object with the keys "id" and "reason"')
        name = row["id"]
        if not isinstance(name, str) or name in out or any(c["id"] == name for c in kept):
            raise GateError(f"{where}: the id must be the id of 1 case that the list does not have")
        out[name] = _case_text(row["reason"], f"{where}: reason")
    return out


def parse_totals(data: bytes) -> list[dict[str, Any]]:
    """The declared total limits of the bytes of a gate file, in order: the check, the name of
    the group or None for all the tests, the most findings, and the names of the tests of the
    total, in the order of the gate file (SPEC.md section 7.15, #757). Raise GateError."""
    return _totals(read_top(data), [test["name"] for test in parse(data)])


def _groups(top: dict[str, Any], names: list[str]) -> dict[str, list[str]]:
    """The declared groups of a gate file: for each group, the names of its tests in the order
    of the gate file."""
    groups = top.get("groups", {})
    if not isinstance(groups, dict) or len(groups) > MAX_GROUPS:
        raise GateError(f'"groups" must be an object with 0 to {MAX_GROUPS} groups')
    out: dict[str, list[str]] = {}
    for group, tests in groups.items():
        where = f"group {json_text(group)}"
        if not state.is_test_id(group):
            raise GateError(f"{where}: the name of a group must have the form of a test id")
        if not isinstance(tests, list) or not tests:
            raise GateError(f"{where} must be a list of 1 or more test names")
        for name in tests:
            if not isinstance(name, str) or name not in names:
                raise GateError(f"{where}: {json_text(name)} is not the name of a test")
        if len(set(tests)) != len(tests):
            raise GateError(f"{where} names one test 2 times")
        out[group] = [name for name in names if name in tests]
    return out


def _totals(top: dict[str, Any], names: list[str]) -> list[dict[str, Any]]:
    groups = _groups(top, names)
    totals = top.get("totals", [])
    if not isinstance(totals, list) or len(totals) > MAX_TOTALS:
        raise GateError(f'"totals" must be a list of 0 to {MAX_TOTALS} total limits')
    out: list[dict[str, Any]] = []
    for n, total in enumerate(totals, 1):
        where = f"total limit {n}"
        if not isinstance(total, dict) or not {"check", "most"} <= set(total) <= TOTAL_KEYS:
            raise GateError(
                f'{where} must be an object with the keys "check" and "most", and optional "group"'
            )
        check, most, group = total["check"], total["most"], total.get("group")
        if not isinstance(check, str) or check not in CHECKS:
            raise GateError(f"{where}: {json_text(check)} is not a check of the trace")
        if not _is_count(most):
            raise GateError(f"{where}: most is not a whole number")
        if "group" in total and (not isinstance(group, str) or group not in groups):
            raise GateError(f"{where}: {json_text(group)} is not the name of a group")
        if any(t["check"] == check and t["group"] == group for t in out):
            raise GateError(f"{where}: an earlier total limit has this check and this group")
        tests = list(names) if group is None else groups[group]
        out.append({"check": check, "group": group, "most": most, "tests": tests})
    return out


def parse_proofs(data: bytes) -> list[dict[str, Any]]:
    """The declared proof files of the bytes of a gate file, in order: the path, the most age
    in seconds, and the bound (the field path and its most value) or None. Raise GateError."""
    proofs = read_top(data).get("proofs", [])
    if not isinstance(proofs, list) or len(proofs) > MAX_PROOFS:
        raise GateError(f'"proofs" must be a list of 0 to {MAX_PROOFS} proof files')
    out: list[dict[str, Any]] = []
    for n, proof in enumerate(proofs, 1):
        where = f"proof file {n}"
        if not isinstance(proof, dict) or not {"path", "max_age"} <= set(proof) <= PROOF_KEYS:
            raise GateError(
                f'{where} must be an object with the keys "path" and "max_age", and optional '
                '"bound"'
            )
        path = _path(proof["path"], f"{where}: path")
        if any(p["path"] == path for p in out):
            raise GateError(f"{where}: the path {path} occurs in an earlier proof file")
        age = proof["max_age"]
        if not _is_count(age) or age < 1:
            raise GateError(f"{where}: max_age must be a whole number of seconds from 1")
        out.append({"path": path, "max_age": age, "bound": _bound(proof.get("bound"), where)})
    return out


def _bound(value: Any, where: str) -> dict[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"field", "most"}:
        raise GateError(f'{where}: bound must be an object with only the keys "field" and "most"')
    field = value["field"]
    if (
        not isinstance(field, list)
        or not 1 <= len(field) <= MAX_FIELD
        or not all(isinstance(k, str) for k in field)
    ):
        raise GateError(f"{where}: the bound field must be a list of 1 to {MAX_FIELD} keys")
    if not is_number(value["most"]):
        raise GateError(f"{where}: the bound most must be a number")
    return {"field": list(field), "most": value["most"]}


def is_number(value: Any) -> bool:
    # A JSON integer can be too large for a float, so only a float gets the finite check.
    if isinstance(value, float):
        return math.isfinite(value)
    return isinstance(value, int) and not isinstance(value, bool)


def _replay(value: Any, where: str) -> dict[str, Any]:
    """The replay check of a test: the id of the base test, the most changed turns, and if the
    test runs with the recorded backends of the base test (SPEC.md section 7.15)."""
    if not isinstance(value, dict) or not {"base", "changed"} <= set(value) <= REPLAY_KEYS:
        raise GateError(
            f'{where}: replay must be an object with the keys "base" and "changed", and optional '
            '"recorded"'
        )
    if not isinstance(value["base"], str) or not state.is_test_id(value["base"]):
        raise GateError(f"{where}: the replay base must be a test id")
    if not _is_count(value["changed"]):
        raise GateError(f"{where}: the replay changed must be a whole number")
    recorded = value.get("recorded", False)
    if not isinstance(recorded, bool):
        raise GateError(f"{where}: the replay recorded must be true or false")
    return {"base": value["base"], "changed": value["changed"], "recorded": recorded}


def _answers(value: Any, where: str) -> dict[str, Any]:
    """The answer key of a test: the path of the key file and its rule, as the manifest key
    `answer_key` gives the rule (SPEC.md section 7.15, "The answer key of a test")."""
    if not isinstance(value, dict) or not {"file", "match"} <= set(value) <= ANSWERS_KEYS:
        raise GateError(
            f'{where}: answers must be an object with the keys "file" and "match", and optional '
            '"field" and "tolerance"'
        )
    file = _path(value["file"], f"{where}: answers: file")
    match, tolerance, field = value["match"], value.get("tolerance"), value.get("field", "")
    problem = answer_key.rule_problem(match, tolerance, field)
    if problem is None and "tolerance" in value and tolerance is None:
        problem = "the tolerance must be a string such as 0.5"
    if problem is None and "field" in value and not field:
        problem = "the field must be a dot path such as count"
    if problem is not None:
        raise GateError(f"{where}: answers: {problem}")
    return {"file": file, "field": field, "match": match, "tolerance": tolerance}
