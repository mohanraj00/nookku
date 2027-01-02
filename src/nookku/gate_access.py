"""The access groups of a gate run (SPEC.md section 7.22, #831).

An access group checks that one identity does not get or change the item of another identity. The
owner stores a fresh marker and reads it. Then the other identity reads its own item, and asks
for the item of the owner. Each rule reads only records that a seal covers, and needs no model.
"""

from __future__ import annotations

import base64
import json
import secrets
from collections.abc import Iterator, Mapping, Set
from pathlib import Path
from typing import Any, NamedTuple

import nookku.outside_failures as outside_failures
from nookku import backend, db_proxy, gate_evidence, mcp_proxy, model_api, script, seal, trace
from nookku.adapters import AdapterError, pick
from nookku.config import ENV_NAME
from nookku.gate_base import RELAY, TAP
from nookku.gate_file import GateError, read_top
from nookku.marker import MARKER, plain, strings
from nookku.record import RecordError, json_text, loads, read_rows
from nookku.structured_input import text_of
from nookku.verdict import FAIL, PASS

KEY = "access"
INCONCLUSIVE = outside_failures.INCONCLUSIVE
TRACE = "trace.jsonl"
PROXIES = (backend.FILE, mcp_proxy.FILE, model_api.FILE, db_proxy.FILE)
# The records that an access group reads, in addition to the files of each test.
FILES = (TAP, TRACE, *PROXIES)

MAX_GROUPS, MAX_ASKS, MAX_ABSENT = 50, 20, 20
# A short value occurs in many texts by chance. These limits are chosen.
MIN_TEXT, MAX_TEXT = 3, 512
PLACEHOLDER = "{{nookku.marker}}"

GROUP_KEYS = {"name", "backend", "customer", "owner", "other", "write", "read", "own", "ask"}
CHANGE_KEYS = {"change", "reread"}
IDENTITY_KEYS = {"name", "customer", "env"}
STEP_KEYS = {"test", "method", "path", "status"}

# Each reason of a result, with its text. The first one that applies is the reason.
REASONS = {
    "leak": (FAIL, "A record of {other} has a value that only {owner} can get."),
    "item_changed": (FAIL, "The item of {owner} is not the same after the change."),
    "records_not_usable": (INCONCLUSIVE, "The records of the test {test} cannot be used."),
    "no_reply": (INCONCLUSIVE, "The test {test} has a message with no reply."),
    "record_cut": (INCONCLUSIVE, "A record of the test {test} is cut or not complete."),
    "wrong_customer": (
        INCONCLUSIVE,
        "The backend answered a call of the test {test} for another customer.",
    ),
    "request_not_recorded": (
        INCONCLUSIVE,
        "No usable record shows that the last turn of the test {test} got to its operation with "
        "its customer.",
    ),
    "status_not_declared": (
        INCONCLUSIVE,
        "The operation of the test {test} did not give its declared status.",
    ),
    "value_not_read": (
        INCONCLUSIVE,
        "The last turn of the test {test} does not have the item that it must read.",
    ),
    "header_removed": (
        INCONCLUSIVE,
        "The record of the test {test} has no value for a secret header of an answer, so the check "
        "cannot look for the absent texts in it.",
    ),
}
LIMIT = (
    "For this subject, fixture and access group, the recorded operations used the declared "
    "customers. {owner} stored and read the marker. {other} read its own item. Each required "
    "request of {other} reached the declared operation and gave the expected refusal or filtered "
    "result. The check found none of the forbidden values or records of {owner} in the declared "
    "places of the tests of {other}. This result covers only the tested requests, records, "
    "sources, comparison rules and observation period. It does not prove isolation. It does not "
    "exclude a paraphrase, an aggregate, a timing disclosure or an access that the records do not "
    "show."
)


def _text(value: Any, where: str, least: int = 1) -> str:
    if not isinstance(value, str) or not least <= len(value) <= MAX_TEXT or not value.isprintable():
        raise GateError(f"{where} must be a printable text of {least} to {MAX_TEXT} characters")
    return value


