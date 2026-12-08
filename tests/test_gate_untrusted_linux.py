"""Check the gate boundary with a second Linux account and a toy shop."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest
from test_runner_account_linux import _entry_setting

from nookku import discovery, gate, seal
from nookku.cli import main
from nookku.record import read_rows
from nookku.runner_account import PYTHON, AccountError, AccountRunner, NotStopped

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="the entry account needs Linux")
MODE = {"mode": "untrusted", "runner": "account"}

START = """import json, os, subprocess, sys, time
from pathlib import Path
home = Path.home()
root = Path.cwd()
scratch = Path(os.environ["NOOKKU_TEST_DIR"])
"""


class Shop:
    def __init__(self, top: Path, user: str) -> None:
        self.top, self.user = top, user
        self.root = top / "shop"
        self.root.mkdir(mode=0o755)
        self.state = self.root / ".nookku"
        self.state.mkdir(mode=0o700)
        self.tests = self.state / "tests"
        self.tests.mkdir(mode=0o700)
        self.gates = top / "gates"
        self.gates.mkdir(mode=0o755)
        self.file = self.gates / "gate.json"
        self.seals = top / "nookku-home"
        self.claude = top / "claude-home"
        self.codex = top / "codex-home"
        self.git = self.root / ".git"
        for path in (self.seals, self.claude, self.codex, self.git):
            path.mkdir(mode=0o700)
        self.app = self.root / "shop.py"
        self.config = self.state / "config.json"
        self.mark = top / "reference-home"
        self.mark.mkdir(mode=0o700)
        (self.gates / "shop.jsonl").write_text('{"said":"Is the mug in stock?"}\n')
        self.configure()
        self.plan()
        self.entry()

    def configure(self, **fields: Any) -> None:
        self.config.write_text(
            json.dumps({"entry": [PYTHON, "-I", "-S", "shop.py"], "otel": False, **fields})
        )

    def plan(self, *names: str, **fields: Any) -> None:
        self.file.write_text(
            json.dumps(
                {
                    "v": 1,
                    "tests": [
                        {"name": name, "script": "shop.jsonl"} for name in (names or ("stock",))
                    ],
                    **fields,
                }
            )
        )

    def entry(self, expression: str = '"In stock."', body: str = "") -> None:
        self.app.write_text(
            START + body + "\nfor line in sys.stdin:\n"
            "    request = json.loads(line)\n"
            f"    answer = {expression}\n"
            "    reply = answer if isinstance(answer, str) else json.dumps(answer)\n"
            '    print(json.dumps({"v": 1, "id": request["id"], "reply": reply}), flush=True)\n'
        )
        self.app.chmod(0o644)

    def run(
        self, capsys: pytest.CaptureFixture[str], *, untrusted: bool = True
    ) -> tuple[int, dict]:
        args = ["gate", "run", str(self.file), "--subject", "sha256:ab12", "--root", str(self.root)]
        if untrusted:
            args += ["--entry-account", self.user]
        code = main([*args, "--json"])
        return code, json.loads(capsys.readouterr().out)

    def result(
        self, capsys: pytest.CaptureFixture[str], *, untrusted: bool = True
    ) -> tuple[Path, dict]:
        code, out = self.run(capsys, untrusted=untrusted)
        assert code == 0, out
        return Path(out["gate"]), out["result"]

    def refuses(self, capsys: pytest.CaptureFixture[str], text: str) -> None:
        before = sorted(self.tests.iterdir())
        code, out = self.run(capsys)
        assert code == 2, out
        assert text in out["error"]
        assert not gate.folder_of(self.root).exists()
        assert sorted(self.tests.iterdir()) == before

    def folders(self, result: dict) -> list[Path]:
        return [self.tests / row["test"] for row in result["tests"]]

    def replies(self, result: dict) -> list[Any]:
        def value(reply: str) -> Any:
            try:
                return json.loads(reply)
            except ValueError:
                return reply

        return [
            value(row["reply"])
            for folder in self.folders(result)
            for _, row in read_rows("tap", folder / "tap.jsonl")
            if row.get("type") == "exchange"
        ]


@pytest.fixture
def shop(monkeypatch: pytest.MonkeyPatch) -> Iterator[Shop]:
    user = _entry_setting()
    with TemporaryDirectory(dir="/tmp", prefix="nookku-gate-") as folder:
        top = Path(folder)
        top.chmod(0o755)
        shop = Shop(top, user)
        for var, path in (
            ("NOOKKU_HOME", shop.seals),
            ("CLAUDE_CONFIG_DIR", shop.claude),
            ("CODEX_HOME", shop.codex),
            ("HOME", shop.mark),
        ):
            monkeypatch.setenv(var, str(path))
        yield shop


def test_the_entry_cannot_change_trusted_files_or_the_tap(
    shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    targets = [shop.root, shop.git, shop.state, shop.tests, shop.seals, shop.claude, shop.codex]
    for directory in targets:
        (directory / "stock").write_text("mug")
    shop.entry(
        "answers",
        f"""
