"""The gate run: one declared set of scripted tests and one sealed result (SPEC.md section 7.15).

A gate file declares the tests and the proof files. `run` runs each test as `nookku run
--script --verdict` does, and writes one result folder: the gate file, a copy of each declared
file, the ledger of the run (run.json), the result (result.json) and a seal. The caller gives
the subject digest, and Nookku does not interpret it. `verify` reads each file one time, checks
it against the copy of the seal, and computes the result again. Each check is deterministic
and needs no model.
"""

from __future__ import annotations

import datetime
import secrets
import time
from functools import partial
from pathlib import Path
from typing import Any

import nookku.outside_failures as outside_failures
from nookku import (
    bridge,
    discovery,
    gate_account,
    gate_evidence,
    gate_proofs,
    gate_targets,
    gate_totals,
    gate_trust,
    gate_write,
    replay,
    script,
    seal,
    simulated_user,
    state,
    verdict,
)
from nookku.config import move_old_state
from nookku.gate_file import FILE_KEYS as FILE_KEYS
from nookku.gate_file import VERSION as VERSION
from nookku.gate_file import GateError as GateError
from nookku.gate_file import parse as parse
from nookku.gate_file import parse_proofs as parse_proofs
from nookku.gate_file import parse_totals as parse_totals
from nookku.gate_file import read_top
from nookku.gate_proofs import ABOVE_LIMIT as ABOVE_LIMIT
from nookku.gate_proofs import MISSING as MISSING
from nookku.gate_proofs import STALE as STALE
from nookku.gate_proofs import proof_row as proof_row
from nookku.gate_proofs import read_proof as read_proof
from nookku.gate_write import GATE_FILE as GATE_FILE
from nookku.gate_write import INPUTS as INPUTS
from nookku.gate_write import PROOFS as PROOFS
from nookku.gate_write import restore as _restore
from nookku.record import RecordError, json_text, loads
from nookku.runner_account import AccountError, AccountRunner

GATES = "gates"
RUN = "run.json"
RESULT = "result.json"
PREFIX = "gate-"
SUBJECT_MAX = 512
AUDIT, RELAY, TAP = "audit.json", "relay.jsonl", "tap.jsonl"
# The files of the base test and of the new test that the replay check reads (SPEC.md 7.15).
REPLAY_FILES = (RELAY, TAP)
# The files of the base test that a test with the recorded backends of the base pins: the
# manifest, which gives the egress answer of the replay, and each record that the bridge copies
# into the new test (SPEC.md sections 7.10 and 7.15, #758).
RECORDED_FILES = (verdict.MANIFEST, *replay.COPIED)
# The files of a test folder that the checks read, with the script copy of the test.
EVIDENCE = (verdict.MANIFEST, verdict.FINDINGS, verdict.FILE, AUDIT, RELAY)
PASS, FAIL, INCONCLUSIVE = verdict.PASS, verdict.FAIL, outside_failures.INCONCLUSIVE
# The exit code of `nookku gate` for an inconclusive result (SPEC.md section 7.15).
INCONCLUSIVE_EXIT = 3
# The format version of result.json. It is not the gate file version: a change of the gate file
# does not change the contract of the result (docs/reference/gate-result.md, #713).
RESULT_VERSION = 1


def base_pin(
    tests_dir: Path, base: str, recorded: bool = False, untrusted: bool = False
) -> dict[str, Any]:
    """The ledger record of the base test of a replay check: its id and the SHA-256 of its
    relay and tap records in the copy of its seal. A base with no seal copy pins no file.
    With `recorded`, the test runs with the recorded backends of the base: the record has
    `recorded` true, and it also pins the manifest and each proxy record of the base."""
    copy = (seal.copy_files(base) or {}) if (tests_dir / base).is_dir() else {}
    names: tuple[str, ...] = RECORDED_FILES if recorded else REPLAY_FILES
    if untrusted:
        names += (gate_targets.FILE,) if recorded else (verdict.MANIFEST,)
    pin: dict[str, Any] = {
        "base": base,
        "files": {n: copy[n] for n in names if isinstance(copy.get(n), str)},
    }
    if recorded:
        # Only a recorded test has the key, so the ledger of another test does not change.
        pin["recorded"] = True
    return pin


def subject_problem(subject: str) -> str | None:
    """Why the subject is not valid, or None. It is an opaque string from the caller."""
    if not 1 <= len(subject) <= SUBJECT_MAX:
        return f"the subject must have 1 to {SUBJECT_MAX} characters"
    if any(ord(c) < 32 or ord(c) == 127 for c in subject):
        return "the subject must have no control character"
    return None


def folder_of(root: Path) -> Path:
    return state.state(root) / GATES


def _new_folder(root: Path) -> Path:
    return new_folder(folder_of(root), PREFIX)


def new_folder(parent: Path, prefix: str) -> Path:
    """A new folder <prefix><date>-<time>-<8 hex digits> in parent, with no seal copy yet."""
    parent.mkdir(parents=True, exist_ok=True)
    stamp = prefix + datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    # The seal copy is $NOOKKU_HOME/seals/<gate id>.json, and other projects
    # can share NOOKKU_HOME. Thus the id has a random part, as a test id has.
    for _ in range(100):
        folder = parent / f"{stamp}-{secrets.token_hex(4)}"
        if seal.copy_path(folder.name).exists():
            continue
        try:
            folder.mkdir()
        except FileExistsError:
            continue
        return folder
    raise GateError(f"cannot make a new folder in {parent}")


