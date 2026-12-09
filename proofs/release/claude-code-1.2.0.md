# Release proofs of 1.2.0

I ran 13 proofs with no model and the seeded faults of the 1.2.0 release candidate on macOS, in the worktree of the branch `claude/prep-1.2.0`. The base is `main` at ff118a86. The runs used the branch at c3fef813, which sets the version to 1.2.0 ([#827](https://github.com/mohanraj00/nookku/issues/827)). The spec version stays 1.0.

The runs were from 02:40 to 02:44 UTC on 2026-12-09. The results files give the local date, 2026-12-08.

No proof with a model, with Docker or with kind ran for 1.2.0. [The carried records](#the-carried-records) name them.

## Runs with no model

Each command ran from the root of the worktree, one at a time, with the Python of the virtual environment of the worktree (`python` in the table).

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
| Output of the tutorial | `python scripts/proof_tutorial.py` | pass, run 1 | [run](tutorial-1.2.0/run.json), [output](tutorial-1.2.0/output.txt) |
| Simulated user with a declared command | `python scripts/proof_simulated_user.py --runner command` | pass, run 1 | [results](../simulated-user/command.json) |
| Driver trace of a database | `python scripts/proof_driver_trace.py` | pass, run 1 | [results](../driver-trace/results.json) |
| Call that the in-app trace does not show | `UV_EXCLUDE_NEWER=2026-12-03T23:59:59Z python scripts/proof_inapp_trace.py` | pass, run 2 ([the failed run](#the-failed-run)) | [results](../inapp-trace/results.json) |

In each results file, only the date, the version, the test ids, the ports, the order of keys and the times changed from the record of 1.1.0, with one exception. The SSE test of the streamed transports recorded 2 parts, and the record of 1.1.0 has 3. The proof needs more than 1 part, and the reply bytes matched in both runs. The record of 0.7.0 also has 2 parts.

`proof_tutorial.py` with no model writes `proofs/tutorial/`, and replaces the record of the `--model` run of 0.6.0. So I moved the 2 files of this run to [tutorial-1.2.0/](tutorial-1.2.0/), as in 1.1.0. In the output, only the date, the version and the test ids changed from the [output of 1.1.0](tutorial-1.1.0/output.txt).

## The seeded faults

`nookku faults --json > proofs/release/faults-1.2.0.json` ran with no model, at run 1. It found 127 of 127 faults in 61 cases, and each of the 35 checks has a fault ([data](faults-1.2.0.json)). 1.1.0 found 122 of 122 faults in 59 cases ([data](faults-1.1.0.json)).

## The failed run

Run 1 of `python scripts/proof_inapp_trace.py`, at 02:42 UTC, stopped before the test started, because Phoenix exited with an `ImportError`. The proof pins arize-phoenix 21.0.0, but not the packages that Phoenix needs. The install gave Phoenix opentelemetry-sdk 1.46.1, which has no `LoggingHandler` in `opentelemetry.sdk._logs`. The cause is in the install, not in nookku. Run 2 used only packages that were on PyPI by 2026-12-03, the day of the 1.1.0 run, and passed.

No other run failed.

## The carried records

These proofs did not run for 1.2.0, and each keeps its last record:

| Proof | Why it did not run | Last record |
|---|---|---|
| P1 to P4, the key guard, the simulated user with Claude Code, and P5 to P8 | They use a model. See the text below the table. | [1.1.0](claude-code-1.1.0.md#runs-with-the-model) |
| The hook gate of Codex, P1 to P4 in Codex, and the hook keys | The Codex relay and its hook gate did not change. See the text below the table. | [1.1.0](claude-code-1.1.0.md#runs-with-codex) |
| `HEAD /api/hello`, and the timeout of a hook | They test Claude Code. The tested version in CI did not change (2.1.319). | [1.1.0](claude-code-1.1.0.md#runs-with-no-model) |
| Client trace of a queue, and LiteLLM gateway logs | They use Docker. | [1.1.0](claude-code-1.1.0.md#runs-with-the-network) |
| Claude Code of each Agent SDK release | It reads the Agent SDK releases, not nookku. | [1.1.0](claude-code-1.1.0.md#runs-with-the-network) |
| HTTP tap at a cluster Service URL | It uses kind. `tap.py` did not change. | [1.1.0](claude-code-1.1.0.md#runs-with-kind) |
| Koodam TestKey on kind, and the Koodam release samples | The CI jobs `kind-testkey` and `release-samples` of the PR run them. | [ci.yml](../../.github/workflows/ci.yml) |
| `proof_cluster.py` | It uses kind and a login. | [results.md](../../docs/results.md#claude-code-in-a-koodam-workspace) |

From v1.1.0 to ff118a86, the relay files `hook.py`, `kit.py`, `claude_gate.py` and `codex_gate.py` in `src/nookku/`, the HTTP tap `tap.py` and the folder `plugins/` have no change. `stdio.py`, which has the tap of the stdio mode, and the bridge changed. Thus P1 to P4 did not run with a model on the changed stdio tap. The tutorial proof sends 3 messages through the hook, the bridge and the stdio tap with no model, and its audit found no break ([output](tutorial-1.2.0/output.txt)).
