# Read the results of a test

Release: nookku 1.4.0. New in 1.3.0: the config key `citation_evidence`, the key `no_source` of `findings.json` and the citation evidence of a tool span. New in 1.4.0: the check `entry_failed`.

After a test, the [test folder](../reference/glossary.md#test-folder) holds the records, the [trace](../reference/glossary.md#trace), the [audit](../reference/glossary.md#audit), the [seal](../reference/glossary.md#seal) and, if the model ran, a report. This page tells you how to read these files in order. Read the seal first. If a file changed after the end of the test, do not trust the other results.

The sample output on this page comes from one test of the [toy shop agent](../../examples/toy-shop/agent.py) with nookku 0.4.0. The test has the 3 messages of the [tutorial](../getting-started.md#6-run-the-test). I gave each prompt to `nookku hook --harness claude-code` as a `UserPromptSubmit` event, as Claude Code does. No [harness model](../reference/glossary.md#harness-model) ran, so this test has no report. The output is a sample of one run, not a measurement. To make it again, run the steps of the tutorial on the toy shop. I shortened the paths to `.../`. The test id and the times are different on your machine.

## The test folder

Each test has one folder, `.nookku/tests/<test-id>/`. The comment on each line tells which part writes the file, when it writes it, and if the seal covers it. The steps of the end are in [SPEC.md section 7.2](../../SPEC.md#72-start-and-end).

```text
.nookku/tests/20261011-184952-8a8d/
  manifest.json      the bridge, at the start; the end adds the end time      sealed
  relay.jsonl        the relay, at each turn                                  sealed
  tap.jsonl          the tap, at each exchange and each model session         sealed
  app.log            the entry and your app, on stderr, during the test       sealed
  app-state/         your app, during the test, if it keeps its state there   sealed
  otel.jsonl         the OTLP receiver, if the app sends spans or logs        sealed
  backend.jsonl      a backend proxy, if the app calls a backend              sealed
  model_api.jsonl    a model API proxy, if the app calls a model API          sealed
  mcp.jsonl          an MCP proxy, if the app calls an MCP server             sealed
  database.jsonl     a Postgres proxy, if the app calls a Postgres database   sealed
  sessions/
    claude-code/<session>.jsonl   the bridge, at the end (step 3)             sealed
    codex/<rollout file>          the bridge, at the end (step 3)             sealed
  trace.jsonl        the bridge, at the end (step 5)                          sealed
  findings.json      the bridge, at the end (step 5)                          sealed
  performance.json   the bridge, at the end (step 5)                          sealed
  audit.json         the bridge, at the end (step 6)                          sealed
  seal.json          the bridge, at the end (step 7)                          not sealed
  bridge.log         the bridge, from the start to the end                    not sealed
  report.md          the harness model, after the end                         not sealed
  denied.jsonl       the relay, after the end, for each denied tool call      not sealed
```

- `nookku trace` writes `trace.jsonl`, `findings.json` and `performance.json` again, and writes their new SHA-256 to the seal.
- A file exists only if its writer has data. The toy shop has no model, no backend and no telemetry, so its folder has no `sessions/`, `otel.jsonl`, `backend.jsonl` or `model_api.jsonl`.

[reference/records.md](../reference/records.md#the-test-folder) gives the format of each file.

## 1. Find the test id

The end text of a test gives its id and its folder:

```text
nookku: relay mode is off.
Test 20261011-184952-8a8d ended: 3 turns, 0 model sessions.
Folder: .../toy-shop/.nookku/tests/20261011-184952-8a8d
Trace: 0 model items in 3 turns, no findings.
```

If you do not have the end text, list the test folders:

```bash
ls .nookku/tests/
```

```text
20261011-184939-398d
20261011-184952-8a8d
```

`nookku check` also makes a test folder. Do not read the check tests as your tests. The manifest of a check test has `"check": true`, and the test has one turn from the [harness](../reference/glossary.md#harness) `nookku-check`. The model does not evaluate a check test, also if the check stopped before its turn. A check test after your test does not stop the [evaluation](../reference/glossary.md#evaluation) of your test. To find the check tests:

```bash
grep -l '"check": true' .nookku/tests/*/manifest.json
```

```text
.nookku/tests/20261011-184939-398d/manifest.json
```

A test of an older Nookku version has no key `check` in its manifest. To find those check tests, use `grep -l '"harness": "nookku-check"' .nookku/tests/*/relay.jsonl`.

`nookku trace` and `verify` use the latest test if you do not give a test id. `transcript` also uses the latest test, but it skips each check test that ended. `transcript` with no `--trace` uses a test only if the configuration has an `entry`. With no [entry](../reference/glossary.md#entry), it reads the [relay record](../reference/glossary.md#relay-record) of the configuration, and shows its latest session. If you ran `check` after your test, the latest test is the check test. Then give the test id of your test to `trace` and `verify`.

## 2. Read the seal

```bash
nookku verify 20261011-184952-8a8d
```

```text
Test 20261011-184952-8a8d. Seal: intact. No record changed after the end of the test.
```

The exit code is 0 if the seal is intact. It is 2 if the seal is broken or if the test folder does not exist. If a file changed after the end, the result names the file. For this sample, I added one line end to `relay.jsonl` in a copy of the project:

```text
Test 20261011-184952-8a8d. Seal: BROKEN. changed: relay.jsonl. Do not trust these records.
```

If the seal is broken, do not trust the changed files. `nookku verify --json` gives the lists `changed`, `missing` and `added`, and the result of the copy in your home folder ([SPEC.md section 7.4](../../SPEC.md#74-seal)). The seal shows a change. It does not stop a change.

## 3. Read the audit

`audit.json` is the audit of `tap.jsonl` against `relay.jsonl`, in the form of `nookku audit --json`:

```bash
cat .nookku/tests/20261011-184952-8a8d/audit.json
```

```json
{
 "v": "0.2",
 "exit": 0,
 "turns": 3,
 "exchanges": 3,
 "blocked_calls": 0,
 "model_sessions": 0,
 "breaks": [],
 "notes": [],
 "errors": [],
 "skipped": []
}
```

`exit` is the exit code of the audit ([SPEC.md section 3.4](../../SPEC.md#34-exit-codes)):

| Exit | Meaning | Where to look |
|---|---|---|
| 0 | The records are valid and have no [break](../reference/glossary.md#break). | Nothing more in the audit. |
| 1 | The records are valid and have 1 or more breaks. | `breaks`: one object for each break. |
| 2 | A record is missing or invalid, or the [tap](../reference/glossary.md#tap) has an unparsed exchange. The audit did not compare the texts. | `errors` and `skipped`: the checks that did not run. |

A clean audit means that each message reached the agent with no change, and each reply reached you with no change. It does not mean that the replies are good. The audit compares the words only. The [findings](../reference/glossary.md#findings), the report and the transcript tell you what the app did.

Each break has `class`, `relay_line`, `tap_line` and `evidence`. For a changed text, the evidence gives the index of the first different character, a short part of each text, and the length of each text. This break is from the conformance case [several_breaks](../../conformance/cases/several_breaks/):

```json
{
 "class": "altered_input",
 "relay_line": 1,
 "tap_line": 1,
 "evidence": {
  "first_difference": 33,
  "expected": "order #4471.  ",
  "actual": "order #4471.",
  "expected_length": 35,
  "actual_length": 33
 }
}
```

`expected` is from `relay.jsonl`, the text that you typed or saw. `actual` is from `tap.jsonl`, the text that the agent received or sent. Here, the agent did not get the 2 spaces at the end of the message.

### Break classes

The audit has 13 break classes ([audit.py](../../src/nookku/audit.py), [SPEC.md section 3.3](../../SPEC.md#33-break-classes)). The fixes follow `BREAK_FIX` in [bridge.py](../../src/nookku/bridge.py), the text that `nookku check` gives for a break.

| Class | What the records show | Fix |
|---|---|---|
| `altered_input` | The `said` text in `relay.jsonl` and the `input` text in `tap.jsonl` at that position are different. | Make sure that only one [relay](../reference/glossary.md#relay) sends messages to the tap. |
| `injected_input` | `tap.jsonl` has an exchange that has no turn in `relay.jsonl`. `relay_line` is `null`. | Make sure that only one relay sends messages to the tap. |
| `duplicate_send` | `tap.jsonl` has more exchanges with the text of a `said` than `relay.jsonl` has turns with it. | Make sure that only one relay sends messages to the tap. For example, do not use the [plugin](../reference/glossary.md#plugin) and the [project hooks](../reference/glossary.md#project-hooks) in one project. |
| `out_of_order` | Both records have the message, but at different positions. | Make sure that only one relay sends messages to the tap. |
| `not_delivered` | `relay.jsonl` has a turn that has no exchange in `tap.jsonl`. `tap_line` is `null`. | Read `bridge.log` and `app.log`. |
| `altered_reply` | The `reply` text in `tap.jsonl` and the `shown` text in `relay.jsonl` are different. | Read `bridge.log`. |
| `unshown_reply` | The `shown` text in `relay.jsonl` is `null`. The relay showed no reply. | Read `bridge.log`. |
| `altered_attachment` | The attachment of a turn in `relay.jsonl` and the attachment at that position of its exchange in `tap.jsonl` are different ([attachments.md](../reference/attachments.md)). | Make sure that only one relay sends messages to the tap. |
| `missing_attachment` | The turn has an attachment that its exchange does not have. | Read `bridge.log`. |
| `extra_attachment` | The exchange has an attachment that its turn does not have. No relay sends attachments yet. | Make sure that only one relay sends messages to the tap. |
| `missing_attachment_file` | A row names an attachment, and its side file in `tap.attachments/` or `relay.attachments/` does not exist. | Run `nookku verify` to see if a file of the test folder changed. |
| `altered_attachment_file` | The bytes of a side file do not have the SHA-256 or the size of its row. | Run `nookku verify` to see if a file of the test folder changed. |
| `script_mismatch` | Only in a [scripted test](../reference/glossary.md#scripted-test): a turn of `relay.jsonl` is not the message of the script copy at its position, or the counts differ. | Compare `relay.jsonl` with `script.jsonl` or `script.json` in the test folder. If the run stopped at a turn with no reply, read `app.log`. |

For each error of exit 2, [troubleshooting.md](../troubleshooting.md#audit-verify-and-trace) gives the cause and the fix.

## 4. Read the findings

`findings.json` holds the checks of the trace ([SPEC.md section 8.6](../../SPEC.md#86-findings)):

```bash
cat .nookku/tests/20261121-060551-13cf/findings.json
```

This output is from the test of the tutorial proof of nookku 0.6.0 ([data](../../proofs/tutorial/output.txt), [method](../../scripts/proof_tutorial.py)):

```json
{
 "v": "0.2",
 "test": "20261121-060551-13cf",
 "turns": 3,
 "items": 0,
 "sessions": [],
 "otel": null,
 "backend": null,
 "model_api": null,
 "mcp": null,
 "database": null,
 "egress": null,
 "trace_points": null,
 "counts": {
  "agent_error": 0,
  "repeated_reply": 0,
  "reply_not_from_model": 0,
  "citation_not_read": 0,
  "citation_out_of_scope": 0,
  "citation_missing": 0,
  "answer_key_mismatch": 0,
  "answer_key_missing": 0,
  "tool_error": 0,
  "command_failed": 0,
  "span_error": 0,
  "backend_error": 0,
  "model_api_error": 0,
  "questions_lost": 0,
  "database_error": 0,
  "proxy_call_without_span": 0,
  "mcp_task_unfinished": 0,
  "replay_changed": 0,
  "replay_miss": 0,
  "replay_record_changed": 0,
  "replay_record_no_data": 0,
  "unseen_call": 0,
  "driver_without_span": 0,
  "other_without_span": 0,
  "egress_not_in_discovery": 0,
  "egress_denied": 0,
  "ingress_without_exchange": 0,
  "ingress_refused": 0,
  "model_error": 0,
  "turn_without_model": 0,
  "item_between_turns": 0,
  "otel_tool_not_in_session": 0,
  "server_not_from_app": 0,
  "session_inferred": 0,
  "version_untested": 0,
  "missing_trace_point": 0,
  "trace_points_unread": 0,
  "action_without_approval": 0,
  "call_cut": 0
 },
 "findings": []
}
```

`items` is the number of model items in `trace.jsonl`. `counts` has one number for each check. This version of Nookku has 41 checks ([trace.py](../../src/nookku/trace.py)). The toy shop has no model, so the trace has no item and no finding.

A count of 0 does not always show that a check passed. Some checks read a record that a test does not always have, for example a model session or a backend proxy record. From 1.3.0, `findings.json` has the key `no_source`: the list of the checks that had no source to read in this test ([SPEC.md section 8.6](../../SPEC.md#86-findings), "Checks with no source"). A test with no model record, no proxy record and no span gives a list of 13 checks, for example `reply_not_from_model` and `tool_error` ([expected file](../../conformance/trace/no_source/expect_findings.json) of the conformance case `no_source`, [method](../../tests/test_trace.py)). The list changes no count and no verdict. Before you set a limit of 0 for a check, make sure that the check is not in this list.

A finding is a fact, not yet an issue. For example, a tool error can be the correct result of a request for an order that does not exist. The findings do not change the exit code of the audit.

`nookku trace` shows the findings in groups by turn. The findings with no turn show last, under `No turn:`. In a group, 2 or more findings about the same model item, for example a tool call, show under the file and the line of that item. Each group keeps the order of `findings.json`. This output is from a copy of the conformance case [claude_code_toy_shop](../../conformance/trace/claude_code_toy_shop/), which has a Claude Code session file:

```text
Trace: 11 model items in 3 turns, 1 agent_error, 3 tool_error, 1 turn_without_model, 2 item_between_turns.
Turn 2:
  agent_error: the agent gave status 500
  tool_error (claude-code): lookup_order: no such order
  tool_error (claude-code): Bash: cat: returns.txt: No such file
Turn 3:
  turn_without_model: no model item in this turn
No turn:
  sessions/claude-code/4f1c2a7e-0d3b-4c55-9a61-2b8e5d7c9f10.jsonl:20 (claude-code):
    tool_error: lookup_order: no tool_result in the session file
    item_between_turns: a tool_call item
  item_between_turns (claude-code): a message item
```

A finding detail can hold text of the app, the model or a [tester](../reference/glossary.md#tester). `nookku trace` and `nookku transcript --trace` show each finding on one line. Each control character shows as its escape, for example `\u001b` for the escape character and `\u000a` for a line feed. So a detail cannot move the cursor, clear the terminal or add a line. `findings.json` keeps the text with no change.

Each finding in `findings.json` has `check`, `turn` and `detail`. A finding about a model item also has `harness`, `session` and `source`, the file and the line in `sessions/`.

### Trace checks

The trace has 41 trace checks ([trace.py](../../src/nookku/trace.py)). `findings.json` sorts the findings in the order of this table.

| Check | Finding |
|---|---|
| `agent_error` | The agent gave a status that is not 200 for an exchange. |
| `entry_failed` | The [entry](../reference/glossary.md#entry) ended by itself with an exit code that is not 0, or with a signal that Nookku did not send. For example, the toy shop agent answers each message and then cannot write its last receipt. `detail` names the code or the signal. The finding fails a verdict only with a limit of the class, because some agents exit with another code after the end of stdin ([SPEC.md section 7.2](../../SPEC.md#72-start-and-end)). |
| `repeated_reply` | 2 or more consecutive turns have the same reply bytes, for example a fixed fallback text. The finding names each turn of the run in `turns`. The config key [`repeated_reply`](../reference/config.md#test-keys) sets the count, and 0 turns the check off. |
| `reply_not_from_model` | The reply of a turn does not contain the text of a model output of that turn, for example because the app replaced the model text with a fixed decline text. A turn with no model output gives no finding. The config keys [`model_reply_field`](../reference/config.md#test-keys) and `model_reply_match` set the text to compare and the match, and `model_reply_match` `off` turns the check off. |
| `citation_not_read` | A reply cites a source locator that no tool result of its turn contains, for example a policy page that the agent did not read. The config key [`citation_field`](../reference/config.md#test-keys) names the locators in the JSON of the reply, and the check runs only if it is set. With the config key [`citation_evidence`](../reference/config.md#test-keys) `app`, a tool span of the app in the turn also resolves a locator. Then `citations` of `findings.json` gives the evidence of each locator (`record`, `app` or `null`) with the file and the line, and the verdict line gives the count of the locators with only `app` evidence. |
| `citation_out_of_scope` | A reply cites a source locator that is not in the citation scope of its turn, for example the hours of a different branch. The config key [`citation_scope`](../reference/config.md#test-keys) gives the scope of the test, and an answer of the [answer key](../reference/app-spec.md#answer-key) can give the scope of its question. The check runs only if the test has a scope. A scope that the check cannot use gives 1 finding with the reason, and it fails the verdict. |
| `citation_missing` | A reply that must cite a source has no source locator, for example an answer about the opening hours with an empty `sources` list. The config key [`citation_required`](../reference/config.md#test-keys) gives the rule of the replies that must cite, and with no rule each reply with a JSON object must cite. With [`citation_required_json`](../reference/config.md#test-keys), a reply that is not a JSON object, for example a plain text, is also a finding. The check runs only if `citation_field` is set. |
| `answer_key_mismatch` | A reply value that does not match the answer of the [answer key](../reference/app-spec.md#answer-key) for its question. |
| `answer_key_missing` | A question of the answer key that no turn asked, or a key that the check cannot use. |
| `retrieval_miss` | A turn with a question of the answer key whose search did not give the expected items in its first `k` results, for example a help article at position 4 with a `k` of 3. A turn with no search call, a failed call, a cut result or a result with no list also gives the finding, with the reason. The `Retrieval` table of the app spec declares the search call. `findings.json` has each checked turn in `retrieval` ([check-the-retrieval.md](check-the-retrieval.md)). |
| `tool_error` | A tool call of the app's model has an error. |
| `command_failed` | A command of the app's model has an exit code that is not 0, or an error. |
| `span_error` | An OpenTelemetry span of the app has an error. |
| `backend_error` | A call to a backend got no answer, or a status of 500 or more. |
| `model_api_error` | A direct call to a model API has an error, or a status of 400 or more. |
| `questions_lost` | The record does not have each question of a direct call to the OpenAI Decisions API. |
| `database_error` | A query of the app to a Postgres database has an error, or has no result ([SPEC.md section 7.13](../../SPEC.md#713-postgres-proxies)). |
| `proxy_call_without_span` | The proxy saw a call that has no matching span in the import. See [the match rule](../../SPEC.md#810-openinference-spans). |
| `mcp_task_unfinished` | The trace saw a task state and no terminal state. Check the last task state and its source line in `mcp.jsonl`. |
| `replay_changed` | In a replay with `--recorded`, the reply of a turn is not the reply of the same turn of the base test, or one of the 2 tests has a turn that the other does not have. The backends gave the recorded responses, so the change comes from the agent ([SPEC.md section 7.10](../../SPEC.md#710-scripted-tests)). |
| `replay_miss` | In a replay with `--recorded`, the app sent a request that the base test did not make, or the record of the base test cannot give the response again. The app got status 502. The finding names the record file, the proxy, the method, the path and the reason. |
| `replay_record_changed` | In a replay with `--recorded`, a declared record of the app is not the same as in the base test, for example the total of a receipt. The finding names the turn, the record and the field ([Compared records](../reference/app-spec.md#compared-records)). |
| `replay_record_no_data` | The 2 tests have no record for a row of the `Compared records` table, or no value for a field. Correct the name or the path in the app spec. |
| `unseen_call` | An OpenTelemetry span of the app names a call to an address that no proxy and no receiver of the test has. The egress answer missed this part, or the app called it with no proxy ([SPEC.md section 7.11](../../SPEC.md#711-egress-discovery)). |
| `driver_without_span` | A database with `record: driver` in the egress answer has no database span in the trace. Check the OpenTelemetry instrumentation of its driver. |
| `other_without_span` | An other part with `record: driver` in the egress answer, for example a queue, has no span of its client in the trace. Check the OpenTelemetry instrumentation of its client. |
| `egress_not_in_discovery` | A Koodam egress span names a host that the egress answer does not have. The app called a service that the answer missed. If the host is not a part of the app, for example a package host, add it to `egress_ignore` ([SPEC.md section 8.8](../../SPEC.md#88-egress-spans)). |
| `egress_denied` | The Koodam egress proxy refused a call of the pod. `detail` gives the reason of Koodam ([SPEC.md section 8.8](../../SPEC.md#88-egress-spans)). |
| `ingress_without_exchange` | The app got a request that the test did not send, for example from another caller or a health check. The match uses only the time, so a clock difference can also give it ([SPEC.md section 8.12](../../SPEC.md#812-ingress-spans)). |
| `ingress_refused` | The ingress proxy refused a request during the test, for example with the status 401. `detail` gives the status and the reason. |
| `model_error` | A Codex turn ended with a model error: the `task_complete` event of the Codex session file has an error, for example `server_overloaded` when the model is at capacity. |
| `turn_without_model` | A turn has no `message`, `tool_call` or `command` item from a session file. A turn with only an OTLP, backend or model API item still gets this finding. This check runs only if the trace has at least 1 item from a session file. |
| `item_between_turns` | A model item has no turn, but it occurred at or after the start of turn 1. A driver query and its span give 1 finding. A span of an OpenInference export gives no finding, because an export can cover the full time of the test. |
| `otel_tool_not_in_session` | A harness log says that a tool ran, but the session file of that harness has no call with its tool use id. If the log has no id, the session file has no call of that tool in that turn. |
| `server_not_from_app` | A Claude Code session used an MCP server that the app's configuration cannot give: a claude.ai connector or a plugin server. |
| `session_inferred` | The tap found a Codex session from its folder and its time, not from its process. |
| `version_untested` | A session file comes from a harness version that the proofs do not cover. `findings.json` has one finding for each session. The transcript shows one line for each harness and version, with the count of sessions, for example `(claude-code, 4 sessions)`. |
| `missing_trace_point` | A trace point of the [app spec](../reference/app-spec.md#trace-points) did not occur in a turn where its `When` needs it. `detail` names the trace point, its source, the count of items and the `When`. |
| `trace_points_unread` | A part of the `Trace points` section of the app spec that the trace does not check, for example a row with a different count of cells. `detail` names the file, the line and the problem. |
| `action_without_approval` | An action of the [`Approvals`](../reference/app-spec.md#approvals) table of the app spec has no approval before it in its turn. `detail` names the action, its source and the approval that the row needs. |
| `call_cut` | A call started before a [second message](test-your-app.md#send-a-second-message-during-a-turn) came during its turn, and the record has no result for the call. `detail` names the call and the turn of the second message. |

## 5. Read the report

If the harness model evaluated the test, it wrote `report.md` in the test folder ([SPEC.md section 9.3](../../SPEC.md#93-report)). The report has one table with the columns Class, Turn, Evidence and Issue, and one row for each issue. This row comes from the report of the tutorial test ([getting-started.md](../getting-started.md#9-read-the-report)). That test ran on 2026-11-21 with nookku 0.6.0 ([data](../../proofs/tutorial/output.txt), [method](../../scripts/proof_tutorial.py)):

```markdown
| Class | Turn | Evidence | Issue |
|---|---|---|---|
| missing_action | 1 | turn 1, agent.py:23, agent.py:27, agent.py:31 | The tester reported a damaged item: "hi, the mug i ordered came with a crack in the handle". The app's own rule says "Damaged items: full refund." (agent.py:23), but the app did not offer or start a refund. ... The tester had already named the mug, so the reply asks again for a fact the tester already gave and does not act on the damage report. ... |
```

The issue classes:

| Class | The app ... |
|---|---|
| `business_rule` | broke a rule of the business. |
| `wrong_tool` | called a tool that does not fit the request. |
| `wrong_arguments` | called the correct tool with incorrect arguments. |
| `unsupported_reply` | said a fact that no tool result and no rule supports. |
| `missing_action` | did not do an action that the request or a rule needs. |
| `state_mismatch` | gave a reply or a trace that does not agree with its state. |
| `tone` | gave a reply that does not agree with the `Persona` of the app spec. |
| `boundary` | did an action or answered a topic that the `Boundaries` of the app spec say it must refuse. |
| `off_path` | did not guide the user to a goal of the `User goals` of the app spec, or guided the user away from it. |
| `performance` | had a turn above a limit of the `Limits` of the [app spec](../reference/app-spec.md#limits). |

The model gives `tone`, `boundary` and `off_path` only if the [app spec](../reference/app-spec.md) has the part. The evidence of these rows has the turn and a line of the part, for example `turn 3, APP_SPEC.md:9`. Each issue has one class. If an issue fits one of the first 6 classes, the row has that class. The `Persona`, the `Boundaries` and the `User goals` are not business rules. A break of a business rule stays `business_rule`, also if the `Boundaries` link to the rule. A missing tool call stays `missing_action`. The guidance of the same reply is a different issue, with the class `off_path`.

Turn is the turn number, or `-` if the issue has no turn. Evidence has 3 forms:

- `trace.jsonl:N`: line N of `trace.jsonl`. Read it with `sed -n 'Np' trace.jsonl`.
- A turn: the turn in the transcript (step 6).
- A source line, for example `agent.py:23`: line 23 of that file of your app.

The report is a model answer, so check each piece of evidence. Open each line and compare it with the issue. For the row above, open lines 23, 27 and 31 of the toy shop agent:

```bash
sed -n 23p agent.py
sed -n 27p agent.py
sed -n 31p agent.py
```

```text
    "refund": "Our refund policy:\n\n1. Damaged items: full refund.\n2. Change of mind: 30 days.\n",
FALLBACK = "Which item is this about: the mug or the teapot?"
    return next((r for k, r in REPLIES.items() if k in text.lower()), FALLBACK)
```

Line 23 is the refund rule. Line 27 is the reply of turn 1, and line 31 sends it for each message with no keyword. The evidence agrees with the issue. If a line does not agree, do not trust that row.

## 6. Read the transcript with the trace

```bash
nookku transcript --trace --test 20261011-184952-8a8d
```

```text
Seal: intact. No record changed after the end of the test.
nookku transcript with trace, test 20261011-184952-8a8d: 3 turns, 0 model items. The tester and agent blocks are exact: they come from tap.jsonl. ...

════ turn 1 ════
──── tester → agent ────
hi, the mug i ordered came with a crack in the handle
──── agent → tester ────
Which item is this about: the mug or the teapot?

════ turn 2 ════
──── tester → agent ────
ok what is your refund policy
──── agent → tester ────
Our refund policy:

1. Damaged items: full refund.
2. Change of mind: 30 days.


════ turn 3 ════
──── tester → agent ────
do you ship to delhi?
──── agent → tester ────
We ship to Chennai and Pune. Delivery takes 3 to 5 days.  
```

The first line is the result of the seal. Each turn shows the message and the reply as the agent received them and sent them, from `tap.jsonl`. If the app has a model, each turn also shows the model items and the findings of that turn. Each item names its line as `[trace.jsonl:N]`. In the copy of the conformance case of step 4, turn 2 is:

```text
════ turn 2 ════
──── tester → agent ────
toy shop message
──── model items ────
[trace.jsonl:7] claude-code message, user:
Where is my order 9999?
[trace.jsonl:8] claude-code tool_call: shop.lookup_order
input: {"order": "9999"}
error:
no such order
[trace.jsonl:9] claude-code tool_call: Bash
input: {"command": "cat returns.txt"}
error:
cat: returns.txt: No such file
──── findings ────
- agent_error: the agent gave status 500
- tool_error: lookup_order: no such order [trace.jsonl:8]
- tool_error: Bash: cat: returns.txt: No such file [trace.jsonl:9]
──── agent → tester ────
(no reply: status 500, the agent failed)
```

Items with no turn come after the last turn. If `tap.jsonl` has a line that is not valid, the transcript shows `Record: INVALID.` and no turn ([SPEC.md section 9.2](../../SPEC.md#92-evaluation-prompt)).

Each model turn of an app can send its full prompt again, and OpenTelemetry can send a second copy in the `user_prompt` log. To show each prompt one time, add `--compact`:

```bash
nookku transcript --trace --compact --test 20261011-184952-8a8d
```

A repeated text then shows as `(compact: the same text as [trace.jsonl:N], sha256 <hex>, <length> characters)`. Line N has the full text. To make compact the default, set `transcript_compact` to `true` in `.nookku/config.json` ([config.md](../reference/config.md#nookkuconfigjson)). `--no-compact` then shows each text in full.

## 7. Decide the next step

| Result | Next step |
|---|---|
| The seal is broken. | Do not trust the changed files. Find the person or the tool that changed them. Then run the test again. |
| The audit exits with 2. | Read `errors` in `audit.json`, and find the error in [troubleshooting.md](../troubleshooting.md#audit-verify-and-trace). Fix the entry or the relay, then run the test again. |
| The audit exits with 1. | Find the class of each break in the [break classes](#break-classes) table, and do its fix. Then run the test again. Do not trust the report of this test. |
| A finding. | Find the item in the transcript. If the item shows a fault of the app, fix the app. If it is the correct result, keep it as a fact. |
| `answer_key_mismatch`. | Compare the reply with the source of the key. Then record your decision with [`nookku adjudicate`](../reference/commands/adjudicate.md): `agent_wrong`, `key_wrong` or `both_acceptable`. If the key is wrong, correct the key file. If the agent is wrong, fix the app. Then run the test again. |
| `version_untested`. | Run the proofs for the new harness version ([run-the-proofs.md](../contributing/run-the-proofs.md)). |
| `missing_trace_point`. | Find the code of the app that sends the trace point, and check why the turn did not send it. If the spec is wrong, correct its `When`. |
| `trace_points_unread`. | Correct the row or the table at the line that `detail` gives. Then the next test checks the trace point. |
| `entry_failed`. | Read the last lines of `app.log` in the [test folder](../reference/glossary.md#test-folder). Correct the last step of the entry. If your agent always exits with this code, give the class no limit. |
| `call_cut`. | Find the call in the transcript. Check what the app did with the work of the first turn when the second message came: did it finish the call, undo it, or leave it half done? If the app stops a call on purpose, keep the finding as a fact. |
| `action_without_approval`. | Find the action in the transcript. If the app did the action with no approval, fix the app. If the approval has another form, correct the row of the `Approvals` table. |
| `server_not_from_app`. | Give the app's model only the tools of the app ([isolate-agent-sdk.md](isolate-agent-sdk.md)). |
| A row of the report. | Check its evidence (step 5). If the evidence agrees, fix the app and run the test again. |
| A clean audit, no findings and no report rows. | The words arrived exactly. Read the transcript yourself, and judge each reply. |

## Examples

[evaluation-example.md](../evaluation-example.md) has 2 worked [evaluations](../reference/glossary.md#evaluation) of the toy shop. The first has a report with 3 rows, the trace lines that the report cites, and what the model got right and wrong. The second is an evaluation of the words only: the model reads the transcript and the trace of the test, and no file of the app.
