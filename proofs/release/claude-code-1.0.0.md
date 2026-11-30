# Claude Code release proofs of 1.0.0

I ran the proofs with no model of the 1.0.0 release candidate on 2026-11-29, on macOS, in the worktree of the branch `claude/release-1.0.0`. The base is `main` at 56dabed7. The runs used the branch at 12cd504a, which sets the version to 1.0.0 and the spec version to 1.0 ([#735](https://github.com/mohanraj00/nookku/issues/735)).

This page gives the runs with no model, with and without the network, and the seeded faults of 2026-11-29. It also gives the refresh of the Agent SDK record and the runs with the model, with kind and with Codex of 2026-11-30, at 13a7c39b, the head of the PR. After 12cd504a, the head changes only a test, the proof records and the docs that cite them. [The carried records](#the-carried-records) give the proofs that did not run.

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
| Claude Code of each Agent SDK release | `uv run python scripts/proof_sdk_bundles.py 0.2.163 0.2.164 0.2.165 0.2.166 0.2.167 0.2.168` | pass, run 1 | [results](https://github.com/mohanraj00/nookku/blob/13a7c39b/proofs/trace/sdk-bundles.json) |
| Koodam release samples | `uv run python scripts/release_samples.py` | pass, run 1 | [results](../release-samples/results.json) |
| Client trace of a queue | `uv run python scripts/proof_queue_trace.py` | pass, run 1 | [results](../queue-trace/results.json) |
| LiteLLM gateway logs | `uv run python scripts/proof_gateway.py` | pass, run 1 | [results](../gateway/results.json) |

`proof_sdk_bundles.py` found the same 6 rows as in 0.7.0. Only the date changed. I gave it the same 6 releases as in 0.7.0, so that the 2 records compare. On 2026-11-30, the refresh with the 21 later releases replaced this record ([the refresh](#the-refresh-of-the-agent-sdk-record)). The link of the table gives the record of this run at 13a7c39b. `release_samples.py` read the samples of the Koodam tag `v0.5.0`, the pin of the CI job. The gateway proof passed each of its 10 checks with a clock skew of 0.041 seconds (the key `clock_skew_seconds`).

## The refresh of the Agent SDK record

On 2026-11-30, from 15:24 to 15:28 UTC, I read the Claude Code version of each Agent SDK release from 0.2.169 to 0.2.189. These are the 21 releases after 0.2.168 on PyPI. The run used no model, and it passed at run 1:

`UV_NO_CACHE=1 UV_HTTP_TIMEOUT=300 .venv/bin/python scripts/proof_sdk_bundles.py 0.2.169 0.2.170 0.2.171 0.2.172 0.2.173 0.2.174 0.2.175 0.2.176 0.2.177 0.2.178 0.2.179 0.2.180 0.2.181 0.2.182 0.2.183 0.2.184 0.2.185 0.2.186 0.2.187 0.2.188 0.2.189`

With `UV_NO_CACHE=1`, each `uv run` of the script uses a temporary cache, and uv deletes it at the end of the call. Thus the disk holds only one release at a time. The uv cache was 908904 KB before and after the run. `UV_HTTP_TIMEOUT=300` gives each download 300 seconds. A 30-second download test before the run got 10.6 MB/s. The [measurements](measurements-1.0.0.json) give these values and the command of each (the keys `sdk_refresh` and `download_speed_bytes_per_second`).

The 21 releases bundle Claude Code 2.1.305 to 2.1.332 ([results](../trace/sdk-bundles.json)). The trace has tests for Claude Code versions up to 2.1.301 only (`TESTED` of [trace.py](../../src/nookku/trace.py)). Thus the session file of an app with one of these releases gives a `version_untested` finding.

## Runs with the model

The owner gave a model slot for Claude Code. Before and after the runs, I read the weekly usage of the Claude account, and it stayed below each stop limit of the slot. The runs started at 2026-11-30 14:20 UTC, at 13a7c39b, one at a time, and ended at 14:27 UTC. A run that fails with HTTP 429 or a quota error counts as inconclusive. No run got one.

| Proof | Setup | Command | Result | Data |
|---|---|---|---|---|
| P1 to P4 | plugin-claude-code | `uv run python scripts/proofs_relay.py plugin-claude-code` | pass, run 1 | [results](../plugin-claude-code/results.json) |
| P1 to P4 | hooks-claude-code | `uv run python scripts/proofs_relay.py hooks-claude-code` | pass, run 1 | [results](../hooks-claude-code/results.json) |
| Key guard | plugin-claude-code | `uv run python scripts/proof_key_guard.py plugin-claude-code` | K1 to K5 pass, run 1 | [results](../key-guard/plugin-claude-code.json) |
| Key guard | hooks-claude-code | `uv run python scripts/proof_key_guard.py hooks-claude-code` | K1 to K5 pass, run 1 | [results](../key-guard/hooks-claude-code.json) |
| Simulated user, runner `claude-code` |  | `uv run python scripts/proof_simulated_user.py` | U1 to U4 pass, run 1 | [results](../simulated-user/results.json) |
| P5 to P8, evaluation | plugin-claude-code | `uv run python scripts/proof_report.py plugin-claude-code` | pass, run 1 | [results](../report/plugin-claude-code.json) |

Each run used Claude Code 2.1.319 (the key `version` or `versions` of each results file). In each relay proof, P1 and P2 passed in 10 of 10 turns, the model used 0 output tokens in each relay turn, P3b blocked the call to the tap, and P4 found 5 of 5 planted faults with 0 breaks. The report of the evaluation has 1 row: `business_rule` in turn 2 (the key `issues`). The 0.7.0 run of this setup also had an `unsupported_reply` row in turn 3. The model writes the report, so its rows can change from run to run. P6 needs the `business_rule` row of turn 2.

## Runs with kind

The owner gave kind slot 1. These runs use no model. They ran one at a time. Before each run and each 30 seconds during it, I read the free space of the Docker VM (`df -m /var/lib/docker` in the VM) and of this computer. I set a stop at 3072 MB for the VM and at 20 GB for this computer. No stop occurred. The values of the second table are in the [measurements](measurements-1.0.0.json) (the key `kind_runs`), with the command of each.

| Proof | Command | Result | Data |
|---|---|---|---|
| HTTP tap at a cluster Service URL | `uv run python scripts/proof_cluster_tap.py` | pass, run 1 | [results](../cluster-tap/results.json) |
| Koodam TestKey on kind | `uv run python scripts/kind_testkey.py --out proofs/testkey/kind.json` | pass in the CI job of the PR, on a GitHub runner. On this computer, runs 1 and 2 failed and run 3 passed ([the failed runs](#the-failed-runs)). | [results](../testkey/kind.json) |

| Run | Start (UTC) | 1-minute load | VM free before | Lowest VM free | VM free after |
|---|---|---|---|---|---|
| Cluster tap, run 1 | 14:27 | 4.79 | 16269 MB | 14879 MB | 16237 MB |
| TestKey, run 1 | 14:32 | 7.52 | 16237 MB | 14637 MB | 16237 MB |
| TestKey, run 2 | 14:43 | 6.11 | 16237 MB | 14746 MB | 16237 MB |
| TestKey, run 3 | 15:28 | 8.01 | 16251 MB | 12990 MB | 16251 MB |

Each form of the cluster tap proof passed: same pod, Service and default deny. Each pod had nookku 1.0.0. The runs used kind v0.33.0 and Kubernetes v1.37.0 (the key `versions` of each form).

The TestKey record is from the CI job `kind-testkey` of the PR, and not from this computer: [run 46261736604](https://github.com/mohanraj00/nookku/actions/runs/46261736604), job 141342786959, at the head 13a7c39b, on 2026-11-29. The job runs the same command on a Linux runner. I downloaded its artifact `kind-testkey` and put it at `proofs/testkey/kind.json`, with no change. The record has the same keys as the 0.7.0 record. It used the Koodam tag `v0.5.0` at `a08e48c`, the chart SHA-256 and the 2 image digests of the CI job. Its 2 tests passed K1 to K4 and had distinct key aliases.

Run 3 on this computer ran after the VPN of this computer was off. It used `--cluster nk-l6-diag --keep` and an output file outside the repo, so it did not change the record. A 30-second download test before it got 66.9 MB/s ([measurements](measurements-1.0.0.json)). Its 2 tests passed K1 to K4, with distinct key aliases. In the kind node, the pull of the LiteLLM image `ghcr.io/berriai/litellm-database:v1.104.2` took 54 seconds, and the pull of each other Koodam image took 8 seconds or less (the events of the cluster, in the key `testkey_run_3_image_pulls` of the [measurements](measurements-1.0.0.json)). After the run, I saved the pods and the events, and each pod was ready. Then I deleted the cluster.

After each run, `kind get clusters` gave no cluster. The scripts deleted the clusters of the cluster tap and of TestKey runs 1 and 2, and I deleted the cluster of run 3. The runs added 1 image to Docker, `nookku-cluster-tap:1.0.0`, which the cluster tap proof builds. I removed only that image after the runs.

## Runs with Codex

The owner gave a Codex slot, and did the person steps of [run-the-proofs.md](../../docs/contributing/run-the-proofs.md#trust-the-codex-hooks-once): the trust of the plugin hooks, the login of the project hooks setup and the trust of the project hooks. The runs used codex-cli 0.169.0, one at a time. Part A and the hook keys proof ran at 15:08 UTC, before the trust. The other runs ran from 15:13 to 15:18 UTC. Before and after the Codex runs, the weekly usage of the Claude account stayed below each stop limit of the slot. No run had HTTP 429.

| Proof | Setup | Command | Result | Data |
|---|---|---|---|---|
| Hook gate, part A |  | `uv run python scripts/proof_codex_gate.py` | 8 of 8 checks pass, run 1 | [results](../codex-gate/gate.json) |
| Hook gate, part B |  | `uv run python scripts/proof_codex_gate.py --trusted`, after the owner trusted the 2 hooks | 5 of 5 checks pass, run 1 | [results](../codex-gate/gate.json) |
| P1 to P4 | plugin-codex | `uv run python scripts/proofs_relay.py plugin-codex` | pass, run 1 | [results](../plugin-codex/results.json) |
| Keys of a hook in `hooks/list`, no model |  | `uv run python scripts/proof_codex_hook_keys.py` | pass, run 1 | [results](../codex-gate/hook-keys.json) |
| P1 to P4 | hooks-codex | `uv run python scripts/proofs_relay.py hooks-codex`, in a separate clone | pass, run 1 | [results](../hooks-codex/results.json) |

In part A, `nookku start` refused the 2 untrusted hooks and wrote a sealed refusal record. In each relay proof, P1 and P2 passed in 10 of 10 turns, the model used 0 output tokens in each relay turn, P3b blocked the call to the tap, and P4 found 5 of 5 planted faults with 0 breaks.

I ran `hooks-codex` in a separate clone of the branch at 13a7c39b, from the start, because Codex maps the project trust of a git worktree to the main checkout ([run notes of 0.6.2](claude-code-0.6.2.md#runs-with-codex)). I copied the 3 record files of the clone into this branch.

## The seeded faults

`uv run nookku faults --json > proofs/release/faults-1.0.0.json` ran with no model, at run 1. It found 108 of 108 faults in 52 cases, and each of the 33 checks has a fault ([data](faults-1.0.0.json)). These are the same counts as in 0.7.0 ([data](faults-0.7.0.json)).

## The failed runs

- Runs 1 and 2 of `kind_testkey.py` on this computer failed, at 14:32 and 14:43 UTC. In each run, `helm install --wait --timeout 10m` stopped before the Deployment `koodam-litellm` was ready. In run 2, the Deployment `koodam-controller-manager` was also not ready. The script deleted its cluster at the end of each run.
- A check of `UV_NO_CACHE=1 .venv/bin/python scripts/proof_sdk_bundles.py 0.2.169 0.2.170` gave no Claude Code version for the 2 releases. uv stopped the download of each 110 MB wheel at its network timeout of 30 seconds (the key `sdk_check_of_2_releases` of the [measurements](measurements-1.0.0.json)). I put the record of 2026-11-29 back.

Run 3 supports a slow image pull as the cause of the TestKey fails. The [measurements](measurements-1.0.0.json) give each value of this paragraph and its command. In run 3, the LiteLLM image took 54 seconds to pull, after a download test at 66.9 MB/s. Its arm64 image has 389 MB of compressed layers. A download from PyPI after run 2 got 0.5 MB/s. At that speed, the pull of the LiteLLM image takes about 13 minutes, which is more than the 10 minutes of the helm wait. In runs 1 and 2, the Docker VM used 1.5 to 1.6 GB, and the 0.7.0 run used about 3.3 GB ([run notes of 0.7.0](claude-code-0.7.0.md#runs-with-kind)). At the start of runs 1 and 2, the 1-minute load of this computer was 7.5 and 6.1. In run 2, a second script had to save the pods and the events of the cluster each minute. It kept its kubectl command in a zsh variable, and zsh did not split the variable into words. Thus each read failed, and I have no data from the cluster of the 2 runs.

No other run failed.

## The carried records

These proofs did not run for 1.0.0, and each keeps its last record:

| Proof | Why it did not run | Last record |
|---|---|---|
| Each other proof with the model | It was not in the model slot of 1.0.0. | [Claude Code run notes of 0.7.0](claude-code-0.7.0.md#the-carried-records) |
| `proof_cluster.py` | It was not in the kind slot of 1.0.0. | [results.md](../../docs/results.md#claude-code-in-a-koodam-workspace) |
