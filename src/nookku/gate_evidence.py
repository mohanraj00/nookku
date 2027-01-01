"""Classify the limited checks of an untrusted gate (SPEC.md section 7.15)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, NamedTuple

from nookku import (
    app_spec,
    approvals,
    backend,
    db_proxy,
    discovery,
    gate_targets,
    mcp_proxy,
    model_api,
    replay,
    seal,
    trace,
    verdict,
)
from nookku.record import RecordError, loads

TAP = "tap.jsonl"
PARSERS = {
    backend.FILE: ("backend", {"call", "connection_refused"}, trace.read_backend),
    model_api.FILE: ("api", {"call", "connection_refused"}, trace.read_model_api),
    mcp_proxy.FILE: ("server", {"call", "message", "connection_refused"}, trace.read_mcp),
    db_proxy.FILE: ("database", {"connect", "cancel", "message"}, trace.read_database),
}
FILES = (TAP, gate_targets.FILE, *PARSERS)

# Only these checks can drop out of the default list after an evidence check.
CLASSIFIED = {
    "citation_not_read",
    "reply_not_from_model",
    "turn_without_model",
    "missing_trace_point",
    "action_without_approval",
    "backend_error",
    "model_api_error",
    "database_error",
    "call_cut",
    "mcp_task_unfinished",
}


class Targets(NamedTuple):
    proxies: dict[str, set[str]]
    driver: bool
    stdio: set[str]


def _targets(manifest: dict[str, Any]) -> Targets | None:
    egress = manifest.get("egress")
    try:
        answer = discovery.parse(egress.get("answer") if isinstance(egress, dict) else None)
    except discovery.AnswerError:
        return None
    return Targets(
        {
            backend.FILE: {p["name"] for p in answer["backends"]},
            model_api.FILE: {p["api"] for p in answer["model_apis"]},
            mcp_proxy.FILE: {
                p["name"]
                for p in answer["mcp_servers"]
                if p["transport"] == "http" and p["env"] is not None
            },
            db_proxy.FILE: {p["name"] for p in answer["databases"] if p["record"] == "proxy"},
        },
        bool(discovery.drivers(answer)),
        {p["name"] for p in answer["mcp_servers"] if p["transport"] == "stdio"},
    )


def _base_calls(data: bytes | None, field: str, file: str) -> dict[int, str]:
    """The rows that can be the outside response of a player, by their line in the base."""
    rows = trace.proxy_rows(data) if data is not None else None
    return {
        n: row[field]
        for n, row in rows or []
        if row.get("type") == "call"
        and isinstance(row.get(field), str)
        and "replay" not in row
        and (file != mcp_proxy.FILE or row.get("transport") == "http")
    }


def _from_base(row: dict[str, Any], name: str, calls: dict[int, str]) -> bool:
    replay = row.get("replay")
    if not isinstance(replay, dict) or replay.get("miss") is not None:
        return False
    line = replay.get("line")
    return type(line) is int and calls.get(line) == name


def _proxy_items(
    targets: Targets | None,
    data: dict[str, bytes | None],
    base: dict[str, bytes | None] | None,
) -> tuple[list[dict[str, Any]], dict[str, set[str]], set[str]]:
    outside = gate_targets.outside((data if base is None else base).get(gate_targets.FILE))
    items: list[dict[str, Any]] = []
    covered: dict[str, set[str]] = {}
    incomplete = set()
    for file, (field, kinds, reader) in PARSERS.items():
        expected = targets.proxies[file] if targets is not None else set()
        trusted = expected & outside
        body = data.get(file)
        rows = trace.proxy_rows(body) if body is not None else None
        kept: trace.ProxyRows = []
        if rows is None:
            incomplete.add(file)
            covered[file] = set()
            continue
        calls = _base_calls(base.get(file), field, file) if base is not None else {}
        for n, row in rows:
            name = row.get(field)
            kind = row.get("type")
            if not isinstance(name, str) or not isinstance(kind, str) or kind not in kinds:
                incomplete.add(file)
                trusted.clear()
                kept = []
                break
            if (
                file == mcp_proxy.FILE
                and kind != "connection_refused"
                and (kind != "call" or row.get("transport") != "http")
            ):
                incomplete.add(file)
                trusted.discard(name)
                continue
            if (
                name not in trusted
                or (base is None and "replay" in row)
                or (base is not None and kind == "call" and not _from_base(row, name, calls))
            ):
                incomplete.add(file)
                trusted.discard(name)
                continue
            kept.append((n, row))
        try:
            parsed, _ = reader(kept)
            if any(
                (it["ts"] is not None and (type(it["ts"]) is bool or not math.isfinite(it["ts"])))
                or (it["exit_code"] is not None and type(it["exit_code"]) is not int)
                for it in parsed
            ):
                raise ValueError("invalid proxy item")
        except (ValueError, TypeError, KeyError, ArithmeticError, RecursionError):
            incomplete.add(file)
            parsed = []
            trusted.clear()
        if file == model_api.FILE:
            # The provider gave the assistant output and the tool inputs. Later requests of the
            # entry supply tool results, so those results cannot prove a check.
            parsed = [it for it in parsed if it["role"] != "user"]
            for it in parsed:
                if it["kind"] == "tool_call":
                    it.update(output=None, error=None)
        items.extend(it for it in parsed if it["kind"] != "elicitation")
        covered[file] = trusted
    return items, covered, incomplete


def outside_backend(manifest: dict[str, Any], data: dict[str, bytes | None], name: str) -> bool:
    """True if the held records prove that the backend `name` is a server outside the entry."""
    _, covered, incomplete = _proxy_items(_targets(manifest), data, None)
    return name in covered[backend.FILE] and backend.FILE not in incomplete


def _trace_points_pass(manifest: dict[str, Any], items: list[dict[str, Any]], turns: int) -> bool:
    raw = manifest.get("trace_points", [])
    points = app_spec.valid(raw)
    if not isinstance(raw, list) or len(raw) != len(points):
        return False
    for point in points:
        rule = app_spec.rule(point)
        if rule is None or rule[0] == "each_call" or point["source"] in ("session", "otel"):
            return False
    return not app_spec.missing(points, items, turns)


def _approved(
    manifest: dict[str, Any],
    exchanges: trace.ProxyRows,
    items: list[dict[str, Any]],
    covered: dict[str, set[str]],
    targets: Targets | None,
) -> bool:
    def covered_action(source: str, name: str) -> bool:
        if targets is None:
            return False
        if source == "backend":
            file = backend.FILE
            candidates = {p for p in targets.proxies[file] if name.startswith(f"{p} ")}
        elif source == "mcp":
            file = mcp_proxy.FILE
            servers = targets.proxies[file] | targets.stdio
            candidates = {p for p in servers if name.startswith(f"mcp__{p}__")}
        else:
            return False
        return bool(candidates) and candidates <= covered[file]

    rows = approvals.of_manifest(manifest)
    if rows is None:
        return False
    for row in rows:
        if not covered_action(row["source"], row["action"]):
            return False
        by = row["by"]
        if by != "message" and (by != "backend" or not covered_action(by, row["approval"])):
            return False
    trusted = items + trace.tap_items(rows, exchanges)
    return not trace.actions_without_approval(trusted, rows)


def proved(
    limits: set[str],
    manifest: dict[str, Any],
    data: dict[str, bytes | None],
    base: dict[str, bytes | None] | None,
) -> set[str]:
    """The classified checks that pass on the trusted part of the held records."""
    if not limits & CLASSIFIED:
        return set()
    targets = _targets(manifest)
    items, covered, incomplete = _proxy_items(targets, data, base)

    def complete(file: str) -> bool:
        return (
            targets is not None
            and file not in incomplete
            and targets.proxies[file] <= covered[file]
        )

    passed = set()
    if complete(backend.FILE):
        passed.add("backend_error")
    if complete(model_api.FILE):
        passed.add("model_api_error")
    if targets is not None and not targets.driver and complete(db_proxy.FILE):
        passed.add("database_error")
    # HTTP MCP also observes task states sent by the app. Outside servers do not prove those.
    if (
        targets is not None
        and not targets.stdio
        and not targets.proxies[mcp_proxy.FILE]
        and complete(mcp_proxy.FILE)
    ):
        passed.add("mcp_task_unfinished")

    tap = data.get(TAP)
    if tap is None:
        return passed
    try:
        exchanges = trace.exchange_rows(Path(TAP), tap)
        turns = [row for _, row in exchanges]
        windows = trace.windows(turns)
    except (RecordError, ValueError, OverflowError, RecursionError):
        return passed
    if not turns or any(not math.isfinite(end) for _, end in windows):
        return passed
    trace.assign(items, windows)
    keys = trace.trace_keys(manifest)
    if "citation_not_read" in limits and not trace.citations_not_read(
        turns, items, keys["citation_field"], keys["citation_prefix"]
    ):
        passed.add("citation_not_read")
    if "reply_not_from_model" in limits:
        field, match = keys["model_reply_field"], keys["model_reply_match"]
        if match == "off" or all(
            not isinstance(row.get("reply"), str)
            or trace.matches_model_text(row["reply"], trace.model_texts(items, n, field), match)
            for n, row in enumerate(turns, 1)
        ):
            passed.add("reply_not_from_model")
    if "turn_without_model" in limits and all(
        trace.model_texts(items, n, "") for n in range(1, len(turns) + 1)
    ):
        passed.add("turn_without_model")
    if "missing_trace_point" in limits and _trace_points_pass(manifest, items, len(turns)):
        passed.add("missing_trace_point")
    if "action_without_approval" in limits and _approved(
        manifest, exchanges, items, covered, targets
    ):
        passed.add("action_without_approval")
    if "call_cut" in limits and (
        not trace.second_messages(turns)
        or (
            targets is not None
            and not targets.stdio
            and isinstance(manifest.get("models"), list)
            and "claude-code" not in manifest["models"]
            and all(complete(file) for file in (backend.FILE, mcp_proxy.FILE, db_proxy.FILE))
        )
    ):
        passed.add("call_cut")
    return passed


def read_bytes(path: Path) -> bytes | None:
    """The bytes of a file, or None if it cannot be read."""
    try:
        return path.read_bytes()
    except OSError:
        return None


def read_json(data: bytes | None) -> Any:
    if data is None:
        return None
    try:
        return loads(data.decode("utf-8"))
    except ValueError:
        return None


def pin_problem(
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
        if pin_problem(name, pinned, copy, data) is None:
            out[name] = data[name]
        elif name in PARSERS and name not in pinned and name not in copy:
            out[name] = b""
        else:
            out[name] = None
    return out


def proved_entry_checks(
    limits: set[str],
    declared: dict[str, Any],
    row: dict[str, Any] | None,
    proof: dict[str, Any] | None,
    checks: list[dict[str, Any]],
) -> set[str]:
    if row is None or proof is None or not limits & CLASSIFIED:
        return set()
    passed = {check["check"] for check in checks if check["verdict"] == verdict.PASS}
    if not {"evidence", "script", "entry", "entry_trust"} <= passed:
        return set()
    manifest = read_json(proof["files"][verdict.MANIFEST])
    want = declared["replay"]
    base = None
    if want and want["recorded"]:
        if not {"missing_base", "recorded"} <= passed:
            return set()
        base = _classification_files(
            (gate_targets.FILE, *replay.COPIED), row["replay"].get("files"), proof["base"]
        )
    files = _classification_files(FILES, row.get("files"), proof)
    return proved(limits, manifest, files, base)