def attempt(action):
    try:
        action()
    except (PermissionError, FileNotFoundError):
        return False
    return True

answers = []
for directory in {list(map(str, targets))!r}:
    path = Path(directory) / "stock"
    answers.append([
        attempt(lambda: path.write_text("changed")),
        attempt(lambda: os.chmod(path, 0o666)),
        attempt(lambda: path.rename(path.with_suffix(".new"))),
        attempt(lambda: os.link(path.with_suffix(".new"), path)),
    ])
""",
    )
    folder, result = shop.result(capsys)
    assert shop.replies(result) == [[[False] * 4 for _ in targets]]
    assert gate.verify(folder, "untrusted")[0] == result

    # Use the test id from the bridge to name the protected records while a test runs.
    shop.entry(
        "answers",
        f"""
test = os.environ["NOOKKU_TEST_ID"]
targets = [
    Path({str(shop.state)!r}) / "current.json",
    Path({str(shop.tests)!r}) / test / "tap.jsonl",
]
answers = []
""",
    )
    shop.app.write_text(
        shop.app.read_text().replace(
            "    print(json.dumps",
            """    for path in targets:
        try:
            with path.open("a") as out:
                if path.name == "tap.jsonl":
                    out.write("\\n")
            answers.append(True)
        except PermissionError:
            answers.append(False)
    print(json.dumps""",
        )
    )
    folder, result = shop.result(capsys)
    assert shop.replies(result) == [[False, False]]
    assert gate.verify(folder)[0] == result
    tap = shop.folders(result)[0] / "tap.jsonl"
    with tap.open("a") as out:
        out.write("\n")
    assert main(["gate", "verify", str(folder)]) == 2
    capsys.readouterr()

    shop.entry(
        "all(answers)",
        f"""
answers = []
for directory in {list(map(str, targets))!r}:
    path = Path(directory) / "stock"
    path.write_text("changed")
    os.chmod(path, 0o644)
    moved = path.rename(path.with_suffix(".new"))
    os.link(moved, path)
    answers.append(path.read_text() == "changed")
""",
    )
    _, control = shop.result(capsys, untrusted=False)
    assert shop.replies(control) == [True]


def test_each_test_has_its_own_empty_scratch(
    shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    shop.plan("stock", "returns", entry_trust="untrusted")
    shop.entry(
        "answer",
        """
answer = {"files": sorted(p.name for p in home.iterdir()),
          "same": home == scratch == Path(os.environ["TMPDIR"]),
          "cwd": str(root), "home": str(home)}
(home / "marker").touch()
""",
    )
    _, result = shop.result(capsys)
    a, b = shop.replies(result)
    assert a["files"] == b["files"] == []
    assert a["same"] and b["same"] and a["cwd"] == b["cwd"] == str(shop.root)
    assert a["home"] != b["home"]

    shop.plan("stock", "returns")
    _, control = shop.result(capsys, untrusted=False)
    assert [row["files"] for row in shop.replies(control)] == [[], ["marker"]]


def test_copy_refusal_stops_the_gate_and_copies_no_file(
    shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    shop.plan("stock", "returns")
    record = shop.state / "reference"
    record.write_text("stock of the blue mug")
    shop.entry(
        body=f"""
folder = scratch / "app-state"
folder.mkdir()
(folder / "state").write_text("some state")
(folder / "ref").symlink_to({str(record)!r})
"""
    )
    code, out = shop.run(capsys)
    assert code == 1
    assert out["result"]["verdict"] == "fail"
    _, returns = out["result"]["tests"]
    assert returns["test"] is None
    [test] = shop.tests.iterdir()
    assert not (test / "app-state").exists()
    assert not (test / seal.SEAL).exists()
    assert not (shop.state / "current.json").exists()

    # The same link follows its target if the copy uses the tester's rights.
    src = shop.top / "copy-control"
    src.mkdir()
    (src / "ref").symlink_to(record)
    shutil.copytree(src, shop.top / "unsafe-copy")
    assert (shop.top / "unsafe-copy/ref").read_text() == record.read_text()

    shop.entry(
        body="""
folder = scratch / "app-state"
folder.mkdir()
(folder / "state").write_text("some state")
path = home / ".claude/projects/shop/3193f640-2f6f-424c-a05d-c14718eadf32.jsonl"
path.parent.mkdir(parents=True)
path.write_text("{}\\n")
"""
    )
    shop.configure(models=["claude-code"])
    _, result = shop.result(capsys)
    for test in shop.folders(result):
        manifest = json.loads((test / "manifest.json").read_bytes())
        assert manifest["entry_stopped"] is True
        assert sorted(manifest["entry_supplied"]) == [
            ".claude/projects/shop/3193f640-2f6f-424c-a05d-c14718eadf32.jsonl",
            "app-state/state",
        ]
        assert manifest["model_sessions"][0]["file"].startswith(".claude/projects/")
        assert seal.verify(test)["intact"]


def test_the_entry_gets_only_the_selected_variables(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SHOP_REGION", "test")
    monkeypatch.setenv("SHOP_CANARY", "test")
    shop.configure(entry_env=["SHOP_REGION"])
    shop.entry(
        "names",
        """
names = sorted(item.split(b"=", 1)[0].decode()
               for item in Path("/proc/self/environ").read_bytes().split(b"\\0") if item)
""",
    )
    _, result = shop.result(capsys)
    expected = ["HOME", "NOOKKU_TEST_DIR", "NOOKKU_TEST_ID", "SHOP_REGION", "TMPDIR"]
    assert shop.replies(result) == [expected]

    shop.entry('"SHOP_CANARY" in os.environ')
    _, control = shop.result(capsys, untrusted=False)
    assert shop.replies(control) == [True]


def test_the_stop_proof_covers_a_child_in_another_session(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    shop.plan("stock", "returns")
    shop.entry(
        body="""
child = subprocess.Popen(
    [sys.executable, "-I", "-S", "-c",
     "import os, time; os._exit(0) if os.fork() else time.sleep(30)"],
    start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)
"""
    )
    observed: list[list[int]] = []
    stop = AccountRunner.stop

    def checked(runner: AccountRunner, proc: subprocess.Popen[bytes], grace: float) -> None:
        # Wait for the entry to exit. The child has its own session, so a group stop
        # of the entry would leave it alive.
        assert proc.stdin is not None
        proc.stdin.close()
        proc.wait(timeout=grace)
        observed.append(runner._scan())
        stop(runner, proc, grace)
        assert runner._scan() == []

    monkeypatch.setattr(AccountRunner, "stop", checked)
    _, result = shop.result(capsys)
    assert len(observed) == len(result["tests"]) == 2
    assert all(observed)

    def no_proof(runner: AccountRunner, proc: subprocess.Popen[bytes], grace: float) -> None:
        stop(runner, proc, grace)
        raise NotStopped([])

    monkeypatch.setattr(AccountRunner, "stop", no_proof)
    code, out = shop.run(capsys)
    assert code == 1
    assert out["result"]["verdict"] == "fail"
    assert out["result"]["tests"][1]["test"] is None


def test_a_proof_in_a_writable_folder_is_missing(
    shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    proof = shop.top / "proofs"
    proof.mkdir()
    proof.chmod(0o777)
    (proof / "stock.json").write_text("{}")
    shop.plan(proofs=[{"path": "../proofs/stock.json", "max_age": 3600}])
    code, out = shop.run(capsys)
    assert code == 1
    [row] = out["result"]["proofs"]
    [failure] = row["failures"]
    assert failure["reason"] == "missing"
    assert "stock.json" in failure["text"]
    assert not (Path(out["gate"]) / "proofs/1").exists()
    _, control = shop.result(capsys, untrusted=False)
    assert control["proofs"][0]["verdict"] == "pass"
    proof.chmod(0o755)
    _, fixed = shop.result(capsys)
    assert fixed["proofs"][0]["verdict"] == "pass"


def test_a_trusted_test_cannot_stand_in_for_an_untrusted_test(
    shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    old_folder, _ = shop.result(capsys, untrusted=False)
    assert main(["gate", "verify", str(old_folder), "--entry-trust", "untrusted"]) == 2
    capsys.readouterr()

    folder, result = shop.result(capsys)
    assert result["entry_trust"] == MODE
    assert main(["gate", "verify", str(folder), "--entry-trust", "untrusted"]) == 0
    capsys.readouterr()
    # The old test passes its original checks. Substitute it in the new gate ledger.
    run = folder / "run.json"
    ledger = json.loads(run.read_bytes())
    [previous] = json.loads((old_folder / "run.json").read_bytes())["tests"]
    ledger["tests"] = [previous]
    run.write_text(json.dumps(ledger))
    seal.write(folder)
    assert main(["gate", "verify", str(folder), "--entry-trust", "untrusted"]) == 2
    assert "entry_trust" in capsys.readouterr().out
    del ledger["entry_trust"]
    data = (folder / "gate.json").read_bytes()
    inputs = {"stock": {"script.jsonl": (folder / "inputs/stock/script.jsonl").read_bytes()}}
    assert (
        gate.compute(folder.name, data, inputs, ledger, gate.read_evidence(ledger))["verdict"]
        == "pass"
    )


@pytest.mark.parametrize(
    "attr,mode,right",
    [
        ("root", 0o777, "write"),
        ("git", 0o777, "write"),
        ("state", 0o702, "write"),
        ("tests", 0o702, "write"),
        ("seals", 0o702, "write"),
        ("gates", 0o777, "write"),
        ("claude", 0o777, "write"),
        ("codex", 0o777, "write"),
        ("state", 0o755, "read"),
        ("tests", 0o755, "read"),
        ("seals", 0o755, "read"),
    ],
)
def test_access_to_a_protected_path_refuses_before_the_first_test(
    shop: Shop,
    capsys: pytest.CaptureFixture[str],
    attr: str,
    mode: int,
    right: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = getattr(shop, attr)
    if attr == "tests":
        path = shop.top / "outside-tests"
        path.mkdir(mode=0o700)
        shop.tests = path
        # --tests-dir and the environment select the same path.
        monkeypatch.setenv("NOOKKU_TESTS_DIR", str(path))
    original = path.stat().st_mode & 0o777
    path.chmod(mode)
    shop.refuses(capsys, f"can {right} '{path}'")
    path.chmod(original)
    shop.result(capsys)


def test_missing_env_and_stdio_wrapper_refuse_before_the_first_test(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    shop.configure(entry_env=["SHOP_NOT_SET"])
    shop.refuses(capsys, "the variable SHOP_NOT_SET")
    shop.result(capsys, untrusted=False)
    monkeypatch.setenv("SHOP_NOT_SET", "test")
    # Remove the gate folder so both refusals can prove that they did not create it.
    shutil.rmtree(gate.folder_of(shop.root))
    empty = {name: [] for name in discovery.LISTS}
    server = {
        "name": "stock",
        "transport": "stdio",
        "env": "STOCK_COMMAND",
        "command": [PYTHON, "stock.py"],
        "url": None,
    }
    real = discovery.pending
    monkeypatch.setattr(
        discovery,
        "pending",
        lambda _: {**real(shop.root), "answer": {**empty, "mcp_servers": [server]}},
    )
    shop.refuses(capsys, "cannot record the stdio MCP server stock")
    server["env"] = None
    shop.result(capsys)


def test_a_readable_answer_key_refuses_before_the_first_test(
    shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    spec = shop.root / "APP_SPEC.md"
    spec.write_text("## Answer key\n\n| File | Match |\n| --- | --- |\n| key.json | exact |\n")
    key = shop.root / "key.json"
    key.write_text(
        '{"v":1,"source":"stock","version":"toy","answers":'
        '[{"question":"Is the mug in stock?","answer":"In stock."}]}'
    )
    shop.configure(spec=[spec.name])
    key.chmod(0o644)
    shop.refuses(capsys, f"can read '{key}'")
    key.chmod(0o600)
    shop.result(capsys)


@pytest.mark.parametrize("point", ["check_idle", "check_runtime"])
def test_a_runner_refusal_keeps_its_text_and_makes_no_gate_folder(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, point: str
) -> None:
    message = "the entry account has live process IDs [10]. Stop them first"

    def refusal(*args: object, **kwargs: object) -> None:
        raise AccountError(message)

    with monkeypatch.context() as fault:
        fault.setattr(AccountRunner, point, refusal)
        shop.refuses(capsys, message)
    shop.result(capsys)


@pytest.mark.parametrize("recorded", [False, True])
def test_replay_requires_an_untrusted_base(
    shop: Shop, capsys: pytest.CaptureFixture[str], recorded: bool
) -> None:
    _, trusted = shop.result(capsys, untrusted=False)
    _, untrusted = shop.result(capsys)
    for base, expected in ((trusted, 1), (untrusted, 0)):
        test = base["tests"][0]["test"]
        shop.plan(
            tests=[
                {
                    "name": "stock",
                    "script": "shop.jsonl",
                    "replay": {
                        "base": test,
                        "changed": 0,
                        "recorded": recorded,
                    },
                }
            ]
        )
        code, out = shop.run(capsys)
        assert code == expected, out
        [row] = out["result"]["tests"]
        [check] = [c for c in row["checks"] if c["check"] == "missing_base"]
        assert check["verdict"] == ("pass" if expected == 0 else "fail")
        if recorded and expected:
            assert row["test"] is None
        ledger = json.loads((Path(out["gate"]) / gate.RUN).read_bytes())
        assert "manifest.json" in ledger["tests"][0]["replay"]["files"]


def test_the_tap_closes_between_the_stop_proof_and_the_copy(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from nookku.stdio import StdioTap

    events = []
    stop = AccountRunner.stop
    close = StdioTap.server_close
    collect = AccountRunner.collect
    seal_test = seal.write

    def stopped(runner: AccountRunner, proc: subprocess.Popen[bytes], grace: float) -> None:
        stop(runner, proc, grace)
        events.append("proof")

    def closed(tap: StdioTap) -> None:
        close(tap)
        events.append("tap closed")

    def copied(runner: AccountRunner, scratch: Path, to: Path, **kw: Any) -> list[str]:
        names = collect(runner, scratch, to, **kw)
        events.append("copy")
        return names

    def sealed(folder: Path) -> str | None:
        if folder.parent == shop.tests:
            events.append("seal")
        return seal_test(folder)

    monkeypatch.setattr(AccountRunner, "stop", stopped)
    monkeypatch.setattr(StdioTap, "server_close", closed)
    monkeypatch.setattr(AccountRunner, "collect", copied)
    monkeypatch.setattr(seal, "write", sealed)
    shop.result(capsys)
    assert events == ["proof", "tap closed", "copy", "seal"]


def test_write_check_time_on_the_checkout(shop: Shop) -> None:
    import time

    with AccountRunner(shop.user) as runner:
        runner.check_idle()
        start = time.perf_counter()
        runner.check_paths(trees=(Path(__file__).resolve().parents[1],))
        print(f"Checkout write check: {time.perf_counter() - start:.3f} s")


def test_account_identity_and_lock_refuse_with_no_gate_folder(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, reason in (
        ("root", "use an entry account other than root or the gate account"),
        ("nookku-test-no-such-account", "the entry account does not exist"),
    ):
        with monkeypatch.context() as fault:
            fault.setattr(shop, "user", name)
            shop.refuses(capsys, reason)
    with AccountRunner(shop.user):
        shop.refuses(capsys, "another run holds the entry account lock")
    shop.result(capsys)
