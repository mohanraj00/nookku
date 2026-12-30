"""Write conformance/compat/matrix.json: the versions of each release of Nookku (#579).

For each tag `v<version>`, the script reads 3 files at that tag:

- `pyproject.toml`: the package name;
- `SPEC.md`: the spec version of the first line, and the fields of `verdict.json` (section 7.14);
- `record.py` of the package: the row versions that a writer writes and that a reader reads.

It puts the releases with the same values into one row. If the working tree has other values
than the last tag, a last row gives the values of the working tree. Its name is the package
version if that version is after the last tag (the prep of a release), else `unreleased`.
tests/test_compat.py fails if the working tree differs from the last row, or if the table of
docs/reference/compatibility.md differs from the file. After a change to a version, run this
script in a clone with the tags, and commit the file and the table that it prints.

usage: uv run python scripts/compat_matrix.py
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
MATRIX = ROOT / "conformance" / "compat" / "matrix.json"
RECORDS = ("src/nookku/record.py", "src/verbatim_relay/record.py")
# The constants of record.py that name a version that a writer writes.
WRITTEN = (
    "VERSION",
    "FAILED_STREAM_VERSION",
    "STREAM_PART_VERSION",
    "ATTACHMENTS_VERSION",
    "STRUCTURED_INPUT_VERSION",
)
UNRELEASED = "unreleased"

Read = Callable[[str], "str | None"]


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in version.split("."))


def _constants(text: str) -> dict[str, Any]:
    """The string constants and the tuple VERSIONS of a record.py, with no import."""
    found: dict[str, Any] = {}
    for name, value in re.findall(r'^([A-Z_]+) = "([^"]*)"', text, re.M):
        found[name] = value
    tuple_ = re.search(r"^VERSIONS = \(([^)]*)\)", text, re.M)
    if tuple_:
        items = [i.strip() for i in tuple_.group(1).split(",") if i.strip()]
        found["VERSIONS"] = [i.strip('"') if i.startswith('"') else found[i] for i in items]
    return found


def _verdict(spec: str) -> dict[str, Any] | None:
    """The version and the fields of verdict.json in SPEC.md section 7.14, or None."""
    start = spec.find("**`verdict.json`.**")
    if start < 0:
        return None
    end = spec.find("In `classes`", start)
    rows = re.findall(r"^\| `([a-z_]+)` \| [^|]+ \| ([^|]*)\|", spec[start:end], re.M)
    version = next((int(m) for f, m in rows if f == "v" for m in re.findall(r"`(\d+)`", m)), None)
    optional = [f for f, meaning in rows if meaning.strip().startswith("Only ")]
    return {
        "v": version,
        "fields": [f for f, _ in rows if f not in optional],
        "optional": optional,
    }


def cells(read: Read) -> dict[str, Any]:
    """The values of one release, from a function that reads a file of the release."""
    pyproject = read("pyproject.toml") or ""
    spec = read("SPEC.md") or ""
    record = next(text for text in map(read, RECORDS) if text is not None)
    found = _constants(record)
    written = sorted({found[n] for n in WRITTEN if n in found}, key=_key)
    read_ = set(found.get("VERSIONS", [found["VERSION"]]))
    if "STREAM_PART_VERSION" in found:
        read_.add(found["STREAM_PART_VERSION"])
    name = re.search(r'^name = "([^"]+)"', pyproject, re.M)
    header = re.search(r"specification, v(\d+\.\d+)", spec.split("\n", 1)[0])
    return {
        "package": name.group(1) if name else None,
        "spec": header.group(1) if header else None,
        "writes": written,
        "reads": sorted(read_, key=_key),
        "verdict": _verdict(spec),
    }


def _at(tag: str) -> Read:
    def read(path: str) -> str | None:
        done = subprocess.run(
            ["git", "show", f"{tag}:{path}"], cwd=ROOT, capture_output=True, text=True
        )
        return done.stdout if done.returncode == 0 else None

    return read


def tree(path: str) -> str | None:
    """Read a file of the working tree."""
    file = ROOT / path
    return file.read_text(encoding="utf-8") if file.is_file() else None


def matrix() -> list[dict[str, Any]]:
    """The rows of the matrix, from the tags and the working tree."""
    listed = subprocess.run(
        ["git", "tag", "--list", "v*"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    tags = [t for t in listed if re.fullmatch(r"v\d+\.\d+\.\d+", t)]
    tags.sort(key=lambda t: _key(t[1:]))
    if not tags:
        raise SystemExit("no tag v<version>: run the script in a clone with the tags")
    rows: list[dict[str, Any]] = []
    for tag in tags:
        values = cells(_at(tag))
        if rows and {k: rows[-1][k] for k in values} == values:
            rows[-1]["to"] = tag[1:]
        else:
            rows.append({"from": tag[1:], "to": tag[1:], **values})
    rows[-1]["to"] = None
    now = cells(tree)
    if {k: rows[-1][k] for k in now} != now:
        # The prep of a release sets the package version before the tag. Then the row of the
        # working tree gets that version, as the script gives it after the tag.
        version = re.search(r'^__version__ = "([^"]+)"', tree("src/nookku/__init__.py") or "", re.M)
        last = tags[-1][1:]
        # The last released row ends at the last tag, so that no 2 rows give the same release.
        rows[-1]["to"] = last
        if version and _key(version.group(1)) > _key(last):
            rows.append({"from": version.group(1), "to": None, **now})
        else:
            rows.append({"from": UNRELEASED, "to": None, **now})
    return rows


def _list(versions: list[str]) -> str:
    return ", ".join(f"`{v}`" for v in versions)


def table(rows: list[dict[str, Any]]) -> str:
    """The Markdown table of docs/reference/compatibility.md."""
    out = [
        "| Nookku | Package | Spec | Rows that it writes | Rows that it reads | `verdict.json` |",
        "|---|---|---|---|---|---|",
    ]
    for row in rows:
        if row["to"] is None:
            span = f"{row['from']} and later" if row["from"] != UNRELEASED else "Unreleased"
        else:
            span = row["from"] if row["from"] == row["to"] else f"{row['from']} to {row['to']}"
        verdict = row["verdict"]
        if verdict is None:
            shown = "none"
        else:
            shown = f"`{verdict['v']}`"
            if verdict["optional"]:
                names = " and ".join(f"`{f}`" for f in verdict["optional"])
                shown += f", with the optional {names}"
        out.append(
            f"| {span} | `{row['package']}` | `{row['spec']}` | {_list(row['writes'])} "
            f"| {_list(row['reads'])} | {shown} |"
        )
    return "\n".join(out) + "\n"


def text(rows: list[dict[str, Any]]) -> str:
    return json.dumps({"v": 1, "rows": rows}, indent=1) + "\n"


if __name__ == "__main__":
    found = matrix()
    MATRIX.parent.mkdir(exist_ok=True)
    MATRIX.write_text(text(found), encoding="utf-8")
    print(table(found), end="")
