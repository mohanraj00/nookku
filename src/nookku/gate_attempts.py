"""The fixed plan of gate runs and the log of their attempts (SPEC.md section 7.21, #856).

`fix` writes `.nookku/plans/<digest>.json`. `run` checks a gate run against its plan, adds the
start row to `.nookku/attempts.jsonl`, runs the gate and adds the end row. The rules are in
`nookku.gate_plan`.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import IO, Any

from nookku import answer_key, gate, gate_plan, gate_write, policy, seal, state
from nookku.config import FILE as CONFIG_FILE
from nookku.config import ConfigError, move_old_state, read_config, spec_contents
from nookku.gate_file import parse, parse_cases, read_top, subject_problem
from nookku.gate_plan import PlanError, is_sha256
from nookku.gate_trust import FIELD
from nookku.record import json_text

PLANS = "plans"
LOG = "attempts.jsonl"


def plan_path(root: Path, sha: str) -> Path:
    return state.state(root) / PLANS / f"{sha}.json"


def read_plan(root: Path, sha: str) -> tuple[bytes, dict[str, Any]]:
    """The bytes and the value of a fixed plan. Raise PlanError if it is not the plan."""
    if not is_sha256(sha):
        raise PlanError("--plan must be a SHA-256 of 64 lowercase hex digits")
    try:
        data = plan_path(root, sha).read_bytes()
    except OSError as e:
        raise PlanError(f"cannot read the plan {sha}: {e}") from None
    if seal.sha256_of(data) != sha:
        raise PlanError(f"the plan file {sha}.json changed, its bytes have another SHA-256")
    return data, gate_plan.parse_fixed(data)


def _name(root: Path, path: Path) -> str:
    """The path of a file relative to the project folder."""
    return Path(os.path.relpath(path.resolve(), root.resolve())).as_posix()


def _digest(path: Path) -> str | None:
    try:
        return seal.sha256_of(path.read_bytes())
    except OSError:
        return None


def content(root: Path, gate_path: Path, data: bytes) -> tuple[dict[str, str], list[str]]:
    """The SHA-256 of each file that decides the result of a gate file, and each such file that
    cannot be read."""
    base = gate_path.absolute().parent
    files: list[Path] = []
    tests_dir = state.tests_dir(root)
    for test in parse(data):
        files += [base / test[key] for key in gate.FILE_KEYS if test[key] is not None]
        if test["answers"] is not None:
            files.append(base / test["answers"]["file"])
        if test["replay"] is not None:
            files.append(tests_dir / test["replay"]["base"] / seal.SEAL)
    cases = parse_cases(data)
    if cases is not None and cases["previous"] is not None:
        files.append(base / cases["previous"])
    try:
        spec = spec_contents(root, read_config(root).get("spec") or [])
        key = answer_key.declaration([(h["path"], b.decode("utf-8", "replace")) for h, b in spec])
    except ConfigError as e:
        raise PlanError(str(e)) from None
    files += [root / row["path"] for row, _ in spec]
    if key is not None:
        files.append(root / key["file"])
    files.append(root / CONFIG_FILE)
    # A project with no policy file has the default policy.
    rules = policy.path(root)
    if rules.exists():
        files.append(rules)
    found, missing = {}, []
    for path in files:
        sha = _digest(path)
        if sha is None:
            missing.append(_name(root, path))
        else:
            found[_name(root, path)] = sha
    return found, sorted(set(missing))


@contextmanager
def _locked(root: Path) -> Iterator[IO[bytes]]:
    """The open log with an exclusive lock. Another process waits for the lock. A symlink at the
    name is refused, because a tested entry can write in the state folder."""
    try:
        import fcntl
    except ImportError:
        raise PlanError("a gate plan needs the file lock of Linux or macOS") from None
    path = state.state(root) / LOG
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, "r+b") as log:
            fcntl.flock(log, fcntl.LOCK_EX)
            yield log
    except OSError as e:
        raise PlanError(f"cannot use the log of the attempts {path}: {e}") from None


def read_attempts(root: Path) -> tuple[bytes, list[dict[str, Any]]]:
    """The bytes of the log and its attempts. A project with no log has no attempt."""
    if not (state.state(root) / LOG).exists():
        return b"", []
    with _locked(root) as log:
        data = log.read()
    return data, gate_plan.read_log(data)


def _append(log: IO[bytes], data: bytes, row: dict[str, Any]) -> int:
    """Add a row after the rows `data`, put it on disk and return its number."""
    lines = data.split(b"\n")[:-1]
    seq = len(lines) + 1
    head: dict[str, Any] = {"v": gate_plan.VERSION, "seq": seq}
    head["before"] = seal.sha256_of(lines[-1]) if lines else None
    log.write(json_text(head | row).encode("utf-8") + b"\n")
    log.flush()
    os.fsync(log.fileno())
    return seq


def fix(
    root: Path, path: Path, subject: str, previous: str | None = None, reason: str | None = None
) -> tuple[str, dict[str, Any]]:
    """Write the fixed plan of a plan file. Return its digest and its value. Raise PlanError or
    GateError. Then no plan is written."""
    problem = subject_problem(subject) or move_old_state(root)
    if problem:
        raise PlanError(problem)
    if (previous is None) != (reason is None):
        raise PlanError("give --previous and --reason together")
    if previous is not None:
        gate_plan.previous_problem(previous, reason)
        read_plan(root, previous)
    try:
        plan = gate_plan.parse(path.read_bytes())
    except OSError as e:
        raise PlanError(f"cannot read the plan file {path}: {e}") from None
    for row in plan["gates"]:
        file = path.absolute().parent / row["path"]
        try:
            data = file.read_bytes()
        except OSError as e:
            raise PlanError(f"cannot read the gate file {row['path']}: {e}") from None
        try:
            gate_plan.conflict(data, row["groups"])
            if row["groups"] and read_top(data).get(FIELD):
                raise PlanError("a group does not permit the untrusted entry mode")
            found, missing = content(root, file, data)
        except gate.GateError as e:
            raise PlanError(f"{row['path']}: {e}") from None
        if missing:
            raise PlanError(f"{row['path']}: cannot read {', '.join(missing)}")
        row |= {"path": _name(root, file), "sha256": seal.sha256_of(data), "content": found}
    names = [row["path"] for row in plan["gates"]]
    if len(set(names)) != len(names):
        raise PlanError("2 paths of the plan file name the same gate file")
    plan["subject"] = subject
    plan["previous"] = None if previous is None else {"sha256": previous, "reason": reason}
    body = (json_text(plan, indent=1) + "\n").encode("utf-8")
    sha = seal.sha256_of(body)
    last = [
        s["plan"]
        for s in read_attempts(root)[1]
        if s["subject"] == subject and s["path"] in names and s["plan"] != sha
    ]
    if last and previous is None:
        raise PlanError(
            f"the log has an attempt of this subject with the plan {last[-1]}. A changed plan "
            "needs --previous SHA256 and --reason TEXT"
        )
    if last and previous not in last:
        raise PlanError(f"--previous must name a plan of an earlier attempt, such as {last[-1]}")
    target = plan_path(root, sha)
    target.parent.mkdir(parents=True, exist_ok=True)
    gate_write.replace(target, body)
    return sha, plan


class Attempt:
    """One attempt of a gate file of a plan. `gate.run` calls `begin` immediately before it makes
    the gate folder, so a run that is refused before that adds no row."""

    def __init__(
        self, root: Path, gate_path: Path, subject: str, sha: str, reason: str | None
    ) -> None:
        self.root, self.gate_path = root, gate_path
        self.sha, self.reason = sha, reason
        self.copy, self.plan = read_plan(root, sha)
        self.path = _name(root, gate_path)
        row = next((g for g in self.plan["gates"] if g["path"] == self.path), None)
        if row is None:
            raise PlanError(f"no test started: the plan does not have the gate file {self.path}")
        if self.plan["subject"] != subject:
            raise PlanError("no test started: the subject is not the subject of the plan")
        if reason is not None:
            gate_plan.one_line(reason, "--retry-reason")
        self.row: dict[str, Any] = row
        self.groups: list[dict[str, Any]] = row["groups"]
        self.named: dict[str, Any] = {}
        self.start: int | None = None

    def begin(self, data: bytes, untrusted: bool) -> bytes:
        """Check the files and the rule of the retry, and add the start row. Return the bytes of
        the plan. Raise PlanError. Then no row is added."""
        if untrusted and self.groups:
            raise PlanError(
                "no test started: a plan with groups takes no --entry-account and no --entry-pod"
            )
        if seal.sha256_of(data) != self.row["sha256"]:
            raise PlanError(f"no test started: {self.path} changed after the plan")
        with _locked(self.root) as log:
            rows = log.read()
            starts = gate_plan.read_log(rows)
            own = [s for s in starts if (s["plan"], s["path"]) == (self.sha, self.path)]
            why = gate_plan.refusal(self.plan["retry"], own, self.reason)
            if why is not None:
                raise PlanError(f"no test started: {why}")
            changes = gate_plan.changes(
                self.row["content"], content(self.root, self.gate_path, data)[0]
            )
            if changes:
                raise PlanError(f"no test started: {'; '.join(changes)}. A change needs a new plan")
            subject = self.plan["subject"]
            self.named = {
                "sha256": self.sha,
                "path": self.path,
                "attempt": len(own) + 1,
                "attempts": self.plan["retry"]["attempts"],
                "before": gate_plan.earlier(starts, subject, self.path),
            }
            row = {
                "type": "start",
                "ts": time.time(),
                "plan": self.sha,
                "path": self.path,
                "subject": subject,
                "attempt": len(own) + 1,
                "retry": self.reason,
            }
            self.start = _append(log, rows, row)
        return self.copy

    def end(self, folder: Path | None, error: str | None) -> None:
        """Add the end row, if the attempt has a start row."""
        if self.start is None:
            return
        outcome, sha = "error", None
        if folder is not None:
            report, error = gate.verify(folder)
            if report is not None:
                outcome = report["verdict"]
                sha = (seal.copy_files(folder.name) or {}).get(gate.RESULT)
        row = {
            "type": "end",
            "ts": time.time(),
            "start": self.start,
            "gate": None if folder is None else folder.name,
            "result_sha256": sha,
            "outcome": outcome,
            "error": error,
        }
        with _locked(self.root) as log:
            rows = log.read()
            gate_plan.read_log(rows)
            _append(log, rows, row)


def run(
    root: Path, gate_path: Path, subject: str, sha: str, reason: str | None, **more: Any
) -> tuple[Path, list[str]]:
    """Run a gate file of a plan as `gate.run` does, and log the attempt."""
    attempt = Attempt(root, gate_path, subject, sha, reason)
    try:
        folder, lines = gate.run(root, gate_path, subject, attempt=attempt, **more)
    except BaseException as e:
        # Also a stop signal (KeyboardInterrupt) is the end of the attempt.
        # An attempt whose end row cannot be written stays a start with no end.
        with suppress(PlanError):
            attempt.end(None, str(e) or "the gate run stopped")
        raise
    attempt.end(folder, None)
    return folder, lines
