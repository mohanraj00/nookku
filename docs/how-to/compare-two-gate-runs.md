# Compare 2 gate runs with a budget

Release: nookku 1.4.0. Not in a release yet: the command `nookku gate compare` comes in the next minor release.

A new version of your agent can give correct replies and be slower. This guide compares the [gate](gate-a-release.md) run of a new version, the candidate, with the gate run of the version before it, the baseline. You declare the limits in a budget file. The comparison then gives `pass`, `fail` or `inconclusive`. [SPEC.md section 7.25](../../SPEC.md#725-comparison-of-2-gate-runs) gives the rules.

The example is the toy catalogue of [examples/toy-shop-catalogue/](../../examples/toy-shop-catalogue/README.md). [scripts/proof_operation_budgets.py](../../scripts/proof_operation_budgets.py) runs these steps with 200 messages for each operation ([results](../../proofs/operation-budgets/results.json)).

## 1. Make one test for each operation

Put the messages of each operation into their own test of the gate file, for example `lookup` and `reserve`. Give each test its own [answer key](gate-a-release.md#give-a-test-its-own-answer-key). The key has the expected answer of each message. Thus a fast wrong reply is a failed attempt, not a good time.

Each message is 1 attempt. Nookku needs 72 attempts for an upper bound of p95 with the confidence 0.95, and 368 for p99 ([the formula](../../SPEC.md#725-comparison-of-2-gate-runs)). With so few attempts the bound is the slowest one, so use more, for example 200.

If you make the messages with a random generator, keep its seed.

## 2. Run the gate for each version

Run both gates on the same computer, with no other load:

```bash
nookku gate run gate.json --subject sha256:aa11
nookku gate run gate.json --subject sha256:bb22
```

Each run prints its gate ID. Do not select the best of some runs. If you need more than 1 run, use a [plan](plan-the-runs-of-a-gate.md): the comparison then shows each earlier attempt, and an earlier failed attempt of the candidate fails it.

## 3. Write the budget

Write the budget before you see the times of the candidate. The path is free, for example `budget.json`:

```json
{"v": 1,
 "gate_sha256": "<SHA-256 of gate.json>",
 "seed": "872",
 "environment": {"os": "Linux", "release": "6.8.0", "machine": "x86_64", "cpu": "<model>",
                 "cpus": 4, "python": "3.13.12", "nookku": "1.4.0"},
 "confidence": 0.95,
 "operations": [
  {"operation": "lookup", "test": "lookup",
   "script_sha256": "<SHA-256 of scripts/lookup.jsonl>",
   "answers_sha256": "<SHA-256 of keys/lookup.json>",
   "least_attempts": 200, "most_failures": 0, "most_failed_calls": 0,
   "limits": [{"stage": "reply", "percentile": 95, "most_seconds": 0.5, "most_ratio": 2}]}]}
```

- `environment` is the object `environment` in `run.json` of the baseline gate folder. Check that it is the computer that you want.
- `most_ratio` 2 permits a candidate that needs at most 2 times the time of the baseline. `most_seconds` is a fixed limit. Use one of them or both.
- `stage` is `reply` for the full reply, or `backend` for the calls of the app to its [backends](add-a-backend.md).
- `most_failed_calls` counts the calls to a backend that failed, also if the app asked again and then gave a correct reply.

These limits are values for the toy catalogue. Select your own limits for your app.

## 4. Compare

```bash
nookku gate compare budget.json --baseline <gate ID> --candidate <gate ID>
```

The end of the output for the version `slow` of the proof:

```text
Operation lookup: fail.
  baseline: 200 attempts, 0 failed, 0 retries, 0 of 200 backend calls failed, load 102.777 for each second.
  candidate: 200 attempts, 0 failed, 0 retries, 0 of 200 backend calls failed, load 27.166 for each second.
  reply p95: fail. baseline 0.006 s (from 0.006 s to 0.007 s), candidate 0.033 s (from 0.033 s to 0.035 s). Limit: most_seconds 0.5, most_ratio 2.
  reply p50: fail. baseline 0.006 s (from 0.006 s to 0.006 s), candidate 0.033 s (from 0.032 s to 0.033 s). Limit: most_ratio 1.5.
  over_limit. The p95 of reply of the candidate is over its limit.
  over_limit. The p50 of reply of the candidate is over its limit.
Operation reserve: pass.
  baseline: 200 attempts, 0 failed, 0 retries, 0 of 200 backend calls failed, load 69.825 for each second.
  candidate: 200 attempts, 0 failed, 0 retries, 0 of 200 backend calls failed, load 71.003 for each second.
  reply p95: pass. baseline 0.011 s (from 0.011 s to 0.012 s), candidate 0.011 s (from 0.011 s to 0.012 s). Limit: most_seconds 0.5, most_ratio 2.
  reply p50: pass. baseline 0.010 s (from 0.010 s to 0.010 s), candidate 0.010 s (from 0.010 s to 0.010 s). Limit: most_ratio 1.5.
Comparison verdict: fail. Budget: 574cfc65ace963bb1adf584385dc043ed871b126344691fd1d0dcab5461e602a
```

Each time has its lower and its upper bound. The limit passes only if the upper bound of the candidate keeps it against the lower bound of the baseline. It fails only if the lower bound of the candidate is above it against the upper bound of the baseline.

The exit code is 0 for `pass`, 1 for `fail` and 3 for `inconclusive`. Check the sealed result later with `nookku gate compare verify`.

## 5. Correct an inconclusive comparison

| Reason | What to do |
|---|---|
| `not_clear`, `few_attempts` | Add messages to the script, run both gates again and write the new digests into the budget. |
| `other_environment` | Run both gates again on the computer of the budget. |
| `other_gate_file`, `other_workload` | Run both gates with the files of the budget. |
| `not_checked` | Add the missing answers to the answer key. |
| `not_measured` | Use the stage `reply`, or record the backend. |
| `not_passed`, `earlier_attempt` | Correct the gate run that did not pass. |

## Limits

- The bounds assume that the attempts are independent. With a cache or a slow start, this is not true.
- A test sends 1 message at a time. The comparison shows the achieved load, but it does not test many users at the same time.
- A test stops at the first message with no reply. The messages after it count as `missing`.
- The facts of the environment do not show other programs on the computer, or the computer of a remote service.
- The comparison shows only the 2 runs that you name.
- A gate run of Nookku 1.4.0 or older, and a run with `--entry-pod`, cannot give a `pass`.