def _input_name(key: str, form: str | None) -> str:
    return script.COPIES[form] if key == "script" and form else key


# The keys of the test start that the gate pins before the first test, and the
# entry check compares with the manifest of each test.
PINNED = ("entry", "policy", "spec", "config_sha256")


def pin(root: Path, entry_name: str | None, untrusted: bool = False) -> dict[str, Any]:
    """The resolved entry, the config hashes and the spec of a test start. Raise
    bridge.BridgeError if the config gives no start for the entry."""
    conf = bridge.load_config(root, entry_name)
    hashes = bridge.config_hashes(root)
    pinned = {
        "entry": conf.entry,
        "policy": conf.policy,
        "spec": conf.spec,
        "config_sha256": hashes,
    }
    if untrusted:
        pinned["verdict_limits"] = sorted(conf.verdict["limits"])
    return pinned


def _same_start(manifest: dict[str, Any], row: dict[str, Any]) -> bool:
    """True if the start keys of a manifest are the ones that the gate pinned. A test start
    adds state files to the config hashes, so only the pinned files must be the same."""
    if any(manifest.get(k) != row.get(k) for k in ("entry", "policy", "spec")):
        return False
    hashes, pinned = manifest.get("config_sha256"), row.get("config_sha256")
    if not isinstance(hashes, dict) or not isinstance(pinned, dict):
        return False
    return all(hashes.get(name) == sha for name, sha in pinned.items())


