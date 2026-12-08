"""The entry mode and the evidence that a gate consumer can use (SPEC.md section 7.15)."""

from typing import Any

FIELD = "entry_trust"
ACCOUNT = {"mode": "untrusted", "runner": "account"}
STOPPED = "entry_stopped"
SUPPLIED = "entry_supplied"
STDIO_ERROR = "mcp_stdio_error"

# These checks use the tap, the answer key, or the recorded players.
INDEPENDENT = frozenset(
    {
        "agent_error",
        "repeated_reply",
        "citation_missing",
        "citation_out_of_scope",
        "answer_key_mismatch",
        "answer_key_missing",
        "replay_changed",
        "replay_miss",
    }
)


def proven(manifest: object) -> bool:
    return (
        isinstance(manifest, dict)
        and manifest.get(FIELD) == ACCOUNT
        and manifest.get(STOPPED) is True
    )


def entry_limits(test: dict[str, Any], totals: list[dict[str, Any]], limits: set[str]) -> set[str]:
    """The limited checks that can use entry-supplied data."""
    limits = limits | test["limits"].keys()
    limits.update(total["check"] for total in totals if test["name"] in total["tests"])
    return limits - INDEPENDENT


def verify_lists(stored: object, computed: dict[str, Any]) -> str | None:
    """Give the reason that a consumer cannot use the lists of an untrusted result."""
    if FIELD not in computed:
        return None
    rows = stored.get("tests") if isinstance(stored, dict) else None
    given = (
        {
            row["name"]: row
            for row in rows
            if isinstance(row, dict) and isinstance(row.get("name"), str)
        }
        if isinstance(rows, list)
        else {}
    )
    failures = []
    for test in computed["tests"]:
        name = test["name"]
        want = test[SUPPLIED]
        row = given.get(name, {})
        listed = row.get(SUPPLIED)
        if listed != want:
            actual = (
                [item for item in listed if isinstance(item, str)]
                if isinstance(listed, list)
                else []
            )
            names = ", ".join(sorted(set(want) | set(actual))) or "none"
            problem = "is missing" if SUPPLIED not in row else "differs from the sealed files"
            failures.append(f"Test {name}: {SUPPLIED} {problem}. Checks: {names}.")
    return " ".join(failures) or None


def supplied_lines(report: dict[str, Any]) -> list[str]:
    """Name each test with a nonempty list from a verified report."""
    if FIELD not in report:
        return []
    return [
        f"Test {test['name']}: entry-supplied checks: {', '.join(test[SUPPLIED])}."
        for test in report["tests"]
        if test[SUPPLIED]
    ]
