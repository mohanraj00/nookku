"""The checks of a test that had no source to read (SPEC.md section 8.6, "Checks with no
source"). Such a check gives no finding, and its count of 0 does not show that it passed. The
list is the key `no_source` of findings.json. It changes no count and no verdict."""

from __future__ import annotations

from typing import Any

from nookku import entry_exit

KEY = "no_source"


def of_report(report: dict[str, Any], manifest: dict[str, Any], keys: dict[str, Any]) -> list[str]:
    """The name of each check with no source, in the order of the table of the findings, from
    the records that findings.json names, the manifest and the config keys of the checks."""
    rows = report["sessions"]
    sessions = [s for s in rows if s["items"] >= 1]
    session = bool(sessions)
    model_api = report["model_api"] is not None or "gateway" in report
    backend, mcp = report["backend"] is not None, report["mcp"] is not None
    database, otel = report["database"] is not None, report["otel"] is not None
    egress = manifest.get("egress")
    proxies = isinstance(egress, dict) and isinstance(egress.get("proxies"), dict)
    span = otel and keys["citation_evidence"] == "app"
    record = session or model_api or backend or mcp or database
    # True: the check is off, or the test has a source of the check.
    has = {
        entry_exit.CHECK: entry_exit.KEY not in manifest or entry_exit.known(manifest) is not None,
        "reply_not_from_model": keys["model_reply_match"] == "off" or session or model_api,
        "citation_not_read": not keys["citation_field"] or record or span,
        "tool_error": session or model_api or mcp,
        "command_failed": session,
        "backend_error": backend,
        "model_api_error": model_api,
        "questions_lost": model_api,
        "database_error": database or otel,
        "proxy_call_without_span": "openinference" in report,
        # The check runs only with the egress answer of the manifest (section 8.8).
        "unseen_call": otel and proxies,
        # The trace reads the errors of a Codex session file that it read.
        "model_error": any(s["harness"] == "codex" and s["version"] is not None for s in rows),
        "turn_without_model": session,
        "call_cut": any(s["harness"] == "claude-code" for s in sessions)
        or backend
        or mcp
        or database,
    }
    return [check for check, found in has.items() if not found]
