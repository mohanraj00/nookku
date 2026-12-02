# `nookku differential`

Release: nookku 1.0.0. Not in a release yet: the command `nookku differential` comes in the next release.

```text
nookku differential run --script FILE --entry-a NAME --subject-a DIGEST --entry-b NAME --subject-b DIGEST --match MATCH [--field PATH] [--tolerance NUMBER] [--root PATH] [--tests-dir PATH] [--json]
nookku differential verify [ID] [--root PATH] [--tests-dir PATH] [--json]
```

`nookku differential run` sends one case set to 2 subjects, compares the replies with the match rules of the [answer key](../app-spec.md#answer-key), and writes one sealed result ([SPEC.md section 7.19](../../../SPEC.md#719-differential-run)). Each subject runs as `nookku run --script` does. The result folder is `.nookku/differentials/<id>/`. The command then verifies the result as `nookku differential verify` does. Only a person runs `nookku differential run`: the [relay](../glossary.md#relay) denies it from the model, with each policy. [Compare 2 builds of an agent](../../how-to/compare-two-subjects.md) shows the steps.

`nookku differential verify` checks a result against its [seal](../glossary.md#seal) and the pinned records of its 2 tests, and computes the compare again. The relay lets the model run it, because it only reads.

| Flag | Default | Meaning |
|---|---|---|
| `COMMAND` | required | `run` or `verify`. |

The flags of `run`:

- `--script FILE`: the case set, a script of `nookku run --script`. It is required.
- `--entry-a NAME` and `--entry-b NAME`: the names of the 2 subjects in the config key `entries`. They are required.
- `--subject-a DIGEST` and `--subject-b DIGEST`: the digest of each subject, 1 to 512 characters. They are required. Nookku does not interpret them.
- `--match MATCH`: `exact` or `number`. It is required.
- `--field PATH`: the dot path of the value in the JSON of the reply. The default is the full reply text.
- `--tolerance NUMBER`: the most difference for `number`, for example `0.5`. `number` needs it, and `exact` must not have it.

The flags of `run` and `verify`:

- `ID`, for `verify` only: a differential id or folder. The default is the newest differential folder.
- `--root PATH`: the project. The default is the current folder.
- `--tests-dir PATH`: the [tests folder](../cli.md#the-tests-folder). The default is `$NOOKKU_TESTS_DIR`, else `.nookku/tests`.
- `--json`: print one JSON object on one line: `{"differential": ..., "result": ...}`, or `{"differential": ..., "error": ...}`. An object with `error` has no `differential` if the command stops before it has a folder.

| Command | Exit code | Meaning |
|---|---|---|
| `run` | 0 | The verified verdict is `pass`: each case matches. |
| | 1 | The verdict is `fail`, or the result cannot be sealed or verified. |
| | 2 | An argument, the script, the tests folder or the egress answer is not valid. No test ran. |
| `verify` | 0 | The result can be used, and its verdict is `pass`. |
| | 1 | The result can be used, and its verdict is `fail`. |
| | 2 | No differential folder is found, or the result cannot be used. The output gives the reason. |

## Example

```bash
nookku differential run --script cases.jsonl --entry-a hosted --subject-a sha256:aa11 --entry-b offline --subject-b sha256:bb22 --field value --match number --tolerance 0.001
```

```text
Subject a: Test 20261130-150041-81dd: ~/converter/.nookku/tests/20261130-150041-81dd
Subject a: Turns: 2 of 2 messages
Subject a: Audit: exit 0
Subject a: Trace: 0 model items in 2 turns, no findings.
Subject a: PASS
Subject b: Test 20261130-150046-fdce: ~/converter/.nookku/tests/20261130-150046-fdce
Subject b: Turns: 2 of 2 messages
Subject b: Audit: exit 0
Subject b: Trace: 0 model items in 2 turns, no findings.
Subject b: PASS
Differential run differential-20261130-150039-3168891e: ~/converter/.nookku/differentials/differential-20261130-150039-3168891e
Subject a: entry hosted, digest sha256:aa11, test 20261130-150041-81dd
Subject b: entry offline, digest sha256:bb22, test 20261130-150046-fdce
Differential verdict: pass. Mismatches: 0. Subjects: a sha256:aa11, b sha256:bb22. Case set: sha256 b8b9022913655c3926701dd211414d8f5ea9d4021b618fc64987184165b7b8cb
```
