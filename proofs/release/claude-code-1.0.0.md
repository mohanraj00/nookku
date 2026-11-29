# Claude Code release proofs of 1.0.0

I ran the proofs with no model of the 1.0.0 release candidate on 2026-11-29, on macOS, in the worktree of the branch `claude/release-1.0.0`. The base is `main` at 56dabed7. The runs used the branch at 12cd504a, which sets the version to 1.0.0 and the spec version to 1.0 ([#735](https://github.com/mohanraj00/nookku/issues/735)).

This page gives the runs with no model, with and without the network, and the seeded faults. The runs with the model, with kind and with Codex did not run yet. [The carried records](#the-carried-records) give the record of each.

## Runs with no model

Each command ran from the root of the worktree, one at a time, from 11:55 to 11:57 UTC. Before each run, I read the free space of the disk. It was 25 GB or more at each read.

| Proof | Command | Result | Data |
|---|---|---|---|
| Backend proxy | `uv run python scripts/proof_backend.py` | pass, run 1 | [results](../backend/results.json) |
| Model API proxy | `uv run python scripts/proof_model_api.py` | pass, run 1 | [results](../model-api/results.json) |
| `HEAD /api/hello` of Claude Code | `uv run python scripts/proof_api_hello.py` | pass, run 1 | [results](../model-api/hello.json) |
| Timeout of a `UserPromptSubmit` hook | `uv run python scripts/proof_hook_timeout.py` | pass, run 1 | [results](../hook-timeout/claude-code.json) |
| Action with no approval | `uv run python scripts/proof_approvals.py` | pass, run 1 | [results](../approvals/results.json) |
| Second message during a slow turn | `uv run python scripts/proof_second_message.py` | pass, run 1 | [results](../second-message/results.json) |
| Replay with the recorded backends | `uv run python scripts/proof_replay.py` | pass, run 1 | [results](../replay/results.json) |
| Rollout gate | `uv run python scripts/proof_rollout_gate.py` | pass, run 1 | [results](../rollout-gate/results.json) |
| MCP tasks | `uv run python scripts/proof_mcp_tasks.py` | pass, run 1 | [results](../mcp-tasks/results.json) |
| OpenInference import | `uv run python scripts/proof_openinference.py` | pass, run 1 | [results](../openinference/results.json) |
| Tap of each streamed transport | `uv run python scripts/proof_tap_streams.py` | pass, run 1 | [results](../tap-streams/results.json) |
| Output of the tutorial | `uv run python scripts/proof_tutorial.py` | pass, run 1 | [run](tutorial-1.0.0/run.json), [output](tutorial-1.0.0/output.txt) |
| Simulated user with a declared command | `uv run python scripts/proof_simulated_user.py --runner command` | U1 to U5 pass, run 1 | [results](../simulated-user/command.json) |

The `HEAD /api/hello` proof and the hook timeout proof ran Claude Code 2.1.319 with a toy model API (the key `versions` of each results file).

`proof_tutorial.py` with no model writes `proofs/tutorial/`, and replaces the record of the `--model` run of 0.6.0. So I moved the 2 files of this run to [tutorial-1.0.0/](tutorial-1.0.0/), as in 0.7.0, and `proofs/tutorial/` keeps the record of 0.6.0. The output is the same as the [output of 0.7.0](tutorial-0.7.0/output.txt), except the date, the version and the test id.

## Runs with the network

These runs use no model. They install packages, download the Koodam samples or start Docker images. They ran from 11:57 to 11:59 UTC.

| Proof | Command | Result | Data |
|---|---|---|---|
| Driver trace of a database | `uv run python scripts/proof_driver_trace.py` | pass, run 1 | [results](../driver-trace/results.json) |
| Call that the in-app trace does not show | `uv run python scripts/proof_inapp_trace.py` | pass, run 1 | [results](../inapp-trace/results.json) |
| Claude Code of each Agent SDK release | `uv run python scripts/proof_sdk_bundles.py 0.2.163 0.2.164 0.2.165 0.2.166 0.2.167 0.2.168` | pass, run 1 | [results](../trace/sdk-bundles.json) |
| Koodam release samples | `uv run python scripts/release_samples.py` | pass, run 1 | [results](../release-samples/results.json) |
| Client trace of a queue | `uv run python scripts/proof_queue_trace.py` | pass, run 1 | [results](../queue-trace/results.json) |
| LiteLLM gateway logs | `uv run python scripts/proof_gateway.py` | pass, run 1 | [results](../gateway/results.json) |

`proof_sdk_bundles.py` found the same 6 rows as in 0.7.0. Only the date changed. I gave it the same 6 releases as in 0.7.0, so that the 2 records compare. The refresh of this record with the later releases runs with the live groups. `release_samples.py` read the samples of the Koodam tag `v0.5.0`, the pin of the CI job. The gateway proof passed each of its 10 checks with a clock skew of 0.041 seconds (the key `clock_skew_seconds`).

## The seeded faults

`uv run nookku faults --json > proofs/release/faults-1.0.0.json` ran with no model, at run 1. It found 108 of 108 faults in 52 cases, and each of the 33 checks has a fault ([data](faults-1.0.0.json)). These are the same counts as in 0.7.0 ([data](faults-0.7.0.json)).

## The failed runs

No run failed.

## The carried records

These proofs did not run for 1.0.0 yet, and each keeps its last record:

| Proof | Why it did not run | Last record |
|---|---|---|
| The runs with the model | They run in a model slot after this page. | [Claude Code run notes of 0.7.0](claude-code-0.7.0.md#runs-with-the-model), [carried records of 0.7.0](claude-code-0.7.0.md#the-carried-records) |
| The runs with kind | They run in a kind slot after this page. | [Claude Code run notes of 0.7.0](claude-code-0.7.0.md#runs-with-kind) |
| The runs with Codex | They run in a Codex slot after this page. | [Claude Code run notes of 0.7.0](claude-code-0.7.0.md#runs-with-codex) |
