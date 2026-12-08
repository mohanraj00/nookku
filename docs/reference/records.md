# Records and files

Release: nookku 1.1.0. New in 0.7.0: the attachments of a row and the record version `"0.5"`.

This page lists each file that Nookku writes, and links to the section of [SPEC.md](../../SPEC.md) that defines its format. SPEC.md is the authority. If this page and SPEC.md disagree, SPEC.md is correct.

## The state folder

`.nookku/` in your project holds the configuration and the tests.

verbatim-relay 0.3.x and earlier used `.verbatim-relay/`. The first `nookku` command in the project moves it to `.nookku/` ([how-to/upgrade.md](../how-to/upgrade.md#040)).

| Path | Writer | Content |
|---|---|---|
| `config.json` | you, `nookku init` or the [harness model](glossary.md#harness-model) | The configuration ([config.md](config.md)). |
| `entry.<ext>` | you or the harness model | The [entry](glossary.md#entry), if it is not in your app ([how-to/connect-your-agent.md](../how-to/connect-your-agent.md)). |
| `nookku-state` | `nookku init`, `nookku start` | A marker of the state folder. `init` refuses a root in a marked folder, also through a symlink with another name ([#148](https://github.com/mohanraj00/nookku/issues/148)). |
| `mode` | the [relays](glossary.md#relay) | `on` or `off`: [relay mode](glossary.md#relay-mode). It survives a restart of the [harness](glossary.md#harness) ([SPEC.md section 7.2](../../SPEC.md#72-start-and-end)). |
| `current.json` | the [bridge](glossary.md#bridge) | The running test: its id, its folder, the [tap](glossary.md#tap) URL, the tap token, the pid and the start time of the bridge. The token is a secret: each relay sends it to the tap ([SPEC.md section 4.2](../../SPEC.md#42-stdio-mode)). Thus the file has mode `0600`, so only the owner can read it. The file exists only while a test runs. |
| `page.json` | `nookku chat` | The port, the pid and the start time `pid_start` of the [chat page](commands/chat.md) server, never the token or the URL. The end of a test and `nookku chat --stop` signal the server only if the pid and `pid_start` identify it ([SPEC.md section 5](../../SPEC.md#5-relays)). The guard denies a model tool call to this port ([SPEC.md section 5](../../SPEC.md#5-relays)). The file has mode `0600`. It exists only while the page server runs. |
| `page.lock` | `nookku chat` | An empty lock file. The page server holds a POSIX record lock on it while it runs, so that only one page server runs for each project. The stop reads the pid of the holder ([SPEC.md section 5](../../SPEC.md#5-relays)). |
| `send.lock` | `nookku chat`, the end of a test | An empty lock file. A send of the chat page and the end of a test take turns with it, so that the end waits for a send that is in progress ([SPEC.md section 5](../../SPEC.md#5-relays)). |
| `ending.json` | `nookku end` | The harness session that ends the test, for the bridge. |
| `tests-dirs.json` | the start of a test | Each tests folder outside `.nookku/` that a test used, the newest last. The [relays](glossary.md#relay) read it, so the guard protects such a folder after the test, also if the harness has no `NOOKKU_TESTS_DIR`. Only nookku writes it ([cli.md](cli.md#the-tests-folder), [SPEC.md section 7](../../SPEC.md#7-tests)). |
| `runs/<test-id>.json` | The bridge | The [test folder](glossary.md#test-folder) and the entry pid of each test. `nookku end` signals only an entry that this file names. |
| `relay.jsonl` | the relays | With no entry: the [relay record](glossary.md#relay-record) ([how-to/http-tap.md](../how-to/http-tap.md)). |
| `tests/<test-id>/` | the bridge, the relays, the tap | One folder for each test (see below). With `--tests-dir` or `NOOKKU_TESTS_DIR`, the tests are in that folder, and the other files stay here ([cli.md](cli.md#the-tests-folder)). |

Add `.nookku/tests/` to `.gitignore` if the conversation must not go into your repo ([SECURITY.md](../../SECURITY.md)).

The bridge also writes a copy of each [seal](glossary.md#seal) to `~/.nookku/seals/<test-id>.json`, or under `NOOKKU_HOME` if it is set.

## The test folder

Each test is a new conversation, with a new test id and a new entry process. The [test folder](glossary.md#test-folder) is `.nookku/tests/<test-id>/`, or `<tests folder>/<test-id>/` with `--tests-dir` or `NOOKKU_TESTS_DIR`. The test id is the start time and a random part, for example `20261007-133823-0b63`.

| File | Content | Format |
|---|---|---|
| `relay.jsonl` | What you typed and saw. In a [scripted test](glossary.md#scripted-test), each row has `"harness": "script"`. A turn that the chat page sent has `"harness": "pane"`. | [SPEC.md section 2.2](../../SPEC.md#22-relay-record) |
| `notes.jsonl` | Your notes on the turns, from the chat page: a thumbs up, a thumbs down or a comment. The [evaluation](glossary.md#evaluation) reads them as your opinion, not as a [finding](glossary.md#findings). | [SPEC.md section 2.3](../../SPEC.md#23-notes-record) |
| `script.jsonl` or `script.json` | Only in a scripted test: a copy of the script file. | [SPEC.md section 7.10](../../SPEC.md#710-scripted-tests) |
| `tap.jsonl` | What the entry received and sent, and the model sessions that the tap found. | [SPEC.md section 2.1](../../SPEC.md#21-tap-record) |
| `tap.attachments/`, `relay.attachments/` | The bytes of each attachment of a record, in a file named by its SHA-256 ([attachments.md](attachments.md)). | [SPEC.md section 2.4](../../SPEC.md#24-attachments) |
| `app.log` | The stderr of the entry and your app. | text |
| `bridge.log` | The steps of the bridge, and each error of the [trace](glossary.md#trace), the [audit](glossary.md#audit) or the seal. | text |
| `manifest.json` | The test id, the times, the entry, the harness versions and the SHA-256 of each configuration file. | [SPEC.md section 7.2](../../SPEC.md#72-start-and-end) |
| `sessions/` | A copy of each session file of your app's model sessions. | [SPEC.md section 7.3](../../SPEC.md#73-model-sessions) |
| `trace.jsonl` | Each message, tool call and command of those sessions, and each item of `otel.jsonl`, `backend.jsonl`, `model_api.jsonl`, `mcp.jsonl` and `database.jsonl`, with its result, its turn and its line in the source file. | [SPEC.md section 8.2](../../SPEC.md#82-trace-record) |
| `findings.json` | The checks of the trace: failed tools and commands, agent errors, turns with no model item, and more. | [SPEC.md section 8.6](../../SPEC.md#86-findings) |
| `performance.json` | The time, the model calls and the input and output tokens of each turn. A value that the records do not hold is `null`. | [SPEC.md section 8.7](../../SPEC.md#87-performance) |
| `verdict.json` | `pass` or `fail` for each class of findings, with its count and the limit of the `Verdict` table of the [app spec](app-spec.md#verdict). | [SPEC.md section 7.14](../../SPEC.md#714-verdict) |
| `audit.json` | The audit of the two records, as `nookku audit --json` prints it. | [SPEC.md section 3](../../SPEC.md#3-audit) |
| `seal.json` | The SHA-256 of each sealed file at the end of the test. `nookku verify` shows if a file changed after the end. | [SPEC.md section 7.4](../../SPEC.md#74-seal) |
| `report.md` | The model's [evaluation](glossary.md#evaluation), if it ran. | [SPEC.md section 9.3](../../SPEC.md#93-report) |
| `denied.jsonl` | The model tool calls that the relay denied after the end. | `blocked_call` rows of [SPEC.md section 2.2](../../SPEC.md#22-relay-record) |
| `backend.jsonl` | The calls of your app to its backends. | [SPEC.md section 7.6](../../SPEC.md#76-backend-proxies) |
| `model_api.jsonl` | The direct calls of your app to a model API. | [SPEC.md section 7.7](../../SPEC.md#77-model-api-proxies) |
| `mcp.jsonl` | The calls of your app to its MCP servers. In untrusted gate mode, the bridge writes the stdio rows from the wrapper and seals them as evidence from the entry. | [SPEC.md section 7.12](../../SPEC.md#712-mcp-proxies) |
| `database.jsonl` | The messages of your app and its Postgres databases. | [SPEC.md section 7.13](../../SPEC.md#713-postgres-proxies) |
| `gateway.jsonl` | The model calls of your app that a LiteLLM gateway logged, if you gave `nookku trace --gateway`. | [SPEC.md section 8.9](../../SPEC.md#89-gateway-logs) |
| `otel.jsonl` | The OpenTelemetry spans and logs of your app, if it sent any. | [SPEC.md section 7.5](../../SPEC.md#75-otlp-receiver) |
| `egress.jsonl` | The Koodam egress spans of the test, if you gave them to `nookku trace --egress`. | [SPEC.md section 8.8](../../SPEC.md#88-egress-spans) |
| `ingress.jsonl` | The ingress spans of your app for the test, if you gave them to `nookku trace --ingress`. | [SPEC.md section 8.12](../../SPEC.md#812-ingress-spans) |

The seal does not contain `report.md`, `bridge.log`, `seal.json` and `denied.jsonl`, because these files change after the end.
The seal accepts only regular files and folders. `nookku verify` reports symbolic links and special files.

## Versions of the formats

| Record | Version | Defined in |
|---|---|---|
| [Tap record](glossary.md#tap-record) and relay record | `"0.2"`. The row of a failed stream in the tap record is `"0.3"`. A row with attachments is `"0.5"`. A reader accepts `"0.1"`, `"0.2"`, `"0.3"` and `"0.5"`. | [SPEC.md section 2](../../SPEC.md#2-record-format) |
| [Agent contract](glossary.md#agent-contract) | `1` | [SPEC.md section 6](../../SPEC.md#6-agent-contract-version-1) |
| Trace row | `"0.3"` | [SPEC.md section 8.2](../../SPEC.md#82-trace-record) |
| Seal | `1` | [SPEC.md section 7.4](../../SPEC.md#74-seal) |
| `otel.jsonl`, `backend.jsonl`, `model_api.jsonl`, `mcp.jsonl` and `database.jsonl` rows | `1` | [SPEC.md sections 7.5 to 7.7, 7.12 and 7.13](../../SPEC.md#7-tests) |

## Conformance cases

The folders in [conformance/](../../conformance/) are the executable form of SPEC.md. [conformance/build.py](../../conformance/build.py) writes each case by hand, and the tests in `tests/` run them:

| Folder | Tests | Test file |
|---|---|---|
| [conformance/cases/](../../conformance/cases/) | the audit | [tests/test_conformance.py](../../tests/test_conformance.py) |
| [conformance/contract/](../../conformance/contract/) | the agent contract in stdio mode | [tests/test_contract.py](../../tests/test_contract.py) |
| [conformance/trace/](../../conformance/trace/) | the trace and the [findings](glossary.md#findings) | [tests/test_trace.py](../../tests/test_trace.py) |
| [conformance/gateway/](../../conformance/gateway/) | the read of the gateway logs | [tests/test_gateway.py](../../tests/test_gateway.py) |
| [conformance/seal/](../../conformance/seal/) | `verify` | [tests/test_seal.py](../../tests/test_seal.py) |
| [conformance/otlp/](../../conformance/otlp/) | the OTLP receiver | [tests/test_otlp.py](../../tests/test_otlp.py) |
| [conformance/policy/](../../conformance/policy/) | the deny of each model tool call that can change the [policy file](glossary.md#policy-file) | [tests/test_policy.py](../../tests/test_policy.py) |
| [conformance/guard/](../../conformance/guard/) | the denies of model tool calls on the state folder: test files, drive commands and the read check ([SPEC.md section 5](../../SPEC.md#5-relays)) | [tests/test_guard.py](../../tests/test_guard.py) |
| [conformance/control/](../../conformance/control/) | the refusal of a message near a [control prompt](glossary.md#control-prompt) in [relay mode](glossary.md#relay-mode) | [tests/test_kit.py](../../tests/test_kit.py) |
| [conformance/evaluation/](../../conformance/evaluation/) | the rule for a check test, which gets no evaluation and does not hide the test before it | [tests/test_evaluation.py](../../tests/test_evaluation.py) |
| [conformance/notes/](../../conformance/notes/) | the notes record | [tests/test_notes.py](../../tests/test_notes.py) |
