# The gate result contract

Release: nookku 1.4.0.

A rollout controller reads the result of a gate run to decide if it promotes a new version of an app. This page is the contract of that result, version 1: the fields, their types, the rule of the controller, the exit codes, the JSON output of `nookku gate verify` and the rule for a change ([#713](https://github.com/mohanraj00/nookku/issues/713)). [SPEC.md section 7.15](../../SPEC.md#715-gate-run) gives each rule of a gate run. [Gate a rollout on a gate result](../how-to/gate-a-rollout.md) shows the steps with an example.

A controller reads 2 files. It needs no Nookku code.

- `result.json` in the gate folder, `.nookku/gates/<gate id>/`. It is one JSON object, in UTF-8.
- The copy of the [seal](glossary.md#seal), `$NOOKKU_HOME/seals/<gate id>.json`. It is outside the gate folder.

## The fields of `result.json`

A controller reads these 6 fields. Each of them is always in the result.

| Field | Type | Value |
|---|---|---|
| `v` | integer | The format version of the result: `1`. |
| `verdict` | string | `pass`, `fail` or `inconclusive`. No other value. |
| `subject` | string or null | The digest that the caller gave to `nookku gate run --subject`: 1 to 512 characters. `null` only if the ledger has no valid subject. Then the verdict is `fail`. |
| `gate` | string | The gate id. It is the name of the gate folder and of the copy of the seal. |
| `reasons` | list of objects | Empty if the verdict is not `fail`. Each object is `{"test": string, "check": string}` for a check of a test that fails, or `{"proof": string, "check": string}` for a failure of a proof file. |
| `problems` | list of strings | Empty if the verdict is not `fail`. Each string is a problem of the ledger of the run, of a total limit, of a required case or of a fault variant. |

The result also has these fields. The contract fixes their names and their types. Their items can get new optional fields, and SPEC.md section 7.15 gives the items.

| Field | Type | In the result |
|---|---|---|
| `gate_sha256` | string | Always. The SHA-256 of the gate file. |
| `entry_trust` | object | Only if the [entry](glossary.md#entry) used the untrusted mode. The value is `{"mode": "untrusted", "runner": "account"}` or `{"mode": "untrusted", "runner": "pod"}`. A missing field makes no claim about the trust of the entry. |
| `tests` | list of objects | Always. One object for each declared test. |
| `proofs` | list of objects | Only if the gate file has the key `proofs`. |
| `inconclusive` | list of objects | Only if a test is inconclusive. |
| `totals` | list of objects | Only if the gate file has the key `totals`. |
| `cases` | object | Only if the gate file has the key `cases`. The state of each [required case](../how-to/list-the-required-cases.md), and the cases that an earlier list had. |
| `normal_verdict` | string | Only if the gate file has the key `variants`. The verdict of the subject with no [fault variant](../how-to/check-that-a-gate-finds-a-fault.md): `pass`, `fail` or `inconclusive`. |
| `variants` | list of objects | Only if the gate file has the key `variants`. One object for each fault variant. |
| `plan` | object | Only if the run has a [plan](../how-to/plan-the-runs-of-a-gate.md). The digest of the plan, the number of the attempt, and the earlier attempts that the local log has. |
| `groups` | list of objects | Only if the run has a plan. One object for each group of runs: the counts, the verdict and the tests. |
| `access` | list of objects | Only if the gate file has the key `access`. The result of each [access group](../how-to/check-the-access-of-a-customer.md). |

## The field of the copy of the seal

The copy is a JSON object. A controller reads 1 field of it.

| Field | Type | Value |
|---|---|---|
| `files["result.json"]` | string | The SHA-256 of the bytes of `result.json` at the time of the seal, as 64 lowercase hexadecimal characters. `files` is an object. |

[The trust model](#the-trust-model) gives what the copy shows and what it does not show.

## The trust model

The gate has 2 modes, and each one has its own claim. [Gate code that you do not trust](../how-to/gate-untrusted-code.md) gives the setup of the untrusted entry mode.

### The default mode

The gate trusts the tested code ([SPEC.md section 7.15](../../SPEC.md#715-gate-run), "Known limit of the default mode: the gate trusts the tested code"). A tested [entry](glossary.md#entry) runs with the permissions of the account that runs the gate. The gate does not pin the bytes of the program that an entry starts. Thus the tested code can change a record, the code of a later test or the gate folder before the seal.

A pass shows that the sealed records of the declared tests meet the checks of the gate file. It does not show that the tested code did not change these records. Nookku is not a security boundary ([limits.md](../limits.md)).

The gate result and its seal show only what the [bridge](glossary.md#bridge) collected from the tested entry. The entry is trusted code. A pass proves nothing against a hostile entry, also if the entry cannot write `$NOOKKU_HOME`. A [proof file](../how-to/gate-a-release.md#check-a-proof-file) has the trust of the process that wrote it, and the read of the file follows links.

The seal and its copy show a change to the gate folder after the seal. They do not show a change by the tested code before the seal. The copy shows a later change only if the tested code and the later steps cannot write the place of the copy.

In a CI job, the tested entry and the later steps of the job run with an account that can write `$NOOKKU_HOME`. Thus keep the copy where the later steps cannot change it. For example, upload the gate folder, the tests folder and `$NOOKKU_HOME/seals/` as an artifact right after the gate run. Then run `nookku gate verify` in a later job that only verifies. Nookku does not protect the copy from the account that runs the gate.

Run a gate in the default mode only on code that you trust, for example in a new CI checkout of the subject, and put the digest of that code in `--subject`.

### The untrusted entry mode

For a result with `entry_trust`, the gate verifies the mode, the runner and the stop proof in the sealed manifests. `runner` is `account` for an entry under a second account, and `pod` for an entry in its own pod. The 2 runners depend on different parts of the platform ([SPEC.md section 7.15](../../SPEC.md#715-gate-run), "The trust claim of each mode"). A consumer that requires one runner compares `entry_trust.runner` with that runner. Each test row has `entry_supplied`, the sorted names of its limited checks that trusted items alone do not show pass. Verify requires each list to be present and correct. The text output names each test with a nonempty list and its checks. Use `gate verify --entry-trust untrusted --no-entry-supplied` to require the mode and refuse a nonempty list. A release also refuses a nonempty list. A proof file that the entry account can change fails with `missing`.

The stdio MCP rows show what the wrapper passed on. The server runs as the entry account and its answers are entry-supplied. The entry can start the server directly, so a missing row does not show that no call occurred. [SPEC.md section 7.15](../../SPEC.md#evidence-of-an-untrusted-entry)

A server that repeats its input can give a trusted row with text that the entry selected. An `entry_supplied` name makes no claim that the evidence is false.

The release record copies `entry_trust` into the row of each gate whose verified result has the field. See [SPEC.md section 7.15](../../SPEC.md#715-gate-run) and [section 7.20](../../SPEC.md#720-release-record).

## The rule of the controller

Promote the new version only if each of these is true. Else stop the rollout.

1. `result.json` is a JSON object, and `v` is the integer 1.
2. The SHA-256 of the bytes of `result.json` is `files["result.json"]` of the copy of the seal.
3. `subject` is the digest of the new version. The controller computes this digest itself.
4. `verdict` is the string `pass`.

A controller that can run a command can use the exit code 0 of `nookku gate verify <gate id>` in place of steps 1, 2 and 4. It still does step 3.

## The exit codes

| Code | `nookku gate run` | `nookku gate verify` |
|---|---|---|
| 0 | The verified verdict is `pass`. | The result can be used, and its verdict is `pass`. |
| 1 | The verdict is `fail`, or the result cannot be sealed or verified. | The result can be used, and its verdict is `fail`. |
| 2 | An input is not valid. No test ran. | No gate folder is found, or the result cannot be used. |
| 3 | The verdict is `inconclusive`. Run the gate again. | The result can be used, and its verdict is `inconclusive`. |

Only the exit code 0 is a pass. [The page of `nookku gate`](commands/gate.md) gives each flag and the output.

## The JSON output of `nookku gate verify`

A controller that can run a command uses this form. With no gate id, it reads the newest gate folder of the project `<dir>`:

```bash
nookku gate verify --root <dir> --json
```

The newest gate folder is the folder in `.nookku/gates/` with the latest modification time. It is not always the folder of the last gate run:

- A gate run that exits with 2 writes no gate folder.
- A CI cache or a copy can keep the gate folders of an earlier job.
- A change in an old gate folder gives that folder a new modification time.

Thus the form with no gate id can read an older result of the same subject, and that result can be a pass. Give the gate id that the current `nookku gate run` printed, in its line `Gate <gate id>: <path>`. With `--json`, `nookku gate run` gives the path of the gate folder in `gate`, and `nookku gate verify` also accepts this path:

```bash
nookku gate verify <gate id> --root <dir> --json
```

Then compare `subject` with the digest of the new version (step 3 of [the rule](#the-rule-of-the-controller)). If the current gate run printed no gate id, stop the rollout.

The command prints one JSON object on one line of stdout. The object has one of 2 forms:

| Form | Key | Type | Value | Exit code |
|---|---|---|---|---|
| The result can be used. | `gate` | string | The path of the gate folder. | 0, 1 or 3, from the verdict |
| | `result` | object | The object of `result.json`. | |
| The result cannot be used. | `error` | string | The reason. | 2 |
| | `gate` | string | The path of the gate folder. The key is not in the object if no gate folder is found or the tests folder is not valid. | |

An object never has `result` and `error` together, and the schema refuses such an object. With a gate id or the path of a gate folder after `verify`, the command reads that gate folder, and the output has the same forms.

## The change rule

Version 1 is frozen with Nookku 1.0.0. Each Nookku 1.x release writes `v` 1 and keeps this contract. The rule follows the rule of [`verdict.json` version 1](compatibility.md#verdictjson-version-1-is-frozen) in the [compatibility statement](compatibility.md).

These changes are not breaking. A 1.x release can make them, and `v` stays 1:

- a new optional field in `result.json`, in an object of a list, or in the copy of the seal;
- a new optional key in the JSON output of `nookku gate verify`;
- a new value of `check` in `reasons`, and a new text in `problems`;
- a new file in the gate folder, and a new key in `files`.

Thus a reader must ignore a field that it does not know, and must not compare `check` with a closed list.

These additions came in 1.1.0. Each one is a change of the first list, so `v` stays 1:

| Addition | Where | Meaning |
|---|---|---|
| `recorded` | An optional field of `replay` in an object of `tests`, with the value `true`. | The test ran with the recorded responses of its base test, and called no backend. A test with no such field is a live test ([SPEC.md section 7.15](../../SPEC.md#715-gate-run), "Recorded tests", [#758](https://github.com/mohanraj00/nookku/issues/758)). |
| `recorded` | A new value of `check`, in `reasons` and in the checks of a test. | A recorded test did not use the pinned records of its base test. |
| `totals` | An optional field of `result.json`, a list of objects. | The count, the limit and the verdict of each total limit of the gate file: the most [findings](glossary.md#findings) of one check in all tests or in a group of tests ([SPEC.md section 7.15](../../SPEC.md#715-gate-run), "Total limits", [#757](https://github.com/mohanraj00/nookku/issues/757)). |
| Total limit texts | New texts in `problems`. | A total limit is above its limit, or a test with the verdict `pass` gives no count for it. |

A total above its limit makes the verdict `fail` with a text in `problems`. It adds no object to `reasons`, so `reasons` keeps its 2 forms, and the schema of 1.0.0 accepts the result. Thus `reasons` can be empty in a result with the verdict `fail`, as for a problem of the ledger.

These additions came in 1.2.0. Each one is a change of the first list, so `v` stays 1. All are only in the result of an untrusted run ([the trust model](#the-trust-model)):

| Addition | Where | Meaning |
|---|---|---|
| `entry_trust` | An optional field of `result.json`, an object. | The value is `{"mode": "untrusted", "runner": "account"}`. A missing field makes no claim about the trust of the entry. |
| `entry_supplied` | An optional field of each object of `tests`, a sorted list of strings. | The names of the limited checks that trusted items alone do not show pass ([SPEC.md section 7.15](../../SPEC.md#715-gate-run), "Evidence of an untrusted entry"). |
| `entry_trust` | A new value of `check`, in the checks of a test. | The manifest of the test records the mode and a proven stop of the entry. |

These additions came in 1.3.0. Each one is a change of the first list, so `v` stays 1:

| Addition | Where | Meaning |
|---|---|---|
| `answers` | A new value of `check`, in `reasons` and in the checks of a test. | Only for a test with the key `answers` of the gate file. The test used the answer key that the run read before the first test ([SPEC.md section 7.15](../../SPEC.md#715-gate-run), "The answer key of a test", [#806](https://github.com/mohanraj00/nookku/issues/806)). |
| The runner `pod` | A second value of `entry_trust`: `{"mode": "untrusted", "runner": "pod"}`. | The entry of each test ran in its own pod, and the gate proved the stop of its container from the pod object of the cluster API ([SPEC.md section 7.15](../../SPEC.md#the-pod-runner), [#788](https://github.com/mohanraj00/nookku/issues/788)). Nookku 1.2.0 and older refuse this value in `nookku gate verify` and exit with 2. |

These additions came in 1.4.0. Each one is a change of the first list, so `v` stays 1:

| Addition | Where | Meaning |
|---|---|---|
| `normal_verdict` | A new field of the result. | Only for a gate file with the key `variants`. The verdict of the subject with no fault variant ([SPEC.md section 7.15](../../SPEC.md#715-gate-run), "Fault variants", [#859](https://github.com/mohanraj00/nookku/issues/859)). |
| `variants` | A new field of the result. | Only for a gate file with the key `variants`. The result of each fault variant, its reason and the part of the gate that it ran. A variant that is not `found` makes the verdict `fail` with a text in `problems`. It adds no object to `reasons`. |
| `entry_failed` | A new class in `verdict.json` of a test, and a new check of `limits`. | The entry failed after its last reply ([#861](https://github.com/mohanraj00/nookku/issues/861)). |

These additions come in the next minor release after 1.4.0. Each one is a change of the first list, so `v` stays 1:

| Addition | Where | Meaning |
|---|---|---|
| `cases` | A new field of the result. | Only for a gate file with the key `cases`. The state of each required case ([SPEC.md section 7.15](../../SPEC.md#715-gate-run), "Required cases", [#857](https://github.com/mohanraj00/nookku/issues/857)). A case with `must_pass` that is not `passed` makes the verdict `fail` with a text in `problems`. It adds no object to `reasons`. |
| `plan`, `groups` | 2 new fields of the result. | Only for a run with `--plan` ([SPEC.md section 7.21](../../SPEC.md#721-gate-plan), [#856](https://github.com/mohanraj00/nookku/issues/856)). A group with the verdict `fail` makes the verdict `fail` with a text in `problems`. It adds no object to `reasons`. A failed run that the plan permits changes no verdict. |
| `access` | A new field of the result. | Only for a gate file with the key `access`. The result of each access group, its reason and its findings ([SPEC.md section 7.22](../../SPEC.md#722-access-group), [#831](https://github.com/mohanraj00/nookku/issues/831)). A group with `fail` makes the verdict `fail` with a text in `problems`. It adds no object to `reasons`. |

A controller for version 1 needs no change: the 6 fields that it reads and the rule do not change. A recorded `pass` and a live `pass` have the same `verdict`. A controller that must not promote on recorded responses reads `replay.recorded` of each object of `tests`.

These changes are breaking. They need a new major version of Nookku and a new value of `v`:

- a field of this contract that Nookku removes or renames, or a new type for it;
- a key of the JSON output of `nookku gate verify` that Nookku removes or renames, or a new type for it;
- a new value of `verdict`, or a new meaning of a value;
- a new exit code, or a new meaning of an exit code;
- a change of the rule of the controller that makes a version 1 controller promote a version that the new rule stops.

A version 1 controller stops the rollout if `v` is not 1.

## The schema and the checks

- [gate_result.schema.json](../../src/nookku/gate_result.schema.json) is the JSON Schema of `result.json` version 1. [gate_seal_copy.schema.json](../../src/nookku/gate_seal_copy.schema.json) is the JSON Schema of the field of the copy of the seal. [gate_verify_output.schema.json](../../src/nookku/gate_verify_output.schema.json) is the JSON Schema of the JSON output of `nookku gate verify`. Each schema accepts a field that it does not name.
- [gate_result_v1.json](../../conformance/compat/gate_result_v1.json) pins each field, its type, the 2 forms of an object in `reasons`, the 4 steps of the rule, the 2 forms of the JSON output and the exit codes.
- [tests/test_gate_contract.py](../../tests/test_gate_contract.py) fails if the code, the pin, the 3 schemas, the tables of this page or the field table of SPEC.md section 7.15 do not agree. It checks each expected `result.json` of the [gate cases](../../conformance/gate/) against the pin and the schema.

## Limits

- The 3 schemas check the form only. They do not check a rule that compares 2 fields, and they do not check the seal.
- Step 2 of the rule shows only that `result.json` did not change after the seal. It does not check the [test folders](glossary.md#test-folder). Only `nookku gate verify` does the full check.
- An inconclusive test keeps each of its checks, but a check that fails is not in `reasons` ([SPEC.md section 7.15](../../SPEC.md#715-gate-run), "Inconclusive tests"). Thus read `tests[].checks` for each failed check.
- `nookku gate verify` computes the result again and compares it with `result.json`. An older Nookku version does not compute a field that a later version added, so it can refuse a result of the later version. A later version computes a class of `verdict.json` for each check that it added, so it can also refuse a result of an older version. 1.3.0 added the class `retrieval_miss`, so 1.2.0 and 1.3.0 refuse the gate results of each other ([compatibility.md](compatibility.md#120-and-130-with-the-files-of-each-other)). 1.4.0 added the class `entry_failed`, so 1.3.0 and 1.4.0 refuse the gate results of each other ([compatibility.md](compatibility.md#130-and-140-with-the-files-of-each-other)). Thus run `nookku gate verify` with the Nookku version that made the gate run.
