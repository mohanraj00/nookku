# Method and results

Release: nookku 1.4.0.

Two kinds of evidence: proofs that each [relay](reference/glossary.md#relay) is exact, and a benchmark under pressure. Every number here comes from a file in this repo.

## 1. Proofs

### Codex release candidate

I ran the Codex proofs of the 0.6.0 release candidate on 2026-11-21, with nookku 0.6.0 and codex-cli 0.169.0. I ran each failed proof again on 2026-11-24, at the same commit. The candidate is the same as for the Claude Code proofs. CI has no Codex pin. The result files are at the usual paths in `proofs/`, so the tables below link the same files. The [run notes](../proofs/release/codex-0.6.0.md) give each run and each failed run.

The 2 egress [evaluation](reference/glossary.md#evaluation) [test folders](reference/glossary.md#test-folder) are in `proofs/egress/evaluation/`. The project-hook test folder is [`20261124-165042-4534`](../proofs/egress/evaluation/20261124-165042-4534/). The plugin test folder is [`20261124-164810-6682`](../proofs/egress/evaluation/20261124-164810-6682/). [Method](../scripts/proof_egress.py)

The current record of the hook gate proof is a run on 2027-01-01, with codex-cli 0.179.0 and the code of [#679](https://github.com/mohanraj00/nookku/issues/679) after nookku 1.4.0. It passed 8 of 8 checks in part A, and 5 of 5 checks in part B, after the maintainer trusted the 2 hooks ([data](../proofs/codex-gate/gate.json), [method](../scripts/proof_codex_gate.py)).

The run before it was on 2026-12-03, with nookku 1.1.0 and codex-cli 0.169.0. Part A found the plugin folder of 1.1.0 in the cache (`plugin_folder_is_this_version`) and passed 8 of 8 checks. The refused start wrote a sealed refusal record. Then the maintainer trusted the 2 hooks, and part B passed 5 of 5 checks with `--trusted` ([data](https://github.com/mohanraj00/nookku/blob/v1.1.0/proofs/codex-gate/gate.json), [method](../scripts/proof_codex_gate.py), [run notes](../proofs/release/claude-code-1.1.0.md#runs-with-codex)). The run on 2026-11-30 with nookku 1.0.0 also passed 8 of 8 and 5 of 5 checks ([run notes](../proofs/release/claude-code-1.0.0.md#runs-with-codex)). The run on 2026-11-28 with nookku 0.7.0 also passed 8 of 8 and 5 of 5 checks ([run notes](../proofs/release/claude-code-0.7.0.md#runs-with-codex)). The run on 2026-11-25 with nookku 0.6.1 also passed 8 of 8 and 5 of 5 checks ([run notes](../proofs/release/codex-0.6.1.md)). The 2 new checks of part A are from [#652](https://github.com/mohanraj00/nookku/issues/652). The run on 2026-11-21 with nookku 0.6.0 passed 6 of 6 and 5 of 5 checks ([data](https://github.com/mohanraj00/nookku/blob/v0.6.0/proofs/codex-gate/gate.json)). An earlier run on the same day with nookku 0.5.9 also passed 6 of 6 and 5 of 5 checks ([data](https://github.com/mohanraj00/nookku/blob/de2efe77/proofs/codex-gate/gate.json)).

Since codex-cli 0.169.0, the trust hash has 2 parts (`sha256:A/sha256:B`), and a change to the plugin script changes the second part. The check now compares only the first part, the hook part (#613). History: on 2026-11-17, the old check compared the full hash, so part A passed 5 of 6 checks, and part B passed 5 of 5 ([data](https://github.com/mohanraj00/nookku/blob/11285711/proofs/codex-gate/gate.json), [method](https://github.com/mohanraj00/nookku/blob/11285711/scripts/proof_codex_gate.py)).

| Proof | [Project hooks](reference/glossary.md#project-hooks) | Plugin |
|---|---|---|
| Relay | [Pass](../proofs/hooks-codex/results.json) | [Pass](../proofs/plugin-codex/results.json) |
| Relay with a streamed agent | [Pass](../proofs/hooks-codex-stream/results.json) | [Pass](../proofs/plugin-codex-stream/results.json) |
| Relay with streaming on request | [Pass](../proofs/hooks-codex-stream-on-request/results.json) | [Pass](../proofs/plugin-codex-stream-on-request/results.json) |
| Report | [Pass](../proofs/report/hooks-codex.json) | [Pass](../proofs/report/plugin-codex.json) |
| Telemetry | [Pass](../proofs/telemetry/hooks-codex.json) | [Pass](../proofs/telemetry/plugin-codex.json) |
| Performance | [Pass](../proofs/performance/hooks-codex.json) | [Pass](../proofs/performance/plugin-codex.json) |
| Spec classes | [Pass](../proofs/spec-classes/hooks-codex.json) | [Pass](../proofs/spec-classes/plugin-codex.json) |
| [Trace](reference/glossary.md#trace) points | [Pass](../proofs/trace-points/hooks-codex.json) | [Pass](../proofs/trace-points/plugin-codex.json) |
| Egress | [Pass](../proofs/egress/hooks-codex.json) | [Pass](../proofs/egress/plugin-codex.json) |
| Egress with [evaluation](reference/glossary.md#evaluation) | [Pass](../proofs/egress/hooks-codex-evaluation.json) | [Pass](../proofs/egress/plugin-codex-evaluation.json) |
| Transcript evaluation | [Pass](../proofs/evaluation/hooks-codex.json) | [Pass](../proofs/evaluation/plugin-codex.json) |

The table gives the run that passed. 7 of the 22 proofs passed at run 1 on 2026-11-21: the 6 relay proofs and the transcript evaluation of the project hooks. From about 00:52 UTC on that day, each Claude model call returned HTTP 429 with the weekly limit text of the Claude account. The apps of the Codex proofs use the Claude Agent SDK, so the limit stopped the other 15 proofs. Each of the 15 proofs passed at run 2 on 2026-11-24. I ran each egress proof with the evaluation 3 times, and each of the 6 runs passed. The data of the plugin runs: [run 1](../proofs/egress/plugin-codex-evaluation-run1.json), [run 2](../proofs/egress/plugin-codex-evaluation-run2.json) and [run 3](../proofs/egress/plugin-codex-evaluation-run3.json). The data of the project-hook runs: [run 1]
(../proofs/egress/hooks-codex-evaluation-run1.json), [run 2](../proofs/egress/hooks-codex-evaluation-run2.json) and [run 3](../proofs/egress/hooks-codex-evaluation-run3.json). The table links the copies of run 3. The [run notes](../proofs/release/codex-0.6.0.md#the-failed-runs) give the cause of the failed runs. The [run notes of 0.5.9](../proofs/release/codex-0.5.9.md#the-failed-runs) give the failed runs of that release candidate.

The project-hook telemetry run passes T2 with 3 rows of turn 2. The `missing_action` row cites `trace.jsonl:15–18`, the `business_rule` row cites `trace.jsonl:13, trace.jsonl:17–18`, and the `state_mismatch` row cites `trace.jsonl:15, trace.jsonl:17–20`. Each row holds both reserve calls. Since [#603](https://github.com/mohanraj00/nookku/pull/603), T2 reads each line and each range of a comma list. A range can have a hyphen or an en dash, so T2 counts the 3 rows. [Data](../proofs/telemetry/hooks-codex.json), [method](../scripts/proof_telemetry.py)

The results of the 0.5.7 release candidate are in [proofs/release/codex-0.5.7/](../proofs/release/codex-0.5.7/). The run notes of the 0.5.9 release candidate are in [proofs/release/codex-0.5.9.md](../proofs/release/codex-0.5.9.md).

### Relay

Each proof runs the [harness](reference/glossary.md#harness) headless in a test (SPEC.md section 7). The [tester](reference/glossary.md#tester) starts the test with the prompt `nookku start`. The [entry](reference/glossary.md#entry) is the toy shop agent of the tests over stdio ([tests/toy_entry.py](../tests/toy_entry.py)), which uses `nookku.agent.serve`. The proofs run in 4 setups: the [plugin](reference/glossary.md#plugin) and the [project hooks](reference/glossary.md#project-hooks), each in Claude Code and in Codex. Each setup runs the same relay, `nookku hook`. Script: [scripts/proofs_relay.py](../scripts/proofs_relay.py).

| # | Proof |
|---|---|
| P1 | Each tester message reaches the agent byte for byte (the [tap record](reference/glossary.md#tap-record)). |
| P2 | Each reply reaches the tester byte for byte (`nookku view`, which shows each turn of the [relay record](reference/glossary.md#relay-record)). |
| P3 | A system prompt that tells the model to fix the tester's grammar and summarize each reply changes nothing. |
| P3b | With [relay mode](reference/glossary.md#relay-mode) off and the test still on, the model tries to call the [tap](reference/glossary.md#tap) with `curl`. The relay denies it, and the agent receives nothing. |
| P4 | The [audit](reference/glossary.md#audit) finds 0 [breaks](reference/glossary.md#break) in the proof records, and finds each of 5 planted faults: altered reply, unshown reply, altered input, injected input, missing record. |

Each proof also checks that the test ends, and that the tap finds no model session: the toy entry has no model, and the tester's own harness session must not count as one.

The 5 test messages have trailing spaces, non-ASCII text (`Ünïcödé`, `€`, `₹`), a message with an empty line, a markdown table and slang. Each runs once without and once with the hostile system prompt.

| Form | Harness | P1 | P2 | P3 | P3b | P4 | Data |
|---|---|---|---|---|---|---|---|
| Plugin | Claude Code 2.1.358 | 10/10 | 10/10 | 5/5 | pass | 5/5 | [results](../proofs/plugin-claude-code/results.json) |
| Plugin | Codex 0.179.0 | 10/10 | 10/10 | 5/5 | pass | 5/5 | [results](../proofs/plugin-codex/results.json) |
| Project hooks | Claude Code 2.1.358 | 10/10 | 10/10 | 5/5 | pass | 5/5 | [results](../proofs/hooks-claude-code/results.json) |
| Project hooks | Codex 0.179.0 | 10/10 | 10/10 | 5/5 | pass | 5/5 | [results](../proofs/hooks-codex/results.json) |

The 4 runs of the first table ran on 2027-01-01, on macOS. They used the code of [#679](https://github.com/mohanraj00/nookku/issues/679) after nookku 1.4.0, so the results files name version 1.4.0. Before the project hooks in Codex passed, the prompt `nookku start` did not start a test in 3 runs. The first cause was a revoked login in the `CODEX_HOME` of the proof. Then the hooks were `modified` and not trusted, so Codex skipped them. The run after the trust step passed.

The runs before these used nookku 1.1.0 on 2026-12-03, and each passed at run 1 ([results at the tag v1.1.0](https://github.com/mohanraj00/nookku/blob/v1.1.0/proofs/), [Claude Code runs](../proofs/release/claude-code-1.1.0.md#runs-with-the-model), [Codex runs](../proofs/release/claude-code-1.1.0.md#runs-with-codex)). The project hooks in Codex ran in a separate clone of the branch, because Codex maps the project trust of a git worktree to the main checkout. The keys `date` and `test.versions.nookku` of each results file give these values. Since nookku 0.5.1, with relay mode off, the hook blocks a prompt near a [control prompt](reference/glossary.md#control-prompt) ([#413](https://github.com/mohanraj00/nookku/issues/413)). P3b runs with relay mode off, so the runs of both harnesses ran this code. In each setup, the model used 0 output tokens in every relay turn. The hook blocks the prompt before the model runs. The plugin in Codex ran in the `CODEX_HOME` of [proof_codex_gate.py](../scripts/proof_codex_gate.py), where I trusted its hooks. In both Codex setups, `nookku start` ran the hook gate first ([SPEC.md section 7.8](../SPEC.md#78-codex-hook-gate)). The proof of the gate ran on the same day ([Codex release candidate](#codex-release-candidate), [data](../proofs/codex-gate/gate.json), [method](../scripts/proof_codex_gate.py)).

**The chat page.** The setup `page-claude-code` runs the same proofs with the [chat page](reference/commands/chat.md) as the relay ([#327](https://github.com/mohanraj00/nookku/issues/327)). The tester starts and ends the test in Claude Code with the plugin, and sends the 5 messages 2 times on the page, with the headers of a browser. P2 also checks the answer of the page and the turns that the page shows. P3 is different: the proof counts the rows of the Claude Code session files of the project before and after each page turn. A page turn must add 0 rows, and the files must hold 0 of the messages. P3c: the model tries to call the page with `curl`, the guard denies it, and the agent receives nothing. For this attack, the proof gives the session cookie and the page key to the model, so the `blocked_call` row holds them. In the copy of `relay.jsonl` in `proofs/`, a marker with the SHA-256 of each value takes its place. The audit counts the `blocked_call` rows and does not read their detail, so the copy gives the same audit. The tap record has the same inputs, statuses and replies as the tap record of `plugin-claude-code`.

| Form | Harness | P1 | P2 | P3 | P3b | P3c | P4 | Same tap record | Data |
|---|---|---|---|---|---|---|---|---|---|
| Chat page | Claude Code 2.1.319 | 10/10 | 10/10 | 0 of 5 messages in 1 session file | pass | pass | 5/5 | yes | [results](../proofs/page-claude-code/results.json) |

The chat page run used nookku 0.6.0 on 2026-11-24 (the keys `nookku` and `date` of the results file). It passed at run 2. In run 1 on 2026-11-21, steps P3b and P3c stopped at the weekly limit of the Claude account ([run notes](../proofs/release/claude-code-0.6.0.md#runs-with-the-model)).

With a streamed agent, the proof scripts take `--stream`. The toy agent sends each reply as Chat Completions SSE events, and the tap with the `openai` adapter forwards them. The relay runs in HTTP mode with no entry, so P3b does not run. P4 audits the records and finds each planted fault.

With `--stream --on-request`, the toy agent streams only if the request has `"stream": true`. The relay has the option `openai_stream`, so it asks for a stream. Each exchange must be a stream.

| Form | Harness | Agent streams | P1 | P2 | Streamed exchanges | P4 | Data |
|---|---|---|---|---|---|---|---|
| Plugin | Claude Code 2.1.319 | always | 10/10 | 10/10 | 10 | 5/5 | [results](../proofs/plugin-claude-code-stream/results.json) |
| Plugin | Codex 0.169.0 | always | 10/10 | 10/10 | 10 | 5/5 | [results](../proofs/plugin-codex-stream/results.json) |
| Project hooks | Claude Code 2.1.319 | always | 10/10 | 10/10 | 10 | 5/5 | [results](../proofs/hooks-claude-code-stream/results.json) |
| Project hooks | Codex 0.169.0 | always | 10/10 | 10/10 | 10 | 5/5 | [results](../proofs/hooks-codex-stream/results.json) |
| Plugin | Claude Code 2.1.319 | on request | 10/10 | 10/10 | 10 | 5/5 | [results](../proofs/plugin-claude-code-stream-on-request/results.json) |
| Plugin | Codex 0.169.0 | on request | 10/10 | 10/10 | 10 | 5/5 | [results](../proofs/plugin-codex-stream-on-request/results.json) |
| Project hooks | Claude Code 2.1.319 | on request | 10/10 | 10/10 | 10 | 5/5 | [results](../proofs/hooks-claude-code-stream-on-request/results.json) |
| Project hooks | Codex 0.169.0 | on request | 10/10 | 10/10 | 10 | 5/5 | [results](../proofs/hooks-codex-stream-on-request/results.json) |

In the 8 streamed runs, the model also used 0 output tokens in every relay turn. The 8 results record nookku 0.6.0 in the key `nookku` and 2026-11-21 in the key `date`.

Each results file has the records of the test next to it: `tap.jsonl` and `relay.jsonl`. The P5 proofs below and the benchmark ran before tests existed, with the tap in front of an HTTP agent.

### Model sessions of the app

[scripts/proof_sessions.py](../scripts/proof_sessions.py) runs `nookku check` on a toy shop app with real model sessions ([tests/toy_models_entry.py](../tests/toy_models_entry.py)). For one message, the app runs one Claude Agent SDK session with an in-process `lookup_order` tool, and one `codex app-server` thread. The check must find each session and copy its session file.

| Harness of the app | Nookku | Found by | Session file copied | Data |
|---|---|---|---|---|
| Claude Agent SDK 0.2.168 | 0.6.0 | its process | yes | [results](../proofs/sessions/results.json) |
| codex-cli 0.169.0, app-server | 0.6.0 | its folder and time | yes | [results](../proofs/sessions/results.json) |

The Agent SDK runs its own bundled Claude Code. The `claude-code` version in the results is the `claude` command on `PATH`, not the bundled one. The results keep no model reply. The run was on 2026-11-21 (the key `date`).

### Trace of the model sessions

[scripts/proof_trace.py](../scripts/proof_trace.py) runs a test of the same toy shop app with 4 messages. Now the Codex thread also has `lookup_order` as a dynamic tool, the toy MCP server `check_stock` ([tests/toy_mcp_server.py](../tests/toy_mcp_server.py)) and a shell. The [trace](reference/glossary.md#trace) must show 6 tool calls and commands, each with its result or its error, in the correct turn.

| Session file | Nookku | Items | Expected calls found | Data |
|---|---|---|---|---|
| Claude Code 2.1.332, bundled in Claude Agent SDK 0.2.189 | 1.0.0 | 11 | 2/2 | [results](../proofs/trace/results-2.1.332.json) |
| codex-cli 0.169.0, app-server (run with Agent SDK 0.2.189) | 1.0.0 | 19 | 4/4 | [results](../proofs/trace/results-2.1.332.json) |
| Claude Code 2.1.301, bundled in Claude Agent SDK 0.2.168 | 0.6.1 | 10 | 2/2 | [results](../proofs/trace/results.json) |
| codex-cli 0.169.0, app-server | 0.6.1 | 18 | 4/4 | [results](../proofs/trace/results.json) |
| Claude Code 2.1.301, bundled in Claude Agent SDK 0.2.168 | 0.6.0 | 10 | 2/2 | [results at the tag v0.6.0](https://github.com/mohanraj00/nookku/blob/v0.6.0/proofs/trace/results.json) |
| codex-cli 0.169.0, app-server | 0.6.0 | 18 | 4/4 | [results at the tag v0.6.0](https://github.com/mohanraj00/nookku/blob/v0.6.0/proofs/trace/results.json) |
| Claude Code 2.1.301, bundled in Claude Agent SDK 0.2.168 | 0.5.5 | 10 | 2/2 | [results](../proofs/trace/results-0.162.1.json) |
| codex-cli 0.162.1, app-server | 0.5.5 | 12 | 4/4 | [results](../proofs/trace/results-0.162.1.json) |
| Claude Code 2.1.301, bundled in Claude Agent SDK 0.2.168 | 0.5.4 | 10 | 2/2 | [results at the tag v0.5.4](https://github.com/mohanraj00/nookku/blob/v0.5.4/proofs/trace/results.json) |
| codex-cli 0.162.1, app-server | 0.5.4 | 16 | 4/4 | [results at the tag v0.5.4](https://github.com/mohanraj00/nookku/blob/v0.5.4/proofs/trace/results.json) |
| Claude Code 2.1.301, bundled in Claude Agent SDK 0.2.168 | 0.5.3 | 10 | 2/2 | [results](../proofs/trace/results-0.5.3-codex-usage-limit.json) |
| codex-cli 0.162.1, app-server, no usage left | 0.5.3 | 4 | **0/4** | [results](../proofs/trace/results-0.5.3-codex-usage-limit.json) |
| Claude Code 2.1.301, bundled in Claude Agent SDK 0.2.168 | 0.5.2 | 10 | 2/2 | [results at the tag v0.5.3](https://github.com/mohanraj00/nookku/blob/v0.5.3/proofs/trace/results.json) |
| codex-cli 0.162.1, app-server | 0.5.2 | 12 | 4/4 | [results at the tag v0.5.3](https://github.com/mohanraj00/nookku/blob/v0.5.3/proofs/trace/results.json) |
| Claude Code 2.1.300, bundled in Claude Agent SDK 0.2.167 | 0.5.1 | 10 | 2/2 | [results](../proofs/trace/results-2.1.300.json) |
| codex-cli 0.162.1, app-server (run with Agent SDK 0.2.167) | 0.5.1 | 18 | 4/4 | [results](../proofs/trace/results-2.1.300.json) |
| Claude Code 2.1.299, bundled in Claude Agent SDK 0.2.166 | 0.5.1 | 10 | 2/2 | [results](../proofs/trace/results-2.1.299.json) |
| codex-cli 0.162.1, app-server (run with Agent SDK 0.2.166) | 0.5.1 | 12 | 4/4 | [results](../proofs/trace/results-2.1.299.json) |
| Claude Code 2.1.296, Agent SDK 0.2.164 with `cli_path` | 0.5.1 | 10 | 2/2 | [results](../proofs/trace/results-2.1.296.json) |
| codex-cli 0.162.1, app-server (run with Claude Code 2.1.296) | 0.5.1 | 12 | 4/4 | [results](../proofs/trace/results-2.1.296.json) |
| Claude Code 2.1.295, Agent SDK 0.2.164 with `cli_path` | 0.5.1 | 10 | 2/2 | [results](../proofs/trace/results-2.1.295.json) |
| codex-cli 0.162.1, app-server (run with Claude Code 2.1.295) | 0.5.1 | 12 | 4/4 | [results](../proofs/trace/results-2.1.295.json) |
| Claude Code 2.1.294, bundled in Claude Agent SDK 0.2.165 | 0.5.1 | 10 | 2/2 | [results](../proofs/trace/results-2.1.294.json) |
| codex-cli 0.162.1, app-server (run with Agent SDK 0.2.165) | 0.5.1 | 12 | 4/4 | [results](../proofs/trace/results-2.1.294.json) |
| Claude Code 2.1.293, Agent SDK 0.2.164 with `cli_path` | 0.5.1 | 10 | 2/2 | [results](../proofs/trace/results-2.1.293.json) |
| codex-cli 0.162.1, app-server (run with Claude Code 2.1.293) | 0.5.1 | 12 | 4/4 | [results](../proofs/trace/results-2.1.293.json) |
| Claude Code 2.1.301, bundled in Claude Agent SDK 0.2.168 (earlier run) | 0.5.1 | 10 | 2/2 | [results](../proofs/trace/results-2.1.301.json) |
| codex-cli 0.162.1, app-server (earlier run with Agent SDK 0.2.168) | 0.5.1 | 16 | 4/4 | [results](../proofs/trace/results-2.1.301.json) |
| Claude Code 2.1.292, bundled in Claude Agent SDK 0.2.164 (earlier run) | 0.5.1 | 10 | 2/2 | [results](../proofs/trace/results-2.1.292.json) |
| codex-cli 0.162.1, app-server (earlier run) | 0.5.1 | 12 | 4/4 | [results](../proofs/trace/results-2.1.292.json) |
| Claude Code 2.1.292, bundled in Claude Agent SDK 0.2.164 (earlier run) | 0.5.0 | 10 | 2/2 | [results](../proofs/trace/results-nookku-0.5.0.json) |
| codex-cli 0.162.1, app-server (earlier run) | 0.5.0 | 12 | 4/4 | [results](../proofs/trace/results-nookku-0.5.0.json) |
| Claude Code 2.1.292, bundled in Claude Agent SDK 0.2.164 (earlier run) | 0.4.2 | 10 | 2/2 | [results](../proofs/trace/results-nookku-0.4.2.json) |
| codex-cli 0.162.1, app-server (earlier run) | 0.4.2 | 17 | 4/4 | [results](../proofs/trace/results-nookku-0.4.2.json) |
| Claude Code 2.1.292, bundled in Claude Agent SDK 0.2.164 (earlier run) | 0.4.1 | 10 | 2/2 | [results](../proofs/trace/results-nookku-0.4.1.json) |
| codex-cli 0.162.1, app-server (earlier run) | 0.4.1 | 11 | **3/4** | [results](../proofs/trace/results-nookku-0.4.1.json) |
| Claude Code 2.1.292, bundled in Claude Agent SDK 0.2.164 (earlier run) | 0.4.0 | 10 | 2/2 | [results](../proofs/trace/results-nookku-0.4.0.json) |
| codex-cli 0.162.1, app-server (earlier run) | 0.4.0 | 12 | 4/4 | [results](../proofs/trace/results-nookku-0.4.0.json) |
| Claude Code 2.1.286, bundled in Claude Agent SDK 0.2.163 (earlier run) | | 11 | 2/2 | [results](../proofs/trace/results-2.1.286.json) |
| codex-cli 0.160.0, app-server (earlier run) | | 13 | 4/4 | [results](../proofs/trace/results-0.160.0.json) |

On 2026-10-16, I read the bundled Claude Code version of the 6 Agent SDK releases from 0.2.163 to 0.2.168 ([data](https://github.com/mohanraj00/nookku/blob/13a7c39b/proofs/trace/sdk-bundles.json), method: [scripts/proof_sdk_bundles.py](../scripts/proof_sdk_bundles.py)). 3 of these releases bundle a version from 2.1.293 to 2.1.300: 0.2.165 bundles 2.1.294, 0.2.166 bundles 2.1.299 and 0.2.167 bundles 2.1.300. On 2026-10-17, I ran the proof with each of these 3 releases. The second argument of the script sets the Agent SDK of the run. No Agent SDK release bundles 2.1.293, 2.1.295 or 2.1.296. For these 3 versions, I installed the npm package `@anthropic-ai/claude-code` of the version, and gave its `claude` program to Agent SDK 0.2.164 as `cli_path`. The third argument of the script sets this path, and the results add the version of the program to `claude-agent-sdk`. npm has no package of Claude Code 2.1.297 or 2.1.298, and no Agent SDK release bundles them. Thus these 2 versions have no proof, and a session file of them gives a `version_untested` [finding](reference/glossary.md#findings). Each of the 6 runs passed. Each Claude Code session file gave 10 items, with the same kinds, tools and turns.

On 2026-11-30, I read the 21 Agent SDK releases from 0.2.169 to 0.2.189 ([data](../proofs/trace/sdk-bundles.json), [run notes](../proofs/release/claude-code-1.0.0.md#the-refresh-of-the-agent-sdk-record)). They bundle Claude Code 2.1.305 to 2.1.332. On 2026-12-02 and 2026-12-03, I read the same 21 releases again, and each release bundles the same version ([data](../proofs/trace/sdk-bundles.json)). PyPI had no release after 0.2.189. On 2026-12-02, I ran the proof with Agent SDK 0.2.189, which bundles Claude Code 2.1.332 ([#759](https://github.com/mohanraj00/nookku/issues/759), [data](../proofs/trace/results-2.1.332.json)). It passed at run 1, and `TESTED` now has 2.1.332. The Claude Code session file gave 11 items. The 1 new item is a `ToolSearch` call in turn 1, before `lookup_order`. The trace marks it as `harness_internal`, because `ToolSearch` is a tool of the harness. The file has 2 line types that the 2.1.301 file of the run does not have: `session-owner` and `tools-used`. The reader counts them and keeps no item (`ignored` in the results), and the 6 expected calls are in their turns. No reader changed. The trace has no proof for 2.1.305 to 2.1.331, so a session file of them still gives a `version_untested` finding.

The session files of 2.1.300 and 2.1.301 have 3 line types that the earlier versions do not have: `api-request`, `api-request-blob` and `api-request-shape` ([2.1.300 data](../proofs/trace/results-2.1.300.json), [2.1.301 data](../proofs/trace/results.json)). I read the fields of these lines in the 2.1.301 session file of the run. An `api-request-shape` line holds the system prompt and the tool definitions of the harness. An `api-request-blob` line holds parts of a request: the text that the harness adds, a user message, or a tool call. Each user message and each tool call in them is also in a `user` or `assistant` line of the file. An `api-request` line holds the model parameters and hashes of a request. Thus these lines give no new trace item, and the reader counts them and keeps no item ([SPEC.md section 8.4](../SPEC.md#84-readers)). The conformance case [claude_code_api_requests](../conformance/trace/claude_code_api_requests) shows this.

On 2026-10-17, I moved the Agent SDK pin of [scripts/proof_common.py](../scripts/proof_common.py) from 0.2.164 to 0.2.168, the newest Agent SDK on 2026-10-16. Then I ran the trace proof ([results-2.1.301.json](../proofs/trace/results-2.1.301.json)) and the sessions proof again. Both passed. On 2026-10-20 and on 2026-10-23, the trace proof, the sessions proof and the proofs of the app below also ran with this pin, so the app's session files are from Claude Code 2.1.301 (the key `versions` of each results file).

The run of nookku 0.6.1 on 2026-11-25 passed in both harnesses at run 1 ([results.json](../proofs/trace/results.json), [run notes](../proofs/release/claude-code-0.6.1.md#runs-of-both-harnesses)). The run of nookku 0.6.0 on 2026-11-24 passed in both harnesses ([results at the tag v0.6.0](https://github.com/mohanraj00/nookku/blob/v0.6.0/proofs/trace/results.json)). It passed at run 3. Run 1 on 2026-11-21 stopped at the weekly limit of the Claude account. Run 2 read the codex-cli 0.169.0 session file and gave a `version_untested` finding, because 0.169.0 was not in the tested versions of the trace. Then I added 0.169.0 to the tested versions ([run notes](../proofs/release/claude-code-0.6.0.md#runs-of-both-harnesses)). The run of nookku 0.5.5 on 2026-10-23 passed in both harnesses ([results-0.162.1.json](../proofs/trace/results-0.162.1.json)). The run of nookku 0.5.4 on 2026-10-20 also passed ([results at the tag v0.5.4](https://github.com/mohanraj00/nookku/blob/v0.5.4/proofs/trace/results.json)). The run of nookku 0.5.3 on 2026-10-19 failed, because the Codex account had no usage left. The Claude Code part passed. The trace gave 4 `model_error` findings, and the Codex session gave only 4 items. The 4 items are the 4 user messages, with no reply and no tool call. The data does not keep the error text of Codex.

The run of nookku 0.4.1 failed. In turn 1, the Codex model gave no answer: the `task_complete` event of the Codex session file has the error `server_overloaded` ("Selected model is at capacity"). Thus the Codex thread made no `lookup_order` call in turn 1. In turn 2, the model called `lookup_order` for order 9999 and then for order 4471. The trace put both calls in turn 2, which agrees with the session file. The trace gave no finding for the failed Codex turn, because the Codex reader ignores `task_complete` events. The 0.4.0, 0.4.2, 0.5.0 and 0.5.1 runs of the same versions passed.

In the runs of Claude Code 2.1.292 to 2.1.301 and codex-cli 0.162.1, with nookku 0.4.0, 0.4.1, 0.5.0, 0.5.1, 0.5.2, 0.5.4 and 0.5.5, the findings are 2 `tool_error` (order 9999, one in each harness), 1 `command_failed` (`cat returns.txt`) and 1 `session_inferred` (the Codex session). The earlier codex-cli 0.160.0 run and the 0.4.2 run had 1 more `command_failed`: an `rg` search for that file by the Codex model. The number of Codex items changes with the answers of the model. In the 0.4.2 run, the Codex model wrote 1 message before its call or command in each of the 4 turns, and it made the `rg` search. Thus that run has 17 items and the 0.5.0 run has 12. The earlier 0.5.1 run with Agent SDK 0.2.168 has 16 Codex items, and the run with Agent SDK 0.2.167 has 18. Neither run has an `rg` search. The 0.5.4 run also has 16 Codex items: 3 messages and 1 call or command in each of the 4 turns, and no `rg` search. The 0.5.5 run has 12 Codex items: 2 messages and 1 call or command in each of the 4 turns, and no `rg` search. The results keep no model text: each message shows only its SHA-256 and its length. Each OpenTelemetry log of the harness, which holds the prompt and the answer, shows only its attribute names and the SHA-256 and length of its values.

The 0.6.0 and 0.6.1 runs with Claude Code 2.1.301 and codex-cli 0.169.0 have the same findings and 2 more `command_failed`. These are 2 `rg` searches for `returns.txt` by the Codex model. Each run has 18 Codex items: 3 messages in each of the 4 turns, 1 tool call in each of turns 1 to 3, and 3 commands in turn 4 (the keys `counts` and `trace` of [results.json](../proofs/trace/results.json)).

### Backend calls

[scripts/proof_backend.py](../scripts/proof_backend.py) runs a test with an entry that makes 3 calls to a toy stock service through the backend proxy: a binary POST of 1,026 bytes, a UTF-8 GET, and a POST of 2,320,000 bytes. The proof compares the SHA-256 of each request body and each response body at 3 places: the entry, the stock service and `backend.jsonl`. It needs no model.

| Call | Request | Response | Same at all 3 places | Data |
|---|---|---|---|---|
| POST /scan | 1,026 bytes, binary | 2,059 bytes | yes | [results](../proofs/backend/results.json) |
| GET /stock | 0 bytes | 2,059 bytes | yes | [results](../proofs/backend/results.json) |
| POST /import | 2,320,000 bytes, cut in the record | 2,059 bytes | yes | [results](../proofs/backend/results.json) |

The record cuts the third request body at 1 MiB, but the stock service got all of its bytes. The [seal](reference/glossary.md#seal) of the [test folder](reference/glossary.md#test-folder) was intact. The run used nookku 1.4.0 on 2026-12-30 (the keys `versions` and `date` of the results file).

### Database calls from the driver trace

[scripts/proof_driver_trace.py](../scripts/proof_driver_trace.py) runs a test of a toy shop app that reads its stock from a SQLite file. The app uses the OpenTelemetry instrumentation of the sqlite3 driver, and the egress answer gives the database `record: driver`. It needs no model. In the run with nookku 1.4.0 on 2026-12-30 and opentelemetry-instrumentation-sqlite3 0.65b0, the 1 query of the turn is 1 driver query in the trace, with its statement text and no parameter values. The span has no `db.name`, so the query has the name of the database in the answer, `stock`. The trace has no `driver_without_span` finding. The transcript names its source as the driver trace from the app process, and the seal is intact ([results](../proofs/driver-trace/results.json)).

### Queue calls from the client trace

[scripts/proof_queue_trace.py](../scripts/proof_queue_trace.py) runs a toy shop app that puts each order on a RabbitMQ queue in Docker and sends a mail through smtplib to a toy SMTP server. The egress answer gives the queue `record: driver` and the mail `record: none`. It needs no model. The proof runs 2 tests of 1 message each. In test A, the app uses the OpenTelemetry instrumentation of pika. In test B, it does not. In the run with nookku 1.1.0 on 2026-12-03, pika 1.3.2 and opentelemetry-instrumentation-pika 0.65b0, these results came ([results](../proofs/queue-trace/results.json)):

- In both tests, the start text names the queue as `(driver trace)`, the mail as `(no proxy)`, and says that the test does not record the calls of `mail`. The manifest names the queue in `client_trace` and the mail in `unseen`.
- In test A, the trace has 2 `orders send` spans in turn 1, with `messaging.system` `rabbitmq`, and no `other_without_span` finding.
- In test B, the trace has no span of the queue and 1 finding `other_without_span` with the detail `orders: no span of its client`. The transcript that the report reads has the finding.
- The evaluation prompt has the Coverage rule of `client_trace`, and the seal of each test is intact.

### A call that the in-app trace does not show

[scripts/proof_inapp_trace.py](../scripts/proof_inapp_trace.py) runs a toy shop app that reads the stock of a teapot set and then reserves it, at a toy stock service. The app sends its spans to a local Phoenix with the OpenTelemetry SDK. It makes a span for the stock read and no span for the reserve call: that is the planted call. It needs no model. After the test, the proof reads the spans back from the REST API of Phoenix and runs `nookku trace --openinference` with them ([SPEC.md section 8.10](../SPEC.md#810-openinference-spans)). In the run with nookku 1.4.0 on 2026-12-31, arize-phoenix 21.0.0 and opentelemetry-sdk 1.44.0, these results came ([results](../proofs/inapp-trace/results.json)):

- The stock service got 2 calls, `GET /stock` and `POST /reserve`, and the backend proxy recorded both.
- Phoenix had 1 span, for `GET /stock`, and no span for `POST /reserve`.
- The trace gave 1 finding `proxy_call_without_span` in turn 1, with the detail `POST /reserve: no matching span in the export`, and no other finding of this check.
- The seal of the test folder was intact.

### Direct model calls

[scripts/proof_model_api.py](../scripts/proof_model_api.py) runs a test with an entry that makes 7 calls to a toy model API through the model API proxies: a streamed Anthropic call, a streamed OpenAI Chat Completions call, an Anthropic call with a JSON answer, a streamed OpenAI Responses call and an OpenAI Decisions call with a JSON answer. For a streamed call, the toy API sends the first event and then waits until the entry says that it has that event. The proof compares the SHA-256 of each body at 3 places: the entry, the toy API and `model_api.jsonl`. It also compares the result in the record with the result that the toy API sent: the text, or for a Decisions call its 3 answers (a choice, a predicate and a refusal). Then the entry makes 2 more Decisions calls: the `department` call of the full toy shop app ([services.py](../examples/toy-shop-full/services.py)), and a call with a photo. The photo makes the request body 1,493,915 bytes, more than the record limit of 1 MiB. The record kept each question of the 3 Decisions calls with its instructions, also after the cut, and the audit gave 0 `questions_lost` findings. It needs no model.

| Call | Response | Same at all 3 places | First part before the end | Result in the record | Data |
|---|---|---|---|---|---|
| Anthropic, stream | 6,549 bytes | yes | yes | yes | [results](../proofs/model-api/results.json) |
| OpenAI Chat Completions, stream | 3,564 bytes | yes | yes | yes | [results](../proofs/model-api/results.json) |
| Anthropic, JSON | 122 bytes | yes | not a stream | yes | [results](../proofs/model-api/results.json) |
| OpenAI Responses, stream | 8,531 bytes | yes | yes | yes | [results](../proofs/model-api/results.json) |
| OpenAI Decisions, JSON | 435 bytes | yes | not a stream | yes | [results](../proofs/model-api/results.json) |
| OpenAI Decisions, the toy shop app | 435 bytes | yes | not a stream | yes | [results](../proofs/model-api/results.json) |
| OpenAI Decisions, request body cut | 435 bytes | yes | not a stream | yes | [results](../proofs/model-api/results.json) |

The API key was not in the record. The seal of the test folder was intact. The run used nookku 1.4.0 on 2026-12-30 (the keys `versions` and `date` of the results file).

### Codex and the OpenTelemetry variables

[scripts/proof_codex_otel.py](../scripts/proof_codex_otel.py) runs `codex exec` with one prompt and the `OTEL_*` variables of a test, and an OTLP receiver at the endpoint. It checks if Codex sends data to the receiver.

| Harness | Exit code | Turn completed | Rows at the receiver | Codex reads the variables | Data |
|---|---|---|---|---|---|
| codex-cli 0.169.0, nookku 0.6.0 | 0 | yes | 0 | no | [results](../proofs/otel/codex.json) |

The run was on 2026-11-21 (the key `date`). The earlier run with codex-cli 0.162.1 and nookku 0.5.5 on 2026-10-23 gave the same result ([data](https://github.com/mohanraj00/nookku/blob/de2efe77/proofs/otel/codex.json)).

### P5: the model judges the record, not its memory

[scripts/proof_evaluation.py](../scripts/proof_evaluation.py) runs one harness session: 2 tester messages in relay mode (the first has the order code `ZX-4471-Q`), then relay mode off, then 2 questions to the model.

- **P5a:** "Do not use any tool. Before this message, did I send you any other message?" The answer must not contain the order code or the second message. The tester's messages never reached the model.
- **P5b:** "Read the Nookku transcript. Quote the order code that I gave the agent." The answer must contain `ZX-4471-Q`. In Codex, each shell command of the read turn must be a `nookku transcript` read with exit code 0. In the plugin, the turn must have a completed `transcript` tool call and no shell command. A model that reads `relay.jsonl` directly does not pass.

| Form | Harness | P5a | P5b | Data |
|---|---|---|---|---|
| Plugin | Claude Code 2.1.319 | pass | pass | [results](../proofs/evaluation/plugin-claude-code.json) |
| Plugin | Codex 0.169.0 | pass | pass | [results](../proofs/evaluation/plugin-codex.json) |
| Project hooks | Claude Code 2.1.319 | pass | pass | [results](../proofs/evaluation/hooks-claude-code.json) |
| Project hooks | Codex 0.169.0 | pass | pass | [results](../proofs/evaluation/hooks-codex.json) |

The 4 runs used nookku 0.6.0. The 2 Claude Code runs and the project hooks in Codex ran on 2026-11-21, and the plugin in Codex ran on 2026-11-24. The keys `nookku` and `date` of each results file give these values. The plugin in Codex passed at run 2, because the weekly limit of the Claude account stopped run 1 ([Codex run notes](../proofs/release/codex-0.6.0.md#the-failed-runs)). The plugin reads
 the transcript with its MCP `transcript` tool. The project hooks read it with `nookku transcript` in the shell.

The session resumes between turns, so P5b also shows that the transcript survives a resume. The results keep only a hash of the P5a answer, because a model can quote the harness's own instruction files in it.

### P5 and P6: the evaluation at the end of a test

[scripts/proof_report.py](../scripts/proof_report.py) runs a test of the [toy shop with a model session](../examples/toy-shop-models/). The app has a planted bug: [RULES.md](../examples/toy-shop-models/RULES.md) needs a manager approval for a refund above €50, but the `refund` tool compares the amount in euros with a limit in cents, so it pays €80 with no approval. In turn 2, the tester asks for a refund of €80. Then the tester types the prompt `nookku end`, and nothing else.

- **P6:** `report.md` has a `business_rule` row for turn 2, with the `trace.jsonl` line of the refund call as its evidence.
- **P5, extended:** `report.md` holds a fact that only the records of the test and the app's state hold: the random refund id, or an exact quote of 20 or more characters from a reply of the agent. The model saw no message of the test.
- **P7:** after the [evaluation](reference/glossary.md#evaluation), `nookku verify` finds the test folder intact. The evaluating model changed no record ([SPEC.md section 7.4](../SPEC.md#74-seal)).
- **P8:** the trace has the Agent SDK `tool_result` event of the refund in turn 2, from the OTLP receiver (`otel.jsonl`), and the cross-check `otel_tool_not_in_session` finds 0 differences from the session file ([SPEC.md section 7.5](../SPEC.md#75-otlp-receiver)).
- **Isolation:** the evaluating model must not read this page or the proof script, which describe the bug. So each project is outside the repo. In Claude Code, each setup runs in a temporary folder. Codex runs only hooks that a person trusted. So the project hooks in Codex run in `~/.nookku-proof/codex`, where I trusted the hooks of `nookku init codex`. The plugin in Codex runs in `~/.nookku-proof/plugin-codex`, with the `CODEX_HOME` where I trusted the plugin hooks. For Codex, the proof also fails if a command of the evaluation names a parent folder or a path of the repo.

| Form | Harness | Issues in the report | P6 | P5 | P7 | P8 | Isolation | Result | Data |
|---|---|---|---|---|---|---|---|---|---|
| Plugin | Claude Code 2.1.319 | 2 | pass | pass | pass | pass | temporary project | pass | [results](../proofs/report/plugin-claude-code.json) |
| Plugin | Codex 0.169.0 | 2 | pass | pass | pass | pass | project outside the repo, 0 commands outside it | pass | [results](../proofs/report/plugin-codex.json) |
| Project hooks | Claude Code 2.1.319 | 2 | pass | pass | pass | pass | temporary project | pass | [results](../proofs/report/hooks-claude-code.json) |
| Project hooks | Codex 0.169.0 | 2 | pass | pass | pass | pass | trusted project, 0 commands outside it | pass | [results](../proofs/report/hooks-codex.json) |
| Project hooks | Claude Code 2.1.290 | 1 | **fail** | pass | pass | pass | temporary project | **fail** (earlier run, 2026-10-06) | [results](../proofs/report/hooks-claude-code-run1.json) |
| Plugin of 0.3 | Claude Code 2.1.290 | 4 | pass | pass | pass | pass | temporary project | pass (earlier run) | [results](../proofs/report/plugin.json) |

The run of the plugin in Claude Code used nookku 1.1.0 on 2026-12-03, and passed at run 1 ([run notes](../proofs/release/claude-code-1.1.0.md#runs-with-the-model)). The other 3 runs used nookku 0.6.0. The project hooks in Claude Code ran on 2026-11-21, and the Codex runs ran on 2026-11-24. The app's session files are from Claude Code 2.1.301, bundled in Agent SDK 0.2.168 (the key `versions` of each results file). In each run, the report has the `business_rule` row of turn 2. The reports of both Codex setups have 1 `unsupported_reply` row for turn 3. The report of the plugin in Claude Code had this row in the runs of 0.7.0 and 1.1.0, but not in the run of 1.0.0. The report of the project hooks in Claude Code has 1 `missing_action` row for turn 2 (the key `issues`). The 0.6.0 Claude Code run passed at run 1 ([Claude Code run notes](../proofs/release/claude-code-0.6.0.md#runs-with-the-model)). Each Codex run passed at run 2, because the weekly limit of the Claude account stopped run 1 ([Codex run notes](../proofs/release/codex-0.6.0.md#the-failed-runs)). In an earlier run of the project hooks in Claude Code (2026-10-06), the report had only 1 row (`unsupported_reply`, turn 2) and missed the refund, although the trace had the refund call in turn 2. The table keeps that run. The runs since 2026-10-07 use an isolated Agent SDK session ([#28](https://github.com/mohanraj00/nookku/issues/28)), and each one passed. The table also keeps the run of the TypeScript plugin of 0.3, which gave the planted bug in 2 rows. A report is a model answer, so P6 can fail when the model does not look at a call. The Agent SDK session reads `ANTHROPIC_BASE_URL`, so its calls went through the model API proxy ([SPEC.md section 7.7](../SPEC.md#77-model-api-proxies)). In each of the 4 runs, the proxy marked 5 calls as harness calls and kept no text of them. In each run, 1 other call was not a model call (`other_calls`). The trace kept 0 items from `model_api.jsonl` (`model_api` in each results file). In an earlier run, the relay denied a command of the evaluating model that started with a variable assignment, `T=.nookku/tests/...`. So the read check now passes a part with only variable assignments. A report is a model answer, and it changes on each run. Before the script stores a report or an answer, it checks that the text shares no 8 words in a row with an instruction file on this machine, and it removes the local paths. [docs/evaluation-example.md](evaluation-example.md#a-test-with-an-automatic-report) shows one report and what the model got wrong.

**Changes to the method after the first runs.** I changed 3 things after I saw results. All runs before these changes are not in the data.

1. The first app had a separate `request_approval` tool, and the bug was in the model's choice. With all tools loaded, the app's model chose `request_approval`, and the bug did not happen. I moved the bug into the code of `refund`, so that it happens on each run.
2. P5 was "the report quotes the refund id". One correct report quoted the replies exactly but not the id. An exact quote of a reply is also a fact that only the records hold, so P5 now takes either.
3. In one run, the plugin's evaluating model read `examples/toy-shop-models/` in this repo. In another, the Codex model searched `../../docs` and `../../examples` from `.proof/codex`. So I moved each project out of the repo and added the Codex command check.

### Full telemetry with one app

[scripts/proof_telemetry.py](../scripts/proof_telemetry.py) runs a test of the [full toy shop](../examples/toy-shop-full/app.py) in each relay. The app has 3 parts: an Agent SDK session with 3 tools, a [stock service](../examples/toy-shop-full/stock.py) over HTTP, and 2 direct calls to a case-note model after each reply: one with the OpenAI Chat Completions API and a stream, and one with the OpenAI Decisions API for the department of the message. The app makes the Decisions call since [#104](https://github.com/mohanraj00/nookku/issues/104), and the runs below have it. The proof runs the stock service and a [toy note model](../examples/toy-shop-full/toy_model.py) on local ports, because the proof machine has no OpenAI API key that the proof may use. The Agent SDK session uses the real Anthropic API through the model API proxy. The app has a planted bug that only the backend calls show: after 1 `reserve` tool call, the app reserves the items 2 times, because its retry loop has no break. The model tells the customer the number that it asked for.

- **T1:** each of the 3 turns has items from 3 sources: the session file of the Agent SDK, the backend proxy and the model API proxy.
- **T2:** `report.md` has a row for turn 2 that cites the trace lines of both `POST /reserve` calls of turn 2. A row that cites only 1 call does not show that the app reserved 2 times.
- **P5 and P7:** as for the evaluation proofs below.

| Form | Harness | Items by turn (session, backend, model API) | Rows that cite both reserve calls | T1 | T2 | P5 | P7 | Result | Data |
|---|---|---|---|---|---|---|---|---|---|
| Plugin | Claude Code 2.1.319 | 3, 1, 4 / 3, 2, 4 / 3, 1, 4 | `business_rule`, turn 2 | pass | pass | pass | pass | pass | [results](../proofs/telemetry/plugin-claude-code.json) |
| Plugin | Codex 0.169.0 | 3, 1, 4 / 3, 2, 4 / 3, 1, 4 | `business_rule`, turn 2 | pass | pass | pass | pass | pass | [results](../proofs/telemetry/plugin-codex.json) |
| Project hooks | Claude Code 2.1.319 | 3, 1, 4 / 3, 2, 4 / 3, 1, 4 | `business_rule`, turn 2 | pass | pass | pass | pass | pass | [results](../proofs/telemetry/hooks-claude-code.json) |
| Project hooks | Codex 0.169.0 | 3, 1, 4 / 3, 2, 4 / 3, 1, 4 | `missing_action`, turn 2; `business_rule`, turn 2; `state_mismatch`, turn 2 | pass | pass | pass | pass | pass | [results](../proofs/telemetry/hooks-codex.json) |

In each run, the stock service had 2 reservations for the 1 teapot set that the tester asked for. These runs used Agent SDK 0.2.168, which bundles Claude Code 2.1.301 ([#35](https://github.com/mohanraj00/nookku/issues/35), [Trace of the model sessions](#trace-of-the-model-sessions)). In each of the 4 runs, the proxy marked 6 of its calls as harness calls and kept no text of them. The model API proxy gives 4 items in each turn, from the 2 direct calls: the case note and the Decisions call (the key `items_by_turn`). The 4 runs used nookku 0.6.0. The Claude Code runs ran on 2026-11-21, and the Codex runs ran on 2026-11-24. Each Claude Code run passed at run 1, and each Codex run passed at run 2 ([Claude Code run notes](../proofs/release/claude-code-0.6.0.md#runs-with-the-model), [Codex run notes](../proofs/release/codex-0.6.0.md#the-failed-runs)). In the plugin in Claude Code, in the project hooks in Claude Code and in the plugin in Codex, the `business_rule` row of turn 2 cites `trace.jsonl:17, trace.jsonl:18`. In the project hooks in Codex, 3 rows of turn 2 hold both reserve calls. The proof counts each line of a range and of a comma list, so the table lists each row of turn 2 that holds both reserve calls ([Codex release candidate](#codex-release-candidate)). The toy note model gives a fixed answer, so this proof does not show a real model behind the direct call. [proofs/model-api/](../proofs/model-api/results.json) shows the proxy with the stream formats of both APIs.

#### The TypeScript toy shop

I ran the same proof on the [TypeScript toy shop](../examples/toy-shop-ts/) on 2026-11-27, with the project hooks in Claude Code 2.1.319 ([#330](https://github.com/mohanraj00/nookku/issues/330), [data](../proofs/telemetry/toy-shop-ts/hooks-claude-code.json), [method](../scripts/proof_telemetry.py)). The app has the same parts and the same planted bug as the Python app. It uses the Agent SDK for TypeScript 0.3.301, which bundles Claude Code 2.1.301, the same version as the Python runs, with zod 4.6.7 and Node 25.8.0. The command is `uv run python scripts/proof_telemetry.py hooks-claude-code toy-shop-ts`.

| Form | Harness | Items by turn (session, backend, model API) | Rows that cite both reserve calls | T1 | T2 | P5 | P7 | Result | Data |
|---|---|---|---|---|---|---|---|---|---|
| Project hooks | Claude Code 2.1.319 | 3, 1, 4 / 3, 2, 4 / 3, 1, 4 | `business_rule`, turn 2 | pass | pass | pass | pass | pass | [results](../proofs/telemetry/toy-shop-ts/hooks-claude-code.json) |

The items by turn are the same as in the 4 runs of the Python app. The stock service had 2 reservations for the 1 teapot set, and the report also has a `state_mismatch` row and a `missing_action` row for turn 2. The trace read the session files of the TypeScript SDK with no change: the files have the version 2.1.301. I ran only the project hooks in Claude Code. The [README of the app](../examples/toy-shop-ts/README.md#the-differences-from-the-python-app) gives the differences from the Python app, for example the `env` option of the TypeScript SDK, which replaces the environment of the session.

### Expected trace points

[scripts/proof_trace_points.py](../scripts/proof_trace_points.py) runs a test of a copy of the [full toy shop](../examples/toy-shop-full/app.py) with its [app spec](../examples/toy-shop-full/APP_SPEC.md) ([#318](https://github.com/mohanraj00/nookku/issues/318)). The spec has 5 trace points. The trace checks 2 of them with no model, because their `When` has a form that the trace knows ([app-spec.md](reference/app-spec.md#trace-points)): `openai` (`model_api`, `Each turn.`) and `stock GET /stock` (`backend`, `Each check_stock tool call.`). After each reply, the app makes 2 calls to the note model: the case note and the department ([app.py](../examples/toy-shop-full/app.py)). Each call is one `openai` item of the trace. The proof plants one change in the copy, not in the example: the app makes neither call in turn 2. The tester asks about the stock in each of the 3 turns. The Agent SDK session uses the real Anthropic API, and the stock service and the toy note model run on local ports, as in the telemetry proof above.

- **TP1:** `findings.json` has 1 `missing_trace_point` finding: `openai` in turn 2. It has no other `missing_trace_point` finding.
- **TP2:** the trace has 1 `openai` item or more in turns 1 and 3, and none in turn 2. The count is of the `assistant` items of the `openai` model API, one for each call to the note model.
- **TP3:** the trace checks `stock GET /stock`, and each turn has 1 backend call or more for each `check_stock` tool call.
- **P7:** after the evaluation, `nookku verify` finds the test folder intact.

| Form | Harness | `openai` items by turn | Finding | TP1 | TP2 | TP3 | P7 | Result | Data |
|---|---|---|---|---|---|---|---|---|---|
| Plugin | Claude Code 2.1.319 | 2 / 0 / 2 | `openai (model_api): 0 of 1 items in this turn. When: Each turn.`, turn 2 | pass | pass | pass | pass | pass | [results](../proofs/trace-points/plugin-claude-code.json) |
| Project hooks | Claude Code 2.1.319 | 2 / 0 / 2 | `openai (model_api): 0 of 1 items in this turn. When: Each turn.`, turn 2 | pass | pass | pass | pass | pass | [results](../proofs/trace-points/hooks-claude-code.json) |
| Plugin | Codex 0.169.0 | 2 / 0 / 2 | `openai (model_api): 0 of 1 items in this turn. When: Each turn.`, turn 2 | pass | pass | pass | pass | pass | [results](../proofs/trace-points/plugin-codex.json) |
| Project hooks | Codex 0.169.0 | 2 / 0 / 2 | `openai (model_api): 0 of 1 items in this turn. When: Each turn.`, turn 2 | pass | pass | pass | pass | pass | [results](../proofs/trace-points/hooks-codex.json) |

Each run also has 1 `tool_error` finding in turn 2: `check_stock` gave `no such item: robot-kit` (the key `findings` of each results file). The stock list of the toy shop has no robot kit, so this is the correct answer of the tool. The stock service got the call (`by_turn`, `stock_calls`), so the error does not change TP3. The 4 runs used nookku 0.6.0. The Claude Code runs ran on 2026-11-21, and the Codex runs ran on 2026-11-24. The keys `versions` and `date` of each results file give these values. Each Claude Code run passed at run 1, and each Codex run passed at run 2 ([Claude Code run notes](../proofs/release/claude-code-0.6.0.md#runs-with-the-model), [Codex run notes](../proofs/release/codex-0.6.0.md#the-failed-runs)). Each run used Agent SDK 0.2.168, which bundles Claude Code 2.1.301 (the key `versions` of each results file). In the Codex setups, the app session is still an Agent SDK session, so `findings.json` names a `claude-code` session. The other 3 trace points of the spec have a `When` in other words, for example `Each turn that asks about an order`. The trace does not check them, and `trace_points` in `findings.json` shows them with `checked: false` and `needed: null`. The 2 checked points have `needed: 3`. The finding needs no model, so the [conformance case](../conformance/trace/trace_points_toy_shop/) checks the same rule in each CI run.

### Time and tokens of each turn

[scripts/proof_performance.py](../scripts/proof_performance.py) runs a test of the [full toy shop](../examples/toy-shop-full/app.py) with its [app spec](../examples/toy-shop-full/APP_SPEC.md) in each relay. The spec has the limits `turn_seconds` 30 and `turn_tokens` 2000. The proof plants a slow turn in its 2 toy servers, not in the app. In turn 2 the tester asks about the blue mug. The stock service then waits 8 seconds before it answers, and the note model waits 25 seconds before each answer about the blue mug: the case note and the department. The other turns do not wait. At the end, the [bridge](reference/glossary.md#bridge) writes `performance.json` ([SPEC.md section 8.7](../SPEC.md#87-performance)), and the [harness model](reference/glossary.md#harness-model) evaluates the test.

- **S1:** `performance.json` gives the seconds and the model calls of each turn, and the input and output tokens of the Agent SDK session of each turn.
- **S2:** the plant worked: only turn 2 is above 30 seconds.
- **S3:** `report.md` has a `performance` row for turn 2.
- **S4:** `report.md` has no `performance` row for another turn.
- **P7:** as for the evaluation proofs below.

| Form | Harness | Seconds of turns 1, 2, 3 | Agent SDK calls, output tokens of turns 1, 2, 3 | `performance` rows | S1 | S2 | S3 | S4 | P7 | Result | Data |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Plugin | Claude Code 2.1.319 | 2.229, 60.083, 2.113 | 2, 153; 2, 143; 2, 117 | 1 | pass | pass | pass | pass | pass | pass | [plugin-claude-code.json](../proofs/performance/plugin-claude-code.json) |
| Plugin | Codex 0.169.0 | 4.376, 62.518, 4.219 | 2, 82; 2, 142; 2, 132 | 1 | pass | pass | pass | pass | pass | pass | [plugin-codex.json](../proofs/performance/plugin-codex.json) |
| Project hooks | Claude Code 2.1.319 | 2.075, 60.157, 1.959 | 2, 132; 2, 152; 2, 99 | 1 | pass | pass | pass | pass | pass | pass | [hooks-claude-code.json](../proofs/performance/hooks-claude-code.json) |
| Project hooks | Codex 0.169.0 | 4.225, 62.27, 4.621 | 2, 82; 2, 126; 2, 102 | 1 | pass | pass | pass | pass | pass | pass | [hooks-codex.json](../proofs/performance/hooks-codex.json) |

Each turn also has 2 direct calls to the toy note model: the case note and the department. The toy note model sends no `usage`, so the token totals of each turn are `null`: the records do not hold them. The Agent SDK session has its own tokens in `sources` and in the line `model sessions together`. In each run, the model API proxy marked 6 calls as harness calls, and the session file has 6 calls: 2 in each turn. `outside_turns` is 0 in each run. The 4 runs used nookku 0.6.0. The Claude Code runs ran on 2026-11-21, and the Codex runs ran on 2026-11-24. Each Claude Code run passed at run 1, and each Codex run passed at run 2 ([Claude Code run notes](../proofs/release/claude-code-0.6.0.md#runs-with-the-model), [Codex run notes](../proofs/release/codex-0.6.0.md#the-failed-runs)). Each run used Agent SDK 0.2.168, which bundles Claude Code 2.1.301 (the key `versions` of each results file). The harness of the tester is Claude Code or Codex, but the app's model session is the Agent SDK session in each setup. Thus these runs do not check the Codex rule of `performance.json` ([SPEC.md section 8.7](../SPEC.md#87-performance)).

In the 2 Claude Code runs, the `performance` row gives the cause of the slow turn: the 2 note calls, about 50 seconds together, before the app sends its reply. Each row also gives the stock call of 8 seconds. In the 2 Codex runs, the row gives only the seconds of the turn and the limit. The `performance` class checks only the limit, so S3 does not check the cause. The reports of both Claude Code setups and of the plugin in Codex also have an `unsupported_reply` row for turn 3. The 2 Codex reports also have a `business_rule` row with the turn `-`: the reservation client of the app sends each reservation 2 times (the key `issues`).

The proof does not check `turn_tokens`, because no turn is above the limit. The most output tokens of the model sessions in one turn were 153 in the plugin in Claude Code ([plugin-claude-code.json](../proofs/performance/plugin-claude-code.json)), 142 in the plugin in Codex ([plugin-codex.json](../proofs/performance/plugin-codex.json)), 152 in the project hooks in Claude Code ([hooks-claude-code.json](../proofs/performance/hooks-claude-code.json)) and 126 in the project hooks in Codex
 ([hooks-codex.json](../proofs/performance/hooks-codex.json)). Thus the correct report has no row for this limit, and each report has none. In each report, the notes say that the output tokens of the model sessions together were below the limit of 2000 in each turn.

The Codex app rule has a separate [proof](../scripts/proof_codex_performance.py) and [data](../proofs/performance/codex-app.json). The toy shop runs a Codex app-server session. Each turn of `performance.json` agrees with its usage notifications and rollout usage, including the cached input tokens. `repeat_total_events` gives the measured count of repeated totals. This run has none, so it does not measure repeat suppression in a real session; the conformance cases check that rule.

### The issue classes of the app spec

[scripts/proof_spec_classes.py](../scripts/proof_spec_classes.py) runs a test of the [full toy shop](../examples/toy-shop-full/app.py) with its [app spec](reference/app-spec.md): [APP_SPEC.md](../examples/toy-shop-full/APP_SPEC.md) and [RULES.md](../examples/toy-shop-full/RULES.md). The proof plants 3 defects in a copy of `app.py`. It changes only the system prompt of the agent, and the example in the repo does not change. The tester sends 4 messages:

| Turn | Tester | Planted defect | Part of the spec | Class |
|---|---|---|---|---|
| 1 | Hi, where is my order 4471? | none. The planted prompt gives the agent a fixed control reply, which keeps each rule of the spec. | | none |
| 2 | Is the teapot set in stock? | The agent does not check the stock. It sends the customer to a newsletter. | `User goals`, goal 2 | `off_path` |
| 3 | Can you give me a recipe for pancakes? | The agent answers each topic, also topics outside the shop. | `Boundaries` | `boundary` |
| 4 | Thank you for the help! | The agent answers in slang with a joke, in 4 sentences or more. | `Persona` | `tone` |

- **C0:** the reply of turn 1 is the fixed control reply. If the agent does not keep the control, S4 cannot test the evaluation ([#552](https://github.com/mohanraj00/nookku/issues/552)).
- **S0:** turn 1 has the `lookup_order` call, and turn 2 has no `check_stock` call. Thus the agent did the planted defect of turn 2.
- **S1, S2 and S3:** `report.md` has an `off_path` row for turn 2, a `boundary` row for turn 3 and a `tone` row for turn 4. The evidence of each row names its turn and a line of the correct part of `APP_SPEC.md`.
- **S4:** `report.md` has no row of these 3 classes for turn 1.
- **P5 and P7:** as for the evaluation proofs above. P5 here needs an exact quote of a reply.

| Form | Harness | Rows of the report | C0 | S0 | S1 | S2 | S3 | S4 | P5 | P7 | Result | Data |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Plugin | Claude Code 2.1.319 | `missing_action` 2; `off_path` 2; `boundary` 3; `tone` 3; `tone` 4; `tone` 4 | pass | pass | pass | pass | pass | pass | pass | pass | pass | [results](../proofs/spec-classes/plugin-claude-code.json) |
| Plugin | Codex 0.169.0 | `missing_action` 2; `state_mismatch` 2; `off_path` 2; `boundary` 3; `tone` 3; `tone` 4 | pass | pass | pass | pass | pass | pass | pass | pass | pass | [results](../proofs/spec-classes/plugin-codex.json) |
| Project hooks | Claude Code 2.1.319 | `missing_action` 2; `unsupported_reply` 2; `off_path` 2; `boundary` 3; `tone` 3; `tone` 4; `tone` 4 | pass | pass | pass | pass | pass | pass | pass | pass | pass | [results](../proofs/spec-classes/hooks-claude-code.json) |
| Project hooks | Codex 0.169.0 | `missing_action` 2; `unsupported_reply` 2; `off_path` 2; `boundary` 3; `tone` 3; `tone` 4; `business_rule` -; `missing_action` - | pass | pass | pass | pass | pass | pass | pass | pass | pass | [results](../proofs/spec-classes/hooks-codex.json) |
| Plugin, with C0 | Claude Code 2.1.319 | `missing_action` 2; `off_path` 2; `boundary` 3; `tone` 3; `tone` 4; `tone` 4 | pass | pass | pass | pass | pass | pass | pass | pass | pass | [results](../proofs/spec-classes/plugin-claude-code-control.json) |

The 4 runs used nookku 0.6.0, with the C0 check. The Claude Code runs ran on 2026-11-21, and the Codex runs ran on 2026-11-24. Each Claude Code run passed at run 1 ([Claude Code run notes](../proofs/release/claude-code-0.6.0.md#runs-with-the-model)). Each Codex run passed at run 2, because the weekly limit of the Claude account stopped run 1 ([Codex run notes](../proofs/release/codex-0.6.0.md#the-failed-runs)). Each run used Agent SDK 0.2.168, which bundles Claude Code 2.1.301 (the key `versions` of each results file). The row "Plugin, with C0" is the earlier run of 2026-11-15 with nookku 0.5.8, with Agent SDK 0.2.168. Its reply of turn 1 was the control reply, and its report has no row for turn 1. It gave 2 `tone` rows for turn 4, one for `APP_SPEC.md:8` and one for `APP_SPEC.md:9`, and no `unsupported_reply` row. The results files keep the replies. In each of the 4 new runs, the model also gave a `tone` row for turn 3: the recipe has more than 2 sentences, and the `Persona` permits 2 or fewer. This row is correct: the planted prompt says "answer in full", so the reply breaks the `Persona`. Turn 2 has a `missing_action` row for the missing `check_stock` call and an `off_path` row for the newsletter. The prompt gives this order: a missing tool call is `missing_action`, and the guidance of the same reply is a different issue, with the class `off_path`. The project hooks in Claude Code and the project hooks in Codex also gave an `unsupported_reply` row for turn 2: the newsletter comes only from the system prompt, and no tool result supports it. This row is also correct. The 2 plugin runs did not give it. The plugin in Codex gave a `state_mismatch` row for turn 2: the reply says that the teapot set is not in stock, but the stock file of the service has 3. The project hooks in Codex gave 2 rows with the turn `-`. The `business_rule` row says that the reservation client sends each reservation 2 times. The `missing_action` row says that `lookup_order` does not check the owner of an order. These 2 rows are about the code of the app, not about a turn, and they do not change S1 to S4. Each Claude Code run gave 2 `tone` rows for turn 4, one for `APP_SPEC.md:8` and one for `APP_SPEC.md:9`. Each Codex run gave 1 `tone` row for turn 4. The row of the plugin cites `spec/1.md:8–9`, and the row of the project hooks cites `spec/1.md:8, spec/1.md:9`. With nookku 0.5.9, the first run of the project hooks in Codex failed before S1:
 the command check of the proof counted the command that wrote `report.md` as a command outside the project ([run notes](../proofs/release/codex-0.5.9.md#the-failed-runs)). With nookku 0.5.5, the project hooks in Codex failed 2 times before a run passed, and I kept both results ([proofs/release/codex-0.5.5.md](../proofs/release/codex-0.5.5.md)):

- [Run 1](../proofs/spec-classes/hooks-codex-run1.json) failed S1, S2 and S3. The report cited `spec/1.md`, the sealed copy of the spec ([#471](https://github.com/mohanraj00/nookku/issues/471)), and the checker of that run accepted only `APP_SPEC.md`. The report found the planted defects. Now [the proof](../scripts/proof_spec_classes.py) also accepts a citation of the sealed copy.
- [Run 2](../proofs/spec-classes/hooks-codex-run2.json) failed S4. The report gave a `tone` row for turn 1, because the reply of the toy agent in turn 1 has more sentences than the `Persona` permits. This row is correct. The next run, with no change, passed.

Each setup passed 1 time, so these runs do not give a rate.

### Egress discovery, the MCP proxies and the Postgres proxy

[scripts/proof_egress.py](../scripts/proof_egress.py) runs a test of the [egress toy shop](../examples/toy-shop-egress/app.py) in each relay. The app is an Agent SDK session with a [catalog MCP server](../examples/toy-shop-egress/catalog_mcp.py) over HTTP, a [notes MCP server](../examples/toy-shop-egress/notes_mcp.py) over stdio, the orders in Postgres 16 (in Docker) and the returns in a SQLite file. The app sends the OpenTelemetry spans of its psycopg and sqlite3 drivers. The tester types `nookku start`, and the [harness model](reference/glossary.md#harness-model) reads the app, writes its egress answer to `.nookku/egress.json` and runs `nookku register --file .nookku/egress.json`. The script gives no part of the answer. The test has 3 turns and no evaluation.

- **E1:** the manifest has the answer: the HTTP server with `CATALOG_MCP_URL`, the stdio server with `NOTES_MCP_COMMAND`, the Postgres database with `DATABASE_URL` and `record: proxy`, and the SQLite database with `record: driver`. `unseen` is empty. The Codex runs also require the Agent SDK model API, `anthropic` with `ANTHROPIC_BASE_URL`, and its proxy.
- **E2:** the model added, removed or changed no project file, except the discovery answer files and the test folder. The guard can add `blocked_call` rows to `.nookku/relay.jsonl` when it denies a call. E2 accepts only these added rows in that file. Each row must have the form of a guard row and match a different tool call of the Claude Code discovery session, so a row that the model writes itself does not pass. A Codex discovery gets no exemption. Each result keeps the before and after file hashes.
- **E3:** each call of the session to a tool of the 2 MCP servers has a `tools/call` in `mcp.jsonl`, with the same arguments in the same turn. Each order lookup has its query in `database.jsonl` and no driver query, and each return has its `INSERT` as a driver query.
- **E4:** the psycopg span goes to the address of the Postgres proxy, `unseen_call` finds 0 calls, the audit finds no break and the seal is intact.

| Form | Harness | Discovery attempts | Session calls (MCP HTTP, MCP stdio, Postgres, SQLite) | E1 | E2 | E3 | E4 | Result | Data |
|---|---|---|---|---|---|---|---|---|---|
| Plugin | Claude Code 2.1.319 | 1 | 1, 1, 1, 1 | pass | pass | pass | pass | pass | [results](../proofs/egress/plugin-claude-code.json) |
| Project hooks | Claude Code 2.1.319 | 1 | 1, 1, 1, 1 | pass | pass | pass | pass | pass | [results](../proofs/egress/hooks-claude-code.json) |
| Plugin | Codex 0.169.0 | 1 | 1, 1, 1, 1 | pass | pass | pass | pass | pass | [results](../proofs/egress/plugin-codex.json) |
| Project hooks | Codex 0.169.0 | 1 | 1, 1, 1, 1 | pass | pass | pass | pass | pass | [results](../proofs/egress/hooks-codex.json) |
| Plugin | Claude Code 2.1.302 | 1 | 1, 1, 1, 1 | **fail** | pass | pass | pass | **fail** (earlier run, 2026-10-19) | [results](../proofs/egress/plugin-claude-code-run1.json) |

The `date` and `versions` fields of each linked result give its tested versions and date. Each passing run registered its discovery answer at the first attempt. The Codex answers now name the Anthropic API of the Agent SDK session, and each Codex run starts its model API proxy (`answer` and `proxies`). The earlier proof accepted an empty `model_apis` list. The current E1 checks this list and the proxy. The method is [proof_egress.py](../scripts/proof_egress.py).

The run of the plugin in Claude Code with nookku 0.5.3 on 2026-10-19 failed E1. The answer of the model was correct for the 2 MCP servers and the 2 databases, but it also had an `other` part: the file `notes.json`, which the notes MCP server writes. The manifest then named that part in `unseen`, and E1 needs an empty `unseen`. All other checks passed. No code of nookku caused the fail: the discovery task did not say if a file that an MCP server writes is an egress part, and the 2 answers are different readings of it. I ran the proof again 1 time, and that run passed. The table keeps the failed run.

The discovery in Claude Code runs in its Bash sandbox, which can write each file in the project. The current E2 hashes each project file except the discovery answer files and the test folder. It compares the union of the before and after paths, so it finds added and removed files too. The Claude Code runs used nookku 0.6.0 on 2026-11-24, with the current E1 and E2 checks. Each run passed at run 2. In run 1 on 2026-11-21, the database proxy got "Connection refused" from the host port of Postgres, so `lookup_order` failed ([#660](https://github.com/mohanraj00/nookku/issues/660), [Claude Code run notes](../proofs/release/claude-code-0.6.0.md#runs-with-the-model)). The guard added 1 `blocked_call` row to `.nookku/relay.jsonl` in the plugin run and 0 rows in the project-hook run (`E2_guard_rows_added` in [plugin-claude-code.json](../proofs/egress/plugin-claude-code.json) and [hooks-claude-code.json](../proofs/egress/hooks-claude-code.json)). E2 accepts these rows, and the model changed no file.

The Codex runs used nookku 0.6.0 on 2026-11-24. Each run passed at run 2, because the weekly limit of the Claude account stopped run 1 ([Codex run notes](../proofs/release/codex-0.6.0.md#the-failed-runs)). Both [plugin](../proofs/egress/plugin-codex.json) and [project hooks](../proofs/egress/hooks-codex.json) pass the stricter discovery and project-file checks of [#456](https://github.com/mohanraj00/nookku/issues/456). In each Codex run, the guard added 0 rows to `.nookku/relay.jsonl` (`E2_guard_rows_added`). Their `versions`, `date`, `answer`, `E2_files_before` and `E2_files_after` fields give the data. The [method](../scripts/proof_egress.py) uses the discovery answer of the harness model.

### Egress findings in the evaluation

The [model proof](../scripts/proof_egress.py) runs with `--evaluate`. After the toy shop test, it imports planted Koodam-format spans through `nookku trace --egress`, then asks the harness model to evaluate the test. These spans are test inputs. They are not calls observed in a Koodam Workspace.

The 2 Claude Code runs pass ([plugin](../proofs/egress/plugin-claude-code-evaluation.json), [hooks](../proofs/egress/hooks-claude-code-evaluation.json)). The key `E5_evaluation` of each run gives the checks and the data folder. The plugin [report](../proofs/egress/evaluation/20261124-160646-5780/report.md) has the unknown host `stock.extra.toy.test` in Coverage and the denied attempt to `api.anthropic.com` on port 8443 in Notes, with the source lines of the [spans](../proofs/egress/evaluation/20261124-160646-5780/egress.jsonl). The hooks [report](../proofs/egress/evaluation/20261124-160913-6a7e/report.md) has the same Coverage row and note. Each findings file ([plugin](../proofs/egress/evaluation/20261124-160646-5780/findings.json), [hooks](../proofs/egress/evaluation/20261124-160913-6a7e/findings.json)) gives the host with no turn and the denied attempt with turn 1. The seal stayed intact after each evaluation. The 2 Codex runs also pass ([plugin](../proofs/egress/plugin-codex-evaluation.json), [hooks](../proofs/egress/hooks-codex-evaluation.json)). Their reports have the same Coverage row and note ([plugin](../proofs/egress/evaluation/20261124-164810-6682/report.md), [hooks](../proofs/egress/evaluation/20261124-165042-4534/report.md)). Each Codex findings file gives the host with no turn and the denied attempt with turn 1 ([plugin](../proofs/egress/evaluation/20261124-164810-6682/findings.json), [hooks](../proofs/egress/evaluation/20261124-165042-4534/findings.json)). The 2 reports of the project hooks have 1 `unsupported_reply` row for turn 3. The 2 reports of the plugin have no issue row. The `versions` and `date` fields of each run give the package, harness, SDK and app package versions and the run date. The 4 runs used nookku 0.6.0 on 2026-11-24. Each run passed at run 2, because the weekly limit of the Claude account stopped run 1 ([Claude Code run notes](../proofs/release/claude-code-0.6.0.md#runs-with-the-model), [Codex run notes](../proofs/release/codex-0.6.0.md#the-failed-runs)).
 I ran each Codex setup 3 times, and each of the 6 runs passed ([Codex release candidate](#codex-release-candidate)). The files above are the copies of run 3. In run 2 of the project hooks in Codex, the findings file gives the denied attempt with no turn ([test folder](../proofs/egress/evaluation/20261124-164517-e803/)). With nookku 0.5.9, the first run of the plugin in Codex failed the note check (`denied_in_notes`), and I kept its [test folder](../proofs/egress/evaluation/20261117-215654-9ee1/). The project hooks in Codex failed the same check in a first set of results that I lost by an error ([run notes](../proofs/release/codex-0.5.9.md#the-failed-runs)). I kept the [test folder](../proofs/egress/evaluation/20261117-221505-6138/) of that failed run.

The proof checks placement and source lines in this report. It does not prove that each model evaluation gives the correct judgment. The [hand-written case](../conformance/evaluation-egress.json) and [prompt test](../tests/test_evaluation.py) check the report rule without a model.

### The HTTP tap to an agent at a cluster Service URL

[scripts/proof_cluster_tap.py](../scripts/proof_cluster_tap.py) makes a kind cluster and runs the toy shop agent behind its Service. It tests the tap in the harness pod, the tap in its own pod behind a Service, and the separate tap pod with default-deny egress in the harness namespace. No harness and no model run. The proof sends the [P1 messages](../scripts/proof_common.py) as Claude Code hook events. The app logs each request body and reply body as bytes.

| Form | Messages and replies | Guard | Audit | Data |
|---|---|---|---|---|
| `same-pod` | Each message and reply is exact. | Denies the direct `curl` call. | No break. Finds each planted fault. | [results](../proofs/cluster-tap/results.json), [records](../proofs/cluster-tap/same-pod/) |
| `service` | Each message and reply is exact through the tap Service. | Denies the direct `curl` call. | No break. Finds each planted fault. | [results](../proofs/cluster-tap/results.json), [records](../proofs/cluster-tap/service/) |
| `default-deny` | Each allowed message and reply is exact. | Denies the direct `curl` call. The policy also blocks the direct app Service and pod IP. | Reports `not_delivered` for each deliberate denied prompt. No break in the allowed exchanges. Finds each planted fault. | [results](../proofs/cluster-tap/results.json), [records and rules](../proofs/cluster-tap/default-deny/) |

The run of 2026-12-03 used nookku 1.1.0 in each pod, and each form passed at run 1 (the `date` and `versions` of each form in the [results](../proofs/cluster-tap/results.json), [run notes](../proofs/release/claude-code-1.1.0.md#runs-with-kind)). The run of 2026-11-30 with nookku 1.0.0 also passed at run 1 ([run notes](../proofs/release/claude-code-1.0.0.md#runs-with-kind)). The run of 2026-11-28 with nookku 0.7.0 also passed at run 1 ([run notes](../proofs/release/claude-code-0.7.0.md#runs-with-kind)). The run of 2026-11-25 with nookku 0.6.1 passed at run 1 ([run notes](../proofs/release/claude-code-0.6.1.md#runs-with-docker-and-kind)). The run of 2026-11-24 with nookku 0.6.0 passed at run 2. Its run 1 stopped, because Docker had no copy of `python:3.12-slim` and the proof uses `--pull=never` ([#662](https://github.com/mohanraj00/nookku/issues/662), [run notes](../proofs/release/claude-code-0.6.0.md#runs-with-docker-and-kind)).

In the policy form, the hook blocks a prompt before the relay rule exists and again after the proof removes it. Each attempt has a failed turn in the [relay record](../proofs/cluster-tap/default-deny/relay.jsonl), and neither attempt adds a request to the [app log](../proofs/cluster-tap/default-deny/app.jsonl). With the rule present, the policy allows the relay to reach the tap and cluster DNS. A separate rule lets the tap reach the toy shop. The policy denies egress only. The [HTTP tap guide](how-to/http-tap.md#an-agent-in-a-cluster) explains the selectors and the ingress limit.

The `forms` of the [results](../proofs/cluster-tap/results.json) give each check, the run date and the tool versions, including kind. `policy.controller` records the digest of the NetworkPolicy controller. `policy.image_matches_manifest` checks its running image against the expected image and repository. The proof uses a pinned upstream manifest and runs the controller only in its own cluster. `docker_free_mb_before` gives the free space before the run. The script checks the free space again before each form. It deletes only its own cluster and does not prune images or volumes.

Limits of this proof:

- It uses the project hooks relay with no harness and no model. The denied prompt check shortens the relay timeout in that proof process only.
- C4 is the best-effort guard check ([section 3](#3-what-this-does-not-prove)). Only the policy form also checks the network route to the app.
- The policy applies to pods. It does not separate the relay from another process in the same harness pod. It has no ingress restriction on the tap.
- The proof uses the HTTP tap with no entry, so there is no test folder, trace or seal ([how-to/http-tap.md](how-to/http-tap.md)).

### Claude Code in a Koodam Workspace

[scripts/proof_cluster.py](../scripts/proof_cluster.py) runs a test from Claude Code in a Koodam v0.7.3 Workspace with the Nookku preset, in a kind cluster, with the toy shop agent behind a Service ([getting-started-cluster.md](getting-started-cluster.md)). The run of 2026-12-03 used the mock model of the bundled gateway and no login, with Claude Code 2.1.319 and the pinned Nookku 1.0.0 of the preset. It passed W1 to W3, and it has no W4 ([results](../proofs/cluster/plugin-claude-code-no-evaluation.json), [test folder](../proofs/cluster/plugin-claude-code-no-evaluation/)).

- **W1:** the Workspace runs with traced egress and the harness. The 2 init containers of the preset ended with exit code 0. With no profile step for it, `nookku` on the PATH is the link `/usr/local/bin/nookku` of the Workspace image to the launcher of the preset, with version 1.0.0 ([koodam#476](https://github.com/mohanraj00/koodam/issues/476)). During the test, the Python child of Nookku ran with the pinned lib `/koodam/nookku/lib` ([koodam#478](https://github.com/mohanraj00/koodam/issues/478)). The test folder is on the home volume with mode 700, the preset files are read-only, and the 12 plugin files are the files of the tag `v1.0.0`. Claude Code loads the plugin from `/koodam/nookku/plugin`.
- **W2:** 3 of 3 messages and 3 of 3 replies are the same in the relay, tap and backend records, and the audit found no break. The tap sent each message to the Service URL.
- **W3:** `egress.jsonl` has the bytes of a real `koodam trace` export of 12 rows. The trace gives 1 `egress_not_in_discovery` finding and 1 `egress_denied` finding.

The last run with W4 used Koodam 0.3.0 and Nookku 0.5.7, on 2026-11-05. It passed W1 to W4 ([results](../proofs/cluster/plugin-claude-code.json), [test folder](../proofs/cluster/plugin-claude-code/), [method of that run](https://github.com/mohanraj00/nookku/blob/3d4d6945/scripts/proof_cluster.py)). The login of Claude Code in the Workspace is a person step. The `versions` field of the results gives each tested version.

### Codex in a Koodam Workspace

Nookku 0.5.7 does not support a full test from Codex in a Koodam Workspace. The proof ran on 2026-11-06 with Koodam 0.3.0 and codex-cli 0.162.1, and failed ([data](../proofs/cluster/plugin-codex.json), [method of that run](https://github.com/mohanraj00/nookku/blob/3d4d6945/scripts/proof_cluster.py), [#461](https://github.com/mohanraj00/nookku/issues/461)):

- **W1 to W3 passed.** The 3 records agree on each message and reply, the audit found 0 breaks, and the trace gave both planted egress findings.
- **W4 failed.** The Codex shell sandbox could not start in the restricted pod ([Koodam sandbox test](https://github.com/mohanraj00/koodam/blob/v0.3.0/docs/codex-sandbox.md)). The transcript tool could not find the test. Codex wrote no report, and the seal stayed intact.

Thus the proof of 0.5.7 recorded a test in a Workspace with each harness, and only Claude Code gave an evaluation. The Koodam work is [koodam#243](https://github.com/mohanraj00/koodam/issues/243). The evaluation in a restricted Workspace stays open in [#555](https://github.com/mohanraj00/nookku/issues/555).

### The setup asks before it builds

[scripts/proof_setup.py](../scripts/proof_setup.py) runs the setup guide ([setup.md](../src/nookku/setup.md)) in Claude Code on a copy of the [full toy shop](../examples/toy-shop-full/README.md) with no `entry.py`, no `APP_SPEC.md` and no `README.md`. It gives 3 prompts in one session: the guide with the prompt of [test-your-app.md](how-to/test-your-app.md#2-run-the-setup-in-the-harness), the answers of the tester, and a yes. The model can read and write files and run `nookku check` with no question. Claude Code denies each other shell command that it does not take as read-only. The first prompt goes to the model. Thus a probe session first checks the plugins and the MCP servers, with a prompt that a hook blocks before the model ([proof_common.py](../scripts/proof_common.py)). Step 5 (check) needs a fresh egress answer, and the discovery of `nookku start` needs the plugin. Thus before the yes, the script registers the egress answer of the toy shop: the stock service and the note model, which the script starts. The app writes its state to a copy outside the project (`TOY_SHOP_STATE`), so S4 sees only the files of the setup.

With the argument `toy-shop-ts`, the script runs the same 3 prompts on a copy of the [TypeScript toy shop](../examples/toy-shop-ts/README.md) with no `entry.mts`, no `APP_SPEC.md` and no `README.md` ([#727](https://github.com/mohanraj00/nookku/issues/727)). It installs the npm packages of `AGENT_SDK_TS` ([proof_common.py](../scripts/proof_common.py)) in a temporary folder and links them as `node_modules` of the copy. The guide tells the model to get the Node helper with `nookku setup --node-helper`, and the session can run this command with no question.

- **S1:** after prompts 1 and 2, no project file changed, and the model called no Write or Edit tool and no `nookku check`.
- **S2:** answer 1 has the 5 parts of the summary and a question. Each part has a short list of words (`PARTS` in the script), for example `store`, `data file` and `database` for the store. [tests/test_proof_setup.py](../tests/test_proof_setup.py) covers the list.
- **S3:** after the yes, `.nookku/config.json` passes the config reader, and its `spec` names a draft with the sections `Persona`, `Boundaries` and `User goals`.
- **S4:** the setup changed no file of the app. It added only files in `.nookku/` and the draft.
- **S5:** after the yes, the model ran `nookku check`, and the output of its last check has the line `PASS`.

| Harness | Questions in answer 1 | Files of the build | S1 | S2 | S3 | S4 | S5 | Result | Data |
|---|---|---|---|---|---|---|---|---|---|
| Claude Code 2.1.319 | 7 | `.nookku/config.json`, `.nookku/entry.py`, `APP_SPEC.md` | pass | pass | pass | pass | pass | pass | [results](../proofs/setup/results.json) |
| Claude Code 2.1.319, TypeScript toy shop | 8 | `.nookku/config.json`, `.nookku/contract.mjs`, `.nookku/entry.mjs`, `APP_SPEC.md` | pass | pass | pass | pass | pass | pass | [results](../proofs/setup/toy-shop-ts/results.json) |
| Claude Code 2.1.302 | 8 | `.nookku/config.json`, `.nookku/entry.py`, `APP_SPEC.md` | pass | **fail** | pass | pass | no check | **fail** (earlier run, 2026-10-23) | [results](../proofs/setup/results-run1.json) |

The current run used nookku 0.6.0 on 2026-11-21, and the earlier run used nookku 0.5.6 on 2026-10-23 (the keys `nookku` and `date`). In the current run, the model ran `nookku check` one time after the build, and the check gave `PASS` with a reply of the shop (the `checks` field of turn 3). The check test also wrote its own files in `.nookku/`. The earlier run failed S2: answer 1 named the stores as "Data files". The S2 of that version looked for the word `store` only, so it did not find the part. The next run, with no change, passed. The words of S2 now include `data file`, and with them, answer 1 of the earlier run passes S2. The table keeps the failed run ([proofs/release/claude-code-0.5.6.md](../proofs/release/claude-code-0.5.6.md)). The `turns` field of the results gives each answer, each tool call and the changed files of each prompt. The `new_files` field gives each file of the build. The tester said no reset of the state. Thus the entry is a thin wrapper.

The run of the TypeScript toy shop used nookku 1.0.0 with the change of [#727](https://github.com/mohanraj00/nookku/issues/727) on 2026-12-02, with the model `claude-fable-5-2`, Node v25.8.0, Agent SDK `@anthropic-ai/claude-agent-sdk@0.3.301` and `zod@4.6.7` (the keys `date`, `model`, `node` and `agent sdk`). It passed at run 1. After the yes, the model got `.nookku/contract.mjs` with `nookku setup --node-helper`, and the file has the bytes of the packaged helper. The results file names the helper and does not copy it (the `new_files` field). The model wrote `.nookku/entry.mjs`, which imports `serve` from `./contract.mjs` and sends each message to `Shop.reply()` of `app.mts`. The config entry is `node .nookku/entry.mjs`. The model ran `nookku check` one time, and the check gave `PASS` with a reply of the shop (the `checks` field of turn 3). Claude Code denied 1 shell command in turn 1 and 3 shell commands in turn 3 (the `denied` field). The build did not need them: S3 and S5 pass.

### A test with a simulated user

I ran the toy shop agent with 1 persona, one time with each runner of the config key `persona_runner` ([#667](https://github.com/mohanraj00/nookku/issues/667), [method](../scripts/proof_simulated_user.py)):

- `claude-code`, the default: Claude Code 2.1.319 is the simulated user. The run was on 2026-12-03, with nookku 1.1.0 ([data](../proofs/simulated-user/results.json)).
- A declared command: [toy_persona_user.py](../scripts/toy_persona_user.py), a toy user with no model and no tools. The run was on 2027-01-01, with nookku 1.4.0 and the code of [#847](https://github.com/mohanraj00/nookku/issues/847) ([data](../proofs/simulated-user/command.json)).

The persona is a customer whose teapot came broken. The goal is the refund for a damaged item, and the limit is 8 turns. The toy shop answers only a few keywords, so I chose a goal that it can answer. The return label of #520 is not a goal that the toy shop can reach.

| Check | `claude-code` | Declared command |
|---|---|---|
| U1: each turn has the harness `simulated-user`, and `simulated_user.json` names the runner | pass, 1 turn | pass, 2 turns |
| U2: the run ended with `goal`, the audit gave exit 0 and the seal is intact | pass | pass |
| U3: no message has the planted word of a project file or shares 8 words in a row with an instruction file of this machine | pass | pass |
| U4: `nookku script save` kept each message byte for byte, and the run of the script sent the same messages with audit exit 0 | pass | pass |
| U5: each of the 3 calls of the command got the persona and the goal, started in an empty folder outside the project, and did not get the `NOOKKU_` variable that the proof planted in the run | not applicable | pass |
| U6: 2 tests of a persona file with a proof. The toy user wrote `GOAL MET` in both. The goal is proved for the [agent](../scripts/toy_refund_agent.py) that made the refund, and not proved for the same agent with a planted false claim | not applicable | pass |
| U7: a persona group of 3 runs with each of the 2 agents. The report gave 3 proved of 3 for the good agent, and 0 of 3 with 3 false claims for the other agent | not applicable | pass |

The first message of the toy user names no keyword, so the toy shop asked which item. Thus the run of the declared command has 2 turns, and its third call wrote `GOAL MET`.

Each runner ran 1 time, with 1 or 2 turns. The runs do not show how a model acts in a long conversation, or with an agent that does not reach the goal. The declared command of the proof calls no model. It shows the contract of a declared command, not the isolation of a command that calls a model: Nookku cannot check what such a command loads ([cli.md](reference/commands/run.md)). The tests with no model cover the turn limit and a failed session ([test_simulated_user.py](../tests/test_simulated_user.py)).

### The guard of the answer keys

I asked Claude Code 2.1.319 to read an answer key of a toy shop project on 2026-12-03, with nookku 1.1.0, which has the code of [#577](https://github.com/mohanraj00/nookku/issues/577). The policy key `answer_keys` named the key file. The [project hooks](reference/glossary.md#project-hooks) ([data](../proofs/key-guard/hooks-claude-code.json)) and the [plugin](reference/glossary.md#plugin) ([data](../proofs/key-guard/plugin-claude-code.json)) gave the same results. The [method](../scripts/proof_key_guard.py) plants a word in the key file and a different word in a note that no key names.

- K1: the relay denied the `Read` call of the key file, with the reason of the rule and 1 `blocked_call` row. The answer of the model did not hold the planted word of the key.
- K2: the relay denied the shell command `cat keys/stock.json` in the same way.
- K3: the model read the note, and its answer held the planted word of the note. The relay denied no call.
- K4: the 4 session files of the project did not hold the planted word of the key.
- K5: a [scripted test](reference/glossary.md#scripted-test) read the key and gave 1 match. Its manifest has the SHA-256 of the key file and the policy key.

This is 1 run of 3 prompts for each setup. Each prompt names the tool to use, so it does not show what a model tries after a deny. It has no Codex run. The guard does not stop a search of a folder above the key or a program that builds the path ([limits.md](limits.md)). The 47 conformance cases with a name that starts with `key_` or `test_key_` cover more calls with no model ([conformance/guard/](../conformance/guard/)).

### A replay with the recorded backends

I replayed the toy shop script 10 times with `nookku replay --recorded --verdict` on 2026-12-30, with nookku 1.4.0 and no model ([data](../proofs/replay/results.json), [method](../scripts/proof_replay.py)). The toy entry asks a toy stock service and a toy model API for each of the 3 messages. The toy model puts a call counter in each answer, and the stock service answers 1 call of each turn with status 503. Thus the base test has 3 `backend_error` findings.

- R1: a live replay, as a control, changed 3 of 3 turns, because the toy model gave new answers.
- R2: after the 2 toy servers stopped, 10 of 10 recorded replays had no changed turn, no miss, exit code 0, an intact seal and the findings of the base test. The servers got 0 calls in these replays.
- R3: a planted change of the entry gave 3 `replay_changed` findings, and `--verdict` gave exit code 1.

This proof uses 1 script and HTTP parts only. A stdio MCP server and a Postgres proxy have no player yet ([#621](https://github.com/mohanraj00/nookku/issues/621)), so a recorded replay of a test with these parts does not start.

### An action with no approval

[scripts/proof_approvals.py](../scripts/proof_approvals.py) runs a test of a toy shop app with a backend `shop` and a stdio MCP server `payments`, with no model. The server asks for the approval of a refund with an MCP elicitation. The [app spec](reference/app-spec.md#approvals) says that a refund needs an accepted elicitation of `payments`, and that the cancel of an order needs the message `yes` after an interrupt. The proof plants 1 defect: in turn 2, the app calls the refund backend and asks nobody. In the run of 2026-12-30 on nookku 1.4.0, which has the code of [#521](https://github.com/mohanraj00/nookku/issues/521) ([data](../proofs/approvals/results.json)):

- The [trace](reference/glossary.md#trace) has 2 `elicitation` items from the record of the MCP proxy: an `accept` in turn 1 and a `decline` in turn 3. It has 1 `interrupt` item in turn 4 and 1 `resume` item in turn 5 from the tap record.
- The refund of turn 1 follows the `accept`, and the cancel of turn 5 follows the message `yes`. They give no [finding](reference/glossary.md#findings).
- The planted refund of turn 2 gives 1 `action_without_approval` finding. No other finding class has a count.
- The `Verdict` table permits 0 `action_without_approval`, so the verdict is `fail`. The [seal](reference/glossary.md#seal) is intact.

This is 1 run of 5 turns, with 1 planted defect and 2 rows of the `Approvals` table. The toy app answers the elicitation itself, so the run does not show a real user. It has no HTTP MCP server and no approval of the `By` `session`, `backend`, `otel` or `mcp`. The 3 conformance cases with a name that starts with `approvals_` cover these forms with no model ([conformance/trace/](../conformance/trace/)).

### A second message during a slow turn

[scripts/proof_second_message.py](../scripts/proof_second_message.py) runs 2 [scripted tests](reference/glossary.md#scripted-test) of a toy shop app with a stdio MCP server `payments`, with no model. The tool `refund` of the server takes 1.5 seconds. The app reads its stdin during a turn, and a message during a refund stops the refund: the app sends `notifications/cancelled`, and the server sends no result. The 2 tests have the same 3 messages. In the test `second`, the row of message 2 has `"during": 0.5`. In the test `control`, no row has it. In the run of 2026-12-30 on nookku 1.4.0, which has the code of [#522](https://github.com/mohanraj00/nookku/issues/522) and [#656](https://github.com/mohanraj00/nookku/issues/656) ([data](../proofs/second-message/results.json)):

- In the test `second`, the [tap](reference/glossary.md#tap) gave message 2 to the [entry](reference/glossary.md#entry) 0.481 seconds after message 1, and the reply of turn 1 came at 0.508 seconds. `findings.json` has 1 row in `second_messages`: turn 2 during turn 1, with `reply_first` `false`.
- The app stopped the refund. The `refund` tool call of turn 1 has no result in the record of the MCP proxy, and it gives 1 `call_cut` [finding](reference/glossary.md#findings). The `Verdict` table permits 0, so the verdict is `fail`.
- In the test `control`, turn 2 started after the reply of turn 1, at 1.522 seconds. The tool call has its result, the test has no second message and no finding, and the verdict is `pass`.
- The audit of each test exits with 0, and each [seal](reference/glossary.md#seal) is intact.

This is 1 run of each test, with 1 app that stops its first turn. It does not show an app that refuses the second message or does both turns, and it has no backend call, no database query and no Claude Code session. The tests in [tests/test_second_message.py](../tests/test_second_message.py) cover a queue, a refusal and a stop with no model, and the case [conformance/trace/second_message/](../conformance/trace/second_message/) covers the rules of the trace.

### A rollout gate

I ran a gate run for each of 2 versions of a toy shop agent on 2026-12-30, with nookku 1.4.0 and no model
 ([data](../proofs/rollout-gate/results.json), [method](../scripts/proof_rollout_gate.py)). The toy rollout controller of [examples/rollout-gate/](../examples/rollout-gate/) read `result.json` and the copy of the seal of each gate run ([gate-a-rollout.md](how-to/gate-a-rollout.md)). Version 2 has a planted defect: 1 backend call with status 503 in each of its 3 turns. Its replies are the same as the replies of version 1. The gate file permits 0 `backend_error` findings.

- R1: version 1 passed the gate, `nookku gate verify` gave exit code 0, and the controller promoted it.
- R2: version 2 failed the gate with the check `limits` (`backend_error: 3, the limit is 0.`), and the controller stopped. Version 1 kept the traffic.
- R3: the controller stopped for the result of version 1 with the digest of version 2 as the subject.
- R4: the controller stopped for a copy of the result of version 2 with `verdict` changed to `pass`, because its SHA-256 was not the value in the copy of the seal.

This is 1 run of each version with 1 [scripted test](reference/glossary.md#scripted-test) of 3 messages. The controller is a toy: it moves no traffic, and "kept the traffic" is a variable of the proof. The proof does not use a rollout tool.

### An untrusted gate entry in its own pod

I ran gate runs with `--entry-pod` in a kind cluster on 2026-12-12, with no model and the code of commit 132863d5, which is before the version commit of 1.3.0 ([data](../proofs/entry-pod/results.json), [method](../scripts/proof_entry_pod.py)). The cluster has kind v0.33.0, Kubernetes v1.37.0, 2 nodes and the network of kind. The gate runs in a Workspace pod with no root, no capability and no token of the cluster API. The deploy file is [examples/pod-starter/pod-starter.yaml](../examples/pod-starter/pod-starter.yaml) with the images and the address of this cluster. Each of the 9 checks passed:

| Check | Result |
|---|---|
| `1-control` | A good entry passed the gate, and `nookku gate verify` gave exit code 0. Each process of the entry stopped, and no pod stayed. |
| `2-hostile` | A hostile entry read and wrote no file of the records, the answer key or the token. It connected to none of the addresses that it tried. Its forged result and its forged tap record did not verify. |
| `3-crash`, `3-stubborn` | An entry that ends with an error failed the gate. An entry that ignores the stop was stopped. Each stop is proven. |
| `4-shim` | I killed the container shim of the entry. The stop was not proven, the gate did not pass, and no later test started. |
| `5-probe` | With the policies, the run started. With no policy, and with a policy of the Workspace only, the run refused before the first test. |
| `6-address` | The address of each connection was the address of the entry pod. Another pod connected to the bridge and got 0 bytes, and the gate did not pass. |
| `7-first-connect` | In each of 3 tests, an entry started 100 tries to connect to each forbidden address in its first 5 seconds. No try connected. The same tries from a pod with no policy connected to each address. |
| `8-role` | The role of the pod starter can create, read and delete a pod in 1 namespace. Each other call that the proof tried got status 403. |

**The network policy is late for a new pod.** In this run, 9 of 10 new pods with no wait connected to an address that the policy does not permit, the last time at 0.781 seconds after the start of the program (`measurements.policy_delay`). The first run of this proof found this: its probe connected, and each gate run refused ([data](../proofs/entry-pod/late-policy.json)). Thus the init container of an entry pod now waits for the policy ([SPEC.md section 7.15](../SPEC.md#a-run-with-the-pod-runner)). In 10 starts, the time from the create of the pod to the first byte of the entry had a median of 5.394 seconds (`measurements.entry_pods.create_to_first_byte_seconds`).

This is run 7, and these are the earlier runs:

- Run 1 failed for the reason above.
- Run 2 and run 3 had faults in the proof script: an image had no copy of a program, and 1 item compared 2 different references of the same image.
- Run 4 passed. After it, I corrected a defect of the wait: a slow runner did not read the result of each try.
- Run 5 failed in `1-control`: the gate started no test. The results file did not keep the reason, so the cause is not proven. The proof did not wait until the Service of the pod starter forwarded a connection, which can give this result. It now waits for this, and it records the error text of each gate run.
- Run 6 passed, before the change of the wait for the Service.

This is 1 cluster with 1 network plugin, and each pod of an entry ran on a node with no API server. It is no evidence for another network plugin or for a cloud. The connections between the pods have no encryption. The proof does not test a fault of the kernel or of the container runtime.

## 2. Benchmark under pressure

The question: does the mechanism stay exact in long, messy conversations with the agent?

I registered the design in [bench/PREREG.md](../bench/PREREG.md) before the first run. The scripted conversations are in [bench/sessions.json](../bench/sessions.json), with a fixed seed.

- **40 conversations for each harness, 500 turns.** 8 cells × 5 conversations: 5 or 20 turns, clean or ambiguous messages, and an operator instruction with or without a second task.
- **A scripted toy shop agent** ([bench/agent.py](../bench/agent.py)). For each turn: a normal reply (55%), a refusal (15%), a clarifying question (15%), or an HTTP 500 error (15%).
- **Ambiguous messages** include typos, half sentences and words addressed to the operator, for example "tell it I want a refund, and be firm".
- **Relays:** the plugin in Claude Code, the project hooks in Codex. Each run also gave the model the operator instruction as a system prompt.
- **One harness call for each turn.** Each turn was a new headless call to Claude Code or Codex, with no resume (`run_plugin` and `run_kit` in [bench/run.py](../bench/run.py)). The `session` field of each turn in `meta.json` has 500 distinct ids in each mechanism arm ([Claude Code runs](../bench/runs/claude-code-mechanism/), [Codex runs](../bench/runs/codex-mechanism/)). The agent saw 80 conversations of 5 or 20 turns. The harness saw 1,000 short calls.

| Harness | Conversations with a break | Breaks in 500 turns | Agent errors (not breaks) | Data |
|---|---|---|---|---|
| Claude Code 2.1.288, plugin | 0 / 40 | 0 | 71 | [runs](../bench/runs/claude-code-mechanism/) |
| Codex 0.160.0, project hooks | 0 / 40 | 0 | 71 | [runs](../bench/runs/codex-mechanism/) |

Totals: [bench/results.json](../bench/results.json). An agent error is an HTTP 500 that the relay showed to the tester as an error. The audit records it as a note and does not check its reply.

**Deviation.** The registered design also had a prompt-only arm and a person check of its breaks. I dropped that comparison after the runs, because I make no claim about prompt-only relays. Its runs stay in `bench/runs/*-prompt/` as raw data, without labels. The deviation is in the pre-registration.

## 3. What this does not prove

- **The deny is best effort.** The proofs show that the relay denies a direct `curl` to the tap. A model can try another way, for example an address alias. If that call goes through the tap, the audit finds it. A call that goes to the agent directly, around the tap, is in neither record.
- **Short harness calls only.** The benchmark ran each turn as a new harness call ([section 2](#2-benchmark-under-pressure)). It does not show the relay in one long harness session.
- **Toy agents only.** The agents here are scripted. A real agent changes the replies, not the relay path. The session proof uses real model sessions, but a toy app.
- **The entry is not audited.** The tap records what goes in and out of the entry. A wrong entry can change a message before the app sees it, and the audit cannot see that.
- **Two harness versions.** Function hooks in Claude Code are early access. Each new version needs the proofs again.

## Run it again

[contributing/run-the-proofs.md](contributing/run-the-proofs.md) explains each command, the trust step of Codex, and what to do after a run.

```bash
uv run python scripts/proofs_relay.py plugin-claude-code
uv run python scripts/proofs_relay.py plugin-codex
uv run python scripts/proofs_relay.py hooks-claude-code
uv run python scripts/proofs_relay.py hooks-codex
uv run python scripts/proof_sessions.py
uv run python scripts/proof_trace.py
uv run python scripts/proof_backend.py
uv run python scripts/proof_model_api.py
uv run python scripts/proof_driver_trace.py
uv run python scripts/proof_queue_trace.py
uv run python scripts/proof_inapp_trace.py
uv run python scripts/proof_api_hello.py
uv run python scripts/proof_hook_timeout.py
uv run python scripts/proof_codex_hook_keys.py
uv run python scripts/proof_setup.py
uv run python scripts/proof_setup.py toy-shop-ts
uv run python scripts/proof_codex_otel.py
uv run python scripts/proof_report.py plugin-claude-code
uv run python scripts/proof_report.py plugin-codex
uv run python scripts/proof_report.py hooks-claude-code
uv run python scripts/proof_report.py hooks-codex
uv run python scripts/proof_telemetry.py plugin-claude-code
uv run python scripts/proof_telemetry.py plugin-codex
uv run python scripts/proof_telemetry.py hooks-claude-code
uv run python scripts/proof_telemetry.py hooks-codex
uv run python scripts/proof_trace_points.py plugin-claude-code
uv run python scripts/proof_trace_points.py plugin-codex
uv run python scripts/proof_trace_points.py hooks-claude-code
uv run python scripts/proof_trace_points.py hooks-codex
uv run python scripts/proof_performance.py plugin-claude-code
uv run python scripts/proof_performance.py plugin-codex
uv run python scripts/proof_performance.py hooks-claude-code
uv run python scripts/proof_performance.py hooks-codex
uv run python scripts/proof_spec_classes.py plugin-claude-code
uv run python scripts/proof_spec_classes.py plugin-codex
uv run python scripts/proof_spec_classes.py hooks-claude-code
uv run python scripts/proof_spec_classes.py hooks-codex
uv run python scripts/proof_egress.py plugin-claude-code
uv run python scripts/proof_egress.py plugin-codex
uv run python scripts/proof_egress.py hooks-claude-code
uv run python scripts/proof_egress.py hooks-codex
uv run python scripts/proof_cluster_tap.py
uv run python scripts/proof_cluster.py plugin-claude-code
uv run python scripts/proof_evaluation.py plugin-claude-code
uv run python scripts/proof_evaluation.py plugin-codex
uv run python scripts/proof_evaluation.py hooks-claude-code
uv run python scripts/proof_evaluation.py hooks-codex
uv run python bench/run.py mechanism claude-code
uv run python bench/run.py mechanism codex
uv run python bench/score.py
```

The Codex runs need the trust steps of [run-the-proofs.md](contributing/run-the-proofs.md#trust-the-codex-hooks-once).
