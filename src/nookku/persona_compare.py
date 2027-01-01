"""The comparison of 2 persona reports (SPEC.md section 7.24, "Compare", #847).

It reads 2 reports that `persona_group.verify` accepts and gives the difference of the proved
part for each persona, b minus a. It refuses 2 reports whose runs are not the same measurement.
It writes no file, runs no test and uses no model."""

from __future__ import annotations

import math
from typing import Any

from nookku.persona_group import _percent, wilson_limits

VERSION = 1


def refusal(a: dict[str, Any], b: dict[str, Any]) -> str | None:
    """Why the 2 reports cannot be compared, or None."""
    if a["run"] == b["run"]:
        return "the 2 reports are the same report"
    for key, text in (("runner", "runner"), ("prompt_sha256", "prompt template")):
        if a[key] != b[key]:
            return f"the 2 reports have a different {text}"
    rows = [{p["name"]: p for p in report["personas"]} for report in (a, b)]
    other = sorted(set(rows[0]) ^ set(rows[1]))
    if other:
        return f"only 1 of the 2 reports has the persona {other[0]}"
    for name, row in rows[0].items():
        # The bytes of the persona file include its proofs.
        if row["sha256"] != rows[1][name]["sha256"]:
            return f"the persona file of {name} is different"
        if row["goal"]["runs"] != rows[1][name]["goal"]["runs"]:
            return f"the repeats of {name} are different"
    return None


def newcombe(a: tuple[int, int], b: tuple[int, int]) -> list[float] | None:
    """The 95% interval of the difference b minus a of 2 independent parts, each as (proved,
    count), with the Newcombe method 10. None if a part has no run."""
    first, second = wilson_limits(*a), wilson_limits(*b)
    if first is None or second is None:
        return None
    p, q = a[0] / a[1], b[0] / b[1]
    low = q - p - math.hypot(q - second[0], first[1] - p)
    high = q - p + math.hypot(second[1] - q, p - first[0])
    return [round(max(-1.0, low), 4), round(min(1.0, high), 4)]


def _side(goal: dict[str, Any]) -> dict[str, Any]:
    return {k: goal[k] for k in ("counted_proved", "counted", "rate", "inconclusive")}


def _difference(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    found = None
    if a["counted"] and b["counted"]:
        found = round(b["counted_proved"] / b["counted"] - a["counted_proved"] / a["counted"], 4)
    return {"a": _side(a), "b": _side(b), "difference": found}


def _with_range(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    pairs = [(x["counted_proved"], x["counted"]) for x in (a, b)]
    return {**_difference(a, b), "range": newcombe(pairs[0], pairs[1])}


def compare(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """The comparison of 2 reports that `refusal` accepts."""
    other = {p["name"]: p for p in b["personas"]}
    return {
        "v": VERSION,
        "a": {k: a[k] for k in ("run", "subject", "versions")},
        "b": {k: b[k] for k in ("run", "subject", "versions")},
        "group": _difference(a["group"]["goal"], b["group"]["goal"]),
        "personas": [
            {
                "name": p["name"],
                "goal": _with_range(p["goal"], other[p["name"]]["goal"]),
                "outcomes": [
                    {"name": x["name"], **_with_range(x, y)}
                    for x, y in zip(p["outcomes"], other[p["name"]]["outcomes"], strict=True)
                ],
            }
            for p in a["personas"]
        ],
    }


def _points(value: float) -> str:
    return f"{100 * value:+.1f}"


def _line(who: str, row: dict[str, Any]) -> str:
    sides = []
    for side in ("a", "b"):
        part = row[side]
        rate = "no run counts" if part["rate"] is None else _percent(part["rate"])
        sides.append(f"{side} {part['counted_proved']} of {part['counted']} ({rate})")
    text = f"{who}: {', '.join(sides)}. Difference b minus a: "
    if row["difference"] is None:
        return text + "none, because a report has no run that counts."
    text += f"{_points(row['difference'])} points"
    found = row.get("range")
    if found is None:
        return text + "."
    text += f", 95% range {_points(found[0])} to {_points(found[1])}."
    if found[0] <= 0 <= found[1]:
        text += " The range includes 0, so these runs do not show a difference."
    return text


def summary(found: dict[str, Any]) -> list[str]:
    """The lines of a comparison."""
    lines = [f"{s}: {found[s]['run']}, subject {found[s]['subject']}" for s in ("a", "b")]
    if found["a"]["versions"] != found["b"]["versions"]:
        names = [", ".join(map(str, found[s]["versions"])) or "none" for s in ("a", "b")]
        lines.append(
            f"Warning: the simulated user had other versions: a {names[0]}, b {names[1]}. A "
            "difference can come from that."
        )
    lines += [_line(f"Persona {p['name']}", p["goal"]) for p in found["personas"]]
    lines.append(_line("Group", found["group"]))
    lines.append("This comparison is no verdict. Simulated users are not real users.")
    return lines
