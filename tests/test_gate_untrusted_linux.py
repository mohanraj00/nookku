"""Check the gate boundary with a second Linux account and a toy shop."""

from __future__ import annotations

import importlib.util
import json
import shutil
import socket
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest
import toy_access_database
from test_runner_account_linux import _entry_setting

from nookku import bridge, discovery, gate, seal
from nookku.cli import main
from nookku.record import read_rows
from nookku.runner_account import PYTHON, AccountError, AccountRunner, NotStopped

ROOT = Path(__file__).resolve().parent.parent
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
        for path in (self.seals, self.claude, self.codex):
            path.mkdir(mode=0o700)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.git.chmod(0o700)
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

    def entry(self, expression: str = '"In stock."', body: str = "", turn: str = "") -> None:
        self.app.write_text(
            START + body + "\nfor line in sys.stdin:\n"
            "    request = json.loads(line)\n" + turn + f"    answer = {expression}\n"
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
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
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

    # The first turn makes the tap record. The gate confirms both paths before turn 2.
    (shop.gates / "shop.jsonl").write_text(
        '{"said":"Is the mug in stock?"}\n{"said":"Can I buy it?"}\n'
    )
    send = bridge.send

    def check_paths(cur: dict, message: str, **kw: Any) -> tuple[str, bool]:
        if message == "Can I buy it?":
            assert (shop.state / "current.json").is_file()
            assert (Path(cur["dir"]) / "tap.jsonl").is_file()
        return send(cur, message, **kw)

    monkeypatch.setattr(bridge, "send", check_paths)

    def attempt_open(*, append: bool) -> None:
        shop.entry(
            '"In stock." if request["message"] != "Can I buy it?" else answers',
            f"""
test = os.environ["NOOKKU_TEST_ID"]
targets = [
    Path({str(shop.state)!r}) / "current.json",
    Path({str(shop.tests)!r}) / test / "tap.jsonl",
]
""",
            turn=f"""
    answers = []
    if request["message"] == "Can I buy it?":
        for path in targets:
            try:
                with path.open("a") as out:
                    if {append!r} and path.name == "tap.jsonl":
                        out.write("\\n")
                answers.append(True)
            except PermissionError:
                answers.append(False)
""",
        )

    attempt_open(append=True)
    folder, result = shop.result(capsys)
    assert shop.replies(result) == ["In stock.", [False, False]]
    assert gate.verify(folder)[0] == result
    tap = shop.folders(result)[0] / "tap.jsonl"
    with tap.open("a") as out:
        out.write("\n")
    assert main(["gate", "verify", str(folder)]) == 2
    capsys.readouterr()

    attempt_open(append=False)
    _, control = shop.result(capsys, untrusted=False)
    assert shop.replies(control) == ["In stock.", [True, True]]
    (shop.gates / "shop.jsonl").write_text('{"said":"Is the mug in stock?"}\n')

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
            "app.log",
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
    previous["verdict_limits"] = []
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


def test_missing_env_refuses_before_the_first_test(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    shop.configure(entry_env=["SHOP_NOT_SET"])
    shop.refuses(capsys, "the variable SHOP_NOT_SET")
    shop.result(capsys, untrusted=False)
    monkeypatch.setenv("SHOP_NOT_SET", "test")
    shop.result(capsys)


STOCK_COMMAND = "STOCK_COMMAND"
MCP_CALL = '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"check_stock"}}\n'


def stock_stdio(shop: Shop, program: str, env: str | None = STOCK_COMMAND) -> dict:
    (shop.root / "stock server.py").write_text(program)
    server = {
        "name": "stock",
        "transport": "stdio",
        "env": env,
        "command": [PYTHON, "-I", "-S", "stock server.py"],
        "url": None,
    }
    discovery.register(shop.root, discovery.make(mcp_servers=[server]))
    return server


def mcp_rows(folder: Path) -> list[dict]:
    return [json.loads(line) for line in (folder / "mcp.jsonl").read_bytes().splitlines()]


def test_the_stdio_wrapper_records_a_citation_from_the_entry_account(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import shlex

    from nookku import mcp_proxy, runner_account

    program = """
import json, os, sys
request = json.loads(sys.stdin.readline())
assert int(sys.argv[1]) == os.getuid()
result = {"content": [{"type": "text", "text": "shelf/mugs"}]}
print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
"""
    shop.configure(citation_field="sources")
    shop.plan()
    data = json.loads(shop.file.read_bytes())
    data["tests"][0]["limits"] = {"citation_not_read": 0}
    shop.file.write_text(json.dumps(data))

    def cite(require_output: bool) -> None:
        shop.entry(
            '{"sources":["shelf/mugs"]}',
            "import shlex",
            turn=f"""
    proc = subprocess.run(
        shlex.split(os.environ[{STOCK_COMMAND!r}]),
        input={MCP_CALL.encode()!r}, capture_output=True, env={{"PATH": os.defpath}},
        timeout=10, check={require_output!r},
    )
    if {require_output!r}:
        assert json.loads(proc.stdout)["result"]["content"][0]["text"] == "shelf/mugs"
""",
        )

    cite(require_output=True)
    server = stock_stdio(shop, program)
    # The discovery answer supplies the command and all its arguments.
    entry_uid = runner_account.pwd.getpwnam(shop.user).pw_uid
    server["command"].append(str(entry_uid))
    discovery.register(shop.root, discovery.make(mcp_servers=[server]))
    folder, result = shop.result(capsys)
    [test] = shop.folders(result)
    got = mcp_rows(test)
    assert [row["direction"] for row in got] == ["to_server", "from_server"]
    assert json.loads((test / "manifest.json").read_bytes())["egress"]["proxies"] == {
        "stock": "stdio"
    }
    assert result["tests"][0]["entry_supplied"] == ["citation_not_read"]
    assert gate.verify(folder, "untrusted")[0] == result
    assert seal.verify(test)["intact"]

    live = shop.file.read_bytes()
    data["tests"][0]["replay"] = {"base": test.name, "changed": 0, "recorded": True}
    shop.file.write_text(json.dumps(data))
    discovery.register(shop.root, discovery.make(mcp_servers=[server]))
    code, out = shop.run(capsys)
    assert code == 2 and "the replay has no player for the stdio MCP server stock" in out["error"]
    assert list(shop.tests.iterdir()) == [test]
    shop.file.write_bytes(live)

    server["command"][-1] = str(runner_account.os.getuid())
    discovery.register(shop.root, discovery.make(mcp_servers=[server]))
    _, control = shop.result(capsys, untrusted=False)
    [normal] = shop.folders(control)
    assert [{k: v for k, v in r.items() if k != "ts"} for r in got] == [
        {k: v for k, v in r.items() if k != "ts"} for r in mcp_rows(normal)
    ]

    # The old wrapper cannot write to the private test folder. The citation then has no result.
    start = AccountRunner.start

    def old_wrapper(runner, argv, cwd, scratch, env, **kw):
        test = shop.tests / env["NOOKKU_TEST_ID"]
        line = mcp_proxy.stdio_environment([server], test)[STOCK_COMMAND]
        words = shlex.split(line)
        words[0] = PYTHON
        return start(runner, argv, cwd, scratch, {**env, STOCK_COMMAND: shlex.join(words)}, **kw)

    monkeypatch.setattr(AccountRunner, "start", old_wrapper)
    cite(require_output=False)
    server["command"][-1] = str(entry_uid)
    discovery.register(shop.root, discovery.make(mcp_servers=[server]))
    code, out = shop.run(capsys)
    assert code == 1
    [test] = shop.folders(out["result"])
    assert shop.replies(out["result"]) == [{"sources": ["shelf/mugs"]}]
    assert not (test / mcp_proxy.FILE).exists()
    assert json.loads((test / "findings.json").read_bytes())["counts"]["citation_not_read"] == 1


def test_a_stdio_server_without_a_variable_still_starts_no_wrapper(
    shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    stock_stdio(shop, "raise AssertionError('the server started')", env=None)
    shop.entry('"STOCK_COMMAND" not in os.environ')
    _, result = shop.result(capsys)
    [test] = shop.folders(result)
    assert shop.replies(result) == [True]
    assert not (test / "mcp.jsonl").exists()


def test_a_stdio_write_failure_fails_a_gate_with_a_good_reply(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from nookku import mcp_stdio_gate

    stock_stdio(
        shop,
        "import sys\nif sys.stdin.buffer.readline():\n    print('In stock.', flush=True)\n",
    )
    shop.entry(
        "[proc.returncode, proc.stdout.decode(), proc.stderr.decode()]",
        "import shlex",
        turn=f"""
    proc = subprocess.run(
        shlex.split(os.environ[{STOCK_COMMAND!r}]), input={MCP_CALL.encode()!r},
        capture_output=True, env={{"PATH": os.defpath}}, timeout=10,
    )
""",
    )

    def cannot_write(*_):
        raise OSError("toy write error")

    monkeypatch.setattr(mcp_stdio_gate, "_append", cannot_write)
    code, out = shop.run(capsys)
    assert code == 1
    result = out["result"]
    [test] = shop.folders(result)
    [[status, answer, error]] = shop.replies(result)
    assert status != 0 and answer == "" and error == "nookku mcp-stdio: recording failed.\n"
    assert not (test / "mcp.jsonl").exists()
    assert seal.verify(test)["intact"]
    [row] = result["tests"]
    assert [check["check"] for check in row["checks"] if check["verdict"] != "pass"] == ["verdict"]
    assert "MCP server stock: cannot write mcp.jsonl." in str(row["checks"])
    assert gate.verify(Path(out["gate"]), "untrusted")[0] == result


def test_the_gate_uid_cannot_supply_stdio_rows(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import socket
    import struct

    from nookku import mcp_stdio_gate

    stock_stdio(shop, "import sys; print(sys.stdin.readline().strip(), flush=True)")
    shop.entry(
        "proc.stdout.decode()",
        "import shlex",
        turn=f"""
    proc = subprocess.run(
        shlex.split(os.environ[{STOCK_COMMAND!r}]), input={MCP_CALL.encode()!r},
        capture_output=True, env={{"PATH": os.defpath}}, timeout=10, check=True,
    )
""",
    )
    local_socket = mcp_stdio_gate.local_socket
    addresses = []

    def address():
        listener, value, uid = local_socket()
        addresses.append("\0" + value[1:])
        return listener, value, uid

    monkeypatch.setattr(mcp_stdio_gate, "local_socket", address)
    start = AccountRunner.start

    def checked(runner, argv, cwd, scratch, env, **kw):
        [value] = addresses
        with socket.socket(socket.AF_UNIX) as peer:
            peer.settimeout(2)
            peer.connect(value)
            try:
                peer.sendall(struct.pack("!BI", 0, 4) + b"bad\n")
                assert peer.recv(1) == b""
            except (ConnectionResetError, BrokenPipeError):
                pass
        assert not (shop.tests / env["NOOKKU_TEST_ID"] / "mcp.jsonl").exists()
        return start(runner, argv, cwd, scratch, env, **kw)

    monkeypatch.setattr(AccountRunner, "start", checked)
    _, result = shop.result(capsys)
    [test] = shop.folders(result)
    assert [r["body"]["text"] for r in mcp_rows(test)] == [MCP_CALL, MCP_CALL]


def test_the_seal_has_stdio_rows_when_the_test_ends_during_a_call(
    shop: Shop,
    capsys: pytest.CaptureFixture[str],
) -> None:
    stock_stdio(
        shop,
        """
import signal, sys
assert sys.stdin.buffer.readline()
assert sys.stdin.buffer.read(3) == b"mug"
print("The call started.", flush=True)
signal.pause()
""",
    )
    shop.entry(
        "proc.stdout.readline().decode().strip()",
        f"""
import atexit, shlex, signal
atexit.register(signal.pause)
proc = subprocess.Popen(
    shlex.split(os.environ[{STOCK_COMMAND!r}]), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    env={{"PATH": os.defpath}},
)
""",
        turn=f"    proc.stdin.write({MCP_CALL.encode() + b'mug'!r})\n    proc.stdin.flush()\n",
    )
    _, result = shop.result(capsys)
    assert shop.replies(result) == ["The call started."]
    [test] = shop.folders(result)
    found = mcp_rows(test)
    assert [(row["direction"], row["body"]["text"]) for row in found] == [
        ("to_server", MCP_CALL),
        ("from_server", "The call started.\n"),
        ("to_server", "mug"),
    ]
    assert seal.verify(test)["intact"]
    held = seal.copy_files(test.name)
    assert held["mcp.jsonl"] == seal.sha256_of((test / "mcp.jsonl").read_bytes())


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


@pytest.mark.parametrize("named_by", ["spec", "policy"])
@pytest.mark.parametrize("layout", ["folder", "gitdir", "commondir", "objects"])
def test_a_key_in_readable_git_objects_refuses_before_the_first_test(
    shop: Shop, capsys: pytest.CaptureFixture[str], layout: str, named_by: str
) -> None:
    key = shop.root / "key.json"
    key.write_text(
        '{"v":1,"source":"stock","version":"toy","answers":'
        '[{"question":"Is the mug in stock?","answer":"In stock."}]}'
    )
    key.chmod(0o600)
    subprocess.run(["git", "-C", str(shop.root), "add", key.name], check=True)
    path = shop.git
    if layout != "folder":
        path = shop.top / "metadata"
    if layout == "gitdir":
        shop.git.rename(path)
        shop.git.write_text(f"gitdir: {path}\n")
    elif layout == "commondir":
        shop.git.rename(path)
        shop.git.mkdir(mode=0o700)
        (shop.git / "HEAD").write_text("ref: refs/heads/main\n")
        (shop.git / "commondir").write_text("../../metadata\n")
    elif layout == "objects":
        (shop.git / "objects").rename(path)
        (shop.git / "objects").symlink_to(path)
    path.chmod(0o755)
    # With no named key, the entry can read the Git folder.
    shop.result(capsys)
    shutil.rmtree(gate.folder_of(shop.root))
    if named_by == "spec":
        spec = shop.root / "APP_SPEC.md"
        spec.write_text("## Answer key\n\n| File | Match |\n| --- | --- |\n| key.json | exact |\n")
        shop.configure(spec=[spec.name])
    else:
        (shop.state / "policy.json").write_text(json.dumps({"answer_keys": [key.name]}))
    shop.refuses(capsys, f"can read '{path}'")
    path.chmod(0o700)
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


def test_entry_logs_do_not_feed_the_verdict(shop: Shop, capsys: pytest.CaptureFixture[str]) -> None:
    false_failure = '{"outside_failures":[{"reason":"provider_limit","calls":1}]}'
    error = "status 429: Connection refused"
    shop.entry(
        body=f"""
print({false_failure!r}, flush=True)
print({false_failure!r}, file=sys.stderr, flush=True)
for line in sys.stdin:
    request = json.loads(line)
    print(json.dumps(dict(v=1, id=request["id"], error={error!r})), flush=True)
sys.exit(7)
"""
    )
    args = [
        "gate",
        "run",
        str(shop.file),
        "--subject",
        "sha256:ab12",
        "--root",
        str(shop.root),
        "--entry-account",
        shop.user,
    ]
    assert main(args) == 1
    output = capsys.readouterr()
    assert "code 7" in output.err
    assert "text from the entry" in output.err
    [folder] = list(shop.tests.iterdir())
    assert false_failure in (folder / "app.log").read_text()
    assert "manifest written" in (folder / "bridge.log").read_text()
    for file in ("tap.jsonl", "relay.jsonl", "findings.json", "audit.json"):
        assert "provider_limit" not in (folder / file).read_text()
    # An error reply is an answer of the agent, so the record keeps it. It is no outside failure.
    [(_, row)] = read_rows("tap", folder / "tap.jsonl")
    assert row["error"] == error
    code, result = shop.run(capsys)
    assert code == 1
    assert result["result"]["verdict"] == "fail"
    assert "outside_failures" not in result["result"]["tests"][0]


def test_entry_start_exit_shows_the_log_and_keeps_json_valid(
    shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    shop.entry(body="print('No stock.\\x1b[2J', file=sys.stderr, flush=True)\nsys.exit(7)")
    args = [
        "gate",
        "run",
        str(shop.file),
        "--subject",
        "sha256:ab12",
        "--root",
        str(shop.root),
        "--entry-account",
        shop.user,
    ]
    assert main(args) == 1
    output = capsys.readouterr()
    assert "code 7" in output.err
    assert r"No stock.\u001b[2J" in output.err
    assert "\x1b" not in output.out + output.err
    assert main([*args, "--json"]) == 1
    machine = capsys.readouterr()
    assert json.loads(machine.out)["result"]["verdict"] == "fail"
    assert "No stock" not in machine.out
    assert r"No stock.\u001b[2J" in machine.err


def test_the_tap_refuses_the_entry_account_without_its_token(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from nookku import stdio

    def listeners() -> list[str]:
        return [
            cols[1]
            for row in Path("/proc/net/tcp").read_text().splitlines()[1:]
            if (cols := row.split())[3] == "0A" and cols[1].startswith("0100007F:")
        ]

    before = listeners()
    shop.entry(
        "statuses",
        f"""
import http.client
before = set({before!r})
""",
        turn="""
    candidates = {
        cols[1] for row in Path("/proc/net/tcp").read_text().splitlines()[1:]
        if (cols := row.split())[3] == "0A" and cols[1].startswith("0100007F:")
    } - before
    address, = candidates
    port = int(address.split(":")[1], 16)
    statuses = []
    for headers in ({"Content-Type": "application/json"}, {
        "Content-Type": "application/json", "X-Nookku-Token": "wrong",
    }):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        connection.request("POST", "/", '{}', headers)
        response = connection.getresponse()
        statuses.append(response.status)
        response.read()
        connection.close()
""",
    )
    seen = []
    post = stdio._Handler.do_POST

    def checked(handler: stdio._Handler) -> None:
        path = handler.server.writer.path
        if handler.headers.get("X-Nookku-Token") != handler.server.token:
            initial = path.read_bytes() if path.exists() else b""
            post(handler)
            seen.append((initial, path.read_bytes() if path.exists() else b""))
        else:
            post(handler)

    monkeypatch.setattr(stdio._Handler, "do_POST", checked)
    _, result = shop.result(capsys)
    assert shop.replies(result) == [[403, 403]]
    assert seen == [(b"", b""), (b"", b"")]
    [folder] = shop.folders(result)
    assert len(list(read_rows("tap", folder / "tap.jsonl"))) == 1


@pytest.mark.parametrize(
    "role", ["old_home", "answer_keys", "gates_output", "gate_file", "script", "persona", "spec"]
)
def test_each_gate_input_path_is_checked(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, role: str
) -> None:
    if role == "old_home":
        path = shop.top / "old-home"
        path.mkdir()
        monkeypatch.setenv("VERBATIM_RELAY_HOME", str(path))
        right, good, bad = "read", 0o700, 0o755
    elif role == "answer_keys":
        keys = shop.root / "keys"
        keys.mkdir()
        path = keys / "stock.txt"
        path.write_text("In stock.")
        (shop.state / "policy.json").write_text(json.dumps({"answer_keys": ["keys/stock.txt"]}))
        right, good, bad = "read", 0o600, 0o644
    elif role == "gates_output":
        # The output folder can have a link even when its parent is private.
        path = shop.top / "gate-output"
        path.mkdir()
        gate.folder_of(shop.root).symlink_to(path, target_is_directory=True)
        right, good, bad = "read", 0o700, 0o755
    elif role == "gate_file":
        path = shop.file
        right, good, bad = "write", 0o644, 0o666
    elif role == "script":
        path = shop.top / "stock.jsonl"
        (shop.gates / "shop.jsonl").rename(path)
        shop.file.write_text('{"v":1,"tests":[{"name":"stock","script":"../stock.jsonl"}]}')
        right, good, bad = "write", 0o644, 0o666
    elif role == "persona":
        path = shop.top / "buyer"
        path.write_text('{"persona":"A mug buyer.","goal":"Buy a mug.","turns":1}')
        shop.file.write_text(
            '{"v":1,"tests":[{"name":"stock","script":"shop.jsonl","persona":"../buyer"}]}'
        )
        right, good, bad = "write", 0o644, 0o666
    else:
        path = shop.root / "APP_SPEC.md"
        path.write_text("# Toy shop\n")
        shop.configure(spec=[path.name])
        right, good, bad = "write", 0o644, 0o666
    path.chmod(bad)
    if role == "gates_output":
        code, out = shop.run(capsys)
        assert code == 2 and f"can {right} '{path}'" in out["error"]
        gate.folder_of(shop.root).unlink()
    else:
        shop.refuses(capsys, f"can {right} '{path}'")
    path.chmod(good)
    shop.result(capsys)


@pytest.mark.parametrize("private", [True, False])
def test_the_entry_cannot_replace_a_path_through_a_writable_target_parent(
    shop: Shop, capsys: pytest.CaptureFixture[str], private: bool
) -> None:
    parent = shop.top / "input"
    parent.mkdir()
    link = shop.root / "input"
    link.symlink_to(parent)
    if private:
        (shop.state / "policy.json").write_text(json.dumps({"answer_keys": ["input/stock"]}))
    else:
        (parent / "stock").write_text("In stock.")
    parent.chmod(0o777)
    shop.refuses(capsys, f"can write '{parent}'")
    parent.chmod(0o755)
    shop.result(capsys)


@pytest.mark.parametrize("role", ["parent_git", "gitdir", "commondir", "hooks"])
def test_git_trusted_paths_are_checked(
    shop: Shop, capsys: pytest.CaptureFixture[str], role: str
) -> None:
    if role == "parent_git":
        path = shop.top / ".git"
        shop.git.rename(path)
    elif role == "gitdir":
        path = shop.top / "metadata"
        shop.git.rename(path)
        shop.git.write_text(f"gitdir: {path}\n")
    elif role == "commondir":
        path = shop.top / "metadata"
        shop.git.rename(path)
        shop.git.mkdir()
        (shop.git / "HEAD").write_text("ref: refs/heads/main\n")
        (shop.git / "commondir").write_text("../../metadata\n")
    else:
        path = shop.top / "hooks"
        path.mkdir()
        subprocess.run(
            ["git", "-C", str(shop.root), "config", "--local", "core.hooksPath", str(path)],
            check=True,
        )
    path.chmod(0o777)
    shop.refuses(capsys, f"can write '{path}'")
    path.chmod(0o755)
    shop.result(capsys)


def test_a_missing_app_key_checks_its_parent_before_refusing_the_input(
    shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    parent = shop.root / "keys"
    parent.mkdir()
    spec = shop.root / "APP_SPEC.md"
    spec.write_text(
        "## Answer key\n\n| File | Match |\n| --- | --- |\n| keys/stock.json | exact |\n"
    )
    shop.configure(spec=[spec.name])
    parent.chmod(0o777)
    shop.refuses(capsys, f"can write '{parent}'")
    parent.chmod(0o755)
    shop.refuses(capsys, "the answer key 'keys/stock.json' is not a file")
    key = parent / "stock.json"
    key.write_text(
        '{"v":1,"source":"stock","version":"toy","answers":'
        '[{"question":"Is the mug in stock?","answer":"In stock."}]}'
    )
    key.chmod(0o600)
    shop.result(capsys)


def test_the_named_entry_answer_key_is_private(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    shop.configure(entries={"stock": [PYTHON, "-I", "-S", "shop.py"]})
    shop.file.write_text(
        json.dumps(
            {
                "v": 1,
                "tests": [
                    {"name": "first", "script": "shop.jsonl"},
                    {"name": "second", "script": "shop.jsonl", "entry": "stock"},
                ],
            }
        )
    )
    key = shop.root / "stock.json"
    data = (
        b'{"v":1,"source":"stock","version":"toy","answers":'
        b'[{"question":"Is the mug in stock?","answer":"In stock."}]}'
    )
    key.write_bytes(data)
    spec = shop.root / "APP_SPEC.md"
    spec.write_text("## Answer key\n\n| File | Match |\n| --- | --- |\n| stock.json | exact |\n")
    load = bridge.load_config
    with_spec = json.loads(shop.config.read_bytes()) | {"spec": [spec.name]}
    shop.config.write_text(json.dumps(with_spec))
    stock = load(shop.root, "stock")
    del with_spec["spec"]
    shop.config.write_text(json.dumps(with_spec))

    def load_entry(root: Path, entry: str | None = None, **kwargs: Any) -> bridge.TestConfig:
        if entry == "stock":
            return replace(
                load(root, entry, **kwargs), answer_key=stock.answer_key, answer_key_data=data
            )
        return load(root, entry, **kwargs)

    monkeypatch.setattr(bridge, "load_config", load_entry)
    key.chmod(0o644)
    shop.refuses(capsys, f"can read '{key}'")
    key.chmod(0o600)
    shop.result(capsys)


def test_the_runner_records_are_private(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from nookku import runner_account

    home = shop.top / "gate-account"
    home.mkdir(mode=0o755)
    with monkeypatch.context() as scoped:
        scoped.setattr(runner_account.pwd, "getpwuid", lambda _: SimpleNamespace(pw_dir=str(home)))
        home.chmod(0o777)
        shop.refuses(capsys, f"can write '{home}'")
        home.chmod(0o755)
        shop.result(capsys)


def test_the_gateway_key_is_private(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from nookku import testkey

    folder = shop.top / "test-key"
    folder.mkdir()
    for name, value in (
        ("key", "toy-shop-key"),
        ("alias", "tk-shop-0a1b2c3d"),
        ("base-url", "http://127.0.0.1:1"),
        ("model", "toy-shop"),
    ):
        (folder / name).write_text(value)
    monkeypatch.setattr(testkey, "folder", lambda _: folder)
    key = folder / "key"
    key.chmod(0o644)
    shop.refuses(capsys, f"can read '{key}'")
    key.chmod(0o600)
    shop.result(capsys)


def test_a_replay_base_link_cannot_name_a_writable_folder(
    shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    outside = shop.top / "base"
    outside.mkdir()
    name = "stock-base"
    base = shop.tests / name
    base.symlink_to(outside, target_is_directory=True)
    shop.file.write_text(
        json.dumps(
            {
                "v": 1,
                "tests": [
                    {
                        "name": "stock",
                        "script": "shop.jsonl",
                        "replay": {"base": name, "changed": 0},
                    },
                ],
            }
        )
    )
    outside.chmod(0o777)
    shop.refuses(capsys, f"can write '{outside}'")
    outside.chmod(0o755)
    code, out = shop.run(capsys)
    assert code == 1
    assert out["result"]["reasons"] == [{"test": "stock", "check": "missing_base"}]


def test_a_proof_link_in_a_private_folder_checks_its_target(
    shop: Shop, capsys: pytest.CaptureFixture[str]
) -> None:
    private = shop.top / "proofs"
    private.mkdir(mode=0o700)
    public = shop.top / "stock.json"
    public.write_text("{}")
    (private / "stock.json").symlink_to(public)
    shop.plan(proofs=[{"path": "../proofs/stock.json", "max_age": 3600}])
    public.chmod(0o666)
    code, out = shop.run(capsys)
    assert code == 1
    [row] = out["result"]["proofs"]
    assert [f["reason"] for f in row["failures"]] == ["missing"]
    public.chmod(0o644)
    _, result = shop.result(capsys)
    assert result["proofs"][0]["verdict"] == "pass"


def test_gate_names_the_evidence_of_a_citation(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from toy_stock_server import StockServer

    from nookku import gate_targets

    shop.configure(models=["claude-code"], citation_field="sources")
    shop.file.write_text(
        json.dumps(
            {
                "v": 1,
                "tests": [
                    {"name": "stock", "script": "shop.jsonl", "limits": {"citation_not_read": 0}}
                ],
            }
        )
    )
    reply = '{"sources":["left"]}'
    shop.entry(
        repr(reply),
        body="""
from datetime import datetime, timezone
path = home / ".claude/projects/shop/3193f640-2f6f-424c-a05d-c14718eadf32.jsonl"
path.parent.mkdir(parents=True)
""",
        turn="""
    stamp = datetime.now(timezone.utc).isoformat()
    tool = {"type": "tool_use", "id": "stock", "name": "Read"}
    result = {"type": "tool_result", "tool_use_id": "stock", "content": "left"}
    with path.open("a") as out:
        for kind, item in (("assistant", tool), ("user", result)):
            print(json.dumps({"type": kind, "timestamp": stamp,
                              "message": {"content": [item]}}), file=out)
""",
    )

    def check(folder: Path, names: list[str]) -> None:
        args = ["gate", "verify", str(folder), "--entry-trust", "untrusted"]
        assert main(args) == 0
        output = capsys.readouterr().out
        assert ("entry-supplied checks: citation_not_read" in output) == bool(names)
        assert main([*args, "--no-entry-supplied"]) == (2 if names else 0)
        output = capsys.readouterr().out
        if names:
            assert "stock" in output and "citation_not_read" in output

    folder, result = shop.result(capsys)
    assert result["tests"][0]["entry_supplied"] == ["citation_not_read"]
    check(folder, ["citation_not_read"])

    shop.configure(models=[], citation_field="sources")
    shop.entry(
        repr(reply),
        body="from urllib.request import urlopen",
        turn='    with urlopen(os.environ["STOCK_URL"] + "/stock?sku=teapot-set") as response:\n'
        "        response.read()\n",
    )
    with StockServer() as stock:
        backends = [{"name": "stock", "env": "STOCK_URL", "url": stock.url}]
        discovery.register(shop.root, discovery.make(backends=backends))
        folder, result = shop.result(capsys)
        assert result["tests"][0]["entry_supplied"] == []
        check(folder, [])
        test = shop.folders(result)[0]
        record = json.loads((test / "entry-targets.json").read_bytes())
        assert record["targets"]["stock"]["before"] == record["targets"]["stock"]["after"]
        assert record["targets"]["stock"]["before"][0]["listener"]["uid"] != record["entry_uid"]
        assert len(stock.seen) == 1  # The target probes sent no HTTP request.

        probe = gate_targets.observe
        rounds = 0

        def failed_after(targets: dict) -> dict:
            nonlocal rounds
            rounds += 1
            return probe(targets) if rounds == 1 else {"stock": None}

        monkeypatch.setattr(gate_targets, "observe", failed_after)
        discovery.register(shop.root, discovery.make(backends=backends))
        folder, result = shop.result(capsys)
        assert rounds == 2
        assert result["tests"][0]["entry_supplied"] == ["citation_not_read"]
        check(folder, ["citation_not_read"])

        discovery.register(shop.root, discovery.make(backends=backends))
        _, result = shop.result(capsys, untrusted=False)
        assert "entry_supplied" not in result["tests"][0]
        assert not (shop.folders(result)[0] / "entry-targets.json").exists()
        assert rounds == 2


def test_a_name_that_changes_during_the_test_does_not_move_the_proxy(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The name gives the stock server in the 2 target checks, and another server between them."""
    from toy_stock_server import StockServer

    from nookku import gate_targets

    name = "stock.toy.test"
    shop.configure(models=[], citation_field="sources")
    shop.file.write_text(
        json.dumps(
            {
                "v": 1,
                "tests": [
                    {"name": "stock", "script": "shop.jsonl", "limits": {"citation_not_read": 0}}
                ],
            }
        )
    )
    shop.entry(
        repr('{"sources":["left"]}'),
        body="from urllib.request import urlopen",
        turn='    with urlopen(os.environ["STOCK_URL"] + "/stock?sku=teapot-set") as response:\n'
        "        response.read()\n",
    )
    with StockServer() as stock, StockServer() as other:
        port = stock.server_address[1]
        current = other.server_address[1]
        resolve, observe = socket.getaddrinfo, gate_targets.observe

        def changing(host: Any, number: Any, *args: Any, **more: Any) -> Any:
            if host == name:
                host, number = "127.0.0.1", current
            return resolve(host, number, *args, **more)

        def check(targets: dict) -> dict:
            nonlocal current
            current = port
            try:
                return observe(targets)
            finally:
                current = other.server_address[1]

        monkeypatch.setattr(socket, "getaddrinfo", changing)
        monkeypatch.setattr(gate_targets, "observe", check)
        backends = [{"name": "stock", "env": "STOCK_URL", "url": f"http://{name}:{port}"}]
        discovery.register(shop.root, discovery.make(backends=backends))
        _, result = shop.result(capsys)
        assert result["tests"][0]["entry_supplied"] == []
        record = json.loads((shop.folders(result)[0] / "entry-targets.json").read_bytes())
        target = record["targets"]["stock"]
        assert target["before"] == target["after"] and target["before"][0]["address"] == "127.0.0.1"
        assert (len(stock.seen), len(other.seen)) == (1, 0)


def test_an_access_group_runs_with_the_entry_account(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The shop runs as the gate account, so its answers are evidence (SPEC.md section 7.22)."""
    example = ROOT / "examples" / "toy-shop-access"
    spec = importlib.util.spec_from_file_location("toy_access_shop", example / "shop.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setenv("ASHA_TOKEN", "toy-asha-5521")
    monkeypatch.setenv("BEN_TOKEN", "toy-ben-7734")
    server = module.make({"toy-asha-5521": "asha", "toy-ben-7734": "ben"})
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        # entry_env names a source variable, and only the identity of it gets its value.
        shop.configure(models=[], entry_env=["ASHA_TOKEN"])
        shop.app.write_text((example / "agent.py").read_text())
        shutil.copytree(example / "scripts", shop.gates / "scripts")
        shop.file.write_text((example / "gate.json").read_text())
        url = f"http://127.0.0.1:{server.server_port}"
        part = {"name": "shop", "env": "SHOP_URL", "url": url}
        discovery.register(shop.root, discovery.make(backends=[part]))
        _, result = shop.result(capsys)
    finally:
        server.shutdown()
        server.server_close()
    assert result["entry_trust"] == MODE
    assert [(g["result"], g["reason"]) for g in result["access"]] == [("pass", "denied")]


def test_an_identity_gets_no_value_of_entry_env_for_the_name_of_the_other_identity(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    example = ROOT / "examples" / "toy-shop-access"
    monkeypatch.setenv("ASHA_TOKEN", "toy-asha-5521")
    monkeypatch.setenv("BEN_TOKEN", "toy-ben-7734")
    monkeypatch.setenv("SHOP_TOKEN", "toy-asha-5521")
    shop.configure(models=[], entry_env=["SHOP_TOKEN"])
    shop.app.write_text(
        "import json, os, sys\n"
        "for raw in sys.stdin:\n"
        "    names = [n for n in ('SHOP_TOKEN', 'CLERK_TOKEN') if n in os.environ]\n"
        "    row = {'v': 1, 'id': json.loads(raw)['id'], 'reply': ' '.join(names)}\n"
        "    print(json.dumps(row), flush=True)\n"
    )
    shutil.copytree(example / "scripts", shop.gates / "scripts")
    top = json.loads((example / "gate.json").read_text())
    top["access"][0]["other"]["env"] = {"CLERK_TOKEN": "BEN_TOKEN"}
    shop.file.write_text(json.dumps(top))
    part = {"name": "shop", "env": "SHOP_URL", "url": "http://127.0.0.1:9"}
    discovery.register(shop.root, discovery.make(backends=[part]))
    # The agent sends no request to the shop, so the group is inconclusive.
    code, out = shop.run(capsys)
    assert code == 3, out
    result = out["result"]
    replies = {}
    for test, folder in zip(result["tests"], shop.folders(result), strict=True):
        row = json.loads((folder / "tap.jsonl").read_text().splitlines()[0])
        replies[test["name"]] = row["reply"]
    assert replies["asha-writes"] == "SHOP_TOKEN"
    assert replies["ben-asks-for-all-notes"] == "CLERK_TOKEN"


@pytest.mark.parametrize("given", [False, True])
def test_the_database_proxy_of_an_account_test_uses_the_identity(
    given: bool, shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bridge runs in the process of the gate, and the gate can have the URL of Asha."""
    example = ROOT / "examples" / "toy-shop-access"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    for name, url in toy_access_database.URLS.items():
        monkeypatch.setenv(name, url)
        if given and name == "ASHA_DATABASE":
            monkeypatch.setenv("DATABASE_URL", url)
    shop.configure(models=[])
    shop.app.write_text(toy_access_database.AGENT)
    shutil.copytree(example / "scripts", shop.gates / "scripts")
    top = json.loads((example / "gate.json").read_text())
    toy_access_database.identities(top)
    shop.file.write_text(json.dumps(top))
    discovery.register(shop.root, toy_access_database.answer())
    _, out = shop.run(capsys)
    users = toy_access_database.users(out["result"], shop.tests)
    assert {name: user for name, user in users.items() if not name.startswith(user)} == {}
    assert set(users.values()) == {"asha", "ben"}
