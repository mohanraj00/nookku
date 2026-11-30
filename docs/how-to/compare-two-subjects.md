# Compare 2 builds of an agent on one case set

Release: nookku 1.0.0. Not in a release yet: the command `nookku differential` comes in the next release.

You can ship one agent behavior on 2 targets, for example a hosted build and an offline build, or 2 model versions. A differential run sends the same [scripted](../reference/glossary.md#scripted-test) cases to the 2 targets and compares the replies. Each mismatch shows the case, the field and the value of each target. The result is sealed and names the digest of each target and of the case set. [SPEC.md section 7.19](../../SPEC.md#719-differential-run) gives the format and each rule.

A differential run shows that the 2 targets agree. It does not show that they are correct. To check the answers, use an [answer key](../reference/app-spec.md#answer-key) or [gate a release](gate-a-release.md).

## Declare the 2 subjects

Each subject is a name of the config key `entries` in `.nookku/config.json`. This example is a unit converter with a hosted build and an offline build:

```json
{
  "entry": ["python3", "hosted/agent.py"],
  "entries": {
    "hosted": ["python3", "hosted/agent.py"],
    "offline": ["python3", "offline/agent.py"]
  },
  "models": []
}
```

The 2 names can be the same. Then the run shows if one [entry](../reference/glossary.md#entry) gives the same replies 2 times.

## Write the case set

The case set is a script of `nookku run --script` ([SPEC.md section 7.10](../../SPEC.md#710-scripted-tests)), for example `cases.jsonl`:

```json
{"said": "5 inches in cm?"}
{"said": "10 inches in cm?"}
```

`nookku script save` writes a script from a test.

## Select the rule

The rule uses the match rules of the answer key ([SPEC.md section 7.17](../../SPEC.md#717-answer-key)):

- `--field`: the dot path of the value in the JSON of the reply, for example `value`. Without it, the value is the full reply text.
- `--match exact`: the 2 values are strings with the same bytes.
- `--match number --tolerance T`: the 2 values are numbers, and their difference is `T` or less. A number can be a JSON number or a string with a decimal number. The compare uses decimal values, so `12.70` and `12.7` are the same number.

A case with no reply, or a reply with no value at the field, is a mismatch. Thus 2 subjects that both give no value do not agree.

## Run the 2 subjects

1. Register the egress answer of the app, as for each test (`nookku register`). The run uses one answer for the 2 tests.
2. Run the case set with the digest of each subject, for example the digest of each image:

   ```bash
   nookku differential run --script cases.jsonl --entry-a hosted --subject-a sha256:aa11 --entry-b offline --subject-b sha256:bb22 --field value --match number --tolerance 0
   ```

The hosted build replies `12.70` to case 1, and the offline build replies `12.7001`. With the tolerance 0, this is a mismatch:

```text
Subject a: Test 20261130-150023-f4e5: ~/converter/.nookku/tests/20261130-150023-f4e5
Subject a: Turns: 2 of 2 messages
Subject a: Audit: exit 0
Subject a: Trace: 0 model items in 2 turns, no findings.
Subject a: PASS
Subject b: Test 20261130-150029-3093: ~/converter/.nookku/tests/20261130-150029-3093
Subject b: Turns: 2 of 2 messages
Subject b: Audit: exit 0
Subject b: Trace: 0 model items in 2 turns, no findings.
Subject b: PASS
Differential run differential-20261130-150018-5f216946: ~/converter/.nookku/differentials/differential-20261130-150018-5f216946
Subject a: entry hosted, digest sha256:aa11, test 20261130-150023-f4e5
Subject b: entry offline, digest sha256:bb22, test 20261130-150029-3093
Mismatch, turn 1, value: a gives 12.70, and b gives 12.7001
Differential verdict: fail. Mismatches: 1. Subjects: a sha256:aa11, b sha256:bb22. Case set: sha256 b8b9022913655c3926701dd211414d8f5ea9d4021b618fc64987184165b7b8cb
```

With `--tolerance 0.001`, the same replies give the verdict `pass`. The command exits with 0 for `pass`, with 1 for `fail`, and with 2 if an argument is not valid and no test ran.

If a subject does not start, for example if its program does not exist, the run still runs the other subject. The result then has the problem `subject b did not start: <error>` and the verdict `fail`.

## Read the result

The result folder is `.nookku/differentials/<id>/`. `result.json` is plain JSON:

```json
{
 "v": 1,
 "differential": "differential-20261130-150018-5f216946",
 "verdict": "fail",
 "case_set": {"sha256": "b8b9022913655c3926701dd211414d8f5ea9d4021b618fc64987184165b7b8cb", "cases": 2},
 "rule": {"field": "value", "match": "number", "tolerance": "0"},
 "subjects": [
  {"side": "a", "entry": "hosted", "subject": "sha256:aa11", "test": "20261130-150023-f4e5"},
  {"side": "b", "entry": "offline", "subject": "sha256:bb22", "test": "20261130-150029-3093"}
 ],
 "mismatches": [
  {"turn": 1, "said": "5 inches in cm?", "field": "value", "a": "12.70", "b": "12.7001"}
 ],
 "problems": []
}
```

A CI job reads `verdict`, and compares each `subject` with the digest that it expects, because the digest is only what the caller gave.

## Replay the compare

`nookku differential verify` checks the [seal](../reference/glossary.md#seal) of the result folder and the pinned records of the 2 tests. Then it computes the compare again from these records. It runs no subject and uses no model, so it gives the same verdict, the same mismatches and the same digests:

```bash
nookku differential verify differential-20261130-150018-5f216946
```

It exits with 0 for `pass`, with 1 for `fail`, and with 2 if the result cannot be used, for example if a record of a test changed after the run.

## Limits

- Only a person runs `nookku differential run`. The [relay](../reference/glossary.md#relay) denies it from the model, with each policy. The model can run `nookku differential verify`, because it only reads.
- The run does not pin the bytes of the program of an entry. Subject a runs first with the permissions of your account, so it can change the code of subject b. Run a differential run only on code that you trust.
