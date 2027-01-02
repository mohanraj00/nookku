"""The running bridge of a test (SPEC.md section 7.2)."""

from __future__ import annotations

import contextlib
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from typing import Any

from nookku import (
    __version__,
    answer_key,
    backend,
    bridge,
    db_proxy,
    discovery,
    entry_exit,
    gate_targets,
    gate_trust,
    mcp_proxy,
    mcp_stdio_gate,
    model_api,
    otlp,
    replay,
    replay_records,
    script,
    simulated_user,
)
from nookku.bridge import BridgeError
from nookku.proxy_socket import LOCAL
from nookku.record import RecordError, loads, turns
from nookku.runner_account import AccountError
from nookku.runner_pod import EntryRunner, PodError, PodRunner, trust_of
from nookku.state import TOKEN_KEY, lock_sends, process_start, state, tests_dir
from nookku.stdio import TIMEOUT as AGENT_TIMEOUT
from nookku.stdio import Agent, StdioTap, start_in_thread


@contextlib.contextmanager
def running(
    root: Path,
    test: str,
    tester_session: str | None,
    timeout: float = AGENT_TIMEOUT,
    entry_name: str | None = None,
    script_source: str | None = None,
    check: bool = False,
    persona_source: str | None = None,
    play_base: str | None = None,
    *,
    account: EntryRunner | None = None,
    entry_env: dict[str, str] | None = None,
    environ: dict[str, str] | None = None,
    ready: Callable[[], None] | None = None,
) -> Iterator[dict[str, Any]]:
    """Start the tap and entry, supply the relay address, then end and seal the test. The proxies
    get their addresses from `environ`, or from the variables of this process."""
    variables = os.environ if environ is None else environ
    root = root.resolve()
    folder = tests_dir(root) / test
    log = partial(bridge._log, folder=folder)
    config = bridge.load_config(root, entry_name)
    # A gate test with its own answer key uses that key in place of the key of the app spec
    # (SPEC.md section 7.15, "The answer key of a test").
    own_key = bridge._start_key(folder)
    if own_key is not None:
        config.answer_key, config.answer_key_data = own_key
    bridge.refuse_retrieval(config.answer_key, config.answer_key_data, config.retrieval)
    copy = script.copy_in(folder)
    persona = folder / simulated_user.COPY
    pid_start = process_start(os.getpid())
    if pid_start is None:
        raise BridgeError("cannot read the start time of its process")
    egress = bridge._start_egress(folder)
    if egress is None:
        raise BridgeError("the test folder has no valid egress answer")
    key = bridge.gateway_key()
    backends, model_apis = bridge.egress_proxies(egress["answer"], variables, config.otel, key)
    started = time.time()
    manifest: dict[str, Any] = {
        "v": "0.2",
        "test": test,
        "dir": str(folder),
        "root": str(root),
        "entry": config.entry,
        "entry_name": entry_name,
        "script": None
        if copy is None
        else {
            "source": script_source,
            "file": copy.name,
            "sha256": script.sha256(copy.read_bytes()),
        },
        "persona": None
        if persona_source is None or not persona.is_file()
        else {
            "source": persona_source,
            "file": persona.name,
            "sha256": script.sha256(persona.read_bytes()),
        },
        "models": config.models,
        "started": started,
        "ended": None,
        "versions": {"nookku": __version__, "claude-code": None, "codex": None},
        "config_sha256": bridge.config_hashes(root),
        "policy": config.policy,
        "trace": config.trace,
        "spec": config.spec,
        # The bridge copies the spec files into spec/ (SPEC.md section 7.2).
        "spec_copies": True,
        "trace_points": config.trace_points,
        "trace_points_unread": config.trace_points_unread,
        "verdict": config.verdict
        if play_base is None
        else {
            **config.verdict,
            "limits": {
                **replay.LIMITS,
                **(replay_records.LIMITS if config.compared_records else {}),
                **config.verdict["limits"],
            },
        },
        # A replay with the recorded backends: the base test and the SHA-256 of each copied base
        # record (SPEC.md section 7.10).
        "replay": None
        if play_base is None
        else replay.manifest_key(folder, play_base, config.replay_ignore),
        # After the entry stops, the bridge copies the key file into answer_key.json (SPEC.md
        # section 7.17).
        "answer_key": config.answer_key,
        # The actions that need an approval (SPEC.md section 7.18).
        "approvals": config.approvals,
        # The app records that a replay compares (SPEC.md section 7.23).
        replay_records.KEY: config.compared_records,
        # The search call of the retrieval check, or None (SPEC.md section 7.17).
        "retrieval": config.retrieval,
        # How the entry ended. The bridge knows it after the stop (SPEC.md section 7.2).
        entry_exit.KEY: None,
        "tester_sessions": [tester_session] if tester_session else [],
        "model_sessions": [],
        "codex_gate": {"start": bridge._start_gate(folder), "end": None},
        "check": check,
        # The accepted answer, the parts that no proxy sees, and the URL of each proxy.
        "egress": {
            **egress,
            "unseen": discovery.unseen(egress["answer"]),
            "driver": discovery.drivers(egress["answer"]),
            "client_trace": discovery.clients(egress["answer"]),
            "proxies": {},
            "sslmode": {},
            "receiver": None,
        },
        # The alias, the base URL and the model of the gateway key, never the key (section 7.16).
        "test_key": None if key is None else key.record(),
    }
    if account is not None:
        manifest.update(
            {
                gate_trust.FIELD: trust_of(account),
                gate_trust.STOPPED: False,
                gate_trust.SUPPLIED: [],
            }
        )
    paths = [h["path"] for h in config.spec]
    bridge.write_spec_copies(folder, list(zip(paths, config.spec_data, strict=True)))
    bridge._write_json(folder / "manifest.json", manifest)
    log("manifest written")
    # A `--version` call can take seconds. The test must not wait for it to start.
    versions: dict[str, str | None] = {}
    lookup = threading.Thread(
        target=lambda: versions.update(
            claude=bridge._version("claude"), codex=bridge._version("codex")
        ),
        daemon=True,
    )
    lookup.start()

    with contextlib.ExitStack() as listeners:
        # A test of the pod runner listens on the pod address and accepts only the entry pod. Its
        # receiver also needs a token of the test (SPEC.md section 7.15, "The addresses").
        listen, otlp_token = LOCAL, None
        if isinstance(account, PodRunner):
            listen, otlp_token = account.listen, secrets.token_urlsafe(32)
        receiver = (
            otlp.Receiver((listen.host, 0), folder / otlp.FILE, listen.peers, otlp_token)
            if config.otel
            else None
        )
        env = dict(entry_env or {})
        if receiver:
            if otlp_token is not None:
                for name in otlp.signal_variables(env):
                    del env[name]
                    log(f"removed the variable {name} of entry_env: the test has a receiver")
            env.update(otlp.environment(receiver.url, otlp_token))
        if receiver:
            start_in_thread(receiver)
            listeners.callback(receiver.server_close)
            listeners.callback(receiver.shutdown)
            log(f"OTLP receiver on {receiver.url}")
            # The coverage check skips the calls to the receiver (SPEC.md section 8.6).
            manifest["egress"]["receiver"] = receiver.url
        # The backend, model API and MCP proxies share one budget for the request bodies.
        buffered_limit = backend.BODY_LIMIT if config.body_limit == "stream" else config.body_limit
        budget = backend.Budget(backend.BODIES_TIMES * buffered_limit)
        proxies = backend.Proxies(
            backends,
            folder / backend.FILE,
            keep=config.record_limit,
            body_limit=config.body_limit,
            budget=budget,
            listen=listen,
        )
        if play_base is not None:
            bridge._play(folder, proxies, backend.FILE, config.replay_ignore)
        listeners.callback(proxies.stop)
        env.update(proxies.start())
        for p in proxies.proxies:
            log(f"backend {p.backend.name}: {p.backend.env}={p.url} -> {p.backend.url}")
        apis = backend.Proxies(
            model_apis,
            folder / model_api.FILE,
            model_api.ModelProxy,
            config.record_limit,
            buffered_limit,
            budget,
            listen,
        )
        if play_base is not None:
            bridge._play(folder, apis, model_api.FILE, config.replay_ignore)
        listeners.callback(apis.stop)
        env.update(apis.start())
        # The app can keep its state in the test folder, for example in app-state/, so that the seal
        # covers it (SPEC.md section 6.1).
        env.update({bridge.TEST_DIR: str(folder.resolve()), bridge.TEST_ID: test})
        if key is not None:
            # The key goes only to the entry, and only for its model APIs (SPEC.md section 7.16).
            env.update(key.environment([p.backend.name for p in apis.proxies]))
            log(f"test gateway key {key.alias}: {key.base_url}, model {key.model}")
        for p in apis.proxies:
            log(f"model API {p.backend.name}: {p.backend.env}={p.url} -> {p.backend.url}")
        # The MCP servers that have a variable (SPEC.md section 7.12).
        servers = egress["answer"]["mcp_servers"]
        stdio_servers = mcp_proxy.stdio_servers(servers)
        mcp = backend.Proxies(
            mcp_proxy.http_servers(servers),
            folder / mcp_proxy.FILE,
            mcp_proxy.HttpProxy,
            body_limit=buffered_limit,
            budget=budget,
            listen=listen,
        )
        if play_base is not None:
            bridge._play(folder, mcp, mcp_proxy.FILE, config.replay_ignore)
        listeners.callback(mcp.stop)
        env.update(mcp.start())
        for p in mcp.proxies:
            log(f"MCP server {p.backend.name}: {p.backend.env}={p.url} -> {p.backend.url}")
        stdio_recorders = None
        if account is None:
            wrappers = mcp_proxy.stdio_environment(servers, folder)
        elif stdio_servers:
            if isinstance(account, PodRunner):
                bridge._start_failed(folder, manifest)
                raise BridgeError("the pod runner cannot run a stdio MCP server")
            stdio_recorders = mcp_stdio_gate.StdioRecorders(folder, account.uid)
            listeners.callback(stdio_recorders.stop, proven=False)
            try:
                wrappers = stdio_recorders.start(servers)
            except OSError:
                bridge._start_failed(folder, manifest)
                raise BridgeError("cannot start the stdio MCP recorder") from None
        else:
            wrappers = {}
        env.update(wrappers)
        for name in wrappers:
            log(f"MCP server wrapper: {name}")
        # The Postgres databases that have a variable (SPEC.md section 7.13). egress_proxies checked
        # each value.
        db_lock = threading.Lock()
        dbs = [
            db_proxy.Proxy(d, folder / db_proxy.FILE, db_lock, listen)
            for d in db_proxy.databases(egress["answer"]["databases"], variables)
        ]
        for d in dbs:
            start_in_thread(d)
            listeners.callback(d.stop)
            # The log line has no value of the variable: the URL can hold a password.
            log(f"database {d.database.name}: {d.database.env} -> {d.url}")
        env.update(db_proxy.environment(dbs, variables))
        every = proxies.proxies + apis.proxies + mcp.proxies
        manifest["egress"]["proxies"] = {p.backend.name: p.url for p in every}
        manifest["egress"]["proxies"].update({d.database.name: d.url for d in dbs})
        # The sslmode of each proxy to its database (SPEC.md section 7.13).
        manifest["egress"]["sslmode"] = {d.database.name: d.database.sslmode for d in dbs}
        # A stdio server has no address. Its value is STDIO (SPEC.md section 7.12).
        manifest["egress"]["proxies"].update({p["name"]: mcp_proxy.STDIO for p in stdio_servers})
        # The bridge passes the tap address only to the relay.
        scratch = None if account is None else account.scratch()
        agent = Agent(
            config.entry,
            root,
            folder / "app.log",
            timeout=timeout,
            env=env,
            account=account,
            scratch=scratch,
        )
        tap = StdioTap(
            ("127.0.0.1", 0),
            agent,
            folder / "tap.jsonl",
            structured=config.structured_input and script_source is not None,
        )
        log(f"tap bound to {tap.url}")
        with contextlib.ExitStack() as cleanup:
            cleanup.callback(tap.server_close)
            if account is None:
                # A stop signal can come before the test is ready (SPEC.md section 7.10).
                cleanup.callback(bridge.stop_start.last, agent.stop)
            try:
                targets: dict[str, gate_targets.Endpoint] = {}
                before = {}
                # The targets of a pod test are not observed (SPEC.md section 7.15).
                uid = None if account is None else account.uid
                if uid is not None:
                    targets = {
                        p.backend.name: (p.host, p.port or (443 if p.scheme == "https" else 80))
                        for p in every
                        if p.player is None
                    }
                    targets.update(
                        {d.database.name: (d.database.host, d.database.port) for d in dbs}
                    )
                    before = gate_targets.observe(targets)
                    # The entry can control the DNS of a name, so the name is not resolved again.
                    for p in every:
                        p.addresses = gate_targets.addresses(before.get(p.backend.name))
                    for d in dbs:
                        d.addresses = gate_targets.addresses(before.get(d.database.name))
                with bridge.stop_start.held():
                    agent.start()
                log(f"entry started: {config.entry}")
                assert agent.proc is not None
                if account is None:
                    exited = bridge._exits_at_start(agent.proc)
                else:
                    try:
                        agent.proc.wait(timeout=bridge.START_CHECK)
                        exited = True
                    except subprocess.TimeoutExpired:
                        exited = False
                if exited:
                    if account is None:
                        raise BridgeError(f"the entry exited at start:\n{agent.tail()}")
                    raise BridgeError("the entry did not start")
            except (OSError, AccountError, BridgeError) as error:
                bridge._start_failed(folder, manifest)
                if account is not None:
                    assert scratch is not None
                    if agent.proc is None:
                        account.stop_all()
                    else:
                        agent.stop(0)
                    account.discard(scratch)
                    log(str(error))
                    if isinstance(error, AccountError):
                        raise
                    if agent.proc is not None:
                        print(agent.entry_diagnostic(), file=sys.stderr)
                    raise BridgeError("the entry did not start") from None
                if isinstance(error, OSError):
                    raise BridgeError(f"cannot start the entry {config.entry}: {error}") from None
                raise

            # An exception before the relay is ready must also stop the entry.
            if account is not None:
                cleanup.callback(agent.stop)
            # The entry of a pod has no process ID in this container.
            pid = agent.proc.pid
            manifest.update(entry_pid=pid, entry_pid_start=pid and process_start(pid))
            pids = {k: manifest[k] for k in ("entry_pid", "entry_pid_start")}
            bridge._write_run(root, test, {"test": test, "dir": str(folder), **pids})
            bridge._write_json(folder / "manifest.json", manifest)
            if ready is not None:
                ready()
            watcher = None
            if account is None:
                watcher = bridge.ClaudeWatcher(agent.proc.pid, tap.writer)
                watcher.start()
                cleanup.callback(watcher.stop)
            start_in_thread(tap)
            cur = {
                "v": 1,
                "test": test,
                "dir": str(folder),
                "tap_url": tap.url,
                TOKEN_KEY: tap.token,
                "pid": os.getpid(),
                "pid_start": pid_start,
            }
            if account is not None:
                cur[gate_trust.FIELD] = trust_of(account)
            current = state(root) / "current.json"
            try:
                bridge._write_json(current, cur, mode=0o600)
                log(f"test {test} on {tap.url}")
                yield cur
            finally:
                log("ending")
                # Keep later sends out until the seal (SPEC.md section 5).
                sends = lock_sends(root)
                try:
                    cleanup.pop_all()
                    stop_error = None
                    if account is not None:
                        if stdio_recorders is not None:
                            stdio_recorders.begin_end()
                        try:
                            agent.stop()
                        except (AccountError, OSError) as error:
                            stop_error = error
                        else:
                            manifest[gate_trust.STOPPED] = True
                            if isinstance(account, PodRunner):
                                # The pod of the stop proof (SPEC.md section 7.15).
                                manifest[gate_trust.POD_RECORD] = account.record
                                if account.delete_error is not None:
                                    # The stop stays proven. The pod object stays in the cluster.
                                    log(f"cannot delete the entry pod: {account.delete_error}")
                            cur["entry_diagnostic"] = agent.entry_diagnostic
                        if stdio_recorders is not None:
                            mcp_error = stdio_recorders.stop(proven=stop_error is None)
                            if mcp_error is not None:
                                manifest[gate_trust.STDIO_ERROR] = mcp_error
                        if stop_error is None and uid is not None:
                            after = gate_targets.observe(targets)
                            with contextlib.suppress(OSError):
                                bridge._write_json(
                                    folder / gate_targets.FILE,
                                    gate_targets.record(uid, before, after),
                                )
                    tap.shutdown()
                    if watcher is not None:
                        watcher.stop()
                        watcher.poll()
                        agent.stop()
                    manifest[entry_exit.KEY] = agent.exit()
                    if stop_error is None:
                        tap.record_rest()
                    if account is not None:
                        tap.server_close()
                    if receiver:
                        if stop_error is None:
                            receiver.quiet()
                        receiver.shutdown()
                        if account is not None:
                            receiver.cut_requests()
                        receiver.server_close()
                    proxies.stop()
                    apis.stop()
                    mcp.stop()
                    mcp_proxy.close(folder)
                    for database in dbs:
                        database.stop()
                    listeners.pop_all()
                    refused = []
                    if isinstance(account, PodRunner):
                        counts = [(p.backend.name, p.refused) for p in every]
                        counts += [(d.database.name, d.refused) for d in dbs]
                        if receiver:
                            counts.append(("the OTLP receiver", receiver.refused))
                        for name, count in counts:
                            log(f"the peer address check of {name} refused {count} connections")
                        refused = [name for name, count in counts if count]
                    if stop_error is not None:
                        manifest.update(ended=time.time())
                        bridge._write_json(folder / "manifest.json", manifest)
                        if isinstance(stop_error, AccountError):
                            raise stop_error
                        runner = trust_of(account)["runner"] if account else "account"
                        raise AccountError(f"cannot prove the stop of the entry {runner}") from None
                    if refused:
                        # The records can miss a call, so this test cannot pass.
                        manifest.update(ended=time.time())
                        bridge._write_json(folder / "manifest.json", manifest)
                        raise PodError(
                            "a connection did not come from an address of the entry pod, so a "
                            f"record of the test can miss a call: {', '.join(refused)}"
                        )
                    if account is not None:
                        assert scratch is not None
                        try:
                            manifest[gate_trust.SUPPLIED] = [
                                "app.log",
                                *account.collect(scratch, folder, keep_on_discard_error=False),
                            ]
                        except AccountError:
                            manifest.update(ended=time.time())
                            bridge._write_json(folder / "manifest.json", manifest)
                            raise
                    _finish(root, folder, manifest, watcher, tap, lookup, versions, config, copy)
                finally:
                    current.unlink(missing_ok=True)
                    os.close(sends)
                    if account is None:
                        tap.server_close()
    log(f"test {test} ended")