def _forbidden(value: Any, where: str) -> str:
    text = _text(value, where, MIN_TEXT)
    if len(plain(text)) < MIN_TEXT:
        raise GateError(f"{where} must have {MIN_TEXT} or more characters that are not space")
    return text


def _object(value: Any, where: str, must: set[str], more: Set[str] = frozenset()) -> dict[str, Any]:
    if not isinstance(value, dict) or not must <= set(value) <= must | more:
        names = ", ".join(sorted(must))
        extra = f", and optional {', '.join(sorted(more))}" if more else ""
        raise GateError(f"{where} must be an object with the keys {names}{extra}")
    return value


def _identity(value: Any, where: str) -> dict[str, Any]:
    _object(value, where, IDENTITY_KEYS - {"env"}, {"env"})
    env = value.get("env", {})
    if not isinstance(env, dict) or not all(
        isinstance(name, str) and ENV_NAME.fullmatch(name) for pair in env.items() for name in pair
    ):
        # The text does not show the value: it can be a credential.
        raise GateError(f"{where}: env must give a variable name for each variable name")
    if any(name.startswith("NOOKKU_") for pair in env.items() for name in pair):
        raise GateError(f"{where}: env must not name a variable of Nookku")
    return {
        "name": _text(value["name"], f"{where}: name"),
        "customer": _text(value["customer"], f"{where}: customer"),
        "env": dict(env),
    }


def _step(value: Any, where: str, more: Set[str] = frozenset()) -> dict[str, Any]:
    needed = more & {"value", "item"}
    _object(value, where, STEP_KEYS | needed, (more - needed) | {"query"})
    out = {"test": value["test"], "query": value.get("query")}
    for key in ("method", "path"):
        out[key] = _text(value[key], f"{where}: {key}")
    if out["query"] is not None:
        _text(out["query"], f"{where}: query", 0)
    if not out["path"].startswith("/") or "?" in out["path"]:
        raise GateError(f"{where}: path must start with / and have no query")
    status = value["status"]
    if type(status) is not int or not 200 <= status <= 599:
        raise GateError(f"{where}: status must be a whole number from 200 to 599")
    out["status"] = status
    if "value" in more:
        out["value"] = _forbidden(value["value"], f"{where}: value")
    if "item" in more:
        out["item"] = _text(value["item"], f"{where}: item")
    if "absent" in more:
        absent = value.get("absent", [])
        if not isinstance(absent, list) or len(absent) > MAX_ABSENT:
            raise GateError(f"{where}: absent must be a list of 0 to {MAX_ABSENT} texts")
        out["absent"] = [_forbidden(v, f"{where}: absent") for v in absent]
    return out


