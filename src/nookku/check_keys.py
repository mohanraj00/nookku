"""The config keys of the trace checks (SPEC.md sections 7.1 and 8.6): their defaults, and
their values in the manifest of a test."""

from __future__ import annotations

from typing import Any

from .config import MATCHES, is_host_list, is_required, is_scope

# The default of the config key repeated_reply: the count of consecutive turns with the same
# reply that gives a repeated_reply finding (SPEC.md section 8.6).
REPEATED_REPLY = 2
# The config keys of the checks, with their defaults. The manifest records their values
# (recorded_keys).
TRACE_KEYS: dict[str, Any] = {
    "repeated_reply": REPEATED_REPLY,
    "model_reply_field": "",
    "model_reply_match": "normalized",
    # The dot path of the source locators in the JSON of a reply, and the prefix that the
    # citation_not_read check removes from a locator (SPEC.md section 8.6). Empty: no check.
    "citation_field": "",
    "citation_prefix": "",
    # The locators and the prefixes that a reply can cite (citation_out_of_scope). Empty: no
    # scope for the test.
    "citation_scope": [],
    # The rule of the replies that must have a locator (citation_missing). Empty: each reply
    # with a JSON object.
    "citation_required": {},
    # True: a reply that is not a JSON object gives a citation_missing finding.
    "citation_required_json": False,
    # The evidence that resolves a locator in the citation_not_read check: `record` or `app`
    # (SPEC.md section 8.6, "Citation evidence").
    "citation_evidence": "record",
    # The hosts that the checks of the egress spans skip (SPEC.md section 8.8).
    "egress_ignore": [],
}


def recorded_keys(data: dict[str, Any]) -> dict[str, Any]:
    """The value of each config key of the checks for `trace` in the manifest (SPEC.md section
    7.2), from a checked config. The manifest has citation_required_json only if it is true, and
    citation_evidence only if it is `app`, so the manifest of a test that does not use these
    keys is the same as in 1.1.0."""
    out = {k: data.get(k, default) for k, default in TRACE_KEYS.items()}
    if not out["citation_required_json"]:
        del out["citation_required_json"]
    if out["citation_evidence"] != "app":
        del out["citation_evidence"]
    return out


def trace_keys(manifest: dict[str, Any]) -> dict[str, Any]:
    """The config keys of the checks that the manifest records. A key that a manifest from
    before the key does not have, or a value that config.check refuses, gives the default."""
    keys = manifest.get("trace")
    keys = keys if isinstance(keys, dict) else {}
    out = dict(TRACE_KEYS)
    count = keys.get("repeated_reply")
    if isinstance(count, int) and not isinstance(count, bool) and (count == 0 or count >= 2):
        out["repeated_reply"] = count
    field = keys.get("model_reply_field")
    if isinstance(field, str) and (field == "" or all(field.split("."))):
        out["model_reply_field"] = field
    if keys.get("model_reply_match") in MATCHES:
        out["model_reply_match"] = keys["model_reply_match"]
    field = keys.get("citation_field")
    if isinstance(field, str) and (field == "" or all(field.split("."))):
        out["citation_field"] = field
    if isinstance(keys.get("citation_prefix"), str):
        out["citation_prefix"] = keys["citation_prefix"]
    if "citation_scope" in keys:
        # A scope that the check cannot use is None, so the check fails closed.
        scope = keys["citation_scope"]
        out["citation_scope"] = scope if is_scope(scope) else None
    # A rule that is not valid gives the default, the rule with the most replies.
    if is_required(keys.get("citation_required")):
        out["citation_required"] = keys["citation_required"]
    # A value that is not a boolean is true, the value with the most findings.
    out["citation_required_json"] = keys.get("citation_required_json", False) is not False
    # Each value that is not `app` is `record`, the value with the most findings.
    if keys.get("citation_evidence") == "app":
        out["citation_evidence"] = "app"
    ignore = keys.get("egress_ignore")
    if is_host_list(ignore):
        out["egress_ignore"] = ignore
    return out