def _finish(
    root: Path,
    folder: Path,
    manifest: dict[str, Any],
    watcher: bridge.ClaudeWatcher | None,
    tap: StdioTap,
    lookup: threading.Thread,
    versions: dict[str, str | None],
    config: bridge.TestConfig,
    copy: Path | None,
) -> None:
    log = partial(bridge._log, folder=folder)
    ended = time.time()
    relay = folder / "relay.jsonl"
    tester = set(manifest["tester_sessions"])
    ending = state(root) / bridge.ENDING
    with contextlib.suppress(OSError, ValueError):
        data = loads(ending.read_text())
        if (
            isinstance(data, dict)
            and data.get("test") == manifest["test"]
            and isinstance(data.get("tester_session"), str)
        ):
            tester.add(data["tester_session"])
    ending.unlink(missing_ok=True)
    infer = True
    try:
        tester |= {t.session for t in turns(relay, missing_ok=True) if t.session is not None}
    except RecordError as e:  # the test must still end
        # Without the tester sessions, an inferred Codex session can be a tester session.
        infer = False
        log(f"the relay record is invalid, so the test infers no Codex session: {e}")
    sessions: list[dict[str, Any]] = []
    copies = folder / "sessions"
    if watcher is None:
        sessions = _entry_sessions(folder, manifest, tester)
        infer = False
    for sid, pid in watcher.found.items() if watcher is not None else []:
        files = sorted((bridge.claude_home() / "projects").glob(f"*/{sid}.jsonl"))
        for f in files:
            (copies / "claude-code").mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, copies / "claude-code" / f.name)
        sessions.append(
            {
                "harness": "claude-code",
                "session": sid,
                "pid": pid,
                "inferred": False,
                "file": f"sessions/claude-code/{sid}.jsonl" if files else None,
            }
        )
    for f, meta in bridge.codex_sessions(root, manifest["started"], ended, tester) if infer else []:
        row: dict[str, Any] = {
            "type": "model_session",
            "harness": "codex",
            "session": meta["id"],
            "pid": None,
            "inferred": True,
        }
        if isinstance(meta.get("originator"), str):
            row["originator"] = meta["originator"]
        tap.writer.append(row)
        (copies / "codex").mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, copies / "codex" / f.name)
        sessions.append(
            {**{k: v for k, v in row.items() if k != "type"}, "file": f"sessions/codex/{f.name}"}
        )
    lookup.join(timeout=40)
    manifest["versions"].update(
        {"claude-code": versions.get("claude"), "codex": versions.get("codex")}
    )
    manifest.update(ended=ended, tester_sessions=sorted(tester), model_sessions=sessions)
    try:
        from nookku import codex_gate

        manifest["codex_gate"]["end"] = codex_gate.check(root)
    except Exception as e:  # the test must still end
        manifest["codex_gate"]["end"] = {"codex": None, "hooks": [], "problems": [repr(e)]}
    bridge._write_json(folder / "manifest.json", manifest)
    if config.answer_key is not None:
        # The entry stopped, so it cannot read the copy (SPEC.md section 7.17).
        try:
            answer_key.place(folder, config.answer_key_data)
        except OSError as e:  # the test must still end, and the check fails closed
            log(f"the copy of the answer key failed: {e!r}")
    bridge._collect(folder, copy, log)


def _entry_sessions(
    folder: Path, manifest: dict[str, Any], tester: set[str]
) -> list[dict[str, Any]]:
    """Name session files from the runner copy in the manifest for the trace."""
    files = manifest[gate_trust.SUPPLIED]
    sessions: list[dict[str, Any]] = []
    if "claude-code" in manifest["models"]:
        for file in files:
            if file.startswith(".claude/projects/"):
                sid = Path(file).stem
                if bridge.SESSION_ID.fullmatch(sid) and sid not in tester:
                    sessions.append(
                        {
                            "harness": "claude-code",
                            "session": sid,
                            "file": file,
                            "pid": None,
                            "inferred": True,
                        }
                    )
    if "codex" in manifest["models"]:
        for path, meta in bridge.codex_sessions(
            Path(manifest["root"]),
            manifest["started"],
            time.time(),
            tester,
            folder / ".codex/sessions",
        ):
            sessions.append(
                {
                    "harness": "codex",
                    "session": meta["id"],
                    "file": path.relative_to(folder).as_posix(),
                    "pid": None,
                    "inferred": True,
                }
            )
    return sessions
