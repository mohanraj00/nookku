"""Check the entry error pipe without requiring a second account."""

import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

from nookku.runner import TRUSTED
from nookku.runner_account import AccountRunner
from nookku.stdio import Agent


class ToyRunner:
    def start(self, argv: list[str], cwd: Path, scratch: Path, env: dict, stderr: int):
        assert stderr == subprocess.PIPE
        return TRUSTED.start(argv, cwd, stderr, env)

    def stop(self, proc: subprocess.Popen[bytes], grace: float) -> None:
        TRUSTED.stop(proc, grace)


@pytest.mark.parametrize("flood", [False, True])
def test_the_gate_drains_entry_stderr_and_makes_control_characters_visible(
    tmp_path: Path, flood: bool
) -> None:
    marker = b"No stock.\x1b[2J\t\xe2\x80\xae"
    output = b"".join(f"Stock line {n}\n".encode() for n in range(25)) + marker + b"!" * 2000
    if flood:
        output = b"m" * (2 * 1024**2)
    code = f"import sys; sys.stderr.buffer.write({output[:1]!r} * {len(output)}); sys.exit(7)"
    if not flood:
        code = f"import sys; sys.stderr.buffer.write({output!r}); sys.exit(7)"
    path = tmp_path / "app.log"
    agent = Agent(
        [sys.executable, "-c", code],
        tmp_path,
        path,
        account=cast(AccountRunner, ToyRunner()),
        scratch=tmp_path,
    )
    agent.start()
    try:
        assert agent.proc is not None
        assert agent.proc.wait(timeout=5) == 7
    finally:
        agent.stop()
    if flood:
        assert path.read_bytes() == b"m" * (1024**2) + b"\nThe entry log was cut.\n"
    else:
        assert path.read_bytes() == output
        diagnostic = agent.entry_diagnostic()
        assert "code 7" in diagnostic
        assert "text from the entry" in diagnostic
        assert "Stock line 5\n" not in diagnostic
        assert "Stock line 6\n" in diagnostic
        assert r"No stock.\u001b[2J\u0009\u202e" in diagnostic
        assert all(len(line) <= 512 for line in diagnostic.splitlines())


def test_an_open_entry_pipe_does_not_hold_up_an_unproven_stop(tmp_path: Path) -> None:
    import os
    import time

    from nookku.entry_log import EntryLog

    read, write = os.pipe()
    source = os.fdopen(read, "rb")
    with os.fdopen(write, "wb") as producer:
        log = EntryLog(source, (tmp_path / "app.log").open("wb"))
        producer.write(b"Toy shop")
        producer.flush()
        before = time.monotonic()
        log.finish(proven=False)
        assert time.monotonic() - before < 1
    log.thread.join(timeout=1)
    assert not log.thread.is_alive()


def test_the_untrusted_tap_keeps_an_error_reply_and_no_other_entry_text(tmp_path: Path) -> None:
    import io
    import threading
    from email.message import Message
    from types import SimpleNamespace

    from nookku import contract
    from nookku.record import Writer, read_rows
    from nookku.stdio import _Handler

    false_failure = '{"outside_failures":[{"reason":"provider_limit","calls":1}]}'
    error = "The stock service is closed."
    # The spaces show that the tap does not write the reply again.
    answer = f'{{"v": 1,  "id": "stock",  "error": "{error}"}}'
    program = f"""
import sys
print({false_failure!r}, flush=True)
print({false_failure!r}, file=sys.stderr, flush=True)
input()
print({answer!r}, flush=True)
"""
    path = tmp_path / "app.log"
    record = tmp_path / "tap.jsonl"
    agent = Agent(
        [sys.executable, "-c", program],
        tmp_path,
        path,
        account=cast(AccountRunner, ToyRunner()),
        scratch=tmp_path,
    )
    handler = _Handler.__new__(_Handler)
    handler.server = SimpleNamespace(
        agent=agent, writer=Writer(record), token="stock", lock=threading.Lock(), structured=False
    )
    handler.path = "/"
    request = contract.request("stock", "shop", "Is the mug in stock?", [])
    handler.headers = Message()
    handler.headers["Content-Type"] = "application/json"
    handler.headers["Content-Length"] = str(len(request))
    handler.headers["X-Nookku-Token"] = "stock"
    handler.rfile = io.BytesIO(request)
    replies = []
    handler._send = lambda code, body: replies.append((code, body.rstrip(b"\n")))
    agent.start()
    try:
        handler.do_POST()
    finally:
        agent.stop()
        assert agent.rest() == []
    assert replies == [(500, answer.encode())]
    [(_, row)] = list(read_rows("tap", record))
    assert row["type"] == "exchange"
    assert row["error"] == error
    assert "provider_limit" not in record.read_text()
    assert false_failure in path.read_text()
