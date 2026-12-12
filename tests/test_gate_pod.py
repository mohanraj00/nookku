"""A gate run with the pod runner and a pod starter in the test process (SPEC.md section 7.15,
"A run with the pod runner"). The entry is a toy shop agent."""

from __future__ import annotations

import io
import json
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pod_fake import FakeStarter

from nookku import discovery, entry_log, gate, gate_pod, gate_trust, pod_copy, pod_stop, runner_pod
from nookku.cli import main
from nookku.runner_account import AccountError

SUBJECT = "sha256:ab12cd34"
AGENT = """import json, os, sys
scratch = os.environ["NOOKKU_TEST_DIR"]
os.makedirs(os.path.join(scratch, "app-state"))
for line in sys.stdin:
    request = json.loads(line)
    with open(os.path.join(scratch, "app-state", "orders.jsonl"), "a") as out:
        out.write(json.dumps({"mode": os.environ.get("SHOP_MODE"), "cwd": os.getcwd()}) + "\\n")
    print("the toy shop got a message", file=sys.stderr, flush=True)
    print(json.dumps({"v": 1, "id": request["id"], "reply": "In stock."}), flush=True)
"""


class Shop:
    def __init__(self, top: Path) -> None:
        self.root = top / "shop"
        self.state = self.root / ".nookku"
        self.state.mkdir(parents=True)
        self.tests = self.state / "tests"
        (self.root / "shop.py").write_text(AGENT)
        (self.root / "keys").mkdir()
        (self.root / "keys" / "returns.json").write_text('{"refund": "30 days"}')
        (self.state / "policy.json").write_text(json.dumps({"answer_keys": ["keys"]}))
        self.configure()
        self.gates = top / "gates"
        self.gates.mkdir()
        self.file = self.gates / "gate.json"
        (self.gates / "shop.jsonl").write_text('{"said":"Is the mug in stock?"}\n')
        self.plan("stock", "mug")
        self.starter = FakeStarter(top / "pods")

    def configure(self, **fields: Any) -> None:
        entry = [sys.executable, "-I", "-S", "shop.py"]
        (self.state / "config.json").write_text(
            json.dumps({"entry": entry, "otel": False, **fields})
        )

    def plan(self, *names: str) -> None:
        tests = [{"name": name, "script": "shop.jsonl"} for name in names]
        self.file.write_text(json.dumps({"v": 1, "tests": tests, "entry_trust": "untrusted"}))

    def run(self) -> tuple[Path, dict[str, Any], dict[str, Any]]:
        """Run the gate. Return the gate folder, the ledger and the result."""
        folder, _ = gate.run(self.root, self.file, SUBJECT, pod=self.starter)
        ledger = json.loads((folder / "run.json").read_bytes())
        return folder, ledger, json.loads((folder / "result.json").read_bytes())

    def manifests(self, ledger: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            json.loads((self.tests / row["test"] / "manifest.json").read_bytes())
            for row in ledger["tests"]
            if row["test"] is not None
        ]

    def refuses(self, text: str) -> None:
        with pytest.raises(gate.GateError, match=text) as error:
            gate.run(self.root, self.file, SUBJECT, pod=self.starter)
        assert str(error.value).startswith("no test started: ")
        assert not gate.folder_of(self.root).exists()
        assert not self.tests.exists()
        assert self.starter.requests == []


@pytest.fixture
def shop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Shop]:
    monkeypatch.setattr(runner_pod, "POLL", 0.02)
    shop = Shop(tmp_path)
    yield shop
    shop.starter.close()


