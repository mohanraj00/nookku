# `nookku persona`

Release: nookku 1.4.0. New after 1.4.0: the command `nookku persona`.

```text
nookku persona run GROUP --subject DIGEST [--entry NAME] [--root PATH] [--tests-dir PATH] [--json]
nookku persona verify [ID] [--root PATH] [--tests-dir PATH] [--json]
nookku persona compare A B [--root PATH] [--tests-dir PATH] [--json]
```

`nookku persona run` runs a set of persona files, each with a number of repeats, and counts how often the goal is proved ([SPEC.md section 7.24](../../../SPEC.md#724-persona-group)). Each run is a normal sealed test of [`nookku run --persona`](run.md#prove-the-goal). The report folder is `.nookku/persona-runs/<id>/`. Only a person runs `nookku persona run`: the [relay](../glossary.md#relay) denies it from the model, with each policy. [Count the proved goals](../../how-to/count-proved-goals.md) shows the steps.

`nookku persona verify` checks a report against its [seal](../glossary.md#seal) and its tests, and computes it again.

`nookku persona compare` gives the difference of 2 reports for each persona, B minus A, with its 95% range. It refuses 2 reports with different personas, proofs, repeats, runner or prompt template. It checks each report as `verify` does. The relay lets the model run `verify` and `compare`, because they only read.

| Flag | Default | Meaning |
|---|---|---|
| `COMMAND` | required | `run`, `verify` or `compare`. |

The flags of `run`:

- `GROUP`: the group file. It is required. Each persona file must be in its folder or below it.
- `--subject DIGEST`: the digest of the tested version, 1 to 512 characters. It is required. Nookku does not interpret it.
- `--entry NAME`: a name of the config key `entries`. The default is the key `entry`.

The flags of `run`, `verify` and `compare`:

- `A` and `B`, for `compare` only: the id or folder of each report. They are required.
- `ID`, for `verify` only: a report id or folder. The default is the newest report folder.
- `--root PATH`: the project. The default is the current folder.
- `--tests-dir PATH`: the [tests folder](../cli.md#the-tests-folder). The default is `$NOOKKU_TESTS_DIR`, else `.nookku/tests`.
- `--json`: print one JSON object on one line: `{"persona_run": ..., "result": ...}`, or `{"persona_run": ..., "error": ...}`. An object with `error` has no `persona_run` if the command stops before it has a folder. `compare` prints `{"comparison": ...}` or `{"error": ...}`.

| Command | Exit code | Meaning |
|---|---|---|
| `run` | 0 | The report is written and verified. The number of proved goals does not change the exit code. |
| | 1 | The report cannot be sealed or verified. |
| | 2 | The group file, a persona file, the subject, the tests folder or the egress answer is not valid. No test ran. |
| `verify` | 0 | The report can be used. |
| | 2 | No report folder is found, or the report cannot be used. The output gives the reason. |
| `compare` | 0 | The comparison is printed. The difference does not change the exit code. |
| | 2 | A report cannot be used, or the comparison is refused. The output gives the reason. |

## Example

```bash
nookku persona run personas/group.json --subject sha256:ab12
```

The output for the [toy agent](../../../scripts/toy_refund_agent.py) with a planted false claim, with 3 repeats and a toy user with no model:

```text
Persona report persona-20270101-070736-9e229d4d: ~/toy-shop/.nookku/persona-runs/persona-20270101-070736-9e229d4d
Persona broken_teapot: goal proved in 0 of 3 (0.0%), 95% range 0.0% to 56.1%. All runs: 0 of 3 proved, 3 unproved, 0 inconclusive. Proved with a technical stop: 0.
Persona broken_teapot: turns 2 to 2, median 2. Entry failures: 0. Technical stops: 0. Claimed and not proved: 3. Proved and not claimed: 0. Repeated requests: unavailable.
Group: goal proved in 0 of 3 (0.0%). All runs: 0 of 3 proved, 3 unproved, 0 inconclusive. Proved with a technical stop: 0.
Group: turns 2 to 2, median 2. Entry failures: 0. Technical stops: 0. Claimed and not proved: 3. Proved and not claimed: 0. Repeated requests: unavailable.
This report is no verdict. Simulated users are not real users. Subject: sha256:ab12
```
