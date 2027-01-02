"""Run a scripted test through its bridge (SPEC.md section 7.10)."""

from __future__ import annotations

import os
import signal
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

from nookku import bridge, script, seal, state
from nookku.bridge_runtime import running
from nookku.record import Writer
from nookku.runner_pod import EntryRunner
from nookku.state import manifest_of
from nookku.structured_input import StructuredInput
from nookku.structured_input import fields as input_fields


class Limit:
    """The time limit of all the tests of a fault variant (SPEC.md section 7.15). At the limit,
    the bridge gets the signal to end its test, so it stops the entry and its process group."""

    def __init__(self, seconds: float) -> None:
        self._end = time.monotonic() + seconds
        self.fired = False

    def expired(self) -> bool:
        """True if no time is left. Then no other test starts."""
        self.fired = self.fired or time.monotonic() >= self._end
        return self.fired

    def left(self) -> float:
        return max(0.0, self._end - time.monotonic())

    def watch(self, cur: dict[str, Any]) -> threading.Timer:
        timer = threading.Timer(self.left(), self._stop, [cur])
        timer.daemon = True
        timer.start()
        return timer

    def _stop(self, cur: dict[str, Any]) -> None:
        self.fired = True
        # The bridge is a child of this process. Popen sends no signal after it reaped the child,
        # so the signal cannot go to a new process with the same pid.
        proc = state._children.get(cur["pid"])
        if proc is not None:
            with suppress(ProcessLookupError):
                proc.send_signal(signal.SIGTERM)


@contextmanager
def _running(
    root: Path,
    script_path: Path,
    entry_name: str | None,
    egress: dict[str, Any] | None,
    play: Path | None,
    account: EntryRunner | None,
    entry_env: dict[str, str] | None,
    answers: tuple[Path, dict[str, Any]] | None,
    limit: Limit | None,
    environ: dict[str, str] | None,
) -> Iterator[dict[str, Any]]:
    if account is None:
        cur = bridge.start(
            root,
            entry_name=entry_name,
            script_path=script_path,
            egress=egress,
            play=play,
            answers=answers,
            owned=True,
            limit=limit,
            environ=environ,
        )
        timer = None if limit is None else limit.watch(cur)
        try:
            yield cur
        finally:
            try:
                if limit is not None and timer is not None:
                    # The timer can be late, so read the clock before the end of the timer.
                    limit.expired()
                    timer.cancel()
                    timer.join()
                # After the time limit, the bridge can end the test before this call.
                ended = bridge.end(root, find_stopped=False)
            finally:
                # A stop signal of the gate can interrupt the end of the test.
                bridge.release(root, Path(cur["dir"]), cur["pid"])
            cur["manifest"] = ended or manifest_of(Path(cur["dir"])) or {}
    else:
        folder, _ = bridge._prepare_start(
            root, entry_name, script_path, egress, None, play, answers, environ
        )
        with running(
            root,
            folder.name,
            None,
            entry_name=entry_name,
            script_source=str(script_path.resolve()),
            play_base=None if play is None else play.name,
            account=account,
            entry_env=entry_env,
            environ=environ,
        ) as cur:
            yield cur


def _append(root: Path, folder: Path, row: dict[str, Any]) -> bool:
    """Write a relay row. If the bridge ended the test already, for example at a time limit, write
    nothing and return False: a row after the seal breaks the seal. The bridge holds the send lock
    from the start of the end until the seal, so the row cannot come between them."""
    sends = state.lock_sends(root)
    try:
        if (folder / seal.SEAL).exists():
            return False
        Writer(folder / "relay.jsonl").append(row)
        return True
    finally:
        os.close(sends)


def run_script(
    root: Path,
    script_path: Path,
    entry_name: str | None = None,
    egress: dict[str, Any] | None = None,
    gate: bool = False,
    play: Path | None = None,
    account: EntryRunner | None = None,
    entry_env: dict[str, str] | None = None,
    answers: tuple[Path, dict[str, Any]] | None = None,
    limit: Limit | None = None,
    environ: dict[str, str] | None = None,
) -> tuple[bool, list[str], Path]:
    """Run a scripted test (SPEC.md section 7.10). With `play`, the test is a replay with the
    recorded backends of that base test folder. With `answers`, the test is a gate test with its
    own answer key: the copy of the key file and the manifest key (SPEC.md section 7.15). With
    `environ`, the bridge and its entry get only these variables (section 7.22). With `account`,
    the entry gets only `entry_env` and the variables that the bridge makes. Return (passed, the
    report lines, the test folder). With gate, a verdict that is not `pass` also
    fails the run (SPEC.md section 7.14).

    Each message of the script goes to the entry byte for byte, as a relay row with the harness
    script. The lines name the test, the count of turns, the audit and the trace. They do not
    give the replies: the evaluation reads the records. The run stops at the first turn with no
    reply, and the audit then reports each message that was not sent."""
    try:
        _, _, data = script.read(script_path)
        messages, during = script.inputs(data), script.timing(data)
    except script.ScriptError as e:
        raise bridge.BridgeError(str(e)) from None
    if (
        any(isinstance(message, StructuredInput) for message in messages)
        and not bridge.load_config(root, entry_name, read_key=False).structured_input
    ):
        raise bridge.BridgeError("the selected entry does not declare structured input")
    with _running(
        root, script_path, entry_name, egress, play, account, entry_env, answers, limit, environ
    ) as cur:
        folder = Path(cur["dir"])
        sent, failed = 0, None
        while sent < len(messages) and failed is None and not (limit and limit.fired):
            after = during[sent + 1] if sent + 1 < len(messages) else None
            if after is None:
                results = [bridge.send(cur, messages[sent])]
            else:
                # The next message goes to the entry during this turn (SPEC.md section 7.10).
                results = bridge._send_pair(cur, messages[sent], messages[sent + 1], after, limit)
            for shown, ok in results:
                row = {"type": "turn", "harness": "script", **input_fields(messages[sent], "said")}
                if not _append(root, folder, {**row, "shown": shown, "ok": ok}):
                    failed = failed or sent + 1
                    break
                sent += 1
                if not ok and failed is None:
                    failed = sent
        time.sleep(2 * bridge.POLL)
    manifest = cur["manifest"] if account is None else manifest_of(folder) or {}
    lines = [f"Test {cur['test']}: {cur['dir']}", f"Turns: {sent} of {len(messages)} messages"]
    # The audit can be clean when the last message got no reply, so name the turn here.
    first = (
        None if failed is None else f"The entry sent no reply to message {failed} of the script."
    )
    late = bridge._late(folder, during[:sent])
    passed, lines, folder = bridge._report(folder, manifest, lines, first or late, gate)
    if first is not None and late is not None:
        lines.append(f"FAIL: {late}")
    if failed is not None and "entry_diagnostic" in cur:
        print(cur["entry_diagnostic"](), file=sys.stderr)
    return passed, lines, folder
