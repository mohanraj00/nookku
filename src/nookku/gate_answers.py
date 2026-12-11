"""The answer key of a test of a gate file (SPEC.md section 7.15, "The answer key of a test",
#806). `read_key` reads and checks the key file before the run makes the gate folder. `problem`
is the check `answers` of the result: it shows that the test used that key."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from nookku import answer_key, policy, seal, verdict
from nookku.config import OLD_STATE_DIR, STATE_DIR, ConfigError, regular_bytes
from nookku.gate_file import ANSWERS_COPY, GateError
from nookku.gate_write import INPUTS

RUN = "run.json"


def read_key(root: Path, base: Path, declared: dict[str, Any]) -> tuple[dict[str, Any], bytes]:
    """The manifest key `answer_key` and the bytes of the key file of a test with `answers`
    (SPEC.md section 7.15, "The answer key of a test"). `base` is the folder of the gate file.
    Raise GateError if the file is not a file of the project, cannot be read, breaks a rule of
    the key file, or has no protection of the policy key answer_keys."""
    given = declared["file"]
    top = root.resolve()
    try:
        file = (base / given).resolve()
    # Python 3.10 to 3.12 raise RuntimeError for a symlink loop.
    except (OSError, ValueError, RuntimeError):
        raise GateError(f"the answer key {given!r} is not a file") from None
    if not file.is_relative_to(top):
        raise GateError(f"the answer key {given!r} is not in the project folder")
    parts = file.relative_to(top).parts
    if parts and parts[0].casefold() in (STATE_DIR, OLD_STATE_DIR):
        raise GateError(f"the answer key {given!r} is in the state folder")
    inside = "/".join(parts)
    try:
        data = regular_bytes(file, "", f"the answer key {given!r}")
        key = answer_key.parse(data, declared["match"], declared["tolerance"])
        rules = policy.read(root)
    except ConfigError as e:
        raise GateError(str(e)) from None
    except policy.PolicyError as e:
        raise GateError(f"the policy file: {e}") from None
    except ValueError as e:
        raise GateError(f"the answer key {given!r} is not valid: {e}") from None
    if not policy.protects(rules.get("answer_keys"), inside):
        raise GateError(
            f"the policy key answer_keys does not protect the answer key {inside}. A person "
            "adds the path of the file, or of a folder above it, to the key with: nookku policy "
            "set answer_keys"
        )
    return answer_key.record_of(inside, data, key, declared), data


def problem(
    declared: dict[str, Any],
    row: dict[str, Any],
    inputs: dict[str, bytes],
    manifest: dict[str, Any],
    copy: dict[str, Any],
) -> str | None:
    """Why a test with `answers` did not use the key that the run read before the first test, or
    None (SPEC.md section 7.15, the check `answers`). The check reads only the gate file, the
    ledger row, the copy in inputs/, the manifest and the copy of the test seal."""
    key, data = row.get("answer_key"), inputs.get(ANSWERS_COPY)
    names = ("file", "sha256", "source", "version", "field", "match", "tolerance")
    if (
        not isinstance(key, dict)
        or set(key) != set(names)
        or not isinstance(key["file"], str)
        or not key["file"]
    ):
        return f"The row of the test in {RUN} has no valid answer_key."
    if any(key[name] != declared[name] for name in ("field", "match", "tolerance")):
        return f"The answer_key of {RUN} does not have the rule of the gate file."
    where = f"{INPUTS}/{row.get('name')}/{ANSWERS_COPY}"
    if data is None or seal.sha256_of(data) != key["sha256"]:
        return f"{where} is not the key file of the answer_key of {RUN}."
    try:
        parsed = answer_key.parse(data, declared["match"], declared["tolerance"])
    except ValueError as e:
        return f"{where} is not a valid key file: {e}."
    if (parsed["source"], parsed["version"]) != (key["source"], key["version"]):
        return f"{where} does not have the source and the version of the answer_key of {RUN}."
    rules = row.get("policy")
    paths = rules.get("answer_keys") if isinstance(rules, dict) else None
    if not policy.protects(paths, key["file"]):
        return f"The policy key answer_keys does not protect the key file {key['file']}."
    if manifest.get("answer_key") != key:
        return f"The answer_key of {verdict.MANIFEST} is not the answer_key of {RUN}."
    if copy.get(answer_key.COPY) != key["sha256"]:
        return f"{answer_key.COPY} of the test is not the key file of the answer_key of {RUN}."
    return None
