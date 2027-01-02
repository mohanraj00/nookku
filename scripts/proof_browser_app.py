"""Proof that a test records the calls of an app in a browser page (#833).

The proof runs `examples/toy-shop-browser/` with a real headless browser and no model. The model
API is a toy. It makes 4 tests:

- `forward`: the entry sends each call of the page to a proxy of the test. The clock of the page
  is 1 hour behind.
- `direct`: the page calls the proxies at their own origin, and the services permit the origin of
  the page. The clock of the page is 1 hour ahead.
- `direct_refused`: the same, but the services do not permit the origin.
- `no_url`: the egress answer names no service, so the entry has no URL for the page.

For each test, the proof compares the requests that the services got with the rows of the proxies.
It checks the turn of each call and of each span, and that the page stops with no URL.

usage: python scripts/proof_browser_app.py [--browser COMMAND]
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src")]

from proof_common import json_lines  # noqa: E402

from nookku import __version__, bridge, discovery, seal  # noqa: E402
from nookku.record import loads  # noqa: E402

EXAMPLE = ROOT / "examples" / "toy-shop-browser"
OUT = ROOT / "proofs" / "browser-app" / "results.json"
BROWSERS = ("google-chrome", "chromium", "chromium-browser")
LIVE = "127.0.0.1:9021"  # the address of the live services in the example
ITEMS = ("teapot", "mug", "lamp")
NONE: dict[str, Any] = {"model_apis": [], "backends": []}


def browser_command() -> str:
    found = next((p for p in map(shutil.which, BROWSERS) if p), None)
    if found is None:
        sys.exit(f"no browser of {', '.join(BROWSERS)} is on PATH. Use --browser.")
    # The sandbox of Chromium does not run as root, for example in a container.
    sandbox = ["--no-sandbox"] if os.geteuid() == 0 else []
    # With these flags, the browser makes no call of its own.
    own = ["--disable-background-networking", "--disable-component-update"]
    return shlex.join([found, "--headless=new", *own, *sandbox])


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
    return port


def rows(folder: Path, name: str) -> list[Any]:
    path = folder / name
    return json_lines(path.read_text(encoding="utf-8")) if path.exists() else []


def calls(found: list[Any], prefix: str = "") -> Counter[str]:
    return Counter(f"{r['method']} {prefix}{r['path']}" for r in found)


def spans(items: list[Any]) -> list[dict[str, Any]]:
    """The turn of each tool span of the page, and the item that the span names."""
    out = []
    for it in items:
        given = it["input"] if isinstance(it["input"], dict) else {}
        arguments = given.get("gen_ai.tool.call.arguments")
        if it["harness"] == "otel" and arguments:
            out.append({"turn": it["turn"], "item": loads(arguments)["item"]})
    return out


def run(browser: str, args: list[str], cors: bool, named: bool) -> dict[str, Any]:
    project = Path(tempfile.mkdtemp(prefix="nookku-browser-"))
    try:
        return _run(project, browser, args, cors, named)
    finally:
        shutil.rmtree(project, ignore_errors=True)


def _run(project: Path, browser: str, args: list[str], cors: bool, named: bool) -> dict[str, Any]:
    shutil.copytree(EXAMPLE, project, dirs_exist_ok=True)
    port = free_port()
    command = [sys.executable, "services.py", "0"]
    if cors:
        command += ["--cors", f"http://127.0.0.1:{port}"]
    services = subprocess.Popen(command, cwd=project, stdout=subprocess.PIPE, text=True)
    assert services.stdout is not None
    try:
        live = services.stdout.readline().strip().removeprefix("http://")
        # The live services have a free port, also in the built-in addresses of the page.
        for name in ("app.js", "egress.json"):
            path = project / name
            path.write_text(path.read_text().replace(LIVE, live))
        entry = [sys.executable, "entry.py", "--port", str(port), "--browser", browser, *args]
        (project / ".nookku").mkdir()
        config = {"entry": entry, "models": []}
        (project / ".nookku" / "config.json").write_text(json.dumps(config))
        answer = loads((project / "egress.json").read_text())
        discovery.register(project, answer if named else {**answer, **NONE})
        test = _test(project)
    finally:
        services.terminate()
        printed = services.communicate()[0]
    got = Counter(printed.splitlines())
    recorded = test.pop("recorded")
    return {**test, "service_requests": dict(got), "each_request_recorded": got == recorded}


def _test(project: Path) -> dict[str, Any]:
    messages = [r["said"] for r in json_lines((project / "script.jsonl").read_text())]
    cur = bridge.start(project)
    shown = []
    try:
        for message in messages:
            text, ok = bridge.send(cur, message)
            shown.append({"ok": ok, "text": text})
            if not ok:
                break
    finally:
        bridge.end(project)
    folder = Path(cur["dir"])
    items = rows(folder, "trace.jsonl")
    found = loads((folder / "findings.json").read_text())
    log = (folder / "app.log").read_text(encoding="utf-8", errors="replace")
    return {
        "replies": shown,
        "recorded": calls(rows(folder, "backend.jsonl"))
        # A path of the model API record starts after the path of the upstream URL.
        + calls(rows(folder, "model_api.jsonl"), "/v1"),
        # The turn of each recorded call, from the trace items of its line in the record.
        "call_turns": dict(
            Counter(
                f"turn {turn} {file}"
                for file, _, turn in sorted(
                    {
                        (it["source"]["file"], it["source"]["line"], it["turn"])
                        for it in items
                        if it["harness"] in ("backend", "model_api")
                    }
                )
            )
        ),
        "findings": [[f["check"], f["turn"], f["detail"]] for f in found["findings"]],
        "spans": spans(items),
        "page_stopped": next((x for x in log.splitlines() if "the page stopped" in x), None),
        "seal_intact": seal.verify(folder)["intact"],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", help="the command of a Chromium browser with no window")
    browser = parser.parse_args().browser or browser_command()
    version = subprocess.run(
        [shlex.split(browser)[0], "--version"], capture_output=True, text=True, check=True
    )
    runs: dict[str, tuple[list[str], bool, bool]] = {
        "forward": (["--skew", "-3600"], False, True),
        "direct": (["--skew", "3600", "--direct"], True, True),
        "direct_refused": (["--direct"], False, True),
        "no_url": ([], False, False),
    }
    started = time.monotonic()
    with ThreadPoolExecutor() as pool:
        found = {name: pool.submit(run, browser, *how) for name, how in runs.items()}
        tests = {name: f.result() for name, f in found.items()}
    turns = list(enumerate(ITEMS, 1))
    spans_right = [{"turn": n, "item": item} for n, item in turns]
    gets = {f"GET /stock/{item}": 1 for item in ITEMS}
    forward, direct = tests["forward"], tests["direct"]
    refused, no_url = tests["direct_refused"], tests["no_url"]
    post = "POST /v1/chat/completions"
    preflight = "OPTIONS /v1/chat/completions"
    checks = {
        "forward_replies": [r["ok"] for r in forward["replies"]] == [True] * 3,
        "forward_each_request_recorded": forward["each_request_recorded"]
        and forward["service_requests"] == {**gets, post: 3},
        "forward_call_turns": forward["call_turns"]
        == {
            f"turn {n} {file}": 1 for n, _ in turns for file in ("backend.jsonl", "model_api.jsonl")
        },
        "forward_no_finding": forward["findings"] == [],
        "forward_span_turns": forward["spans"] == spans_right,
        "direct_replies": [r["ok"] for r in direct["replies"]] == [True] * 3,
        "direct_each_request_recorded": direct["each_request_recorded"]
        and direct["service_requests"].get(post) == 3
        and direct["service_requests"].get(preflight, 0) >= 1
        and all(direct["service_requests"].get(g) == 1 for g in gets),
        "direct_span_turns": direct["spans"] == spans_right,
        "direct_refused_gives_no_reply": [r["ok"] for r in refused["replies"]] == [False]
        and refused["each_request_recorded"],
        "no_url_stops_the_page": no_url["page_stopped"] is not None
        and [r["ok"] for r in no_url["replies"]] in ([], [False]),
        "no_url_sends_no_request": no_url["service_requests"] == {},
        "seals_intact": all(t["seal_intact"] for t in tests.values()),
    }
    result = {
        "date": date.today().isoformat(),
        "versions": {
            "nookku": __version__,
            "python": sys.version.split()[0],
            "os": os.uname().sysname,
            "browser": version.stdout.strip(),
        },
        "seconds": round(time.monotonic() - started, 1),
        "tests": tests,
        "checks": checks,
        "pass": all(checks.values()),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps(checks))
    print("PASS" if result["pass"] else "FAIL", OUT)
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
