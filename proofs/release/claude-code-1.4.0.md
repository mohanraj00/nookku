# Release proofs of 1.4.0

I ran 13 proofs with no model and the seeded faults of the 1.4.0 release candidate on macOS, in the worktree of the branch `claude/release-1.4.0`. The runs used the branch at f42067a5, which has the version 1.4.0 and the code of [#860](https://github.com/mohanraj00/nookku/pull/860), [#862](https://github.com/mohanraj00/nookku/pull/862), [#863](https://github.com/mohanraj00/nookku/pull/863) and [#878](https://github.com/mohanraj00/nookku/pull/878). The spec version stays 1.0.

The runs were from 21:20 to 21:22 UTC on 2026-12-30. [The earlier runs](#the-earlier-runs) name the runs on older heads and the defect that one of them found.

No proof with a model, with Docker or with kind ran. [The carried records](#the-carried-records) name them. [The gate comparison](#the-gate-comparison-with-130) gives the results of 1.3.0 and 1.4.0 with the files of each other.

## Runs with no model

Each command ran from the root of the worktree, one at a time.

| Proof | Command | Result | Data |
|---|---|---|---|
| Backend proxy | `python scripts/proof_backend.py` | pass, run 1 | [results](../backend/results.json) |
| Model API proxy | `python scripts/proof_model_api.py` | pass, run 1 | [results](../model-api/results.json) |
| Action with no approval | `python scripts/proof_approvals.py` | pass, run 1 | [results](../approvals/results.json) |
| Second message during a slow turn | `python scripts/proof_second_message.py` | pass, run 1 | [results](../second-message/results.json) |
| Replay with the recorded backends | `python scripts/proof_replay.py` | pass, run 1 | [results](../replay/results.json) |
| Rollout gate | `python scripts/proof_rollout_gate.py` | pass, run 1 | [results](../rollout-gate/results.json) |
| MCP tasks | `python scripts/proof_mcp_tasks.py` | pass, run 1 | [results](../mcp-tasks/results.json) |
| OpenInference import | `python scripts/proof_openinference.py` | pass, run 1 | [results](../openinference/results.json) |
| Tap of each streamed transport | `python scripts/proof_tap_streams.py` | pass, run 1 | [results](../tap-streams/results.json) |
| Output of the tutorial | `python scripts/proof_tutorial.py` | pass, run 1 | [run](tutorial-1.4.0/run.json), [output](tutorial-1.4.0/output.txt) |
| Simulated user with a declared command | `python scripts/proof_simulated_user.py --runner command` | pass, run 1 | [results](../simulated-user/command.json) |
| Driver trace of a database | `python scripts/proof_driver_trace.py` | pass, run 1 | [results](../driver-trace/results.json) |
| Call that the in-app trace does not show | `UV_EXCLUDE_NEWER=2026-12-03T23:59:59Z python scripts/proof_inapp_trace.py` | pass, run 1 | [results](../inapp-trace/results.json) |

In each results file, only the date, the version, the test ids, the port of a toy service, the times and the version of a harness changed from the record of 1.3.0, with one exception. The SSE test of the streamed transports recorded 3 parts, and the record of 1.3.0 has 2. The proof needs more than 1 part. The records of the MCP tasks, the OpenInference import and the streamed transports name Claude Code 2.1.358 and codex-cli 0.179.0, the programs on PATH. These proofs do not use them.

`proof_tutorial.py` with no model writes `proofs/tutorial/`, and replaces the record of the `--model` run of 0.6.0. So I moved the 2 files of this run to [tutorial-1.4.0/](tutorial-1.4.0/), as in 1.3.0. In the output, the date, the version and the test ids changed from the [output of 1.3.0](tutorial-1.3.0/output.txt), and `findings.json` has the new count `entry_failed`.

## The earlier runs

The 13 proofs, the seeded faults and the comparison also ran on 2 older heads of the branch.

- **31ac9774.** The proofs ran on 2026-12-30 from 00:20 to 00:24 UTC, and each proof passed. The tutorial proof needed 2 runs. I started run 1 with `uv run python`, so the script had the path `.venv/bin/python3`, and the project hook has the path `.venv/bin/python`. The start check refuses a hook with another command, so `nookku start` refused the test. The cause was in the start of the proof. In the comparison, the first run of the 2 rollout gates had no stock service, so each gate failed in the 2 versions. The second run had the service.
- **f5ff1b5a.** The proofs and the comparison ran on 2026-12-30 from 07:41 to 07:44 UTC. Each proof passed, and the comparison found a defect of the release candidate. A gate with `variants` failed with a run error for each variant after a real `nookku register` ([#877](https://github.com/mohanraj00/nookku/issues/877)). The gate failed on the safe side: it gave no false pass. The tests did not find the defect, because they used an egress answer with no file. [#878](https://github.com/mohanraj00/nookku/pull/878) corrects it and adds a test with a real `nookku register`. No release has the defect.

## The seeded faults

`nookku faults --json > proofs/release/faults-1.4.0.json` ran with no model. It found 159 of 159 faults in 71 cases, and each of the 37 checks has a fault ([data](faults-1.4.0.json)). 1.3.0 found 150 of 150 faults in 68 cases ([data](faults-1.3.0.json)).

## The gate comparison with 1.3.0

On 2026-12-30 (UTC), I ran the same toy shop gates with nookku 1.3.0 and with the 1.4.0 release candidate, on macOS with Python 3.13.12 and with no model. Each version was in its own virtual environment outside the checkout. 1.3.0 came from a `git archive` of the tag `v1.3.0`, and 1.4.0 from a `git archive` of f42067a5. For each gate file, the 2 versions ran `nookku gate run` in the same project, and then each version ran `nookku gate verify` on each gate folder.

| Gate | `gate run` of 1.3.0 | `gate run` of 1.4.0 | `gate verify` of 1.4.0 on the folder of 1.3.0 | `gate verify` of 1.3.0 on the folder of 1.4.0 |
|---|---|---|---|---|
| [examples/rollout-gate/](../../examples/rollout-gate/), version 1 of the agent | exit 0 | exit 0 | exit 2 | exit 2 |
| The same gate, version 2 of the agent with its planted defect | exit 1 | exit 1 | exit 2 | exit 2 |
| [examples/toy-shop-variants/](../../examples/toy-shop-variants/) with no `variants` | exit 0 | exit 0 | exit 2 | exit 2 |
| The same gate, with the match `absent` in a key file | exit 2, no test ran | exit 0 | no folder | exit 2 |
| The same gate, with a limit of `entry_failed` | exit 2, no test ran | exit 0 | no folder | exit 2 |
| The same gate, with its 2 `variants` | exit 2, no test ran | exit 0 | no folder | exit 2 |

Each version accepted each of its own gate folders, with the exit code of its gate run. For the first gate, `result.json` and `run.json` of the 2 versions had the same keys. `nookku verify` of each version accepted the seal of a test of the other version. `nookku gate release` with a gate result of the other version exited with 1, in the 2 directions.

This is 1 run of each gate on 1 computer. The 2 rollout gates used the stock service of `scripts/proof_rollout_gate.py`. The comparison did not test a replay check, an untrusted entry or a differential result.

## The carried records

These proofs did not run for 1.4.0, and each keeps its last record. [The list of 1.3.0](claude-code-1.3.0.md#the-carried-records) gives the last record of each proof and its reason. These proofs are:

- P1 to P4, P5 to P8, the key guard and the simulated user with Claude Code. They use a model.
- The hook gate of Codex, P1 to P4 in Codex, and the hook keys.
- `HEAD /api/hello`, and the timeout of a hook.
- The client trace of a queue and the LiteLLM gateway logs. They use Docker.
- The Claude Code version of each Agent SDK release.
- The HTTP tap at a cluster Service URL, `proof_cluster.py` and the gate entry in its own pod. They use kind.

From v1.3.0 to f42067a5, the relay files `hook.py`, `kit.py`, `claude_gate.py` and `codex_gate.py` in `src/nookku/`, the HTTP tap `tap.py` and `pod_entry.py` have no change. In the folder `plugins/`, only the version and the hook hashes change.

The stdio tap, the runner and the bridge changed. They now record how the entry ended, and the bridge of a scripted test ends with its owner. The bytes of a message and of a reply do not change in this code. The tutorial proof sends 3 messages through the hook, the bridge and the stdio tap with no model, and its audit found no break ([output](tutorial-1.4.0/output.txt)). No proof with a model ran this changed code. The kind proof of the pod runner is from 2026-12-12, before the change of `stdio.py` and `runner.py`.