def test_a_gate_run_with_the_pod_runner_gives_a_result_that_verify_accepts(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    shop.configure(entry_env=["SHOP_MODE"])
    monkeypatch.setenv("SHOP_MODE", "toy")
    folder, ledger, result = shop.run()
    assert ledger["entry_trust"] == result["entry_trust"] == {"mode": "untrusted", "runner": "pod"}
    assert result["verdict"] == "pass", result
    assert [row["error"] for row in ledger["tests"]] == [None, None]
    pods = list(shop.starter.pods.values())
    assert len(pods) == 2 and all(pod.deleted for pod in pods)
    manifests = shop.manifests(ledger)
    for manifest, pod, row in zip(manifests, pods, ledger["tests"], strict=True):
        assert manifest["entry_trust"] == gate_trust.POD
        assert manifest["entry_stopped"] is True
        assert gate_trust.proven(manifest, gate_trust.POD)
        record = manifest["entry_pod"]
        assert set(record) == {"uid", "image", "container_id"}
        assert record["uid"] == pod.created["metadata"]["uid"]
        assert manifest["entry_supplied"] == ["app.log", "app-state/orders.jsonl"]
        assert manifest["entry_pid"] is None
        test = shop.tests / row["test"]
        assert (test / "app.log").read_text() == "the toy shop got a message\n"
        [order] = map(json.loads, (test / "app-state" / "orders.jsonl").read_text().splitlines())
        # The entry ran in the project copy of its pod, with the variable of entry_env.
        assert order == {"mode": "toy", "cwd": str((pod.folder / "project").resolve())}
        assert not (test / "entry-targets.json").exists()
        # The copy has no state folder and no answer key.
        assert sorted(path.name for path in (pod.folder / "project").iterdir()) == ["shop.py"]
    assert manifests[0]["entry_pod"]["uid"] != manifests[1]["entry_pod"]["uid"]
    args = ["gate", "verify", str(folder), "--root", str(shop.root), "--entry-trust", "untrusted"]
    assert main(args) == 0, capsys.readouterr().out
    capsys.readouterr()
    # A manifest with no record of the pod fails the check of the mode.
    path = shop.tests / ledger["tests"][0]["test"] / "manifest.json"
    path.write_text(json.dumps({k: v for k, v in manifests[0].items() if k != "entry_pod"}))
    assert main(args) == 2


def _not_stop_code(pod: dict[str, Any]) -> None:
    state = pod["status"]["containerStatuses"][0]["state"]
    if "terminated" in state:
        state["terminated"]["exitCode"] = 137


def test_a_stop_that_is_not_proven_fails_the_test_and_starts_no_later_test(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner_pod, "STOP_LIMIT", 0.3)
    shop.starter.change = _not_stop_code
    folder, ledger, result = shop.run()
    assert result["verdict"] != "pass"
    first, second = ledger["tests"]
    assert pod_stop.NOT_STOP_EXIT in first["error"]
    assert second["test"] is None and second["error"] == "the gate stopped after stock"
    assert len(shop.starter.pods) == 1
    [manifest] = [json.loads(path.read_bytes()) for path in shop.tests.glob("*/manifest.json")]
    assert manifest["entry_stopped"] is False
    assert "entry_pod" not in manifest
    args = ["gate", "verify", str(folder), "--root", str(shop.root), "--entry-trust", "untrusted"]
    assert main(args) != 0
    capsys.readouterr()


def test_a_pod_that_is_not_the_pod_of_the_request_fails_the_run(shop: Shop) -> None:
    def other_image(pod: dict[str, Any]) -> None:
        pod["spec"]["containers"][0]["image"] = "registry.example/other-shop:1"

    shop.starter.admit = other_image
    _, ledger, result = shop.run()
    assert result["verdict"] != "pass"
    first, second = ledger["tests"]
    assert "the entry pod is not the pod of the request: " in first["error"]
    assert "spec.containers[0].image" in first["error"]
    assert second["test"] is None
    assert [pod.deleted for pod in shop.starter.pods.values()] == [True]
    assert all(
        pod.entry is None or pod.entry.poll() is not None for pod in shop.starter.pods.values()
    )


def test_files_of_the_entry_that_break_a_rule_fail_the_test_and_start_no_later_test(
    shop: Shop,
) -> None:
    mark = "def files(link: Link, scratch: str) -> None:\n"
    header = json.dumps({"type": "file", "name": "seal.json", "size": 1}).encode() + b"\nx"
    body = f"    link.write({header!r})\n    link.send(b'f')\n    return\n"
    shop.starter.text = lambda text: text.replace(mark, mark + body, 1)
    _, ledger, result = shop.run()
    assert result["verdict"] != "pass"
    first, second = ledger["tests"]
    assert "invalid entry file stream" in first["error"]
    assert second["test"] is None
    [manifest] = [json.loads(path.read_bytes()) for path in shop.tests.glob("*/manifest.json")]
    # The stop of the pod is proven, and no file of the entry is in the test folder.
    assert manifest["entry_stopped"] is True and manifest["entry_supplied"] == []
    assert gate_trust.pod_record(manifest["entry_pod"])


def test_a_stdio_mcp_server_is_refused_before_the_first_test(shop: Shop) -> None:
    server = {
        "name": "stock",
        "transport": "stdio",
        "env": "SHOP_STOCK_MCP",
        "command": [sys.executable, "stock.py"],
        "url": None,
    }
    discovery.register(shop.root, discovery.make(mcp_servers=[server]))
    shop.refuses("the pod runner cannot run the stdio MCP server stock")


@pytest.mark.parametrize(
    ("answer", "part"),
    [
        (
            {"backends": [{"name": "stock", "env": "SHOP_STOCK_URL", "url": "http://stock:8080"}]},
            "the backend stock",
        ),
        (
            {"model_apis": [{"api": "anthropic", "env": "ANTHROPIC_BASE_URL", "url": None}]},
            "the model API anthropic",
        ),
        (
            {
                "mcp_servers": [
                    {
                        "name": "orders",
                        "transport": "http",
                        "env": "SHOP_ORDERS_MCP",
                        "command": None,
                        "url": "http://orders:8090/mcp",
                    }
                ]
            },
            "the HTTP MCP server orders",
        ),
        (
            {
                "databases": [
                    {
                        "name": "orders",
                        "kind": "postgres",
                        "env": "SHOP_DATABASE_URL",
                        "address": "orders-db:5432/shop",
                        "record": "proxy",
                    }
                ]
            },
            "the database orders",
        ),
        (
            {
                "databases": [
                    {
                        "name": "carts",
                        "kind": "sqlite",
                        "env": None,
                        "address": "carts.db",
                        "record": "driver",
                    }
                ]
            },
            "the database carts with a driver trace",
        ),
    ],
    ids=["backend", "model_api", "http_mcp_server", "database_proxy", "driver_trace"],
)
def test_a_part_that_a_proxy_or_the_receiver_must_record_is_refused_before_the_first_test(
    answer: dict[str, Any], part: str, shop: Shop
) -> None:
    discovery.register(shop.root, discovery.make(**answer))
    shop.refuses(f"the pod runner cannot record {part}: an entry pod cannot connect")


def test_an_entry_with_the_otlp_receiver_is_refused_before_the_first_test(shop: Shop) -> None:
    shop.configure(otel=True)
    shop.refuses("the pod runner cannot use the OTLP receiver of the entry")


def test_a_project_above_a_limit_of_the_copy_is_refused_before_the_first_test(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    (shop.root / "stock.json").write_text("{}")
    monkeypatch.setattr(pod_copy, "PATHS", 1)
    shop.refuses("the project is above the limit of the project copy")


def test_the_project_copy_has_no_private_folder_of_nookku(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    folders = {"NOOKKU_HOME": "seals", "VERBATIM_RELAY_HOME": "old-seals"}
    folders["NOOKKU_TEST_KEY_DIR"] = "test-key"
    for variable, name in folders.items():
        (shop.root / name).mkdir()
        (shop.root / name / "secret").write_text("toy shop secret")
        monkeypatch.setenv(variable, str(shop.root / name))
    # A second name of the answer key, and a link to it in a folder of answer keys.
    (shop.root / "data").mkdir()
    (shop.root / "data" / "returns.json").write_text('{"refund": "30 days"}')
    (shop.root / "keys" / "returns.json").unlink()
    (shop.root / "keys" / "returns.json").symlink_to("../data/returns.json")
    _, ledger, result = shop.run()
    assert result["verdict"] == "pass", ledger
    for pod in shop.starter.pods.values():
        copied = sorted(
            p.relative_to(pod.folder / "project").as_posix()
            for p in (pod.folder / "project").rglob("*")
        )
        assert copied == ["data", "shop.py"]


def test_a_test_with_its_own_answer_key_uses_it_and_its_pod_does_not_get_it(shop: Shop) -> None:
    key = {
        "source": "the toy shop",
        "version": "1",
        "answers": [{"question": "Is the mug in stock?", "answer": "In stock."}],
    }
    (shop.root / "keys" / "stock.json").write_text(json.dumps(key))
    # The gate file names the key with a link, so the path is not below the folder `keys`.
    (shop.root / "stock-key.json").symlink_to("keys/stock.json")
    shop.file = shop.root / "gate.json"
    (shop.root / "shop.jsonl").write_bytes((shop.gates / "shop.jsonl").read_bytes())
    answers = {"file": "stock-key.json", "match": "exact"}
    limits = {"answer_key_mismatch": 0, "answer_key_missing": 0}
    test = {"name": "stock", "script": "shop.jsonl", "answers": answers, "limits": limits}
    shop.file.write_text(json.dumps({"v": 1, "tests": [test], "entry_trust": "untrusted"}))
    folder, ledger, result = shop.run()
    assert result["verdict"] == "pass", result
    checks = {c["check"]: c["verdict"] for c in result["tests"][0]["checks"]}
    assert checks["entry_trust"] == checks["answers"] == "pass"
    assert ledger["tests"][0]["answer_key"]["file"] == "keys/stock.json"
    assert gate.verify(folder)[1] is None
    for pod in shop.starter.pods.values():
        names = {p.name for p in (pod.folder / "project").rglob("*") if p.is_file()}
        assert not names & {"stock.json", "stock-key.json", "returns.json"}


def test_a_failed_delete_after_a_proven_stop_is_in_the_bridge_log(shop: Shop) -> None:
    shop.starter.fail.add("delete")
    _, ledger, result = shop.run()
    assert result["verdict"] == "pass", ledger
    for row, manifest in zip(ledger["tests"], shop.manifests(ledger), strict=True):
        assert manifest["entry_stopped"] is True and gate_trust.pod_record(manifest["entry_pod"])
        log = (shop.tests / row["test"] / "bridge.log").read_text()
        assert "cannot delete the entry pod: the pod starter cannot delete the entry pod" in log
    assert not any(pod.deleted for pod in shop.starter.pods.values())
    shop.starter.fail.clear()


def test_a_text_of_a_run_names_its_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    for trust, name in ((gate_trust.POD, "pod"), (gate_trust.ACCOUNT, "account")):
        text = gate_trust.not_recorded({gate_trust.FIELD: trust})
        assert text == f"the entry {name} stop was not recorded. Start a new gate run"
    monkeypatch.setattr(entry_log, "DRAIN_WAIT", 0.05)
    read, write = os.pipe()
    with open(write, "wb"), io.BytesIO() as output:
        log = entry_log.EntryLog(open(read, "rb"), output, "pod")  # noqa: SIM115
        with pytest.raises(AccountError, match="after the entry pod stop"):
            log.finish(proven=True)
        log.thread.join(5)


def test_an_unset_variable_of_entry_env_is_refused_before_the_first_test(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    shop.configure(entry_env=["SHOP_MODE"])
    monkeypatch.delenv("SHOP_MODE", raising=False)
    shop.refuses("the variable SHOP_MODE of entry_env is not set")


def test_a_pod_starter_address_that_the_bridge_cannot_use_is_refused(shop: Shop) -> None:
    shop.starter.host = "192.0.2.1"
    shop.refuses("cannot listen for the runner of an entry pod")


def test_the_option_entry_pod_refuses_a_run_with_no_pod_starter(
    shop: Shop, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    args = ["gate", "run", str(shop.file), "--subject", SUBJECT, "--root", str(shop.root)]
    before = sorted(shop.root.rglob("*"))
    monkeypatch.delenv(gate_pod.STARTER, raising=False)
    assert main([*args, "--entry-pod"]) == 2
    assert "no test started: the pod runner needs a pod starter" in capsys.readouterr().out
    monkeypatch.setenv(gate_pod.STARTER, "http://pod-starter.toy-shop.svc:8443")
    assert main([*args, "--entry-pod", "--json"]) == 2
    error = json.loads(capsys.readouterr().out)["error"]
    assert error == "no test started: this version of Nookku has no client for a pod starter"
    assert main([*args, "--entry-pod", "--entry-account", "shop-entry"]) == 2
    refusal = "no test started: give --entry-account or --entry-pod, not the 2 options"
    assert refusal in capsys.readouterr().out
    assert sorted(shop.root.rglob("*")) == before
    # The gate file requires the mode: a run with no runner option starts no test.
    assert main(args) == 2
    assert "requires --entry-account or --entry-pod" in capsys.readouterr().out
