# Release proofs of 1.3.0

This page gives the runs of the 1.3.0 release candidate ([#841](https://github.com/mohanraj00/nookku/issues/841)). The spec version stays 1.0.

## The gate comparison with 1.2.0

On 2026-12-11 (local date), I ran the same toy shop gates with nookku 1.2.0 and with the 1.3.0 release candidate, on macOS with Python 3.13.12 and with no model. Each version was in its own virtual environment outside the checkout. 1.2.0 came from a `git archive` of the tag `v1.2.0`. For each gate file, the 2 versions ran `nookku gate run` in the same project, and then each version ran `nookku gate verify` on each gate folder.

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

This is 1 run of each gate on 1 computer. It did not test a gate of the second account (`--entry-account`), because that mode needs Linux.