def ledger_row(
    name: str,
    folder: Path | None,
    error: str | None,
    pinned: dict[str, Any] | None = None,
    base: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The ledger row of a test: the test id, the start keys that the gate pinned before the
    first test, and the SHA-256 of each file that the checks read, from the copy of the test
    seal. A test with a replay check also has `replay`, the base pin (base_pin), and pins
    tap.jsonl."""
    row: dict[str, Any] = {"name": name, "test": None, "error": error, "files": {}}
    row.update({k: (pinned or {}).get(k) for k in PINNED})
    if pinned is not None and "verdict_limits" in pinned:
        row["verdict_limits"] = pinned["verdict_limits"]
    if base is not None:
        row["replay"] = base
    if folder is None:
        return row
    row["test"] = folder.name
    copy = seal.copy_files(folder.name) or {}
    names = [*EVIDENCE, *script.COPIES.values(), *([TAP] if base is not None else [])]
    if pinned is not None and "verdict_limits" in pinned:
        names.extend(gate_evidence.FILES)
    row["files"] = {n: copy[n] for n in names if isinstance(copy.get(n), str)}
    return row


def run(
    root: Path, gate_path: Path, subject: str, entry_account: str | None = None
) -> tuple[Path, list[str]]:
    """Run each declared test, write the result folder, and return it with the lines of each
    test run. Raise GateError if the gate file or the subject is not valid or no egress answer
    exists. Then no test runs and no folder is written. Raise seal.WriteError if the result
    cannot be sealed."""
    if entry_account is None:
        return _run(root, gate_path, subject)
    completed = None
    try:
        with AccountRunner(entry_account) as runner:
            # The platform and account checks come before the move of an old state folder.
            problem = move_old_state(root)
            if problem:
                raise GateError(f"no test started: {problem}")
            completed = _run(root, gate_path, subject, runner)
    except AccountError as error:
        # A failed test already has its reason in the sealed result. A cleanup retry may
        # also fail as the runner releases its lock.
        if completed is None:
            raise GateError(f"no test started: {error}") from None
    assert completed is not None
    return completed


def _run(
    root: Path, gate_path: Path, subject: str, runner: AccountRunner | None = None
) -> tuple[Path, list[str]]:
    problem = subject_problem(subject)
    if problem:
        raise GateError(problem)
    try:
        data = gate_path.read_bytes()
    except OSError as e:
        raise GateError(f"cannot read the gate file {gate_path}: {e}") from None
    tests = parse(data)
    if read_top(data).get(gate_trust.FIELD) and runner is None:
        raise GateError("no test started: the gate file requires --entry-account")
    declared_proofs = parse_proofs(data)
    egress = discovery.pending(root)
    if egress is None:
        raise GateError(discovery.no_answer())
    tests_dir = state.tests_dir(root).absolute()
    base = gate_path.absolute().parent
    env = None
    if runner is not None:
        try:
            env = gate_account.prepare(runner, root, gate_path.absolute(), tests_dir, tests, egress)
            for test in tests:
                want = test["replay"]
                if want and want["recorded"]:
                    old = tests_dir / want["base"]
                    try:
                        manifest = replay.held_manifest(old)
                        if gate_trust.proven(manifest):
                            gate_account.check_egress(replay.held_egress(old))
                    except replay.ReplayError:
                        pass  # The test reports a base that it cannot use.
        except (GateError, bridge.BridgeError, discovery.AnswerError) as refusal:
            raise GateError(f"no test started: {refusal}") from None
    folder = _new_folder(root)
    (folder / GATE_FILE).write_bytes(data)
    # Snapshot each input of each test before the first test starts. A test can change a
    # project file, so a later read could give bytes that the gate did not declare.
    planned: list[
        tuple[dict[str, Any], Path | None, str | None, dict[str, Any] | None, dict[str, Any] | None]
    ] = []
    # Seal only the snapshot bytes that the gate holds.
    held: dict[str, dict[str, bytes]] = {}
    for test in tests:
        inputs = folder / INPUTS / test["name"]
        inputs.mkdir(parents=True)
        error, form = None, None
        for key in FILE_KEYS:
            if test[key] is None:
                continue
            try:
                body = (base / test[key]).read_bytes()
                if key == "script":
                    form = script.parse(body)[1]
                if key == "persona":
                    simulated_user.parse(body)
            except (OSError, script.ScriptError, simulated_user.PersonaError) as e:
                error = error or f"{key} {test[key]}: {e}"
                continue
            (inputs / _input_name(key, form)).write_bytes(body)
            held.setdefault(test["name"], {})[_input_name(key, form)] = body
        pinned = None
        if error is None or runner is not None:
            # A tested entry can change the config, so the gate reads it before test 1.
            try:
                pinned = pin(root, test["entry"], untrusted=runner is not None)
            except bridge.BridgeError as e:
                error = error or f"the test did not start: {e}"
        snapshot = None if error else inputs / _input_name("script", form)
        # The base of a replay check is pinned before test 1, so a test cannot change it.
        want = test["replay"]
        replay_pin = (
            None
            if want is None
            else base_pin(tests_dir, want["base"], want["recorded"], untrusted=runner is not None)
        )
        planned.append((test, snapshot, error, pinned, replay_pin))
    rows, lines = [], []
    abort = None
    run_test = bridge.run_script
    if runner is not None:
        run_test = partial(run_test, account=runner, entry_env=env)
    try:
        for test, snapshot, error, pinned, replay_pin in planned:
            if abort is not None:
                error = f"the gate stopped after {abort}"
                rows.append(ledger_row(test["name"], None, error, pinned, replay_pin))
                lines.append(f"Test {test['name']}: did not run. {error}")
                continue
            if snapshot is None:
                rows.append(ledger_row(test["name"], None, error, pinned, replay_pin))
                lines.append(f"Test {test['name']}: did not run. {error}")
                continue
            if _read_inputs(folder / INPUTS / test["name"]) != held.get(test["name"], {}):
                error = "the snapshot of the test inputs changed before the test started"
                rows.append(ledger_row(test["name"], None, error, pinned, replay_pin))
                lines.append(f"Test {test['name']}: did not run. {error}")
                continue
            # A recorded test gets the responses of its base test, and its start refuses a base
            # that it cannot trust (SPEC.md section 7.10, "Recorded backends").
            want = test["replay"]
            play = tests_dir / want["base"] if want is not None and want["recorded"] else None
            if runner is not None and play is not None:
                assert replay_pin is not None
                base_info = _base_evidence(play, replay_pin["files"], RECORDED_FILES)
                problem = _base_problem(want, replay_pin, base_info, untrusted=True)
                if problem is not None:
                    rows.append(ledger_row(test["name"], None, problem, pinned, replay_pin))
                    lines.append(f"Test {test['name']}: did not run. {problem}")
                    continue
            try:
                _, out, test_folder = run_test(
                    root, snapshot, test["entry"], egress, gate=True, play=play
                )
            except AccountError as e:
                abort = test["name"]
                rows.append(ledger_row(abort, None, str(e), pinned, replay_pin))
                lines.append(f"Test {abort}: failed. {e}")
                continue
            except bridge.BridgeError as e:
                why = f"the test did not start: {e}"
                rows.append(ledger_row(test["name"], None, why, pinned, replay_pin))
                lines.append(f"Test {test['name']}: did not run. {e}")
                continue
            rows.append(ledger_row(test["name"], test_folder, None, pinned, replay_pin))
            lines += [f"Test {test['name']}: {line}" for line in out]
    finally:
        # The run used the answer for each test. The next run needs a new answer.
        discovery.take(root)
    # A test can make a proof file, so the run reads each one after the last test. The gate
    # keeps the bytes and seals only these bytes.
    proof_rows, proof_bytes = [], {}
    for n, proof in enumerate(declared_proofs, 1):
        path = base / proof["path"]
        problem = None if runner is None else gate_account.read_proof(runner, path)
        body, modified, error = read_proof(path) if problem is None else (None, None, problem)
        proof_rows.append(proof_row(proof["path"], body, modified, int(time.time()), error))
        if body is not None:
            proof_bytes[n] = body
    ledger = {
        "v": VERSION,
        "gate": folder.name,
        "subject": subject,
        "tests_dir": str(tests_dir),
        "tests": rows,
    }
    if "proofs" in read_top(data):
        ledger["proofs"] = proof_rows
    if runner is not None:
        ledger[gate_trust.FIELD] = gate_trust.ACCOUNT
    _restore(folder, data, held, [test["name"] for test in tests], proof_bytes)
    gate_write.replace(folder / RUN, (json_text(ledger, indent=1) + "\n").encode("utf-8"))
    result = compute(folder.name, data, held, ledger, read_evidence(ledger), proof_bytes)
    gate_write.replace(folder / RESULT, (json_text(result, indent=1) + "\n").encode("utf-8"))
    try:
        seal.write(folder)
    except OSError as e:
        raise seal.WriteError(f"Cannot seal the gate result. {e}") from e
    return folder, lines


def _read_inputs(path: Path) -> dict[str, bytes] | None:
    if path.is_symlink() or not path.is_dir():
        return None
    try:
        return {f.name: f.read_bytes() for f in sorted(path.iterdir()) if f.is_file()}
    except OSError:
        return None


def read_evidence(ledger: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """For each test of the ledger: the problem of its seal or None, the files of the copy of
    its seal, and the bytes of each pinned file, read one time."""
    out: dict[str, dict[str, Any]] = {}
    tests_dir = Path(str(ledger.get("tests_dir")))
    untrusted = ledger.get(gate_trust.FIELD) == gate_trust.ACCOUNT
    for row in ledger.get("tests") or []:
        if not isinstance(row, dict):
            continue
        test = row.get("test")
        name = row.get("name")
        pin = row.get("replay")
        base = pin.get("base") if isinstance(pin, dict) else None
        if isinstance(test, str) and state.is_test_id(test):
            folder = tests_dir / test
            result = seal.verify(folder)
            problem = None
            if not result["intact"] or result["copy"] != "same":
                problem = f"The seal of the test is not intact with a copy. {seal.summary(result)}"
            data: dict[str, bytes | None] = {}
            value = row.get("files")
            files = value if isinstance(value, dict) else {}
            # The ledger can pin only evidence files.
            allowed = (*EVIDENCE, TAP, *script.COPIES.values())
            if untrusted:
                allowed += gate_evidence.FILES
            for file in (n for n in files if n in allowed):
                data[file] = _bytes(folder / file)
            info = out[test] = {"seal": problem, "copy": seal.copy_files(test), "files": data}
        elif untrusted and isinstance(name, str) and isinstance(pin, dict):
            info = out.setdefault(f"skipped:{name}", {})
        else:
            continue
        if isinstance(pin, dict) and isinstance(base, str) and state.is_test_id(base):
            names = RECORDED_FILES if pin.get("recorded") is True else REPLAY_FILES
            if untrusted:
                extra = gate_targets.FILE if pin.get("recorded") is True else verdict.MANIFEST
                names = (*names, extra)
            info["base"] = _base_evidence(tests_dir / base, pin.get("files"), names)
    return out


def _bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None


def _base_evidence(folder: Path, files: Any, allowed: tuple[str, ...]) -> dict[str, Any]:
    """The evidence of the base test of a replay check: if its folder exists, the problem of
    its seal or None, the files of the copy of its seal, and the bytes of each pinned file with
    a name in `allowed`."""
    if not folder.is_dir():
        return {"exists": False}
    result = seal.verify(folder)
    problem = None
    if not result["intact"] or result["copy"] != "same":
        problem = f"The seal of the base test is not intact with a copy. {seal.summary(result)}"
    names = [n for n in (files if isinstance(files, dict) else {}) if n in allowed]
    data = {n: _bytes(folder / n) for n in names}
    return {"exists": True, "seal": problem, "copy": seal.copy_files(folder.name), "files": data}


def _pin_problem(
    file: str, pinned: dict[str, Any], copy: dict[str, Any], data: dict[str, bytes | None]
) -> str | None:
    """Why a pinned file of a test cannot be used, or None."""
    if file not in pinned:
        return f"The ledger pins no SHA-256 of {file}."
    if copy.get(file) != pinned[file]:
        return f"{file} in the copy of the test seal is not the file of the gate run."
    if data.get(file) is None:
        return f"{file} cannot be read."
    if seal.sha256_of(data[file] or b"") != pinned[file]:
        return f"{file} is not the file of the gate run."
    return None


def _classification_files(
    names: tuple[str, ...], pins: Any, info: dict[str, Any]
) -> dict[str, bytes | None]:
    """Use only held bytes that match both pins. An absent optional record has no rows."""
    pinned = pins if isinstance(pins, dict) else {}
    copy, data = info.get("copy") or {}, info.get("files") or {}
    out = {}
    for name in names:
        if _pin_problem(name, pinned, copy, data) is None:
            out[name] = data[name]
        elif name in gate_evidence.PARSERS and name not in pinned and name not in copy:
            out[name] = b""
        else:
            out[name] = None
    return out


def _proved_entry_checks(
    limits: set[str],
    declared: dict[str, Any],
    row: dict[str, Any] | None,
    proof: dict[str, Any] | None,
    checks: list[dict[str, Any]],
) -> set[str]:
    if row is None or proof is None or not limits & gate_evidence.CLASSIFIED:
        return set()
    passed = {check["check"] for check in checks if check["verdict"] == PASS}
    if not {"evidence", "script", "entry", "entry_trust"} <= passed:
        return set()
    manifest = _json(proof["files"][verdict.MANIFEST])
    want = declared["replay"]
    base = None
    if want and want["recorded"]:
        if not {"missing_base", "recorded"} <= passed:
            return set()
        base = _classification_files(
            (gate_targets.FILE, *replay.COPIED), row["replay"].get("files"), proof["base"]
        )
    files = _classification_files(gate_evidence.FILES, row.get("files"), proof)
    return gate_evidence.proved(limits, manifest, files, base)


def _check(name: str, ok: bool, text: str | None = None) -> dict[str, Any]:
    return {"check": name, "verdict": PASS if ok else FAIL, "text": None if ok else text}


def _json(data: bytes | None) -> Any:
    if data is None:
        return None
    try:
        return loads(data.decode("utf-8"))
    except ValueError:
        return None


def _turns(data: bytes | None) -> list[tuple[Any, Any]] | None:
    if data is None:
        return None
    rows = []
    try:
        # Split only at "\n", as the record reader does. U+2028 can be in a JSON string.
        for line in data.decode("utf-8").split("\n"):
            if line.strip():
                row = loads(line)
                if isinstance(row, dict) and row.get("type") == "turn":
                    rows.append((row.get("said"), row.get("ok")))
    except ValueError:
        return None
    return rows


def _test_checks(
    declared: dict[str, Any],
    row: dict[str, Any] | None,
    inputs: dict[str, bytes],
    proof: dict[str, Any] | None,
    record: dict[str, Any],
    counted: dict[str, int | None],
    trust: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """The checks of one declared test. The first check that cannot use its records stops the
    list, so that no later check reads bytes that the seal does not cover. `record` gets the
    changed turns of a replay check. `counted` gets the count of each class that the verdict of
    the test uses, only if each check before `verdict` passed and verdict.json is the verdict
    that the check computes again."""
    name = declared["name"]
    if row is None or row.get("name") != name:
        return [_check("missing_test", False, "The ledger has no row for the test.")]
    want = declared["replay"]
    if trust is not None and want and want["recorded"] and proof and "base" in proof:
        value = row.get("replay")
        pin = value if isinstance(value, dict) else {}
        problem = _base_problem(want, pin, proof["base"], untrusted=True)
        if problem is not None and row.get("test") is None:
            return [_check("missing_base", False, problem)]
    if row.get("error") is not None or row.get("test") is None or proof is None:
        why = row.get("error") or "The test did not run."
        return [_check("missing_test", False, str(why))]
    checks = [_check("missing_test", True)]
    pinned: dict[str, Any] = row["files"] if isinstance(row.get("files"), dict) else {}
    copy = proof.get("copy") or {}
    data: dict[str, bytes | None] = proof.get("files") or {}
    form: str | None = None
    snapshot: bytes | None = None
    for key, body in inputs.items():
        if key in script.COPIES.values():
            snapshot, form = body, key
    problem = proof.get("seal")
    tap = [TAP] if declared["replay"] is not None else []
    needed = [*EVIDENCE, *tap, *([form] if form else [])]
    for file in needed:
        if problem:
            break
        problem = _pin_problem(file, pinned, copy, data)
    checks.append(_check("evidence", problem is None, problem))
    if problem is not None:
        return checks
    manifest = _json(data[verdict.MANIFEST])
    if not isinstance(manifest, dict):
        return [*checks, _check("verdict", False, "manifest.json is not a JSON object.")]
    sha = script.sha256(snapshot) if snapshot is not None else None
    recorded: dict[str, Any] = (
        manifest["script"] if isinstance(manifest.get("script"), dict) else {}
    )
    ok = (
        sha is not None
        and form is not None
        and recorded.get("file") == form
        and recorded.get("sha256") == sha
        and seal.sha256_of(data.get(form) or b"") == sha
    )
    checks.append(_check("script", ok, "The script copy of the test is not the declared script."))
    ok = manifest.get("entry_name") == declared["entry"] and _same_start(manifest, row)
    text = "The entry, the config or the spec of the test is not the one that the gate pinned."
    checks.append(_check("entry", ok, text))
    if trust is not None:
        text = "The test does not record the gate entry mode and a proven stop."
        checks.append(_check("entry_trust", gate_trust.proven(manifest), text))
    report = verdict.compute(row["test"], manifest, [], data[verdict.FINDINGS])
    stored = _json(data[verdict.FILE])
    if stored != report:
        text = f"{verdict.FILE} is not the verdict of {verdict.MANIFEST} and {verdict.FINDINGS}."
        checks.append(_check("verdict", False, text))
    else:
        # A failed check before `verdict` gives no count: the findings can then be those of
        # another script or another entry (SPEC.md section 7.15, #780).
        if all(c["verdict"] == PASS for c in checks):
            counted.update(gate_totals.counted(report))
        checks.append(_check("verdict", report["verdict"] == PASS, verdict.summary(report)))
    counts = {c["check"]: c["count"] for c in report["classes"]}
    over = [
        f"{c}: {'no valid count' if counts.get(c) is None else counts[c]}, the limit is {most}"
        for c, most in declared["limits"].items()
        if counts.get(c) is None or counts[c] > most
    ]
    checks.append(_check("limits", not over, "; ".join(over) + "."))
    audit = _json(data[AUDIT])
    ok = (
        isinstance(audit, dict)
        and type(audit.get("exit")) is int
        and audit["exit"] == 0
        and audit.get("breaks") == []
        and audit.get("errors") == []
    )
    checks.append(_check("audit", ok, "audit.json does not exit with 0 with no break and error."))
    try:
        messages = script.parse(snapshot or b"")[0]
    except script.ScriptError:
        messages = None
    turns = _turns(data[RELAY])
    ok = messages is not None and turns == [(m, True) for m in messages]
    text = "The relay record does not have one turn with a reply for each message of the script."
    checks.append(_check("turns", ok, text))
    late = _late_messages(snapshot, data[verdict.FINDINGS])
    if late is not None:
        text = "; ".join(
            f"Message {n} of the script has `during`, but {verdict.FINDINGS} does not show "
            f"that the entry got it during turn {n - 1}"
            for n in late
        )
        checks.append(_check("second_message", not late, text + "."))
    changed = bridge.gate_changed(manifest)
    checks.append(_check("codex_hooks", changed is None, f"The Codex hooks changed: {changed}"))
    if want is not None:
        checks += _replay_checks(want, row, proof, data, record, manifest, trust is not None)
    return checks


def _late_messages(snapshot: bytes | None, findings: bytes | None) -> list[int] | None:
    """The number of each message of a script with `during` (SPEC.md section 7.10) that the entry
    did not get during the turn before it: `second_messages` of findings.json has no row with
    its number as `turn` (section 8.3). None for a script with no `during`, or for a script that
    is not valid, because the check `turns` then fails."""
    try:
        during = script.timing(snapshot or b"")
    except script.ScriptError:
        return None
    wanted = [n for n, after in enumerate(during, 1) if after is not None]
    if not wanted:
        return None
    found = _json(findings)
    rows = found.get("second_messages") if isinstance(found, dict) else None
    got = [r.get("turn") for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    return [n for n in wanted if n not in got]


def _replay_checks(
    want: dict[str, Any],
    row: dict[str, Any],
    proof: dict[str, Any],
    data: dict[str, bytes | None],
    record: dict[str, Any],
    manifest: dict[str, Any],
    untrusted: bool = False,
) -> list[dict[str, Any]]:
    """The checks missing_base, recorded and changed_turns of a replay check. They compare the
    sealed relay and tap records of the base test and of the new test with the rule of `nookku
    replay` (SPEC.md section 7.10). `record` gets the count and the number of each changed
    turn. The check recorded is only for a test with the recorded backends of its base: the
    manifest of the new test must name the pinned records of the base as their source."""
    base = want["base"]
    value = row.get("replay")
    pin: dict[str, Any] = value if isinstance(value, dict) else {}
    found = proof.get("base")
    info: dict[str, Any] = found if isinstance(found, dict) else {}
    value = pin.get("files")
    files: dict[str, Any] = value if isinstance(value, dict) else {}
    problem = _base_problem(want, pin, info, untrusted)
    if problem is not None:
        return [_check("missing_base", False, problem)]
    out = [_check("missing_base", True)]
    if want["recorded"]:
        # The bridge writes the SHA-256 of each copy of a base record into the manifest of the
        # new test. The ledger pinned the same files before the first test.
        used = manifest.get("replay")
        copies = {n: sha for n, sha in files.items() if n in replay.COPIED}
        ok = isinstance(used, dict) and used.get("base") == base and used.get("files") == copies
        text = (
            f"The manifest of the test does not name the pinned records of the base test {base} "
            "as the source of its recorded backends."
        )
        out.append(_check("recorded", ok, text))
    try:
        old = replay.replies(Path(base), info["files"][RELAY], info["files"][TAP])
        new = replay.replies(Path(str(row["test"])), data[RELAY], data[TAP])
    except RecordError as e:
        return [*out, _check("changed_turns", False, f"A record is not valid: {e}")]
    turns = replay.changed_turns(old, new)
    record.update(changed=len(turns), turns=turns)
    numbers = ", ".join(str(n) for n in turns)
    text = f"{len(turns)} changed turns, the limit is {want['changed']}. The turns: {numbers}."
    return [*out, _check("changed_turns", len(turns) <= want["changed"], text)]


def _base_problem(
    want: dict[str, Any], pin: dict[str, Any], info: dict[str, Any], untrusted: bool
) -> str | None:
    base = want["base"]
    value = pin.get("files")
    files: dict[str, Any] = value if isinstance(value, dict) else {}
    problem = None
    if pin.get("base") != base:
        problem = "The ledger does not pin the declared base test."
    elif (pin.get("recorded") is True) != want["recorded"]:
        problem = "The ledger does not record the declared use of the recorded backends."
    elif not info.get("exists"):
        problem = f"The base test {base} does not exist."
    elif info.get("seal"):
        problem = info["seal"]
    else:
        # A recorded test also needs the manifest of the base, and each proxy record that the
        # ledger pins. A base with no such record pins none.
        needed = list(REPLAY_FILES)
        if untrusted:
            needed.append(verdict.MANIFEST)
        if want["recorded"]:
            others = [n for n in replay.COPIED if n not in REPLAY_FILES and n in files]
            needed = [verdict.MANIFEST, *REPLAY_FILES, *others]
        for file in needed:
            problem = problem or _pin_problem(file, files, info.get("copy") or {}, info["files"])
    if (
        problem is None
        and untrusted
        and not gate_trust.proven(_json(info["files"][verdict.MANIFEST]))
    ):
        problem = (
            f"The base test {base} does not record the untrusted entry mode and a proven stop."
        )
    return problem


def persona_of(body: bytes | None) -> dict[str, Any] | None:
    """The persona of a test in the result: the persona, the goal and the SHA-256 of the copy
    in inputs/ (SPEC.md section 7.15), or None if the copy is missing or not valid."""
    if body is None:
        return None
    try:
        found = simulated_user.parse(body)
    except simulated_user.PersonaError:
        return None
    return {"persona": found["persona"], "goal": found["goal"], "sha256": seal.sha256_of(body)}


def _older(report: dict[str, Any]) -> dict[str, Any]:
    """The result with no key persona in a test, as Nookku 0.5.9 and older wrote it."""
    tests = [{k: v for k, v in t.items() if k != "persona"} for t in report["tests"]]
    return {**report, "tests": tests}


class LedgerError(GateError):
    """A fault of run.json."""


def _ledger_trust(ledger: dict[str, Any]) -> dict[str, str] | None:
    if gate_trust.FIELD not in ledger:
        return None
    if ledger[gate_trust.FIELD] != gate_trust.ACCOUNT:
        raise LedgerError("run.json does not have a valid entry_trust")
    return gate_trust.ACCOUNT


def compute(
    gate: str,
    data: bytes,
    inputs: dict[str, dict[str, bytes]],
    ledger: dict[str, Any],
    evidence: dict[str, dict[str, Any]],
    proofs: dict[int, bytes] | None = None,
) -> dict[str, Any]:
    """The result of a gate run from the bytes of the gate file, the bytes of the inputs of each
    test, the ledger, the evidence of each test and the copy of each proof file, by its number
    from 1. It reads no file."""
    declared = parse(data)
    trust = _ledger_trust(ledger)
    if read_top(data).get(gate_trust.FIELD) is not None and trust is None:
        raise LedgerError("run.json does not record the required entry mode")
    declared_totals = parse_totals(data)
    rows: list[Any] = ledger["tests"] if isinstance(ledger.get("tests"), list) else []
    app_limits: list[set[str]] = []
    if trust is not None:
        for n, row in enumerate(rows, 1):
            listed = row.get("verdict_limits") if isinstance(row, dict) else None
            if not isinstance(listed, list) or not all(isinstance(name, str) for name in listed):
                raise LedgerError(f"run.json test row {n} has no valid verdict_limits")
            app_limits.append(set(listed))
    subject = ledger.get("subject")
    problems = []
    if ledger.get("v") != VERSION or ledger.get("gate") != gate:
        problems.append("run.json does not name this gate run.")
    if not isinstance(subject, str) or subject_problem(subject):
        problems.append("run.json has no valid subject.")
    if len(rows) != len(declared):
        problems.append("run.json does not have one row for each declared test.")
    ids = [r.get("test") for r in rows if isinstance(r, dict) and r.get("test") is not None]
    if len(ids) != len(set(ids)):
        problems.append("run.json names one test for 2 declared tests.")
    tests = []
    counted: dict[str, dict[str, int | None]] = {}
    for n, test in enumerate(declared):
        row = rows[n] if n < len(rows) and isinstance(rows[n], dict) else None
        proof = evidence.get(row["test"]) if row and isinstance(row.get("test"), str) else None
        record: dict[str, Any] = {"changed": None, "turns": None}
        used = counted.setdefault(test["name"], {})
        if trust is not None and proof is None:
            proof = evidence.get(f"skipped:{test['name']}")
        limits = app_limits[n] if n < len(app_limits) else set()
        checks = _test_checks(test, row, inputs.get(test["name"], {}), proof, record, used, trust)
        ok = all(c["verdict"] == PASS for c in checks)
        out: dict[str, Any] = {
            "name": test["name"],
            "test": row.get("test") if row else None,
            "verdict": PASS if ok else FAIL,
            "checks": checks,
        }
        if trust is not None:
            limited = gate_trust.entry_limits(test, declared_totals, limits)
            proved = _proved_entry_checks(limited, test, row, proof, checks)
            out[gate_trust.SUPPLIED] = sorted(limited - proved)
        if not any(c["check"] == gate_trust.FIELD and c["verdict"] == FAIL for c in checks):
            outside_failures.judge(out, proof)
        if test["persona"] is not None:
            out["persona"] = persona_of(inputs.get(test["name"], {}).get("persona"))
        if test["replay"] is not None:
            # The base test, the new test and the changed turns of the replay (SPEC.md 7.15).
            out["replay"] = {
                "base": test["replay"]["base"],
                "test": out["test"],
                "most": test["replay"]["changed"],
                **record,
            }
            if test["replay"]["recorded"]:
                # Only a test with the recorded backends has the key (SPEC.md 7.15, #758).
                out["replay"]["recorded"] = True
        tests.append(out)
    reasons: list[dict[str, Any]] = [
        {"test": t["name"], "check": c["check"]}
        for t in tests
        for c in t["checks"]
        # The checks of an inconclusive test are not reasons (outside_failures.judge).
        if c["verdict"] == FAIL and t["verdict"] == FAIL
    ]
    checked = gate_proofs.proof_results(parse_proofs(data), ledger, proofs or {}, problems)
    reasons += [{"proof": p["path"], "check": f["reason"]} for p in checked for f in p["failures"]]
    totals = gate_totals.total_results(declared_totals, tests, counted, problems)
    passed = not problems and not reasons
    waiting = outside_failures.waiting(tests)
    result = {
        "v": RESULT_VERSION,
        "gate": gate,
        "subject": subject if isinstance(subject, str) else None,
        "gate_sha256": seal.sha256_of(data),
        "verdict": FAIL if not passed else INCONCLUSIVE if waiting else PASS,
        "problems": problems,
        "reasons": reasons,
        "tests": tests,
    }
    if trust is not None:
        result[gate_trust.FIELD] = trust
    if waiting:
        # Only a result with an inconclusive test has the key, so an older folder verifies.
        result[INCONCLUSIVE] = waiting
    # Only a gate file with the key "proofs" gets the key in the result. Thus a result of a
    # gate file with no proof files is the same as before #572, and an older folder verifies.
    if "proofs" in read_top(data):
        result["proofs"] = checked
    # Only a gate file with the key "totals" gets the key in the result (#757).
    if "totals" in read_top(data):
        result["totals"] = totals
    return result


def verify(
    folder: Path, entry_trust: str | None = None
) -> tuple[dict[str, Any] | None, str | None]:
    """The result of a gate folder that a process can use, or None and the reason.

    The seal of the folder must be intact with a same copy. The process reads each file of the
    folder one time, and its SHA-256 must be the SHA-256 in the copy of the seal. Each pinned
    file of each test must have its pinned SHA-256. The result that the process computes again
    from these bytes must be result.json."""
    data, why = sealed_files(folder, "gate", (GATE_FILE, RUN, RESULT))
    if data is None:
        return None, why
    ledger, stored = _json(data[RUN]), _json(data[RESULT])
    if not isinstance(ledger, dict):
        return None, f"{RUN} is not a JSON object."
    if (
        isinstance(stored, dict)
        and gate_trust.FIELD in stored
        and stored[gate_trust.FIELD] != gate_trust.ACCOUNT
    ):
        return None, f"{RESULT} does not have a valid entry_trust."
    inputs: dict[str, dict[str, bytes]] = {}
    proofs: dict[int, bytes] = {}
    for name, body in data.items():
        parts = name.split("/")
        if len(parts) == 3 and parts[0] == INPUTS:
            inputs.setdefault(parts[1], {})[parts[2]] = body
        if len(parts) == 2 and parts[0] == PROOFS and parts[1].isdigit():
            proofs[int(parts[1])] = body
    try:
        _ledger_trust(ledger)
        report = compute(
            folder.name, data[GATE_FILE], inputs, ledger, read_evidence(ledger), proofs
        )
    except LedgerError as e:
        return None, str(e)
    except GateError as e:
        return None, f"{GATE_FILE} is not valid: {e}"
    problem = gate_trust.verify_lists(stored, report)
    if problem is not None:
        return None, problem
    if entry_trust is not None and report.get(gate_trust.FIELD, {}).get("mode") != entry_trust:
        return None, f"The result does not record the required entry mode {entry_trust}."
    if stored != report and stored == _older(report):
        # A result of Nookku 0.5.9 or older has no persona. Its other fields are the same.
        return stored, None
    if stored != report:
        why = f"{RESULT} is not the result of the sealed files and the test folders."
        failed = [
            f"{t['name']} {c['check']}: {c['text']}"
            for t in report["tests"]
            for c in t["checks"]
            if c["verdict"] == FAIL
        ] + [
            f"{p['path']} {f['reason']}: {f['text']}"
            for p in report.get("proofs", [])
            for f in p["failures"]
        ]
        return None, " ".join([why, *(f"The new result has {f}" for f in failed[:3])])
    return report, None


def sealed_files(
    folder: Path, kind: str, names: tuple[str, ...]
) -> tuple[dict[str, bytes] | None, str | None]:
    """The bytes of each file of the copy of the seal, from one read each, or None and the
    reason. The seal must be intact with a same copy, each SHA-256 must be the one of the copy,
    and the copy must cover each of names."""
    result = seal.verify(folder)
    if not result["intact"] or result["copy"] != "same":
        return None, f"The seal of the {kind} is not intact with a copy. {seal.summary(result)}"
    files = seal.copy_files(folder.name) or {}
    data: dict[str, bytes] = {}
    for name, sha in sorted(files.items()):
        try:
            data[name] = (folder / name).read_bytes()
        except OSError:
            return None, f"{name} cannot be read."
        if seal.sha256_of(data[name]) != sha:
            return None, f"{name} is not the file of the seal."
    for name in names:
        if name not in data:
            return None, f"The copy of the seal does not cover {name}."
    return data, None


def find(root: Path, gate: str | None) -> Path | None:
    """The gate folder of a gate id or a path, else the newest gate folder."""
    return find_in(folder_of(root), gate)


def find_in(top: Path, name: str | None) -> Path | None:
    """The folder of an id in top or a path, else the newest folder in top."""
    if name is not None:
        path = Path(name)
        if path.is_dir():
            return path
        found = top / name
        return found if state.is_test_id(name) and found.is_dir() else None
    folders = [p for p in top.iterdir() if p.is_dir()] if top.is_dir() else []
    return max(folders, key=lambda p: (p.stat().st_mtime_ns, p.name)) if folders else None


def _short(text: str, most: int = 60) -> str:
    """The text on one line, with at most `most` characters."""
    line = " ".join(text.split())
    return line if len(line) <= most else line[: most - 3] + "..."


def summary(report: dict[str, Any]) -> list[str]:
    """The lines of a result: one line for each test and one line with the verdict."""
    lines = []
    for test in report["tests"]:
        failed = [c for c in test["checks"] if c["verdict"] == FAIL]
        text = "; ".join(f"{c['check']}: {c['text']}" for c in failed)
        about = test["test"] or "no test"
        if "persona" in test:
            found = test["persona"]
            about += f", persona: {_short(found['persona']) if found else 'not valid'}"
        if test.get("replay", {}).get("recorded") is True:
            about += f", recorded backends of {test['replay']['base']}"
        lines.append(f"{test['name']} ({about}): {test['verdict']}. {text}")
    lines.extend(gate_trust.supplied_lines(report))
    for proof in report.get("proofs", []):
        text = "; ".join(f"{f['reason']}: {f['text']}" for f in proof["failures"])
        lines.append(f"Proof file {proof['path']}: {proof['verdict']}. {text}")
    for total in report.get("totals", []):
        got = "not provable" if total["count"] is None else f"{total['count']}, {total['verdict']}"
        where = gate_totals.scope(total)
        lines.append(f"Total {total['check']} in {where}: {got}. The limit is {total['most']}.")
    lines += [f"Problem: {p}" for p in report["problems"]]
    lines += outside_failures.summary(report)
    lines.append(f"Gate verdict: {report['verdict']}. Subject: {report['subject']}")
    return [line.rstrip() for line in lines]
