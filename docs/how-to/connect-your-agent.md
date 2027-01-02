# Connect your own agent

Release: nookku 1.4.0. New in 1.3.0: the rule for the tool spans of an app on another host.

A test runs your app through an [entry](../reference/glossary.md#entry): a thin wrapper that starts the app and speaks the [agent contract](../reference/glossary.md#agent-contract). The entry and its configuration are in `.nookku/`. Your app's code does not change.

This is the plumbing that a test needs. You write it once, when you start to test the app. You change it when the start or the wiring of the app changes, for example a new service or a new start command.

## Let the harness model write the entry

[test-your-app.md](test-your-app.md) gives these steps, from the install to the results, with the expected output. Its steps 2 to 4 run the setup in the [harness](../reference/glossary.md#harness), review the entry and run `nookku check`. With the Claude Code [plugin](../reference/glossary.md#plugin), the `setup` skill also runs the setup.

After the model writes `.nookku/entry.<ext>` and `.nookku/config.json`, do these 2 checks:

1. Review the entry. It is in the message path, and the [audit](../reference/glossary.md#audit) cannot see a change that the entry makes.
2. Make sure that the entry runs your real app ([Make sure that check runs your real app](#make-sure-that-check-runs-your-real-app)). A PASS of `check` does not prove it.

## Write the entry yourself

The entry reads one JSON line on stdin for each message, and writes one JSON line on stdout for each reply ([SPEC.md section 6](../../SPEC.md#6-agent-contract-version-1)).

In:

```json
{"v": 1, "id": "7f3a", "session": "20261007-133823-0b63", "message": "do you ship to delhi?", "history": []}
```

Out:

```json
{"v": 1, "id": "7f3a", "reply": "We ship to Chennai and Pune. Delivery takes 3 to 5 days.  "}
```

If the app has no reply, write `{"v": 1, "id": "7f3a", "error": "the order service is down"}`.

Obey these rules:

- Send `message` to the app with no change. Return the app's reply with no change. Do not trim, format or translate either text.
- Write only contract lines to stdout. Write logs and all other output to stderr. The [tap](../reference/glossary.md#tap) writes stderr to `app.log` in the [test folder](../reference/glossary.md#test-folder).
- Use one app conversation for the whole test. `session` is the test id. Use `history` only if the app needs the earlier turns from outside.
- Read and write UTF-8. Split input lines only on `\n`.
- If the app fails on one message, write an `error` line and continue.
- Exit with code 0 when stdin closes, in 5 seconds or less. The record names another code, and a limit of [`entry_failed`](read-the-results.md) makes it fail the test.

### Contract helpers

The package has a helper for [Python](#in-python-use-serve) and a helper for [Node](#in-node). The Node helper works with TypeScript and JavaScript apps.

The count uses the official SDK docs of four agent frameworks as read on 2026-11-26. It measures SDK support by language. Python is in all four. TypeScript is in three of the four, so Node is the next runtime with a helper. See the [issue comment](https://github.com/mohanraj00/nookku/issues/331#issuecomment-7181515696).

- [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview): Python and TypeScript.
- [OpenAI Agents SDK](https://developers.openai.com/api/docs/guides/agents/sdk): Python and TypeScript.
- [Google Agent Development Kit](https://adk.dev/): Python, TypeScript, Go, Java and Kotlin.
- [Microsoft Agent Framework](https://learn.microsoft.com/agent-framework/overview/agent-framework-overview): Python and C#.

### In Python, use `serve()`

`nookku.agent.serve(reply)` speaks the contract for one function. It writes the contract lines to the original stdout. It sends all other output of the process to stderr, also the output of child processes ([agent.py](../../src/nookku/agent.py)).

```python
from nookku.agent import serve

from toy_shop import Shop  # your app

shop = Shop()


def reply(message: str, history: list[tuple[str, str]]) -> str:
    return shop.answer(message)


serve(reply)
```

If `reply` raises an exception, `serve()` writes an `error` line with the exception, and the test continues.

`serve()` needs `nookku` in the Python environment of your app. `uv tool install` puts it in its own environment, so also add it to your app's environment, for example with `uv add --dev "nookku>=0.3"`. In an earlier version, `serve()` can send the stdout text that the entry printed before it to the tap, and not to stderr ([#46](https://github.com/mohanraj00/nookku/issues/46)). Then use your app's interpreter in the entry command, for example `[".venv/bin/python", ".nookku/entry.py"]`.

### In Node

Copy [contract.mjs](../../src/nookku/helpers/contract.mjs) from `helpers/` in the installed package to `.nookku/contract.mjs`. Copy the [toy shop entry](../../examples/toy-shop-node/entry.mjs) to `.nookku/entry.mjs`. Replace `reply` with the call to your app. It can return a string or a promise of a string.

```js
// The toy shop agent in Node, as the entry of a nookku test (SPEC.md section 6).
// It reads one JSON line on stdin for each message, and writes one JSON line on stdout.
// Usage: node examples/toy-shop-node/entry.mjs

import { serve } from "./contract.mjs";

// The app. Replace this function with the call to your own app.
const REPLIES = {
  refund: "Our refund policy:\n\n1. Damaged items: full refund.\n2. Change of mind: 30 days.\n",
  ship: "We ship to Chennai and Pune. Delivery takes 3 to 5 days.  ",
};

async function reply(message, history) {
  if (message.includes("order")) throw new Error("the order service is down");
  const key = Object.keys(REPLIES).find((k) => message.toLowerCase().includes(k));
  return key ? REPLIES[key] : "Which item is this about: the mug or the teapot?";
}

console.error("toy shop agent: ready");
await serve(reply);
```

The configuration:

```json
{"entry": ["node", ".nookku/entry.mjs"], "models": []}
```

Obey these rules in Node:

- Let the helper read stdin. It splits input only at `\n`. In Node 25, `node:readline` also splits at U+2028 and U+2029. The [relay](../reference/glossary.md#relay) sends these characters as text in the input line. See the [test](../../tests/test_example_entries.py).
- Import the helper before you load the app. It sends console output to stderr from the time of import.
- If the app starts a child process, send its stdout to stderr, for example with `stdio: ["ignore", 2, 2]` in `spawn`.
- If `reply` throws or rejects with an `Error`, the helper writes its name and message, for example `Error: the order service is down`. The test continues.

The helper writes an `error` line with an empty `id` and the reason for each invalid request. It then reads the next line. When stdin closes, the helper answers the last line even if it ends without `\n`.

`nookku check` with this entry gives:

```text
Test 20261007-224419-fac5: /path/to/toy-shop-node/.nookku/tests/20261007-224419-fac5
Reply: Which item is this about: the mug or the teapot?
Audit: exit 0
PASS
```

[tests/test_example_entries.py](../../tests/test_example_entries.py) runs this file through the stdio tap and audits the records. It also checks that this page shows the file with no change. The test skips if `node` is not on `PATH`.

### In another language

Write the same loop in the language of your app. [examples/toy-shop/agent.py](../../examples/toy-shop/agent.py) is a loop with no helper, in the Python standard library only. [examples/toy-shop-full/entry.py](../../examples/toy-shop-full/entry.py) is an entry for an async app with an Agent SDK session.

## Write the configuration

`.nookku/config.json` holds the test keys:

```json
{"entry": ["python3", ".nookku/entry.py"], "models": ["claude-code"]}
```

- `entry` is the command as a list of arguments. It runs in the project root.
- `models` lists the harnesses that your app uses for its own model sessions: `claude-code`, `codex`, both or none. `nookku check` fails if it does not find a session for each one.

[reference/config.md](../reference/config.md) lists each key. For the [project hooks](../reference/glossary.md#project-hooks), `nookku init <harness> --entry "<command>"` writes this file and the hooks in one step.

## Check the connection

`check` needs a fresh egress answer ([cli.md](../reference/commands/register.md)). If you have none, type the prompt `nookku start` in the harness first, or run `nookku register` with the answer.

```bash
nookku check
```

It starts the entry, sends one message, and ends the test. For the toy shop, the output is:

```text
Test 20261007-133809-bbb2: /path/to/toy-shop/.nookku/tests/20261007-133809-bbb2
Reply: Which item is this about: the mug or the teapot?
Audit: exit 0
PASS
```

PASS proves the connection. It does not prove that your app gives correct replies. `check` does these steps, and PASS means that each step passed ([bridge.py](../../src/nookku/bridge.py)):

1. It starts a [test](../reference/glossary.md#test).
2. It sends one message to the entry, the config key `check_message`. The default is `Hello from nookku check. What can you help me with?`
3. The entry must send a reply line, not an `error` line.
4. The [audit](../reference/glossary.md#audit) of the test must be clean. It must exit with 0.
5. For each [harness](../reference/glossary.md#harness) in `models`, the test must find a model session of the app and its session file.

`check` does not do these things:

- It does not judge the reply. Any reply line passes, also a fallback text of your app. The toy shop reply above is the `FALLBACK` text of [agent.py](../../examples/toy-shop/agent.py), because the toy shop has no rule for the check message.
- It sends only one message. It does not check a conversation with more turns.
- It does not use the records of the backends, the model API calls or the OpenTelemetry spans to decide PASS. The end of the check test puts them into the [trace](../reference/glossary.md#trace), but `check` does not examine them.

If all steps pass, `check` exits with 0. Else it exits with 1. If it fails, read `app.log` and `bridge.log` in the [test folder](../reference/glossary.md#test-folder) that it names. [troubleshooting.md](../troubleshooting.md) lists the errors.

## Make sure that check runs your real app

A PASS with wrong replies is possible. In a first test on a real app, each reply was the fallback text of the app, and `check` showed PASS. Before your first test, do these 4 steps.

### 1. Compare the reply

Compare the `Reply:` line with a normal reply of your app to the same message. For example, type the check message in the app's own chat. If the `Reply:` line is a fallback text or an error message of the app, the entry does not run the app as you use it.

### 2. Search app.log

`app.log` in the test folder has the stderr of the entry and your app. Search it for fallback warnings and missing-config warnings:

```bash
grep -i -E 'fallback|warn|missing|not set|default' .nookku/tests/<test-id>/app.log
```

Change the words to the words that your app writes in its logs. For the toy shop, `grep` finds no line and exits with 1. Its `app.log` has only the line `toy shop agent: ready`.

### 3. Send a real message by hand

Run the command of `entry` from the project root. Give it one realistic message on stdin, in the format of the contract. For the toy shop:

```bash
printf '%s\n' '{"v": 1, "id": "1", "session": "by-hand", "message": "what is your refund policy?", "history": []}' | python3 agent.py
```

```text
toy shop agent: ready
{"v": 1, "id": "1", "reply": "Our refund policy:\n\n1. Damaged items: full refund.\n2. Change of mind: 30 days.\n"}
```

The first line is stderr. The second line is the reply line on stdout. Compare the reply with the reply of the app outside the entry. The tap does not record this message, because no test runs.

### 4. Check the interpreter, the environment file and the working folder

The tap starts the entry with these settings ([runner.py](../../src/nookku/runner.py)):

- **Interpreter.** The command is `entry` in `.nookku/config.json`. Its first word is the interpreter. Use the interpreter of your app, for example `.venv/bin/python`. If you use a different interpreter, the packages of your app can be missing.
- **Working folder.** The entry runs in the project root. If your app reads a file with a relative path, for example `.env` or a config file in its own folder, give the app the correct path in the entry.
- **Environment.** The entry gets the environment of the process that starts the test, and the variables of the [bridge](../reference/glossary.md#bridge), for example `ANTHROPIC_BASE_URL`. After `nookku check` in a shell, it is the environment of that shell. With the project hooks or the plugin, the harness starts the test, so it is the environment of the harness. If your app reads its keys from an environment file, load that file in the entry.
- **Test folder.** The bridge gives the entry `NOOKKU_TEST_DIR`, the absolute path of the test folder, and `NOOKKU_TEST_ID`, the test id. To keep the state of your app for a test, for example an event log, write it to `$NOOKKU_TEST_DIR/app-state/`. Do not make the path from the session id. The [seal](../reference/glossary.md#seal) covers each file of the test folder, and the [evaluation](../reference/glossary.md#evaluation) reads `app-state/` ([SPEC.md section 6.1](../../SPEC.md#61-environment-of-the-entry)). The toy shop writes `app-state/answers.jsonl` ([agent.py](../../examples/toy-shop/agent.py)).
- **Child processes.** When the entry exits, the tap stops each process of its process group with SIGKILL. A child with its own session or its own process group, for example a daemon, is not in the group. Stop such a child in the entry ([SPEC.md section 4.2](../../SPEC.md#42-stdio-mode)).

After a change to the entry, run `nookku check` again, and do the 4 steps again.

## If your app is an HTTP server

You can connect an app that is an HTTP server in 2 ways:

- **An entry that calls the server.** The test keeps the test folder, the trace, the seal and the evaluation.
- **The HTTP tap** ([http-tap.md](http-tap.md)). The tap is in front of the server, and there is no entry. You get only the [tap record](../reference/glossary.md#tap-record) and the [relay record](../reference/glossary.md#relay-record). There is no test folder, no trace, no seal and no evaluation.

I recommend the entry. [examples/toy-shop/http_entry.py](../../examples/toy-shop/http_entry.py) starts the toy shop HTTP server ([http_agent.py](../../examples/toy-shop/http_agent.py)), then sends each message to it:

```python
"""An entry for the toy shop HTTP agent. It starts the server, then sends each message to it.

The entry starts the server, so the server gets the environment of the test and its output goes
to app.log. It imports nookku, so the entry gets nookku with uv. From the repo root:

    {"entry": ["uv", "run", "--with", "nookku", "python3", "examples/toy-shop/http_entry.py"]}

In a copy of this folder, the last argument is http_entry.py.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from nookku.agent import serve

PORT = int(os.environ.get("TOY_SHOP_PORT", "8700"))
URL = f"http://127.0.0.1:{PORT}/"
SERVER = Path(__file__).with_name("http_agent.py")


def start_server() -> subprocess.Popen[bytes]:
    """Start the server once, and wait until it accepts a connection. Its output goes to stderr.
    If it does not accept a connection in 30 s, stop it, so that no server stays after the entry."""
    try:
        socket.create_connection(("127.0.0.1", PORT), timeout=1).close()
    except OSError:
        pass
    else:
        # Another process owns the port. Do not send the messages of the test to it.
        raise SystemExit(f"toy shop entry: port {PORT} is in use. Set TOY_SHOP_PORT.")
    server = subprocess.Popen([sys.executable, str(SERVER), str(PORT)], stdout=sys.stderr)
    # HTTPServer looks up the host name before it listens. On some machines this takes seconds.
    deadline = time.monotonic() + 30
    while True:
        try:
            socket.create_connection(("127.0.0.1", PORT), timeout=1).close()
            if server.poll() is None:
                return server
            raise OSError(f"the server stopped: exit {server.returncode}")
        except OSError:
            if server.poll() is not None or time.monotonic() > deadline:
                server.kill()
                server.wait()
                raise
            time.sleep(0.1)


def reply(message: str, history: list[tuple[str, str]]) -> str:
    body = json.dumps({"text": message}).encode()
    request = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
    # 200 s is less than the 240 s of the tap, so the tester gets this error and not a timeout.
    with urllib.request.urlopen(request, timeout=200) as response:
        text: str = json.loads(response.read())["reply"]
        return text


server = start_server()
try:
    serve(reply)
finally:
    server.terminate()
    server.wait()
```

The configuration:

```json
{"entry": ["uv", "run", "--with", "nookku", "python3", "examples/toy-shop/http_entry.py"], "models": [], "agent_url": "http://127.0.0.1:8700/"}
```

Obey these rules for an HTTP server:

- Start the server in the entry, not before the test. Then the server gets the proxy URLs and the OTLP URL in its environment, and the tap writes its stderr to `app.log`. The tap also finds a Claude Code session of the server only if the server is a child of the entry ([SPEC.md section 7.3](../../SPEC.md#73-model-sessions)).
- Send the stdout of the server to stderr. `serve()` does this only for output after it starts, so give `stdout=sys.stderr` to the server process.
- Set `agent_url` to the URL of the server. The relay then denies a model tool call that names this URL, the same as a call to the tap ([reference/config.md](../reference/config.md#relay-keys)). A model call to the server goes around the tap, and no record shows it.
- Give the call to the server a timeout of less than [240 seconds](../../src/nookku/stdio.py), the agent timeout of the tap. Then the [tester](../reference/glossary.md#tester) sees the error of the call.
- If the server streams its reply, read the full stream and return one reply ([test-a-streaming-agent.md](test-a-streaming-agent.md)).

`nookku check` with this entry gives:

```text
Test 20261007-224920-4058: /path/to/toy-shop-http/.nookku/tests/20261007-224920-4058
Reply: Which item is this about: the mug or the teapot?
Audit: exit 0
PASS
```

### The entry and the HTTP tap

| | Entry (the tap in stdio mode) | HTTP tap |
|---|---|---|
| Test folder | Yes: `.nookku/tests/<test-id>/` | No |
| Trace | Yes: `trace.jsonl` and `findings.json` | No |
| Seal | Yes: `seal.json`. `nookku verify` shows each changed file. | No |
| Evaluation | Yes, after the prompt `nookku end` | No |
| Backend and model API proxies | Yes, for the entry and each process that it starts | No |
| OTLP receiver | Yes, for the entry and each process that it starts | No |
| Copies of the model sessions | Yes, in `sessions/` of the test folder | No |
| Record path | `tap.jsonl` and `relay.jsonl` in the test folder | The `--record` file of the tap, and the relay option `record` (default `.nookku/relay.jsonl`) |
| Audit | The bridge writes `audit.json` at the end. | You run `nookku audit --tap FILE --relay FILE`. |
| On | Plugin: `/nookku start`. Project hooks: the prompt `nookku start`. | Plugin: `/nookku on`. Project hooks: `nookku mode on`. |
| Off | Plugin: `/nookku end`. Project hooks: the prompt `nookku end`. | Plugin: `/nookku off`. Project hooks: `nookku mode off`. |
| Streamed replies | The entry joins the stream into one reply. | Only with the `openai` adapter. |

## If your app runs on another host

Some apps do not run on the computer of the test: an app on a phone, an app in a simulator or an emulator, or a browser page. The entry still runs on the computer of the test. It sends each message to the app and gets the reply. [ADR 0004](../contributing/adr/0004-in-process-agent.md#question-4-how-does-an-app-on-another-host-connect) gives the connection for each host: a local port for a simulator, `adb forward` and `adb reverse` for an Android device, a tunnel for an iPhone, and a WebSocket for a browser page. [Test a browser app or a device app](test-a-browser-or-device-app.md) gives an entry for such an app, with the URLs of the proxies.

Such an app often reads its content in its own process. Then no proxy records a read, and the check `citation_not_read` needs the tool spans of the app, with the config key [`citation_evidence`](../reference/config.md#test-keys) `app`. Not each host can send a span to the receiver of the test, which listens on `127.0.0.1` and answers only `POST`. One rule works for each host: **the entry carries the spans.**

1. The app makes one span for each read: `gen_ai.operation.name` is `execute_tool`, `gen_ai.tool.name` is the name of the tool, and `gen_ai.tool.call.result` is the result ([SPEC.md section 8.6](../../SPEC.md#86-findings), "Citation evidence").
2. The app ends each span before it sends the reply.
3. The app gives its spans to the entry together with the reply.
4. The entry sends the spans to `OTEL_EXPORTER_OTLP_ENDPOINT` with `POST /v1/traces` ([SPEC.md section 7.5](../../SPEC.md#75-otlp-receiver)).
5. The entry then writes the output line with the reply.

The trace finds the turn of a span from its start time, and another host has another clock. A span with a wrong time gets no turn or a wrong turn, and then it resolves no locator. Thus the entry moves the times of each span to its own clock:

1. The entry records the time when it sends the message to the app.
2. The app sends the time when it got the message, on its own clock.
3. The entry adds the difference (time 1 minus time 2) to the start and the end of each span.

A span between the message and the reply on the clock of the app is then in the window of its turn. [A test](../../tests/test_citation_evidence.py) shows the rule on a toy shop record: a span of a clock that is 1 hour behind resolves no locator, and the same span resolves its locator after the move.

Nookku has no helper for such an entry. [examples/toy-shop-browser/](../../examples/toy-shop-browser/README.md) has one for a browser page, and a proof runs it in a real browser. No test of this repo runs a phone or a simulator. Write the entry, and make sure that `nookku check` gets a reply from the real app. The spans are a statement of the app, so the result names them as `app` evidence. `nookku` does not see the build on the device. Thus the subject digest of a [gate run](gate-a-release.md) must name that build.

## When the app changes

- **A new start command or interpreter:** change `entry`.
- **A new model harness in the app:** change `models`.
- **A new HTTP service:** add it to `backends` ([add-a-backend.md](add-a-backend.md)).
- **A new direct model call:** check that the SDK reads `ANTHROPIC_BASE_URL` or `OPENAI_BASE_URL` ([record-model-calls.md](record-model-calls.md)).

Then run `nookku check` again. The manifest of each test keeps the SHA-256 of each file in `.nookku/`, so a test shows which entry it ran.

## Next

- An Agent SDK session in your app: [isolate-agent-sdk.md](isolate-agent-sdk.md).
- Run the test: [claude-code-plugin.md](claude-code-plugin.md), [claude-code-project-hooks.md](claude-code-project-hooks.md) or [codex.md](codex.md).
