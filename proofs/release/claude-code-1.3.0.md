# Release proofs of 1.3.0

I ran 13 proofs with no model and the seeded faults of the 1.3.0 release candidate on macOS, in the worktree of the branch `claude/prep-1.3.0`. The runs used the branch at ef795a02 ([#841](https://github.com/mohanraj00/nookku/issues/841)). This commit has the version 1.3.0 of e91714d3, and 6fa132e4, the last commit of [#842](https://github.com/mohanraj00/nookku/pull/842). The spec version stays 1.0.

The runs were from 13:36 to 13:37 UTC on 2026-12-12. The same 13 proofs and the seeded faults also passed at e91714d3, from 07:55 to 07:57 UTC on that day. #842 then changed the pod runner, so I ran them again, and the new records replace the first ones.

No proof with a model, with Docker or with kind ran at ef795a02. [The carried records](#the-carried-records) name them. [The gate comparison](#the-gate-comparison-with-120) gives the results of 1.2.0 and 1.3.0 with the files of each other.

## Runs with no model

Each command ran from the root of the worktree, one at a time, with the Python of a virtual environment outside the worktree (`python` in the table).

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
| Output of the tutorial | `python scripts/proof_tutorial.py` | pass, run 1 | [run](tutorial-1.3.0/run.json), [output](tutorial-1.3.0/output.txt) |
| Simulated user with a declared command | `python scripts/proof_simulated_user.py --runner command` | pass, run 1 | [results](../simulated-user/command.json) |
| Driver trace of a database | `python scripts/proof_driver_trace.py` | pass, run 1 | [results](../driver-trace/results.json) |
| Call that the in-app trace does not show | `UV_EXCLUDE_NEWER=2026-12-03T23:59:59Z python scripts/proof_inapp_trace.py` | pass, run 1 | [results](../inapp-trace/results.json) |

No run failed. The in-app trace proof uses only packages that were on PyPI by 2026-12-03, for the reason that [the failed run of 1.2.0](claude-code-1.2.0.md#the-failed-run) gives.

In each results file, only the date, the version, the test ids, the port of a toy service and the times changed from the record of 1.2.0, with one exception. The records of the MCP tasks, the OpenInference import and the streamed transports name codex-cli 0.177.3, the Codex on PATH. The records of 1.2.0 name 0.169.0. These proofs do not use Codex.

`proof_tutorial.py` with no model writes `proofs/tutorial/`, and replaces the record of the `--model` run of 0.6.0. So I moved the 2 files of this run to [tutorial-1.3.0/](tutorial-1.3.0/), as in 1.2.0. In the output, the date, the version and the test ids changed from the [output of 1.2.0](tutorial-1.2.0/output.txt). `findings.json` in the output also has the new count `retrieval_miss` and the new key `no_source`.

## The seeded faults

`nookku faults --json > proofs/release/faults-1.3.0.json` ran with no model, at run 1. It found 150 of 150 faults in 68 cases, and each of the 36 checks has a fault ([data](faults-1.3.0.json)). 1.2.0 found 127 of 127 faults in 61 cases ([data](faults-1.2.0.json)).

## The gate comparison with 1.2.0

On 2026-12-11 (local date), I ran the same toy shop gates with nookku 1.2.0 and with the 1.3.0 release candidate, on macOS with Python 3.13.12 and with no model. Each version was in its own virtual environment outside the checkout. The code of the candidate was the same as `src/nookku/` at e91714d3. [The check on the merged code](#the-check-on-the-merged-code) repeats 2 of the gates at ef795a02. 1.2.0 came from a `git archive` of the tag `v1.2.0`. For each gate file, the 2 versions ran `nookku gate run` in the same project, and then each version ran `nookku gate verify` on each gate folder.

| Gate | `gate run` of 1.2.0 | `gate run` of 1.3.0 | `gate verify` of 1.3.0 on the folder of 1.2.0 | `gate verify` of 1.2.0 on the folder of 1.3.0 |
|---|---|---|---|---|
| [examples/rollout-gate/](../../examples/rollout-gate/), version 1 of the agent, no new key | exit 0 | exit 0 | exit 2 | exit 2 |
| The same gate, version 2 of the agent with its planted defect | exit 1 | exit 1 | exit 2 | exit 2 |
| A replay check, live and recorded, with a base test of each version (4 gate files) | exit 0 | exit 0 | exit 2 | exit 2 |
| An answer key in the app spec, with a limit and a total limit | exit 0 | exit 0 | exit 2 | exit 2 |
| A gate file whose script does not exist, so no test ran | exit 1 | exit 1 | exit 1 | exit 1 |
| A gate file with the test key `answers` | exit 2, no test ran | exit 0 | no folder | exit 2 |
| [examples/toy-shop-search/](../../examples/toy-shop-search/), with limits of `retrieval_miss` | exit 2, no test ran | exit 1, as the example says | no folder | exit 2 |
| The same key, with an answer that has only a `retrieval` rule, and no gate limit | exit 1, the test did not start | exit 0 | exit 1 | exit 2 |
| A key with 1 answer that has a value and a `retrieval` rule, and a `Verdict` row of `retrieval_miss` | exit 1 | exit 0 | exit 2 | exit 2 |
| The same key, with no `Verdict` row of the class | exit 0, with no message about the rule | exit 0 | exit 2 | exit 2 |
| [examples/toy-shop-offline/](../../examples/toy-shop-offline/), build `offline-spans`, no new config key | exit 1 | exit 1 | exit 2 | exit 2 |
| The same build, with `citation_evidence` `record` | exit 1, the test did not start | exit 1 | exit 1 | exit 2 |
| The same build, with `citation_evidence` `app` | exit 1, the test did not start | exit 0 | exit 1 | exit 2 |

Each version accepted each of its own gate folders, with the exit code of its gate run. For a folder with a test that ran, the refusal of the other version has this text:

```text
FAIL: The gate result cannot be used. result.json is not the result of the sealed files and the test folders. The new result has stock-questions verdict: verdict.json is not the verdict of manifest.json and findings.json.
```

The cause is the class `retrieval_miss`. `verdict.json` of 1.3.0 has 36 classes, and `verdict.json` of 1.2.0 has 35. Each version computes the file again with its own list of classes. `result.json` of the 2 versions had the same keys for the first 2 gates of the table.

These texts are different:

- `answers`: `nookku: test 1 has a key that this version does not know: answers`
- a limit of `retrieval_miss`: `nookku: test 1: "retrieval_miss" is not a check of the trace`
- an answer with only a `retrieval` rule: `the answer key 'keys/answers.json' is not valid: answer 1: the match exact needs a string answer`
- a `Verdict` row of `retrieval_miss`: `APP_SPEC.md line 24: "retrieval_miss" is not a finding class of the trace or an issue class of the evaluation.`
- `citation_evidence`: `.nookku/config.json has unknown keys: ['citation_evidence']. Correct or remove them.`

The other files gave these results:

- **A release record.** `nookku gate release` with a gate result of the other version refused it with the reason `not_verified` and exited with 1, in the 2 directions. `nookku gate release verify` of a record of the other version that passed exited with 2.
- **A test folder.** `nookku verify` and `nookku audit` exited with 0, in the 2 directions. The API gave no verdict for a test of the other version. `verdict_problem` was `verdict.json is not the verdict of manifest.json and findings.json.`
- **A new trace.** `nookku trace` of 1.3.0 on a test of 1.2.0 exited with 0, and then the API of 1.3.0 gave the verdict. After that, the 2 versions refused the gate result of that test with exit 2. `nookku trace` of 1.2.0 on the test with `citation_evidence` `app` gave 3 `citation_not_read` findings.
- **A finding record.** The gate results had no adjudicated mismatch, so I made 1 in a test of each version. 1.2.0 exported the version `1.0`, and 1.3.0 exported the version `1.1` with `key_file`. `nookku finding check` of each version accepted each record.
- **A differential result.** `nookku differential verify` exited with 0, in the 2 directions.
- **The pod runner.** I made 1 gate folder with the toy pod starter of [tests/pod_fake.py](../../tests/pod_fake.py), with no cluster. `nookku gate verify` of 1.3.0 exited with 0. 1.2.0 exited with 2 and the text `result.json does not have a valid entry_trust.` 1.2.0 refuses the option `--entry-pod` with exit 2.

### The check on the merged code

From e91714d3 to ef795a02, the code in `src/nookku/` changed only in `pod_entry.py`, the program in the entry pod. On 2026-12-12, I ran the first 2 gates of the table again with 1.2.0 and with the code of ef795a02. Each exit code and each refusal text was the same as in the first comparison, in the 2 directions. I did not run the other gates again.

### The limits of the comparison

This is 1 run of each gate on 1 computer, and 2 runs of the first 2 gates. It did not test a gate of the second account (`--entry-account`), because that mode needs Linux.

## The carried records

These proofs did not run at ef795a02, and each keeps its last record:

| Proof | Why it did not run | Last record |
|---|---|---|
| P1 to P4, the key guard, the simulated user with Claude Code, and P5 to P8 | They use a model. See the text below the table. | [1.1.0](claude-code-1.1.0.md#runs-with-the-model) |
| The hook gate of Codex, P1 to P4 in Codex, and the hook keys | The Codex relay and its hook gate did not change. See the text below the table. | [1.1.0](claude-code-1.1.0.md#runs-with-codex) |
| `HEAD /api/hello`, and the timeout of a hook | They test Claude Code. The tested version in CI did not change (2.1.319). | [1.1.0](claude-code-1.1.0.md#runs-with-no-model) |
| Client trace of a queue, and LiteLLM gateway logs | They use Docker. | [1.1.0](claude-code-1.1.0.md#runs-with-the-network) |
| Claude Code of each Agent SDK release | It reads the Agent SDK releases, not nookku. | [1.1.0](claude-code-1.1.0.md#runs-with-the-network) |
| HTTP tap at a cluster Service URL | It uses kind. `tap.py` did not change. | [1.1.0](claude-code-1.1.0.md#runs-with-kind) |
| Gate entry in its own pod | It uses kind. Run 7 passed on 2026-12-12 at 132863d5, which is before the version commit. See the text below the table. | [results](../entry-pod/results.json) |
| Koodam TestKey on kind, and the Koodam release samples | The CI jobs `kind-testkey` and `release-samples` of the PR run them. | [ci.yml](../../.github/workflows/ci.yml) |
| `proof_cluster.py` | It uses kind and a login. | [results.md](../../docs/results.md#claude-code-in-a-koodam-workspace) |

From v1.2.0 to 6fa132e4, the relay files `hook.py`, `kit.py`, `claude_gate.py` and `codex_gate.py` in `src/nookku/`, the HTTP tap `tap.py` and the folder `plugins/` have no change. In the release branch, only the version and the hook hashes of the plugin change. In `stdio.py`, a type and the runner label of the entry log changed, not the bytes of a message or a reply. The bridge changed. The tutorial proof sends 3 messages through the hook, the bridge and the stdio tap with no model, and its audit found no break ([output](tutorial-1.3.0/output.txt)).

The last Codex records are from codex-cli 0.169.0. The computer of these runs now has codex-cli 0.177.3, and no proof ran the Codex relay with that version.

From 132863d5 to ef795a02, the folders `scripts/`, `examples/` and `tests/` have no change. In `src/nookku/`, only the version and a doc link of `setup.md` changed. Thus the kind proof ran on the pod runner of this release. [results.md](../../docs/results.md#an-untrusted-gate-entry-in-its-own-pod) gives its 6 earlier runs, with the failed runs.
