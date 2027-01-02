# Plan the runs of a gate

Release: nookku 1.4.0. Not in a release yet: the command `nookku gate plan` and the option `--plan` come in the next minor release.

A live agent can pass a test in one run and fail it in the next one. If you run a [gate](gate-a-release.md) again until it is green, the last result does not show the red ones. A plan fixes 2 things before the first run: how many times each test runs, and when you can run the gate again. Nookku then writes each attempt to a local log. [SPEC.md section 7.21](../../SPEC.md#721-gate-plan) gives the rules.

[tests/test_gate_attempts.py](../../tests/test_gate_attempts.py) runs the steps of this page with a toy shop agent.

## 1. Write the plan file

Write `gates/plan.json`. The path of a gate file is relative to the folder of the plan file:

```json
{"v": 1,
 "gates": [{"path": "stock.json",
            "groups": [{"test": "stock", "runs": 5, "most_failures": 0}]}],
 "retry": {"attempts": 2, "after": ["fail"]}}
```

- `groups` names each test that runs more than 1 time. Each other test runs 1 time.
- `most_failures` is the count of the runs that can fail.
- `attempts` is the most attempts of each gate file. `after` names the outcomes that permit a new attempt: `pass`, `fail`, `inconclusive`, `error` and `no_end`. `no_end` is an attempt that stopped with no end, for example after SIGKILL.

Give each run the same start. Each run has a new [entry](../reference/glossary.md#entry) process, but Nookku does not reset a database of your app.

## 2. Fix the plan

```bash
nookku gate plan gates/plan.json --subject sha256:ab12cd34
```

The command prints the digest of the plan. The plan has the SHA-256 of each gate file, script, persona file, answer key and app spec file, and of the config and the policy.

## 3. Run the gate with the plan

```bash
nookku gate run gates/stock.json --subject sha256:ab12cd34 --plan <digest>
```

If one of these files changed after step 2, the command runs no test and names the file. The output of a passed second attempt has these lines:

```text
Attempt 2 of 2 permitted, attempts recorded locally. Attempt 1: fail.
Group stock: pass. 5 passed, 0 failed, 0 inconclusive of 5 runs. At most 0 can fail.
Upper limit of the failure rate: 45.07% (95%, one-sided, Clopper-Pearson), only if the runs are independent and have the same start.
The lines of a test and the coverage below show only run 1 of each group.
```

5 passed runs of 5 do not show that the agent never fails. With a confidence of 95%, they show only that it fails in less than 45.07% of the runs, and only if the runs are independent. With 59 passed runs of 59, the limit is 4.95% ([the values and the method](../../SPEC.md#721-gate-plan)). An inconclusive run is not a passed run.

## 4. Run the gate again

If attempt 1 failed and the plan permits a new attempt, give the reason:

```bash
nookku gate run gates/stock.json --subject sha256:ab12cd34 --plan <digest> \
  --retry-reason "The stock service had a new start."
```

## 5. Change the plan

A changed file or a changed count needs a new plan. Give the digest of the earlier plan and the reason:

```bash
nookku gate plan gates/plan.json --subject sha256:ab12cd34 \
  --previous <digest> --reason "The key has a new product."
```

The result of the next run also names the attempts of the earlier plan.

## 6. Write the release record

```bash
nookku gate release gates/release.json --gate <gate id> --plan <digest>
```

The plan selects the last attempt of each gate file. If you name an earlier green result, the release verdict is `fail`. The record has a copy of the log.

## Limits

- The log is local. A person with access to the files can delete it, and a gate run with no `--plan` adds no row. Thus the output says `attempts recorded locally`. It does not say that there is no other attempt.
- A test of a group cannot be in a total limit, in an [access group](check-the-access-of-a-customer.md), or in a [required case](list-the-required-cases.md) with `must_pass`. These rules read 1 run of a test.
- A plan with a group takes no `--entry-account` and no `--entry-pod`.
- The plan does not have the files of your agent. The subject names the agent, so give the digest of the real build.