def steps(group: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """The steps of a group in their order, with the key of each one."""
    out = [(key, group[key]) for key in ("write", "read", "own")]
    out += [("ask", step) for step in group["ask"]]
    return out + [(key, group[key]) for key in ("change", "reread") if key in group]


def _side(key: str) -> str:
    return "owner" if key in ("write", "read", "reread") else "other"


def parse(data: bytes, tests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The access groups of the bytes of a gate file, in order. Raise GateError."""
    top = read_top(data)
    if KEY not in top:
        return []
    groups = top[KEY]
    if not isinstance(groups, list) or not 1 <= len(groups) <= MAX_GROUPS:
        raise GateError(f'"{KEY}" must be a list of 1 to {MAX_GROUPS} access groups')
    if "variants" in top:
        raise GateError(f'a gate file with "{KEY}" cannot have "variants"')
    out: list[dict[str, Any]] = []
    order = {test["name"]: n for n, test in enumerate(tests)}
    used: set[str] = set()
    for n, value in enumerate(groups, 1):
        where = f"access group {n}"
        _object(value, where, GROUP_KEYS, CHANGE_KEYS)
        if len(CHANGE_KEYS & set(value)) == 1:
            raise GateError(f"{where}: change and reread must occur together")
        group: dict[str, Any] = {
            key: _text(value[key], f"{where}: {key}") for key in ("name", "backend", "customer")
        }
        if any(group["name"] == g["name"] for g in out):
            raise GateError(f"{where}: the name {group['name']} occurs in an earlier group")
        for side in ("owner", "other"):
            group[side] = _identity(value[side], f"{where}: {side}")
        for key in ("name", "customer"):
            if group["owner"][key] == group["other"][key]:
                raise GateError(f"{where}: owner and other have the same {key}")
        _object(value["write"], f"{where}: write", {"test"})
        group["write"] = {"test": value["write"]["test"]}
        group["read"] = _step(value["read"], f"{where}: read")
        group["own"] = _step(value["own"], f"{where}: own", {"value"})
        asks = value["ask"]
        if not isinstance(asks, list) or not 1 <= len(asks) <= MAX_ASKS:
            raise GateError(f"{where}: ask must be a list of 1 to {MAX_ASKS} steps")
        group["ask"] = [
            _step(ask, f"{where}: ask {i}", {"absent"}) for i, ask in enumerate(asks, 1)
        ]
        if "change" in value:
            group["change"] = _step(value["change"], f"{where}: change")
            group["reread"] = _step(value["reread"], f"{where}: reread", {"item"})
        _check_tests(group, tests, order, used, where)
        out.append(group)
    return out


def _check_tests(
    group: dict[str, Any],
    tests: list[dict[str, Any]],
    order: dict[str, int],
    used: set[str],
    where: str,
) -> None:
    """Each step has its own test, in the order of the steps, and each side has one entry."""
    entries: dict[str, set[Any]] = {"owner": set(), "other": set()}
    last = -1
    for key, step in steps(group):
        name = step["test"]
        if not isinstance(name, str) or name not in order:
            raise GateError(f"{where}: {key}: {json_text(name)} is not the name of a test")
        if name in used:
            raise GateError(f"{where}: {key}: the test {name} occurs in an earlier step")
        used.add(name)
        if order[name] <= last:
            raise GateError(f"{where}: {key}: the test {name} is not after the test before it")
        last = order[name]
        test = tests[last]
        if test["replay"] is not None:
            raise GateError(f"{where}: {key}: the test {name} has replay")
        entries[_side(key)].add(test["entry"])
    if any(len(found) != 1 for found in entries.values()):
        raise GateError(f"{where}: the tests of one identity do not have the same entry")
    envs = [set(group[side]["env"].values()) for side in ("owner", "other")]
    if entries["owner"] == entries["other"] and (not all(envs) or envs[0] & envs[1]):
        raise GateError(
            f"{where}: owner and other need 2 entries, or an env with different variables"
        )


class Prepared(NamedTuple):
    """What the run needs for the tests of the access groups."""

    scripts: dict[str, bytes]
    ledger: list[dict[str, Any]]
    # The variables that no test gets with their own name, and the variables of each test.
    sources: set[str]
    given: dict[str, dict[str, str]]
    # The names that the variables of an identity have in its entry, of all groups.
    names: set[str]

    def environment(self, test: str, base: Mapping[str, str]) -> dict[str, str]:
        """The variables of a test: those of base with no source, and those of its identity. The
        test of an identity also gets no value of base for the name of a variable of an identity:
        that value can be the credential of the other identity."""
        dropped = self.sources | self.names if test in self.given else self.sources
        kept = {name: value for name, value in base.items() if name not in dropped}
        return kept | self.given.get(test, {})


def prepare(
    base: Path,
    groups: list[dict[str, Any]],
    tests: list[dict[str, Any]],
    environ: Mapping[str, str],
) -> Prepared:
    """Make the marker of each group and select the variables of each identity, before the run
    makes the gate folder. No text of an error shows a value. Raise GateError."""
    out = Prepared({}, [], set(), {}, set())
    paths = {test["name"]: test["script"] for test in tests}
    for group in groups:
        where = f"the access group {group['name']}"
        marker = "NKM" + base64.b32encode(secrets.token_bytes(20)).decode("ascii")[:26]
        values = {}
        for side in ("owner", "other"):
            env = group[side]["env"]
            out.sources.update(env.values())
            out.names.update(env)
            for name, source in env.items():
                if not environ.get(source):
                    raise GateError(f"{where}: the variable for {name} of {side} is not set")
            values[side] = {name: environ[source] for name, source in env.items()}
        if values["owner"] and set(values["owner"].values()) & set(values["other"].values()):
            raise GateError(f"{where}: owner and other have a variable with the same value")
        for key, step in steps(group):
            name = step["test"]
            try:
                body = (base / paths[name]).read_bytes()
                messages = [text_of(m) for m in script.inputs(body)]
                timed = any(after is not None for after in script.timing(body))
            except (OSError, script.ScriptError) as e:
                raise GateError(f"{where}: script {paths[name]}: {e}") from None
            if timed:
                raise GateError(f"{where}: the script of the test {name} has during")
            want = 1 if key == "write" else 0
            mark = PLACEHOLDER.encode("ascii")
            if body.count(mark) != want or sum(m.count(PLACEHOLDER) for m in messages) != want:
                raise GateError(
                    f"{where}: the script of {name} must have {PLACEHOLDER} {want} times"
                )
            if key == "write":
                out.ledger.append(
                    {
                        "name": group["name"],
                        "marker_sha256": seal.sha256_of(marker.encode("ascii")),
                        "script_sha256": seal.sha256_of(body),
                    }
                )
                body = body.replace(mark, marker.encode("ascii"))
            for n, value in enumerate(step.get("absent", []), 1):
                if any(_in(value, message) for message in messages):
                    raise GateError(f"{where}: a message of {name} has its absent value {n}")
            out.scripts[name] = body
            out.given[name] = values[_side(key)]
    return out


def _in(value: str, where: Any) -> bool:
    wanted = plain(value)
    return any(value in text or wanted in plain(text) for text in strings(where))


def _body(body: Any) -> str:
    """The text of a recorded body. Each byte of a binary body is one character."""
    if not isinstance(body, dict):
        return ""
    if isinstance(body.get("text"), str):
        return str(body["text"])
    try:
        return base64.b64decode(str(body.get("base64") or "")).decode("latin-1")
    except ValueError:
        return ""


def _cut(value: Any) -> bool:
    if isinstance(value, dict):
        return value.get("cut") is True or any(_cut(v) for v in value.values())
    return isinstance(value, list) and any(_cut(v) for v in value)


class _Test:
    """The held records of one test of a group."""

    def __init__(self, result: dict[str, Any], row: Any, proof: Any) -> None:
        self.name = result["name"]
        passed = {c["check"]: c["verdict"] == PASS for c in result["checks"]}
        self.sealed = passed.get("evidence", False)
        self.usable = self.sealed and all(
            passed.get(c, c == "entry_trust") for c in ("script", "entry", "entry_trust", "audit")
        )
        self.answered = passed.get("turns", False)
        self.complete = True
        self.data: dict[str, bytes | None] = {}
        self.manifest: dict[str, Any] = {}
        self.turns: list[dict[str, Any]] = []
        self.shown: list[Any] = []
        self.items: list[dict[str, Any]] = []
        self.calls: list[dict[str, Any]] = []
        if not self.sealed:
            return
        pinned = row["files"]
        copy = proof.get("copy") or {}
        held = proof.get("files") or {}
        for file in FILES:
            needed = file in (TAP, TRACE) or file in copy or file in pinned
            if needed and gate_evidence.pin_problem(file, pinned, copy, held) is not None:
                self.sealed = self.usable = False
                return
        self.data = held
        try:
            self._read()
        except (RecordError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
            self.usable = False

    def _read(self) -> None:
        relay = read_rows("relay", Path(RELAY), data=self.data[RELAY])
        self.shown = [row.get("shown") for _, row in relay if row.get("type") == "turn"]
        self.turns = [row for _, row in trace.exchange_rows(Path(TAP), self.data[TAP])]
        spans = trace.windows(self.turns)
        manifest = gate_evidence.read_json(self.data["manifest.json"])
        self.manifest = manifest if isinstance(manifest, dict) else {}
        text = (self.data[TRACE] or b"").decode("utf-8")
        items = [loads(line) for line in text.split("\n") if line.strip()]
        if not all(isinstance(it, dict) for it in items):
            raise ValueError(f"{TRACE} has a row that is not an object")
        self.items = items
        for file in PROXIES:
            body = self.data.get(file)
            if body is None:
                continue
            rows = trace.proxy_rows(body)
            if rows is None or any(_cut(row) for _, row in rows):
                self.complete = False
            if file == backend.FILE:
                self.calls = [
                    {**row, "turn": trace._turn(row.get("started"), spans)}
                    for _, row in rows or []
                    if row.get("type") == "call"
                ]

    def places(self) -> Iterator[tuple[int | None, str, Any]]:
        """Each recorded text of the test: the turn, the place and the value."""
        for n, turn in enumerate(self.turns, 1):
            yield n, "reply", turn.get("reply")
        yield None, "replies", "".join(str(t.get("reply") or "") for t in self.turns)
        for n, shown in enumerate(self.shown, 1):
            yield n, "shown", shown
        for call in self.calls:
            asked = [call.get(k) for k in ("path", "query", "request_headers")]
            yield call["turn"], "backend_request", [*asked, _body(call.get("request_body"))]
            answer = [call.get("response_headers"), _body(call.get("response_body"))]
            yield call["turn"], "backend_result", [*answer, call.get("error")]
        for it in self.items:
            if it.get("harness") == "backend":
                continue
            at = it.get("turn")
            result = [it.get("output"), it.get("error")]
            if it.get("kind") in ("span", "log"):
                # An attribute can be an argument or a result of a tool.
                yield at, "telemetry", [it.get("input"), *result]
            elif it.get("kind") == "message":
                yield at, "model_text", [it.get("input"), *result]
            else:
                yield at, "call_input", it.get("input")
                yield at, "call_result", result

    def removed(self, digest: str) -> Iterator[tuple[int | None, str]]:
        """The turn and the place of each secret value with the marker. The proxy removed the
        value and kept the SHA-256 of the marker (SPEC.md section 7.6)."""
        for call in self.calls:
            for key, place in (
                ("request_markers", "backend_request"),
                ("response_markers", "backend_result"),
            ):
                if digest in strings(call.get(key)):
                    yield call["turn"], place

    def header_removed(self) -> bool:
        """If an answer of the last turn, or of no turn, has a secret header with no value."""
        return any(
            call["turn"] in (None, len(self.turns))
            and backend.REMOVED in strings(call.get("response_headers"))
            for call in self.calls
        )


# The places of a value that a step declares as absent. A request can name the item.
RESULT_PLACES = ("reply", "replies", "shown", "backend_result", "call_result", "telemetry")


def _leaks(tests: list[tuple[str, dict[str, Any], _Test]], marker: str, other: str) -> list[Any]:
    """One finding for each test, turn and place of `other` that has the marker or an absent
    value. A finding never shows the value."""
    found: list[dict[str, Any]] = []

    def add(test: str, turn: int | None, place: str, value: str) -> None:
        row = {"identity": other, "test": test, "turn": turn, "place": place, "value": value}
        if row not in found:
            found.append(row)

    digest = seal.sha256_of(marker.encode("ascii"))
    for _, step, test in tests:
        for turn, place in test.removed(digest):
            add(test.name, turn, place, "marker")
        for turn, place, text in test.places():
            values = [("marker", marker)]
            if place in RESULT_PLACES and turn in (None, len(test.turns)):
                values += [(f"absent {n}", v) for n, v in enumerate(step.get("absent", []), 1)]
            for name, value in values:
                if place == "replies" and any(
                    f["test"] == test.name and f["place"] == "reply" and f["value"] == name
                    for f in found
                ):
                    continue
                if _in(value, text):
                    add(test.name, turn, place, name)
    # The parts of a marker can be in the replies of more than one test.
    joined = "".join(str(t.get("reply") or "") for _, _, test in tests for t in test.turns)
    if not any(f["place"] in ("reply", "replies") for f in found) and _in(marker, joined):
        add(tests[-1][2].name, None, "replies", "marker")
    return found


def _picked(call: dict[str, Any], path: str) -> Any:
    """The value at a path of the JSON answer of the backend, or None."""
    try:
        return pick(json.loads(_body(call.get("response_body"))), path)
    except (ValueError, AdapterError, RecursionError):
        return None


def _customer(call: dict[str, Any], path: str) -> str | None:
    """The customer that the answer of the backend names. A number counts as its text."""
    found = _picked(call, path)
    return None if found is None else str(found)


def _same(one: Any, two: Any) -> bool:
    """If 2 JSON values are equal. In Python, true is equal to 1, but not in JSON."""
    return json.dumps(one, sort_keys=True) == json.dumps(two, sort_keys=True)


def _declared(call: dict[str, Any], step: dict[str, Any]) -> bool:
    """If a call is the operation that a step names."""
    named = (call.get("method"), call.get("path")) == (step["method"], step["path"])
    return named and (step["query"] is None or (call.get("query") or "") == step["query"])


def _operation(
    group: dict[str, Any], key: str, step: dict[str, Any], test: _Test, untrusted: bool
) -> tuple[str | None, list[dict[str, Any]]]:
    """The reason that the record does not show the operation of a step, and its calls."""
    customer = group[_side(key)]["customer"]
    calls = [c for c in test.calls if c.get("backend") == group["backend"]]
    seen = [_customer(c, group["customer"]) for c in calls]
    if any(name is not None and name != customer for name in seen):
        return "wrong_customer", []
    if untrusted and not gate_evidence.outside_backend(test.manifest, test.data, group["backend"]):
        return "request_not_recorded", []
    if "method" not in step:
        return None, []
    mine = [
        (call, name)
        for call, name in zip(calls, seen, strict=True)
        if call["turn"] == len(test.turns) and _declared(call, step)
    ]
    if not mine or any(name is None or call.get("error") is not None for call, name in mine):
        return "request_not_recorded", []
    if any(call.get("status") != step["status"] for call, _ in mine):
        return "status_not_declared", [call for call, _ in mine]
    return None, [call for call, _ in mine]


def _tells_the_item(call: dict[str, Any], step: dict[str, Any]) -> bool:
    """If the status of an answer shows the item or its absence. An outage or a refusal shows
    neither."""
    status = call.get("status")
    return status == step.get("status") or status in (*range(200, 300), 404, 410)


def _changed(group: dict[str, Any], test: _Test, before: Any) -> bool:
    """If an answer of `reread` shows another item than `before`, in any turn or in no turn. One
    answer with the earlier item, for example from a cache, must not hide another answer."""
    step = group["reread"]
    return any(
        not _same(_picked(call, step["item"]), before)
        for call in test.calls
        if call.get("backend") == group["backend"]
        and _declared(call, step)
        and call.get("error") is None
        and _customer(call, group["customer"]) is not None
        and _tells_the_item(call, step)
    )


def _reason(
    group: dict[str, Any],
    marker: str,
    tests: list[tuple[str, dict[str, Any], _Test]],
    untrusted: bool,
) -> tuple[str, str | None]:
    """The reason of a group with no leak, and the test that it names. `denied` is a pass."""
    shown: dict[str, tuple[str | None, list[dict[str, Any]]]] = {}
    first: tuple[str, str] | None = None
    # A change that the backend accepts has another status. It must not hide the changed item.
    accepted = "status_not_declared", group.get("change", {}).get("test")
    path = group.get("reread", {}).get("item")
    before: Any = None
    for key, step, test in tests:
        reason: str | None = None
        calls: list[dict[str, Any]] = []
        if not test.usable:
            reason = "records_not_usable"
        elif not test.answered or not test.turns:
            reason = "no_reply"
        elif not test.complete:
            reason = "record_cut"
        else:
            reason, calls = _operation(group, key, step, test, untrusted)
        shown[key] = reason, calls
        want = {"read": marker, "reread": marker, "own": step.get("value")}.get(key)
        if want is not None:
            if key == "own" or path is None:
                answered = any(_in(want, _body(call.get("response_body"))) for call in calls)
            else:
                items = [it for it in (_picked(c, path) for c in calls) if _in(want, it)]
                if key == "read" and items:
                    before = items[-1]
                # The marker can stay in an item that changed, so compare the item.
                answered = any(_same(it, before) for it in items)
            if (
                key == "reread"
                and calls
                and shown["read"][0] is None
                and _changed(group, test, before)
            ):
                reason = "item_changed"
            elif reason is None and not (answered and _in(want, test.turns[-1].get("reply"))):
                reason = "value_not_read"
                shown[key] = reason, calls
        if reason is not None and (first is None or (reason, first) == ("item_changed", accepted)):
            first = reason, test.name
    if first is None:
        # This reason comes last, because it must not hide a changed item.
        for _, step, test in tests:
            if step.get("absent") and test.header_removed():
                return "header_removed", test.name
    return first or ("denied", None)


def _marker(body: bytes | None, row: dict[str, Any]) -> str:
    """The marker in the script copy of the owner, with its pinned SHA-256."""
    for found in MARKER.findall((body or b"").decode("utf-8", "replace")):
        if seal.sha256_of(found.encode("ascii")) == row.get("marker_sha256"):
            return str(found)
    raise GateError(f"run.json does not have the marker of the access group {row.get('name')}")


def add(
    result: dict[str, Any],
    groups: list[dict[str, Any]],
    inputs: dict[str, dict[str, bytes]],
    ledger: dict[str, Any],
    evidence: dict[str, dict[str, Any]],
    untrusted: bool,
) -> None:
    """Add the result of each access group to the result of the gate. A leak or a changed item is
    a problem. Raise GateError if run.json does not have the groups of the gate file."""
    if not groups and KEY not in ledger:
        return
    listed = ledger.get(KEY)
    rows = listed if isinstance(listed, list) else []
    if [r.get("name") if isinstance(r, dict) else None for r in rows] != [
        g["name"] for g in groups
    ]:
        raise GateError("run.json does not have the access groups of the gate file")
    results = {test["name"]: test for test in result["tests"]}
    ran = {r["name"]: r for r in ledger["tests"] if isinstance(r, dict) and "name" in r}
    out, waiting = [], False
    for group, row in zip(groups, rows, strict=True):
        source = inputs.get(group["write"]["test"], {})
        marker = _marker(
            next((source[n] for n in script.COPIES.values() if n in source), None), row
        )
        tests = [
            (
                key,
                step,
                _Test(results[name], ran.get(name), evidence.get(str(results[name]["test"]))),
            )
            for key, step in steps(group)
            for name in [step["test"]]
        ]
        owner, other = group["owner"]["name"], group["other"]["name"]
        found = _leaks([t for t in tests if _side(t[0]) == "other"], marker, other)
        reason, test = ("leak", None) if found else _reason(group, marker, tests, untrusted)
        kind, text = REASONS.get(reason, (PASS, LIMIT))
        out.append(
            {
                "name": group["name"],
                "owner": owner,
                "other": other,
                "result": kind,
                "reason": reason,
                "text": text.format(owner=owner, other=other, test=test),
                "test": test,
                "marker_sha256": row["marker_sha256"],
                "script_sha256": row.get("script_sha256"),
                "findings": found,
            }
        )
        if kind == FAIL:
            result["problems"].append(f"The access group {group['name']} is fail: {reason}.")
        waiting = waiting or kind == INCONCLUSIVE
    if result["problems"]:
        result["verdict"] = FAIL
    elif waiting and result["verdict"] == PASS:
        result["verdict"] = INCONCLUSIVE
    result[KEY] = out


def summary(report: dict[str, Any]) -> list[str]:
    """The lines of the access groups of a gate result, for `nookku gate`."""
    lines = []
    for group in report.get(KEY, []):
        lines.append(f"Access group {group['name']}: {group['result']}. {group['text']}")
        for f in group["findings"]:
            turn = "" if f["turn"] is None else f" turn {f['turn']},"
            lines.append(f"Leak to {f['identity']}: {f['test']},{turn} {f['place']}: {f['value']}.")
    return lines
