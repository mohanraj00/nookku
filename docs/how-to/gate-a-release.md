# Gate a release with a set of tests

Release: nookku 1.4.0. New in 0.7.0: the refusal of a gate file with the test key `answer_key`. New in 1.3.0: the test key `answers` of a gate file. New in 1.4.0: the key `variants` of a gate file. Not in a release yet: the summary of what a result covers comes in the next minor release.

A gate run runs a declared set of [scripted tests](../reference/glossary.md#scripted-test) and writes one sealed result. The result has the verdict of each test, one aggregate verdict and the subject digest that you give, for example the digest of the image that you test. [SPEC.md section 7.15](../../SPEC.md#715-gate-run) gives the format and each check.

## Write the gate file

Put the gate file and the scripts in the project. The paths are relative to the folder of the gate file.

```json
{
  "v": 1,
  "tests": [
    {"name": "refund", "script": "scripts/refund.jsonl", "entry": "shop"},
    {"name": "price", "script": "scripts/price.jsonl", "limits": {"agent_error": 0}}
  ]
}
```

- `name` names the test in the result.
- `script` is a script of `nookku run --script` ([SPEC.md section 7.10](../../SPEC.md#710-scripted-tests)). `nookku script save` writes one from a test.
- `entry` is optional, a name of the config key `entries`.
- `limits` is optional. It adds limits to the `Verdict` table of the app spec. Only the checks of the [trace](../reference/glossary.md#trace) can have a limit. A model issue class, for example `tone`, cannot.

## Check the answers with an answer key

A test of a gate file has no key `answer_key`. The app spec declares the answer key, and each test with that spec checks it, if the test does not name [its own key](#give-a-test-its-own-answer-key) ([app-spec.md](../reference/app-spec.md#answer-key), [SPEC.md section 7.17](../../SPEC.md#717-answer-key)). Add the section `Answer key` to the app spec, for example the toy shop key of stock counts:

```markdown
## Answer key

| File | Field | Match | Tolerance |
|---|---|---|---|
| `keys/stock.json` | `count` | number | 0.5 |
```

Then give the test a limit of `answer_key_mismatch`. With the limit 0, one reply that does not match its answer fails the test:

```json
{"name": "stock", "script": "scripts/stock.jsonl", "limits": {"answer_key_mismatch": 0}}
```

- The check compares each answer with no model, so the same record gives the same result again. A new run of a live agent can give another reply, and then another result ([what a green gate means](#what-a-green-gate-means)).
- A key that the check cannot use fails the test with each limit.
- To stop the [harness model](../reference/glossary.md#harness-model) from a read of the key, run `nookku policy set answer_keys keys/stock.json`.
- Nookku 0.6.2 and older accepted the key `answer_key` in a test, and the test always failed. In 0.7.0, `nookku gate run` refuses such a gate file, runs no test and exits with 2. The error names the `Answer key` section. Remove the key from the test and declare the key in the app spec.

## Give a test its own answer key

One project can have more than one answer key, for example one key for each group of cases. A test names its own key with the key `answers`, and the app spec does not change ([SPEC.md section 7.15](../../SPEC.md#715-gate-run), "The answer key of a test", [#806](https://github.com/mohanraj00/nookku/issues/806)). The toy shop has one app spec, one [entry](../reference/glossary.md#entry) and these key files:

- `keys/stock.json`: questions about stock counts, with the rule `number`;
- `keys/refusals.json`: questions that the shop must refuse, with the rule `exact` on the field `outcome`.

One gate file has one test for each key:

```json
{"v": 1, "tests": [
 {"name": "stock", "script": "scripts/stock.jsonl",
  "limits": {"answer_key_mismatch": 0, "answer_key_missing": 0},
  "answers": {"file": "keys/stock.json", "field": "count", "match": "number", "tolerance": "0.5"}},
 {"name": "refusals", "script": "scripts/refusals.jsonl",
  "limits": {"answer_key_mismatch": 0, "answer_key_missing": 0},
  "answers": {"file": "keys/refusals.json", "field": "outcome", "match": "exact"}}]}
```

- `file` is the path of the key file, relative to the folder of the gate file. The file has the form of each key file ([app-spec.md](../reference/app-spec.md#answer-key)).
- `match`, `tolerance` and `field` are the rule of the key, as the columns `Match`, `Tolerance` and `Field` of the `Answer key` table give it. `tolerance` is a string, for example `"0.5"`. `number` needs it, and `exact` must not have it. `field` is optional.
- A test with `answers` checks only the questions of its own key. Thus the test `stock` gets no `answer_key_missing` [finding](../reference/glossary.md#findings) for a question of `keys/refusals.json`.
- A test with no `answers` uses the key of the app spec, as before. A gate file with no key `answers` gives the same result as before.
- Protect the keys from the [harness model](../reference/glossary.md#harness-model) before the run: `nookku policy set answer_keys keys`. The path of a folder protects each key file in it. If the policy key does not protect the key file of a test, the run refuses the gate file.
- The run reads each key file before the first test. If it cannot use a key file, it refuses the gate file: it runs no test, writes no folder and exits with 2. The error names the test.
- The [seal](../reference/glossary.md#seal) covers the key of each test. The gate folder has the copy `inputs/<name>/answers.json`, and the [test folder](../reference/glossary.md#test-folder) has `answer_key.json`. The result of the test has the check `answers`, and `nookku gate verify` computes it again. Thus a changed copy makes the result unusable.
- The gate file version stays 1. Nookku 1.2.0 and older refuse a gate file with the key `answers`, run no test and exit with 2.

## Compare a test with a base test

A replay check compares the replies of a new test with the replies of an older test, turn by turn, byte for byte. It uses no model. Give the test id of the older test and the most changed turns:

```json
{"name": "refund", "script": "scripts/refund.jsonl", "replay": {"base": "20261101-101500-3f2a", "changed": 0}}
```

- `base` is a [test folder](../reference/glossary.md#test-folder) in the tests folder. The gate run does not run it again. Before the first test starts, the run pins the SHA-256 of its [relay](../reference/glossary.md#relay) and [tap records](../reference/glossary.md#tap-record).
- The check `missing_base` fails if the base test does not exist or its [seal](../reference/glossary.md#seal) is not intact.
- The check `changed_turns` fails if more turns changed than `changed`. The text names each changed turn, and `result.json` records the base test id, the new test id and the count.
- To see the words that changed, run `nookku replay` with the same script and `--base`.

A new version can give the same replies and do another thing, for example charge another total. To find this, declare the records of your app in a [`Compared records`](../reference/app-spec.md#compared-records) table of the app spec. The gate then adds the check `changed_records` to each test with a replay check. It fails if a declared field is not the same as in the base test, or if the 2 tests have no such record. To permit a change, give the class a limit in the test, for example `"limits": {"replay_record_changed": 1}`. The toy shop of [examples/toy-shop-records/](../../examples/toy-shop-records/README.md) shows a changed receipt behind an equal reply. This check is not in a release yet.

## Run a test with the recorded responses of its base test

A live test calls each backend and each model API of the app. A recorded test gets the responses that its base test recorded, so it calls no backend and no model provider ([SPEC.md section 7.15](../../SPEC.md#715-gate-run), "Recorded tests"). Add `"recorded": true` to the replay check:

```json
{"name": "refund", "script": "scripts/refund.jsonl", "replay": {"base": "20261101-101500-3f2a", "changed": 0, "recorded": true}}
```

- The test runs as `nookku replay --recorded` does ([replay.md](../reference/commands/replay.md)). A changed reply gives the [finding](../reference/glossary.md#findings) `replay_changed`, and a request with no recorded response gives the finding `replay_miss`. The default limit of each class is 0, so each one fails the check `verdict`.
- The base test must have an intact [seal](../reference/glossary.md#seal). Else the test does not run, and the check `missing_test` fails.
- The run pins the manifest and the records of the base test before the first test starts. The check `recorded` fails if the new test did not use these records.
- In `result.json`, the `replay` of a recorded test has `"recorded": true`, and the output line of the test has the text `recorded backends of <base>`. A test with no such key is a live test.
- A gate file can have live tests and recorded tests. For example, make the base tests with one live gate run each week. Then run the recorded tests for each release. If a recorded test has a miss after an intended change of the app, run that test live to make a new base.
- Nookku 1.0.0 and older refuse a gate file with the key `recorded` and run no test.

## Limit the total of one check

A gate limit is the most findings of one check in one test. A total limit is the most findings of one check in all tests of the gate file, or in a group of its tests ([SPEC.md section 7.15](../../SPEC.md#715-gate-run), "Total limits"). Use it for a pass bar that is a total, for example "at most 1 answer key mismatch in the refusal tests":

```json
{"v": 1,
 "tests": [
  {"name": "stock_teapot", "script": "scripts/stock_teapot.jsonl"},
  {"name": "stock_mug", "script": "scripts/stock_mug.jsonl"},
  {"name": "refuse_gift", "script": "scripts/refuse_gift.jsonl"},
  {"name": "refuse_price", "script": "scripts/refuse_price.jsonl"}],
 "groups": {
  "stock": ["stock_teapot", "stock_mug"],
  "refusals": ["refuse_gift", "refuse_price"]},
 "totals": [
  {"check": "answer_key_mismatch", "most": 0, "group": "stock"},
  {"check": "answer_key_mismatch", "most": 1, "group": "refusals"}]}
```

- A total limit with no `group` counts all tests of the gate file. A test can be in more than one group.
- `most` is a count. A rate or a percentage is not a total limit.
- `result.json` gives the count, the limit and the verdict of each total in `totals`. A total above its limit makes the gate fail, and `problems` has the text, for example `The total of answer_key_mismatch in the group refusals is 2, the limit is 1.`
- If a test of a total did not run, failed before its verdict or is inconclusive, the total is not provable and has no count. The gate then does not pass.
- A test with an adjudication fails the check `verdict` of a gate result, so an adjudication does not lower a total. Change the key or the agent, and run the gate again.
- `nookku gate verify` computes each total again from the sealed records of the tests.
- Nookku 1.0.0 and older refuse a gate file with the key `groups` or `totals` and run no test.

## Test a set of personas

A persona set is a gate file with one test for each persona ([ADR 0002](../contributing/adr/0002-seeded-faults-personas-answer-keys-verifiers.md#decision-2-persona-sets-547-and-the-simulated-user-520)). The `name` of the test names the persona, and `persona` gives a persona file with the form of `nookku run --persona` ([cli.md](../reference/commands/run.md)):

```json
{"v": 1, "tests": [
 {"name": "new_customer", "script": "scripts/new_customer.jsonl", "persona": "personas/new_customer.json"},
 {"name": "return_customer", "script": "scripts/return_customer.jsonl", "persona": "personas/return_customer.json", "replay": {"base": "20261101-101500-3f2a", "changed": 0}},
 {"name": "short_sentences", "script": "scripts/short_sentences.jsonl", "persona": "personas/short_sentences.json"}
]}
```

1. Run each persona one time with a simulated user: `nookku run --persona personas/return_customer.json`.
2. Save the test as a script: `nookku script save <test id>`. The command writes `.nookku/scripts/<test id>.jsonl`. Copy the file to `gates/scripts/return_customer.jsonl`.
3. Add the test of the persona to the gate file. The gate run sends the messages of the script, so each run sends the same messages. The agent can still give another reply. The gate run never starts a simulated user. It refuses a persona file with the key `proofs`, so give the gate a copy with no `proofs`.

`result.json` gives the verdict and the checks of each test, and `persona` gives the persona, the goal and the SHA-256 of the copy. The output line of each test names its persona. If a persona file is not valid, its test does not run, and the check `missing_test` fails. To compare each persona with an earlier run, give each test a replay check.

## Check a proof file

A gate run can also check a file that a test or an analysis made, for example a measure report. Add the list `proofs` next to `tests`:

```json
"proofs": [{"path": "reports/measure.json", "max_age": 86400, "bound": {"field": ["error_bound"], "most": 0.05}}]
```

- `path` is relative to the folder of the gate file. The run reads the file after the last test, and the seal covers its copy.
- `max_age` is the most age of the file in seconds. An older file fails with the reason `stale`.
- `bound` is optional. `field` gives the keys of a number in the JSON file. A value above `most` fails with the reason `above_limit`.
- A file that the run cannot read fails with the reason `missing`.
- A proof file has the trust of the process that wrote it. The check shows only the bytes at `path` at the time of the read, and the read follows links. Thus let only a trusted step write the file and each folder of its path.

## Run the set

1. Register the egress answer of the app, as for each test (`nookku register`). The gate run uses one answer for all of its tests.
2. Run the gate with the digest of the thing that you test:

   ```bash
   nookku gate run gates/gate.json --subject "sha256:ab12cd34"
   ```

The command prints the lines of each test, one line for each test and the aggregate verdict. It exits with 0 if the aggregate verdict is `pass`, with 1 if it is `fail`, with 3 if it is `inconclusive`, and with 2 if no test ran.

A test is inconclusive if a call failed for a cause outside the app, and no good call followed it: the model provider gave the HTTP status 429, or a service of the test refused the connection ([SPEC.md section 8.13](../../SPEC.md#813-outside-failures)). An inconclusive result is not a pass and not a fail. Stop the release job, and run the gate again when the limit is gone or the service runs.

The result folder is `.nookku/gates/<gate id>/`. In CI, set `NOOKKU_HOME` to a folder that the job can write, because the copy of the seal goes there. The later steps of the job can also write this folder, and in the default mode the tested code can too. The copy does not show a change by them. Thus upload the gate folder, the tests folder and `$NOOKKU_HOME/seals/` as an artifact right after the gate run. Then verify the result in a later job that only verifies ([the trust model](../reference/gate-result.md#the-trust-model)).

## What a green gate means

The recorded runs of the declared tests met the declared limits. It does not say that the agent is correct in general.

These are 3 separate cases:

- **The same record.** `nookku gate verify` reads the sealed records again and uses no model. The same record gives the same result.
- **A new live run.** `nookku gate run` sends the messages again. A live agent can give another reply, so the result can be different.
- **A recorded test.** The app runs again and gets [the recorded responses of its base test](#run-a-test-with-the-recorded-responses-of-its-base-test). It calls no backend and no model provider, but the code of the app runs again.

`nookku gate run` and `nookku gate verify` print a summary before the verdict ([SPEC.md section 7.15](../../SPEC.md#715-gate-run), "What a result covers"). For example, a test asks 3 questions, and the answer key has 1 of them. The agent gives the same reply to the 2 other questions, and the only limit is `answer_key_mismatch`:

```text
What this result covers:
Tests that ran: 1 live, 0 recorded.
Checks with a limit: 1 (answer_key_mismatch).
Findings with no limit: 1 (repeated_reply).
Graded turns: 1 of 3.
Limits on a check with no source: 0.
Gate verdict: pass. Subject: sha256:ab12cd34
```

| Line | What to do |
|---|---|
| `Findings with no limit` is not 0 | Read the [findings](../reference/glossary.md#findings) of the test. To make such a finding fail the gate, add a limit of its check. |
| `Graded turns` is less than all the turns | No answer key checked the other replies. Add their questions to the key, or accept that the gate does not check them. |
| `Limits on a check with no source` is not 0 | The limit passes because the test has no record that the check can read. Add the source, for example a backend proxy, or remove the limit. |
| `Tests not in these counts` | The test did not run, or its records cannot be used. Its output line gives the reason. |

The summary changes no verdict and no exit code, and the JSON output does not have it. It does not tell which behavior has no test. [A list of required cases](list-the-required-cases.md) does.

## Read the result in a CI job or a rollout controller

`result.json` is plain JSON, so a reader needs no Nookku process. [Gate a rollout on a gate result](gate-a-rollout.md) names each file and each field that a controller reads, with an example. Do these steps:

1. Read the aggregate verdict and the subject:

   ```bash
   jq -r '.verdict, .subject' .nookku/gates/<gate id>/result.json
   ```

2. Compare the subject with the digest that you expect. Do not trust the subject alone. It is only the text that the caller gave.
3. Compare the SHA-256 of `result.json` with the copy of the seal:

   ```bash
   shasum -a 256 .nookku/gates/<gate id>/result.json
   jq -r '.files["result.json"]' "$NOOKKU_HOME/seals/<gate id>.json"
   ```

Step 3 shows only that `result.json` did not change after the seal. It does not check the test folders. For a full check, run `nookku gate verify` on a machine that has the gate folder, the tests folder and the copies of the seals:

```bash
nookku gate verify <gate id>
```

It exits with 0 if the result can be used and its verdict is `pass`, with 1 for `fail`, with 3 for `inconclusive`, and with 2 if the result cannot be used. For an inconclusive result, the output gives the count of the inconclusive tests. A later `nookku trace` of a test of the gate changes the seal of the test, so the gate result then cannot be used.

## Bind the gate results of a release

A release often needs more than one gate file for the same subject, for example `gates/stock.json` for the answers and `gates/refusals.json` for the refusals. Each gate run gives its own result. A release record binds them, so that a later step can show 3 facts: the record uses one gate result for each required gate file, these results have the same subject, and no named gate result changed after the record ([SPEC.md section 7.20](../../SPEC.md#720-release-record)).

The record does not list a gate result that you did not name. For example, `gates/stock.json` failed, passed and failed on one subject, and you name only the result that passed. The record then has the verdict `pass`, and it does not show the 2 failed results ([test](../../tests/test_gate_coverage.py)). To select the last attempt and to show the earlier ones, [plan the runs](plan-the-runs-of-a-gate.md) and give `--plan`.

1. Run each gate file on the subject, and keep each gate ID that the command prints.
2. Write the release file `gates/release.json`. Give each required gate file by its path and its SHA-256:

   ```bash
   shasum -a 256 gates/stock.json gates/refusals.json
   ```

   ```json
   {"release": "shop-2.4.0", "subject": "sha256:ab12cd34",
    "gates": [{"path": "gates/stock.json", "sha256": "<sha256 of stock.json>"},
              {"path": "gates/refusals.json", "sha256": "<sha256 of refusals.json>"}]}
   ```

3. Write the release record. Name each gate result with `--gate`:

   ```bash
   nookku gate release gates/release.json --gate <gate id of stock> --gate <gate id of refusals>
   ```

The command never selects a gate result by time, so name the gate result of the last run of each gate file. It refuses a gate result that `nookku gate verify` cannot use, a gate result of another subject, a gate result of a gate file that the release file does not require, and a second gate result of one gate file. The release verdict is `pass` only if each required gate file has one gate result with the verdict `pass`. A refused gate result or a required gate file with no gate result makes the verdict `fail`. An `inconclusive` gate result with no `fail` makes it `inconclusive`. The command exits with 0 for `pass`, with 1 for `fail`, with 3 for `inconclusive`, and with 2 if the release file or a gate ID is not valid.

The record folder is `.nookku/releases/<record id>/`. Upload it with the gate folders, the tests folder and `$NOOKKU_HOME/seals/`. In the later job, check the record:

```bash
nookku gate release verify <record id>
```

It verifies each named gate result again and computes the record again. If a `result.json` of a named gate result changed after the record, the record cannot be used, and the command exits with 2.

## Limits

- Only a person or CI runs `nookku gate plan`, `nookku gate run` and `nookku gate release`. The relay denies them from the model, with each policy.
- By default, the gate trusts the tested code. A tested [entry](../reference/glossary.md#entry) runs with the permissions of the account, so it can change a record before the seal. Run a default gate only on code that you trust ([the trust model](../reference/gate-result.md#the-trust-model)). For other code, [run the entry as a second account](gate-untrusted-code.md) on Linux.
- In 0.7.0, `nookku gate verify` cannot use a gate folder of Nookku 0.6.2 or older whose `gate.json` has the key `answer_key`. It exits with 2. Run the gate again with 0.7.0.
