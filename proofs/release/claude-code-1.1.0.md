# Claude Code release proofs of 1.1.0

I ran the proofs with no model of the 1.1.0 release candidate on 2026-12-03, on macOS, in the worktree of the branch `claude/prep-1.1.0`. The base is `main` at 5c383567. The runs used the branch at 5c9fb685, which sets the version to 1.1.0 ([#794](https://github.com/mohanraj00/nookku/issues/794)). The spec version stays 1.0.

This page gives the runs with no model, with and without the network, the seeded faults, the runs with the model, the run with kind and the runs with Codex. [The carried records](#the-carried-records) give the proofs that did not run.

## Runs with no model

Each command ran from the root of the worktree, one at a time, from 18:14 to 18:17 UTC. Before each run, I read the free space of the disk. It was 33 GB at each read.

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
| Output of the tutorial | `.venv/bin/python scripts/proof_tutorial.py` | pass, run 2 ([the failed runs](#the-failed-runs)) | [run](tutorial-1.1.0/run.json), [output](tutorial-1.1.0/output.txt) |
| Simulated user with a declared command | `uv run python scripts/proof_simulated_user.py --runner command` | U1 to U5 pass, run 1 | [results](../simulated-user/command.json) |

The `HEAD /api/hello` proof and the hook timeout proof ran Claude Code 2.1.319 with a toy model API (the key `versions` of each results file). In each results file, only the date, the version, the test ids, the ports and the times changed from the record of 1.0.0.

`proof_tutorial.py` with no model writes `proofs/tutorial/`, and replaces the record of the `--model` run of 0.6.0. So I moved the 2 files of this run to [tutorial-1.1.0/](tutorial-1.1.0/), as in 1.0.0, and `proofs/tutorial/` keeps the record of 0.6.0. The output has the same steps and exit codes as the [output of 1.0.0](tutorial-1.0.0/output.txt). Only the date, the version and the test ids changed.

## Runs with the network

These runs use no model. They install packages, download the Koodam samples or start Docker images. They ran from 18:16 to 18:22 UTC.

| Proof | Command | Result | Data |
|---|---|---|---|
| Driver trace of a database | `uv run python scripts/proof_driver_trace.py` | pass, run 1 | [results](../driver-trace/results.json) |
| Call that the in-app trace does not show | `uv run python scripts/proof_inapp_trace.py` | pass, run 1 | [results](../inapp-trace/results.json) |
| Koodam release samples | `uv run python scripts/release_samples.py` | pass, run 1 | [results](../release-samples/results.json) |
| Client trace of a queue | `uv run python scripts/proof_queue_trace.py` | pass, run 1 | [results](../queue-trace/results.json) |
| LiteLLM gateway logs | `uv run python scripts/proof_gateway.py` | pass, run 1 | [results](../gateway/results.json) |
| Claude Code of each Agent SDK release | `UV_NO_CACHE=1 UV_HTTP_TIMEOUT=300 .venv/bin/python scripts/proof_sdk_bundles.py 0.2.169 0.2.170 0.2.171 0.2.172 0.2.173 0.2.174 0.2.175 0.2.176 0.2.177 0.2.178 0.2.179 0.2.180 0.2.181 0.2.182 0.2.183 0.2.184 0.2.185 0.2.186 0.2.187 0.2.188 0.2.189` | pass, run 1 | [results](../trace/sdk-bundles.json) |

`release_samples.py` read the samples of the Koodam tag `v0.7.0`, the pin of the CI job. The gateway proof passed each of its 10 checks with a clock skew of 0.016 seconds (the key `clock_skew_seconds`). `proof_sdk_bundles.py` read the same 21 releases as the refresh of 1.0.0 ([run notes of 1.0.0](claude-code-1.0.0.md#the-refresh-of-the-agent-sdk-record)). They bundle Claude Code 2.1.305 to 2.1.332, as before. Only the date changed. PyPI had no release after 0.2.189.

## Runs with the model

The owner gave a model slot for Claude Code. The runs used the branch at 8035ffb0, which merges `main` at 459adff5 ([#792](https://github.com/mohanraj00/nookku/issues/792)) and adds its CHANGELOG line. They started at 2026-12-03 20:12 UTC, one at a time, and ended at 20:17 UTC. Each command ran with `.venv/bin/python`, for the reason in [the failed runs](#the-failed-runs). Before the runs, the weekly usage of the Claude account was 47% for all models and 29% for Fable. After the runs, it was 48% and 30%. A run that fails with HTTP 429 or a quota error counts as inconclusive. No run got one.

| Proof | Setup | Command | Result | Data |
|---|---|---|---|---|
| P1 to P4 | plugin-claude-code | `.venv/bin/python scripts/proofs_relay.py plugin-claude-code` | pass, run 1 | [results](../plugin-claude-code/results.json) |
| P1 to P4 | hooks-claude-code | `.venv/bin/python scripts/proofs_relay.py hooks-claude-code` | pass, run 1 | [results](../hooks-claude-code/results.json) |
| Key guard | plugin-claude-code | `.venv/bin/python scripts/proof_key_guard.py plugin-claude-code` | K1 to K5 pass, run 1 | [results](../key-guard/plugin-claude-code.json) |
| Key guard | hooks-claude-code | `.venv/bin/python scripts/proof_key_guard.py hooks-claude-code` | K1 to K5 pass, run 1 | [results](../key-guard/hooks-claude-code.json) |
| Simulated user, runner `claude-code` |  | `.venv/bin/python scripts/proof_simulated_user.py` | U1 to U4 pass, run 1 | [results](../simulated-user/results.json) |
| P5 to P8, evaluation | plugin-claude-code | `.venv/bin/python scripts/proof_report.py plugin-claude-code` | pass, run 1 | [results](../report/plugin-claude-code.json) |

Each run used Claude Code 2.1.319 with the default model of its login, because the scripts pass no `--model` (the key `version` or `versions` of each results file). In each relay proof, P1 and P2 passed in 10 of 10 turns, the model used 0 output tokens in each relay turn, P3b blocked the call to the tap, and P4 found 5 of 5 planted faults with 0 breaks. The report of the evaluation has 2 rows: `business_rule` in turn 2 and `unsupported_reply` in turn 3 (the key `issues`). The run of 1.0.0 had only the `business_rule` row, and the run of 0.7.0 had both rows. The model writes the report, so its rows can change from run to run. P6 needs the `business_rule` row of turn 2.

## Runs with kind

The owner gave kind slot 1 from 20:59 UTC. The run used no model and 1 cluster, at 10aafcff, the head of the PR after the runs with the model. Before the run, no kind cluster existed and the memory of this computer was 36% free. The rule was to start only at 30% free or more, and to stop and delete the cluster below 15%. Each 30 seconds, I read the free space of the Docker VM (`df -m /var/lib/docker` in the VM), the free memory and the free space of this computer. No stop occurred.

| Proof | Command | Result | Data |
|---|---|---|---|
| HTTP tap at a cluster Service URL | `.venv/bin/python scripts/proof_cluster_tap.py` | pass, run 1 | [results](../cluster-tap/results.json) |

| Run | Start (UTC) | End (UTC) | 1-minute load | Lowest memory free | VM free before | Lowest VM free | VM free after |
|---|---|---|---|---|---|---|---|
| Cluster tap, run 1 | 20:59 | 21:02 | 4.37 | 34% | 12348 MB | 10957 MB | 12315 MB |

Each form of the cluster tap proof passed: same pod, Service and default deny. Each pod had nookku 1.1.0. The run used kind v0.33.0 and Kubernetes v1.37.0 (the key `versions` of each form).

The script deleted its cluster, and after the run `kind get clusters` gave no cluster. The run added 1 image to Docker, `nookku-cluster-tap:1.1.0`, which the proof builds. I removed only that image after the run.

## Runs with Codex

The owner gave a Codex slot, and did the person steps of [run-the-proofs.md](../../docs/contributing/run-the-proofs.md#trust-the-codex-hooks-once): the trust of the plugin hooks, the login of the project hooks setup and the trust of the project hooks. The runs used codex-cli 0.169.0, one at a time, at bfdb6ec0. Part A and the hook keys proof ran at 21:28 UTC, before the trust. The other runs ran from 21:33 to 21:36 UTC, and the record of `hooks-codex` is from its second run at 22:28 UTC ([the failed runs](#the-failed-runs)). Before and after the Codex runs, the weekly usage of the Claude account was 50% for all models and 30% for Fable. No run had HTTP 429.

The relay proofs run Codex with `gpt-5.6-luna`, the fixed model of `CODEX_MODEL` in [proofs_relay.py](../../scripts/proofs_relay.py). This model is a fixed part of the script, not a model under test. In each relay turn, the hook blocks the prompt before the model runs.

| Proof | Setup | Command | Result | Data |
|---|---|---|---|---|
| Hook gate, part A |  | `uv run python scripts/proof_codex_gate.py` | 8 of 8 checks pass, run 1 | [results](../codex-gate/gate.json) |
| Hook gate, part B |  | `uv run python scripts/proof_codex_gate.py --trusted`, after the owner trusted the 2 hooks | 5 of 5 checks pass, run 1 | [results](../codex-gate/gate.json) |
| P1 to P4 | plugin-codex | `uv run python scripts/proofs_relay.py plugin-codex` | pass, run 1 | [results](../plugin-codex/results.json) |
| Keys of a hook in `hooks/list`, no model |  | `uv run python scripts/proof_codex_hook_keys.py` | pass, run 1 | [results](../codex-gate/hook-keys.json) |
| P1 to P4 | hooks-codex | `uv run python scripts/proofs_relay.py hooks-codex`, in a separate clone | pass, runs 1 and 2 | [results](../hooks-codex/results.json) |

In part A, `nookku start` refused the 2 untrusted hooks and wrote a sealed refusal record. In each relay proof, P1 and P2 passed in 10 of 10 turns, the model used 0 output tokens in each relay turn, P3b blocked the call to the tap, and P4 found 5 of 5 planted faults with 0 breaks.

I ran `hooks-codex` in a separate clone of the branch at bfdb6ec0, because Codex maps the project trust of a git worktree to the main checkout ([run notes of 0.6.2](claude-code-0.6.2.md#runs-with-codex)). These Codex runs use `uv run python`, so the hooks that the proof writes have the same Python as the hooks that the owner trusted (`.venv/bin/python3`). I copied the 3 record files of the clone into this branch and checked the SHA-256 of each copy.

## The seeded faults

`uv run nookku faults --json > proofs/release/faults-1.1.0.json` ran with no model, at run 1. It found 122 of 122 faults in 59 cases, and each of the 35 checks has a fault ([data](faults-1.1.0.json)). 1.0.0 found 108 of 108 faults in 52 cases, with 33 checks ([data](faults-1.0.0.json)).

## The failed runs

- Run 1 of `uv run python scripts/proof_tutorial.py`, at 18:16 UTC, stopped with `FileNotFoundError`. `nookku start` refused the start and wrote a sealed refusal record. The refusal said that the command of each project hook was not the command of `nookku init claude-code`.

The cause is in the proof, not in nookku. The path of the worktree has a space. Thus uv writes the console script `.venv/bin/nookku` as a shell script that runs `.venv/bin/python`, and `nookku init claude-code` writes a hook command with that Python. `uv run python` runs `.venv/bin/python3`, and the proof sends each tutorial prompt to the hook with its own Python. The hook gate compares the full command with the command of its own Python, so it found a different command. Run 2 used `.venv/bin/python`, as the Agent SDK proof does, and passed at 18:25 UTC.

- A start of `proof_cluster_tap.py` at 20:40 UTC stopped after the create step of its cluster, because the kind slot was not free yet. It wrote no record, and its cluster was deleted.

- Run 1 of `hooks-codex` passed at 21:36 UTC, but its record is lost. The copy of its 3 files from the clone did not overwrite the files of this branch, and then I removed the clone. Run 2 in a new clone, with a new login and trust by the owner, passed and gave the record.

No other run failed.

## The carried records

These proofs did not run for 1.1.0 yet, and each keeps its last record:

| Proof | Why it did not run | Last record |
|---|---|---|
| Koodam TestKey on kind | Its record comes from the CI job `kind-testkey` of the PR at its last head. | [Claude Code run notes of 1.0.0](claude-code-1.0.0.md#runs-with-kind) |
| `proof_cluster.py` | It was not in the kind slot of 1.1.0. | [results.md](../../docs/results.md#claude-code-in-a-koodam-workspace) |
