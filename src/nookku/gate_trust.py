"""The entry mode and the evidence that a gate consumer can use (SPEC.md section 7.15)."""

from typing import Any

FIELD = "entry_trust"
ACCOUNT = {"mode": "untrusted", "runner": "account"}
# The runner of a Workspace pod with no root: the entry of each test runs in its own pod
# (SPEC.md section 7.15, "The pod runner").
POD = {"mode": "untrusted", "runner": "pod"}
RUNNERS = (ACCOUNT, POD)
STOPPED = "entry_stopped"
# The manifest key of the entry pod of a test of the pod runner, and its string keys.
POD_RECORD = "entry_pod"
POD_KEYS = ("uid", "image", "container_id")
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


def runner_of(value: object) -> dict[str, str] | None:
    """The trust object of a runner that is exactly the value, or None."""
    return next((runner for runner in RUNNERS if value == runner), None)


def not_recorded(manifest: dict[str, object]) -> str:
    """The reason that a test with no recorded stop of its entry cannot get a late end."""
    runner = (runner_of(manifest.get(FIELD)) or ACCOUNT)["runner"]
    return f"the entry {runner} stop was not recorded. Start a new gate run"


def pod_record(value: object) -> bool:
    """True if the value has the form of the manifest key entry_pod."""
    return isinstance(value, dict) and all(
        isinstance(value.get(key), str) and value[key] for key in POD_KEYS
    )


def proven(manifest: object, trust: object) -> bool:
    """True if a manifest records the runner of `trust`, the trust object of the ledger, and a
    proven stop. Thus a ledger of one runner does not accept a test of the other runner. A test
    of the pod runner also needs the record of its entry pod."""
    return (
        isinstance(manifest, dict)
        and runner_of(trust) is not None
        and manifest.get(FIELD) == trust
        and manifest.get(STOPPED) is True
        and (trust != POD or pod_record(manifest.get(POD_RECORD)))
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
