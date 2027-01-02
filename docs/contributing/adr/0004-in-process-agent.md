# ADR 0004: Test an agent whose model and content reads run in one process

Status: accepted on 2026-12-06, with option 2. Date: 2026-12-06. Issue: [#808](https://github.com/mohanraj00/nookku/issues/808). The build is a separate issue.

## Context

Some agents run in one process: the model runs in the app, and the app reads its content from a local file. The [tap](../../reference/glossary.md#tap) records each message and each reply. No proxy sees the model calls or the reads, because the app sends no bytes to another process.

The check `citation_not_read` looks for a source locator in the `output` of a `tool_call`, `command`, `http` or `query` item ([SPEC.md section 8.6](../../../SPEC.md#86-findings)). An in-process read gives no such item. Thus each correct citation of this agent gives a [finding](../../reference/glossary.md#findings).

This record answers the 5 questions of #808. It changes no code and no format.

## The facts of today

The [offline toy shop](../../../examples/toy-shop-offline/README.md) has 4 builds with the same replies. One script, one answer key and one set of limits test each build. The script has 3 questions with a citation, and 1 question that a person must answer. The numbers are the counts that [tests/test_example_offline.py](../../../tests/test_example_offline.py) asserts.

| Build | `citation_not_read` | `citation_out_of_scope` | `citation_missing` | Answer key | Verdict |
|---|---|---|---|---|---|
| `hosted`: a model API and an article service over HTTP | 0 | 0 | 0 | 3 of 3 match | pass |
| `offline`: no socket and no child process | 3, all false | 0 | 0 | 3 of 3 match | fail |
| `offline-spans`: a tool span with the result and a database span for each read | 3, all false | 0 | 0 | 3 of 3 match | fail |
| `offline-mcp`: the reads in a stdio MCP server behind the proxy | 0 | 0 | 0 | 3 of 3 match | pass |

The same tests seed a fault in the answer to 1 question:

| Fault | `hosted` | `offline` |
|---|---|---|
| The agent reads no article and cites the correct locator. | `citation_not_read` 1 | `citation_not_read` 3, the same count as with no fault |
| The reply has no locator. | `citation_missing` 1, `answer_key_mismatch` 1 | the same 2 findings, and 2 false `citation_not_read` |
| The locator is out of the scope. | `citation_out_of_scope` 1, `answer_key_mismatch` 1, `citation_not_read` 1 | the same 3 checks, with 2 more false `citation_not_read` |
| The agent changes the text of the model. | `reply_not_from_model` 1 | no finding |

Thus the checks that read only the reply work for an in-process agent: `citation_missing`, `citation_out_of_scope` and the answer key. `citation_not_read` gives no information, because the correct agent and the agent that reads nothing have the same result.

## Question 1: which ways exist now?

| Way | Item in the [trace](../../reference/glossary.md#trace) | Resolves a locator | Change in the app |
|---|---|---|---|
| A stdio MCP server behind the proxy ([section 7.12](../../../SPEC.md#712-mcp-proxies)) | `tool_call` with the output | yes | The read moves to a child process. The app needs an MCP client and a variable with the command. |
| A local HTTP service behind the backend proxy ([section 7.6](../../../SPEC.md#76-backend-proxies)) | `http` with the output | yes | The read moves behind an HTTP server. The app needs an HTTP client and a variable with the URL. |
| A driver trace of SQLite ([section 7.11](../../../SPEC.md#711-egress-discovery)) | `span`, and `query` with no output | no | The app adds the instrumentation of its driver. |
| A tool span of the app ([section 7.5](../../../SPEC.md#75-otlp-receiver)) | `span` with the result in its attributes | no | The app adds one span for each read. |

The first 2 ways test a different build: the app has a process boundary that the released app does not have. The last 2 ways keep the read in the process, but they do not resolve a locator today.

## Question 2: must a tool span count as a tool result?

Yes, but only if the [tester](../../reference/glossary.md#tester) asks for it. The default does not change.

The GenAI conventions moved to their own repository. I checked the names there on 2026-12-06, in the release v0.1.0 ([tool span](https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/docs/gen-ai/execute-tool.md), [attribute registry](https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/docs/registry/attributes/gen-ai.md)) and in the [`main` commit of 2026-12-04](https://github.com/open-telemetry/semantic-conventions-genai/blob/366c18d5cae0644756042093a0b14061bfa47788/docs/gen-ai/execute-tool.md). The reader uses these attributes of a span:

| Attribute | Use | Level in the convention |
|---|---|---|
| `gen_ai.operation.name` | It must be `execute_tool`. | required |
| `gen_ai.tool.name` | The name of the tool in the result of the check. | required |
| `gen_ai.tool.call.result` | The text that must contain the locator. A value that is not a string is JSON text. | opt-in, type `any` |
| `error.type`, and the span status | A span with an `error.type` or with the status code 2 does not resolve a locator. | conditionally required |

- The `gen_ai` names have the status Development, so a name can change. SPEC.md must pin the release, as [section 8.11](../../../SPEC.md#811-export-as-opentelemetry-genai-spans) does for the export.
- v0.1.0 gives the result only for a successful call. The `main` commit also permits a result that indicates an error. Thus the reader must use the error rule of the table.
- `gen_ai.tool.call.result` is opt-in, so an instrumentation usually does not send it. The app must turn it on, or write the span itself. The convention encourages application developers to write spans for the tools of their own code.
- The reader does not use the `query` item of a driver trace. The [database conventions](https://github.com/open-telemetry/semantic-conventions/blob/v1.45.0/docs/registry/attributes/db.md) have `db.response.returned_rows`, the count of the rows, and no attribute for their content.
- The reader does not use a [retrieval span](https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/docs/gen-ai/retrieval.md) in the first version. Its `gen_ai.retrieval.documents` has an `id` and a `score` for each document, and the `id` is not always the locator.

## Question 3: what is the trust claim?

| Evidence | Writer | What a resolved locator shows |
|---|---|---|
| `record` | a proxy, or the session file of a [harness](../../reference/glossary.md#harness) | Bytes with this locator went from the tool to the app or to its model in this turn. |
| `app` | the app | The app says that a tool gave it this locator in this turn. |

An app with a defect can send a wrong span, for example a span that it makes from the reply and not from the read. Then `citation_not_read` passes. No check of Nookku finds this. Evidence of the type `app` thus finds an honest defect, for example a model that cites an article that the app did not read. It does not find an app that makes a false statement.

The result must show the evidence of each locator, and a reader of the verdict must see that the verdict used `app` evidence.

**The untrusted mode of [ADR 0003](0003-untrusted-gate-mode.md).** In that mode, these items are entry-supplied, because the [entry](../../reference/glossary.md#entry) or a process with its account controls their content:

- the session files of a harness, thus also a part of the `record` evidence;
- the spans, thus all `app` evidence;
- the answers of a server in the untrusted domain, for example a local MCP server of the app, also if a trusted process records them.

[#784](https://github.com/mohanraj00/nookku/issues/784) builds the mode and plans one rule for all of these items. `app` evidence follows the same rule:

- The items count as in the trusted mode, so the verdict does not change between the 2 modes.
- For each test, the gate result names each check with a limit that trusted items alone do not prove. If only a span resolves a locator, the result names `citation_not_read`.
- A consumer of the gate result can refuse such a result.

Today, the app starts the recorder of a stdio MCP server (`mcp-stdio`), so in the mode the recorder would have the account of the entry and could not write `mcp.jsonl`. #784 plans to move this recorder to the trusted domain. The record then shows what the server sent. The answers stay entry-supplied.

The answer key, `citation_missing` and `citation_out_of_scope` read no entry-supplied item. They read only the reply in the [tap record](../../reference/glossary.md#tap-record), the sealed key and the config. Thus a gate with only these limits has no such check in its result, also for an in-process agent.

## Question 4: how does an app on another host connect?

The entry stays on the computer of the tester and speaks the [agent contract](../../reference/glossary.md#agent-contract). It carries each message to the app and each reply back, as the entry of an HTTP server does ([connect-your-agent.md](../../how-to/connect-your-agent.md)). The connection depends on the host. The last column says which connection has a test.

| Host | Connection | Can the app send a span to the receiver? | Tested? |
|---|---|---|---|
| iOS simulator | a local port, because the simulator uses the network of the Mac | yes, at the URL of the receiver | no |
| Android emulator | a local port with `adb forward`. The app reaches the computer at [`10.0.2.2`](https://developer.android.com/studio/run/emulator-networking-address). | yes, at `10.0.2.2` and the port of the receiver | no |
| Android phone | `adb forward` and [`adb reverse`](https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/main/docs/user/adb.1.md) | yes, through `adb reverse` | no |
| iPhone | a port of the app, through a USB or network tunnel | not directly, because the receiver listens on 127.0.0.1 | no |
| Browser page | a WebSocket from the page to the entry, or a browser that the entry controls | no. A page needs a [CORS preflight](https://fetch.spec.whatwg.org/#cors-preflight-fetch) for a JSON body from another origin, and [the receiver](../../../src/nookku/otlp.py) answers only `POST`. | yes, in a headless Chromium browser on Linux ([results](../../../proofs/browser-app/results.json), #833) |

One rule works for each host: **the entry carries the spans.** The app gives its spans to the entry together with the reply. The entry sends them to the receiver, and then writes the output line.

The trace finds the turn of a span from its start time ([section 8.3](../../../SPEC.md#83-turns)). Another host has another clock. A span with a wrong time gets no turn or a wrong turn. If the clock is behind, the span can be before turn 1, and then it also gives no `item_between_turns` finding. Thus the entry must move the times:

1. The entry records the time when it sends the message to the app.
2. The app sends the time when it got the message, on its own clock.
3. The entry adds the difference (time 1 minus time 2) to the start and the end of each span.

A span between the message and the reply on the clock of the app is then in the window of its turn. Its place in the turn is early by the travel time of the message. The app must end each span before it sends the reply.

A [test](../../reference/glossary.md#test) of such an app has one more limit. `nookku` does not see the build on the device, so the subject digest of a gate run must name that build.

## Question 5: which checks cannot run?

| Check or command | Result for the `offline` build | Does the result say so? |
|---|---|---|
| `citation_not_read` | a false finding for each locator | No. The finding says that no tool result contains the locator. |
| `reply_not_from_model` | no finding, also for a changed reply | No. A turn with no model text gives no finding. |
| `turn_without_model` | does not run | No. The count is 0. |
| `model_api_error`, `model_error`, `questions_lost` | no finding | Only in part. The count is 0, and `model_api` of `findings.json` is `null`. |
| `tool_error`, `command_failed`, `backend_error`, `database_error`, `call_cut` | no finding | Only in part. The counts are 0, and `backend`, `mcp` and `database` are `null`. |
| `unseen_call`, `proxy_call_without_span` | nothing to compare | No. The count is 0. |
| `missing_trace_point` | a finding for a `session`, `backend` or `model_api` trace point with the form `Each turn` | Yes. An `otel` trace point works if the app sends spans. |
| Time and tokens ([section 8.7](../../../SPEC.md#87-performance)) | the time of each turn only | Yes. `unknown` is `the test has no model session and no model_api.jsonl`. |
| Recorded replay ([section 7.10](../../../SPEC.md#710-scripted-tests)) | It runs and plays no response. It compares only the replies. | No. `replay_miss` is 0. With the build `offline-mcp`, the replay refuses to start and names the MCP server. |

Thus the trace does not say it today. A `Verdict` row with the limit 0 for `reply_not_from_model` passes, and the check had no model text to compare. The build of this record must name each check that had no source.

## Option 1: a stdio MCP server behind the proxy

- **Change in the app:** the read moves to a child process, and the app needs an MCP client. The tested build is not the released build, unless the released app also uses the server.
- **Trust claim:** a record of a proxy. In the untrusted mode, #784 plans a trusted recorder, and the answers of the server stay entry-supplied.
- **Evidence in the result:** the line of `mcp.jsonl` with the output.
- **Platforms:** a desktop or a server app. A browser page and an iOS app cannot start a child process.
- **Cost:** no change of Nookku. Each app pays the cost. A recorded replay is not possible.

## Option 2: a tool span of the app counts, if the tester asks for it

A new config key, for example `citation_evidence`, has the value `record` (the default) or `app`. With `app`, `citation_not_read` also reads the tool spans of the turn with the rule of question 2. `findings.json` gives the evidence of each locator: `record`, `app` or none, with the file and the line. The verdict and its output line give the count of the locators that only `app` evidence resolved. `findings.json` also names each check that had no source.

- **Change in the app:** one span for each read, with the result. The read stays in the process. The app needs an OTLP exporter, or an entry that carries the spans.
- **Trust claim:** a statement of the app. In the untrusted mode, it is entry-supplied: it counts, and the gate result names the check.
- **Evidence in the result:** the type of the evidence, and the line of `otel.jsonl`.
- **Platforms:** each one, with the entry rule of question 4.
- **Cost:** 1 config key, the span rule in the check, new optional fields in `findings.json` and `verdict.json`, the SPEC.md text and the conformance cases. No new dependency, and no change of the [relay](../../reference/glossary.md#relay) path or of the tap record.

## Option 3: the reads in the output line of the agent contract

The output line gets an optional field, for example `reads`, with the name and the output of each read. The tap writes them to a record.

- **Change in the app:** the app gives its reads to the entry. It needs no OpenTelemetry.
- **Trust claim:** a statement of the app, as in option 2, also in the untrusted mode.
- **Evidence in the result:** the new record, with the exact turn. The `id` of the line gives the turn, so no clock is necessary.
- **Platforms:** each one.
- **Cost:** a change of the agent contract, the tap and the record format, which are released contracts. It is a second form for data that OpenTelemetry already has.

## Option 4: no read evidence

The tester removes the limit of `citation_not_read`. `citation_scope` names each locator of the content, with no prefix, so a locator that does not exist gives a finding. The answer key gives the correct locator of each known question.

- **Change in the app:** none.
- **Trust claim:** the tap record and the config of the tester. It does not depend on the app, also in the untrusted mode.
- **Evidence in the result:** the locator exists, and for a keyed question it is the correct one. The result does not show that the app read the content.
- **Platforms:** each one.
- **Cost:** no change of Nookku. The tester keeps the list of the locators current.

## Comparison

| | 1: stdio MCP server | 2: tool span | 3: contract field | 4: no read evidence |
|---|---|---|---|---|
| Works today | yes | no | no | yes |
| Tests the released build | no | yes, with spans on | yes, with reads on | yes |
| Shows a read in the turn | yes | the app says so | the app says so | no |
| Evidence | proxy record | app | app | reply only |
| iPhone, Android phone, browser page | no, or only with a different build | yes | yes | yes |
| Change of a released contract | no | only new optional parts | yes | no |
| Untrusted mode (the planned rule of #784) | counts, and the result names the check | counts, and the result names the check | counts, and the result names the check | no entry-supplied evidence |

## Recommendation

I recommend option 2, for these reasons:

1. It tests the app with its reads in the process. Option 1 tests a different build.
2. It finds the fault that no other check finds for this agent: a correct locator that the app did not read.
3. It uses the OpenTelemetry names and the receiver that exist. Option 3 changes the agent contract for the same claim.
4. The default does not change, and the result names the weaker evidence. In the untrusted mode, it follows the rule of all entry-supplied evidence, with no special case.

Use option 4 until the build exists, and also if a consumer of the gate result refuses entry-supplied evidence. Use option 1 if the released app already has an MCP server, or if a proxy record is necessary.

## What the owner decided

The owner accepted this record on 2026-12-06, with option 2.

## Consequences

- The build of option 2 is a separate issue, because it changes the trace and a check. Its time is after 1.2.0, together with [#806](https://github.com/mohanraj00/nookku/issues/806) and [#807](https://github.com/mohanraj00/nookku/issues/807). 1.2.0 has only this design note and the example.
- Until then, [limits.md](../../limits.md) says what a test of an in-process agent shows. The test of the example asserts the false findings, so the build must change that test.
- #784 owns the rule for entry-supplied evidence and the trusted recorder of a stdio MCP server. The build of option 2 uses that rule.
- [#819](https://github.com/mohanraj00/nookku/issues/819) built option 2. [SPEC.md section 8.6](../../../SPEC.md#86-findings) gives the config key `citation_evidence`, the span rule, the evidence rows and the list of the checks with no source. The names of the spans are those of release v0.1.0 of the GenAI semantic conventions, as question 2 gives them.
