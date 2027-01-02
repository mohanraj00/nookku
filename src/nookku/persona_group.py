"""A group of persona tests and its report (SPEC.md section 7.24, #847).

`run` runs each persona file of a group file with its number of repeats, keeps each run as a
normal sealed test, and writes one folder: the inputs, the ledger (run.json), the report
(result.json) and a seal. `verify` computes the report again from the sealed bytes. A simulated
user is a model, so the report has no `pass` and no `fail`, and a gate and a release record do
not take it.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Callable
from pathlib import Path
from typing import Any

from nookku import bridge, discovery, gate, persona_proof, seal, simulated_user, state
from nookku.gate_file import GateError, no_duplicates
from nookku.persona_proof import ENTRY_FAILURE, INCONCLUSIVE, PROVED, TECHNICAL, UNPROVED
from nookku.record import json_text, loads

FOLDER = "persona-runs"
PREFIX = "persona-"
GROUP, INPUTS = "group.json", "inputs"
RUN, RESULT = "run.json", "result.json"
VERSION = 1
KEYS = {"v", "personas"}
PERSONA_KEYS = {"name", "persona", "repeats"}
# The most personas of a group and the most repeats of a persona. These are chosen values.
MAX_PERSONAS = 50
MAX_REPEATS = 200
MANIFEST = "manifest.json"
# The files of a test folder that the report reads. The ledger pins each one.
PINNED = (MANIFEST, simulated_user.COPY, simulated_user.RESULT)
# The reasons of a run with no usable result, next to the stop reasons of a test.
NOT_STARTED, NOT_VALID, NO_OUTCOME = "not_started", "evidence_not_valid", "no_outcome"
OTHER_RUNNER = "other_runner"
# The z value of a 95% interval.
Z = 1.96
# The issue of the count of repeated requests. No record shows today which values the app has.
UNAVAILABLE = "unavailable"


class GroupError(GateError):
    """The group file or the arguments are not valid. No test runs and no folder is written."""


def parse(data: bytes) -> list[dict[str, Any]]:
    """The personas of a group file: name, persona (the path) and repeats. Raise GroupError."""
    try:
        top = loads(data.decode("utf-8"), object_pairs_hook=no_duplicates)
    except (UnicodeDecodeError, ValueError, RecursionError) as e:
        raise GroupError(f"the group file is not UTF-8 JSON with no repeated key: {e}") from None
    if not isinstance(top, dict) or set(top) != KEYS:
        raise GroupError("the group file must be an object with only v and personas")
    if type(top["v"]) is not int or top["v"] != VERSION:
        raise GroupError(f"v must be {VERSION}")
    rows = top["personas"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_PERSONAS:
        raise GroupError(f"personas must be a list of 1 to {MAX_PERSONAS} objects")
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) != PERSONA_KEYS:
            raise GroupError(f"persona {n} must be an object with only name, persona and repeats")
        if not isinstance(row["name"], str) or not persona_proof.NAME.fullmatch(row["name"]):
            raise GroupError(f"the name of persona {n} must have 1 to 64 characters of a-z, 0-9, _")
        if not isinstance(row["persona"], str) or not row["persona"] or "\0" in row["persona"]:
            raise GroupError(f"the persona of persona {n} must be a file path")
        if type(row["repeats"]) is not int or not 1 <= row["repeats"] <= MAX_REPEATS:
            raise GroupError(f"the repeats of persona {n} must be from 1 to {MAX_REPEATS}")
    if len({row["name"] for row in rows}) != len(rows):
        raise GroupError("2 personas have the same name")
    return rows


def parse_persona(name: str, data: bytes) -> dict[str, Any]:
    """The persona file of a group. It must have proofs, or the report has no goal to count."""
    try:
        persona = simulated_user.parse(data)
    except simulated_user.PersonaError as e:
        raise GroupError(f"the persona {name}: {e}") from None
    if persona_proof.KEY not in persona:
        raise GroupError(f"the persona {name} has no proofs")
    return persona


def input_of(name: str) -> str:
    return f"{INPUTS}/{name}.json"


def prompt_sha256() -> str:
    """The SHA-256 of the prompt template: the system prompt and the prompt of fixed inputs."""
    persona = {"persona": "<persona>", "goal": "<goal>"}
    turns: list[tuple[str, str | None]] = [("<said>", "<shown>"), ("<said>", None)]
    parts = [simulated_user.SYSTEM, *(simulated_user.prompt(persona, t) for t in ([], turns))]
    return seal.sha256_of("\0".join(parts).encode("utf-8"))


def wilson_limits(proved: int, count: int) -> tuple[float, float] | None:
    """The Wilson score interval of `proved` of `count` at 95%, or None for no run."""
    if not count:
        return None
    rate, z2 = proved / count, Z * Z
    middle = (rate + z2 / (2 * count)) / (1 + z2 / count)
    half = Z * math.sqrt(rate * (1 - rate) / count + z2 / (4 * count * count)) / (1 + z2 / count)
    return max(0.0, middle - half), min(1.0, middle + half)


def wilson(proved: int, count: int) -> list[float] | None:
    limits = wilson_limits(proved, count)
    return None if limits is None else [round(x, 4) for x in limits]


def _rate(part: int, count: int) -> float | None:
    return round(part / count, 4) if count else None


def counts(rows: list[tuple[str, str]]) -> dict[str, Any]:
    """The counts of 1 outcome or of the goal, from the (result, stop) of each run.

    The headline is `rate`. Its 2 parts use 1 rule: they leave out each run with a technical
    stop. If only the runs with no match were left out, a proved run with a technical stop would
    still count, and the rate would be too high."""
    kept = [result for result, stop in rows if stop != TECHNICAL]
    total = [result for result, _ in rows]
    proved = kept.count(PROVED)
    return {
        "runs": len(rows),
        "proved": total.count(PROVED),
        "unproved": total.count(UNPROVED),
        "inconclusive": total.count(INCONCLUSIVE),
        "counted": len(kept),
        "counted_proved": proved,
        "rate": _rate(proved, len(kept)),
        "stopped_proved": total.count(PROVED) - proved,
        "rate_of_all_runs": _rate(total.count(PROVED), len(rows)),
    }


def _with_range(found: dict[str, Any]) -> dict[str, Any]:
    return {**found, "range": wilson(found["counted_proved"], found["counted"])}


def _goal(run: dict[str, Any]) -> str:
    return {True: PROVED, False: UNPROVED, None: INCONCLUSIVE}[run["goal_proved"]]


def _claims(runs: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "entry_failures": sum(r["stop"] == ENTRY_FAILURE for r in runs),
        "technical_stops": sum(r["stop"] == TECHNICAL for r in runs),
        "claimed_not_proved": sum(r["goal_claimed"] and r["goal_proved"] is False for r in runs),
        "proved_not_claimed": sum(not r["goal_claimed"] and r["goal_proved"] is True for r in runs),
    }


def _turns(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """The turns of the runs with no technical stop."""
    found = [r["turns"] for r in runs if r["stop"] != TECHNICAL]
    return {
        "runs": len(found),
        "min": min(found, default=None),
        "median": statistics.median(found) if found else None,
        "max": max(found, default=None),
    }


def persona_row(
    name: str, sha256: str, proofs: list[str], runs: list[dict[str, Any]]
) -> dict[str, Any]:
    """The part of the report for 1 persona, from its runs in order."""
    outcomes = []
    for n, proof in enumerate(proofs):
        found = counts([(r["results"][n], r["stop"]) for r in runs])
        outcomes.append({"name": proof, **_with_range(found)})
    return {
        "name": name,
        "sha256": sha256,
        "goal": _with_range(counts([(_goal(r), r["stop"]) for r in runs])),
        "outcomes": outcomes,
        **_claims(runs),
        "turns": _turns(runs),
        "repeated_requests": UNAVAILABLE,
        "tests": [
            {
                "test": r["test"],
                "goal_claimed": r["goal_claimed"],
                "goal": _goal(r),
                "stop": r["stop"],
                "stop_reason": r["stop_reason"],
                "turns": r["turns"],
            }
            for r in runs
        ],
    }


def _unusable(test: str | None, reason: str, proofs: list[str]) -> dict[str, Any]:
    return {
        "test": test,
        "goal_claimed": False,
        "goal_proved": None,
        "stop": TECHNICAL,
        "stop_reason": reason,
        "turns": None,
        "results": [INCONCLUSIVE] * len(proofs),
        "version": None,
    }


def _json(data: bytes | None) -> dict[str, Any]:
    try:
        found = loads((data or b"").decode("utf-8"))
    except (ValueError, RecursionError):
        return {}
    return found if isinstance(found, dict) else {}


def read_run(
    row: dict[str, Any],
    evidence: dict[str, bytes] | None,
    sha256: str,
    proofs: list[str],
    runner: dict[str, Any],
) -> dict[str, Any]:
    """The facts of 1 run from the pinned files of its test, or a technical stop."""
    test = row.get("test")
    if not isinstance(test, str):
        return _unusable(None, NOT_STARTED, proofs)
    if evidence is None or seal.sha256_of(evidence[simulated_user.COPY]) != sha256:
        return _unusable(test, NOT_VALID, proofs)
    manifest, result = _json(evidence[MANIFEST]), _json(evidence[simulated_user.RESULT])
    if manifest.get("test") != test:
        return _unusable(test, NOT_VALID, proofs)
    outcomes = result.get("outcomes")
    if not isinstance(outcomes, list) or [o.get("name") for o in outcomes] != proofs:
        return _unusable(test, NO_OUTCOME, proofs)
    if {k: result.get(k) for k in ("harness", "command")} != runner:
        return _unusable(test, OTHER_RUNNER, proofs)
    keys = ("goal_claimed", "goal_proved", "stop", "stop_reason", "turns")
    results = [o["result"] for o in outcomes]
    return {"test": test, **{k: result[k] for k in keys}, "results": results} | {
        "version": result.get("version")
    }


def read_evidence(ledger: dict[str, Any]) -> dict[str, dict[str, bytes]]:
    """The bytes of each pinned file of each test whose seal is intact with a same copy. Each
    file must have the SHA-256 of the ledger and of the copy."""
    out = {}
    folder = Path(str(ledger.get("tests_dir")))
    for row in ledger["runs"]:
        test = row.get("test")
        if not isinstance(test, str) or not state.is_test_id(test):
            continue
        data, _ = gate.sealed_files(folder / test, "test", PINNED)
        if data is not None and row.get("files") == {n: seal.sha256_of(data[n]) for n in PINNED}:
            out[test] = {n: data[n] for n in PINNED}
    return out


def _ledger_problem(name: str, ledger: Any, personas: list[dict[str, Any]]) -> str | None:
    """Why run.json cannot be used, or None."""
    if not isinstance(ledger, dict) or ledger.get("v") != VERSION or ledger.get("run") != name:
        return f"{RUN} does not name this persona run."
    subject = ledger.get("subject")
    if not isinstance(subject, str) or gate.subject_problem(subject) is not None:
        return f"{RUN} has no valid subject."
    rows, runner = ledger.get("runs"), ledger.get("runner")
    if not isinstance(runner, dict) or set(runner) != {"harness", "command"}:
        return f"{RUN} has no runner."
    planned = [(p["name"], n) for p in personas for n in range(1, p["repeats"] + 1)]
    if (
        not isinstance(rows, list)
        or not all(isinstance(r, dict) for r in rows)
        or [(r.get("persona"), r.get("repeat")) for r in rows] != planned
    ):
        return f"{RUN} does not have each planned run."
    tests = [r.get("test") for r in rows if r.get("test") is not None]
    if len(set(map(str, tests))) != len(tests):
        return f"{RUN} names a test 2 times."
    return None


def compute(
    name: str, inputs: dict[str, bytes], ledger: Any, evidence: dict[str, dict[str, bytes]]
) -> dict[str, Any]:
    """The report from the bytes of the group file and of each persona file, the ledger, and the
    pinned files of each test. Raise GroupError if an input or the ledger is not valid."""
    personas = parse(inputs[GROUP])
    problem = _ledger_problem(name, ledger, personas)
    if problem is not None:
        raise GroupError(problem)
    rows, every = [], []
    for persona in personas:
        data = inputs.get(input_of(persona["name"]))
        if data is None:
            raise GroupError(f"{input_of(persona['name'])} is missing.")
        found = parse_persona(persona["name"], data)
        proofs = [p["name"] for p in found[persona_proof.KEY]]
        sha256 = seal.sha256_of(data)
        runs = [
            read_run(row, evidence.get(str(row.get("test"))), sha256, proofs, ledger["runner"])
            for row in ledger["runs"]
            if row["persona"] == persona["name"]
        ]
        every += runs
        rows.append(persona_row(persona["name"], sha256, proofs, runs))
    return {
        "v": VERSION,
        "run": name,
        "subject": ledger["subject"],
        "group_sha256": seal.sha256_of(inputs[GROUP]),
        "runner": ledger["runner"],
        "versions": sorted({r["version"] for r in every if isinstance(r["version"], str)}),
        "prompt_sha256": ledger.get("prompt_sha256"),
        "group": {
            "goal": counts([(_goal(r), r["stop"]) for r in every]),
            **_claims(every),
            "turns": _turns(every),
            "repeated_requests": UNAVAILABLE,
        },
        "personas": rows,
    }


def _ledger_row(persona: str, repeat: int, test: Path | None, error: str | None) -> dict[str, Any]:
    copy = {} if test is None else seal.copy_files(test.name) or {}
    return {
        "persona": persona,
        "repeat": repeat,
        "test": None if test is None else test.name,
        "error": error,
        "files": {n: copy[n] for n in PINNED if isinstance(copy.get(n), str)},
    }


def _inside(path: Path, persona: dict[str, Any]) -> Path:
    """The persona file of a group, with each symlink followed. Raise GroupError if it is not in
    the folder of the group file: its text goes to the runner, which can be a hosted model."""
    folder = path.parent.resolve()
    found: Path = (folder / persona["persona"]).resolve()
    if not found.is_relative_to(folder):
        raise GroupError(
            f"the persona {persona['name']}: the file is outside the folder of the group file"
        )
    return found


def run(
    root: Path,
    path: Path,
    subject: str,
    entry: str | None = None,
    say: Callable[[str], None] = lambda text: None,
) -> Path:
    """Run each persona of the group file with its repeats, write the report folder, seal it and
    return it. `say` gets 1 line after each test. Raise GroupError if an argument is not valid or
    no egress answer exists. Then no test runs."""
    problem = gate.subject_problem(subject)
    if problem:
        raise GroupError(problem)
    try:
        data = path.read_bytes()
        personas = parse(data)
        files = {p["name"]: _inside(path, p).read_bytes() for p in personas}
    except (OSError, RuntimeError) as e:
        raise GroupError(f"cannot read a file of the group: {e}") from None
    parsed = {name: parse_persona(name, body) for name, body in files.items()}
    # Each start takes the pending answer, so the run holds 1 answer for all of its tests.
    egress = discovery.pending(root)
    if egress is None:
        raise GroupError(discovery.no_answer())
    for name, persona in parsed.items():
        manifest = {"egress": egress}
        missing = persona_proof.missing_backend(persona[persona_proof.KEY], manifest)
        if missing is not None:
            raise GroupError(
                f"the persona {name}: a proof names {missing}, which is no backend of the egress "
                "answer"
            )
    runner = bridge.load_config(root, entry).persona_runner
    tests_dir = state.tests_dir(root).absolute()
    folder = gate.new_folder(state.state(root) / FOLDER, PREFIX)
    rows = []
    try:
        for persona in personas:
            for repeat in range(1, persona["repeats"] + 1):
                name = persona["name"]
                test, error = None, None
                # The app can write to the folder, so each test starts from the bytes of the run.
                copy = _put(folder, input_of(name), files[name])
                try:
                    _, _, test = bridge.run_persona(root, copy, entry, egress=egress)
                except bridge.BridgeError as e:
                    error = str(e)
                rows.append(_ledger_row(name, repeat, test, error))
                what = f"did not start. {error}" if test is None else f"test {test.name}"
                say(f"Persona {name}, run {repeat} of {persona['repeats']}: {what}")
    finally:
        # The run used the answer for each test. The next run needs a new answer.
        discovery.take(root)
    inputs = {GROUP: data, **{input_of(n): body for n, body in files.items()}}
    for name, body in inputs.items():
        _put(folder, name, body)
    ledger = {
        "v": VERSION,
        "run": folder.name,
        "tests_dir": str(tests_dir),
        "subject": subject,
        "entry": entry,
        "runner": {
            "harness": simulated_user.harness(runner),
            "command": runner if isinstance(runner, list) else None,
        },
        "prompt_sha256": prompt_sha256(),
        "runs": rows,
    }
    _put(folder, RUN, (json_text(ledger, indent=1) + "\n").encode("utf-8"))
    report = compute(folder.name, inputs, ledger, read_evidence(ledger))
    _put(folder, RESULT, (json_text(report, indent=1) + "\n").encode("utf-8"))
    try:
        seal.write(folder)
    except OSError as e:
        raise seal.WriteError(f"Cannot seal the persona report. {e}") from e
    return folder


def _put(folder: Path, name: str, data: bytes) -> Path:
    """Write a file of the report folder. Follow no symlink that the app put there."""
    from nookku.differential import _put as put

    path = folder / name
    if path.parent != folder:
        if path.parent.is_symlink() or path.parent.is_file():
            path.parent.unlink()
        path.parent.mkdir(exist_ok=True)
    put(path, data)
    return path


def verify(folder: Path) -> tuple[dict[str, Any] | None, str | None]:
    """The report of a folder that a process can use, or None and the reason. The seal must be
    intact with a same copy, and the report that the process computes again from the sealed
    bytes must be result.json. A result.json with no `versions` is from a Nookku before
    `persona compare`: each other key must be the same, and the report gets the versions."""
    data, why = gate.sealed_files(folder, "persona report", (GROUP, RUN, RESULT))
    if data is None:
        return None, why
    ledger = _json(data[RUN])
    rows = ledger.get("runs")
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return None, f"{RUN} has no list of runs."
    try:
        report = compute(folder.name, data, ledger, read_evidence(ledger))
    except GroupError as e:
        return None, str(e)
    stored = _json(data[RESULT])
    if {"versions": report["versions"], **stored} != report:
        return None, f"{RESULT} is not the report of the sealed files and the test folders."
    return report, None


def find(root: Path, name: str | None) -> Path | None:
    """The folder of an id or a path, else the newest report folder."""
    return gate.find_in(state.state(root) / FOLDER, name)


def _percent(value: float) -> str:
    return f"{100 * value:.1f}%"


def _goal_line(goal: dict[str, Any]) -> str:
    if goal["rate"] is None:
        text = "no run counts"
    else:
        text = f"{goal['counted_proved']} of {goal['counted']} ({_percent(goal['rate'])})"
    if goal.get("range"):
        text += f", 95% range {_percent(goal['range'][0])} to {_percent(goal['range'][1])}"
    return (
        f"{text}. All runs: {goal['proved']} of {goal['runs']} proved, {goal['unproved']} "
        f"unproved, {goal['inconclusive']} inconclusive. Proved with a technical stop: "
        f"{goal['stopped_proved']}"
    )


def summary(report: dict[str, Any]) -> list[str]:
    """The lines of a report: each persona, the group and the limits of the numbers."""
    lines = []
    for row in [*report["personas"], {"name": None, **report["group"]}]:
        who = "Group" if row["name"] is None else f"Persona {row['name']}"
        lines.append(f"{who}: goal proved in {_goal_line(row['goal'])}.")
        turns = row["turns"]
        about = (
            "no turns"
            if turns["median"] is None
            else f"turns {turns['min']} to {turns['max']}, median {turns['median']:g}"
        )
        lines.append(
            f"{who}: {about}. Entry failures: {row['entry_failures']}. Technical stops: "
            f"{row['technical_stops']}. Claimed and not proved: {row['claimed_not_proved']}. "
            f"Proved and not claimed: {row['proved_not_claimed']}. Repeated requests: "
            f"{row['repeated_requests']}."
        )
    lines.append(
        "This report is no verdict. Simulated users are not real users. Subject: "
        + str(report["subject"])
    )
    return lines
