# `nookku gate`

Release: nookku 1.4.0. New in 0.7.0: the refusal of a gate file with the test key `answer_key`. New in 1.1.0: the command `nookku gate release`. New in 1.2.0: the options `--entry-account`, `--entry-trust` and `--no-entry-supplied`, and the gate file key `entry_trust`. New in 1.3.0: the option `--entry-pod`, and the test key `answers` of a gate file. New in 1.4.0: the option `--variant`, and the key `variants` of a gate file.

```text
nookku gate run FILE --subject DIGEST [--previous-cases SHA256] [--variant NAME=DIGEST ...] [--plan SHA256 [--retry-reason TEXT]] [--entry-account NAME | --entry-pod] [--root PATH] [--tests-dir PATH] [--json]
nookku gate verify [GATE] [--entry-trust untrusted] [--no-entry-supplied] [--root PATH] [--tests-dir PATH] [--json]
nookku gate plan FILE --subject DIGEST [--previous SHA256 --reason TEXT] [--root PATH] [--tests-dir PATH] [--json]
nookku gate release FILE --gate ID [--gate ID ...] [--plan SHA256] [--root PATH] [--json]
nookku gate release verify [RECORD] [--root PATH] [--json]
nookku gate compare FILE --baseline ID --candidate ID [--root PATH] [--json]
nookku gate compare verify [COMPARISON] [--root PATH] [--json]
```

`nookku gate run` runs each test of a gate file, and writes one sealed result ([SPEC.md section 7.15](../../../SPEC.md#715-gate-run)). Each test runs as `nookku run --script --verdict` does. A test with `"recorded": true` in its `replay` object runs as `nookku replay --recorded --verdict` does, with the recorded responses of its base test. A gate file can also give total limits: the most [findings](../glossary.md#findings) of one check in all its tests or in a group of its tests. The output has one line for each total limit. A test can name its own answer key with the key `answers`, and the run refuses the gate file if it cannot use the key file ([Gate a release](../../how-to/gate-a-release.md#give-a-test-its-own-answer-key)). The result folder is `.nookku/gates/<gate id>/`. The command then verifies the result as `nookku gate verify` does. Only a person runs `nookku gate run`: the [relay](../glossary.md#relay) denies it from the model, with each policy. [Gate a release](../../how-to/gate-a-release.md) shows the steps.

`nookku gate verify` checks a gate result against its [seal](../glossary.md#seal) and the pinned files of its tests, and computes the result again. The relay lets the model run it, because it only reads.

| Flag | Default | Meaning |
|---|---|---|
| `COMMAND` | required | `run`, `verify`, `plan`, `release` or `compare`. The sections [`nookku gate plan`](#nookku-gate-plan), [`nookku gate release`](#nookku-gate-release) and [`nookku gate compare`](#nookku-gate-compare) give the last 3. |

The flags of `run` and `verify`:

- `FILE`, for `run` only: the gate file. It is required.
- `--entry-account NAME`, for `run` only. Run the [entry](../glossary.md#entry) under the dedicated Linux account.
- `--entry-pod`, for `run` only. Run the entry of each test in its own pod ([SPEC.md section 7.15](../../../SPEC.md#a-run-with-the-pod-runner)). The option is new in 1.3.0. Its proof ran in a kind cluster ([results.md](../../results.md#an-untrusted-gate-entry-in-its-own-pod)). Do not use it with `--entry-account`. The variables `NOOKKU_POD_STARTER` and `NOOKKU_POD_STARTER_TOKEN_FILE` give the URL and the token of the pod starter ([`nookku pod-starter`](pod-starter.md)). If the [bridge](../glossary.md#bridge) cannot use the pod starter, or the probe of the network policy does not pass, the command starts no test and exits with 2.
- `--entry-trust untrusted`, for `verify` only. Require the untrusted entry mode.
- `--no-entry-supplied`, for `verify` only. Require empty evidence lists. Use it with `--entry-trust untrusted`.
- `--subject DIGEST`, for `run` only: the digest of the tested thing, 1 to 512 characters. It is required. Nookku does not interpret it.
- `--previous-cases SHA256`, for `run` only: the SHA-256 of the earlier gate file that `previous` of the [required cases](../../how-to/list-the-required-cases.md) names. A gate file with `previous` requires it. The option comes in the next minor release after 1.4.0.
- `--variant NAME=DIGEST`, for `run` only: the digest of a fault variant of the gate file. Give it one time for each variant. A gate file with the key `variants` requires it ([how-to](../../how-to/check-that-a-gate-finds-a-fault.md)). A digest cannot be the subject. The option is new in 1.4.0.
- `--plan SHA256`, for `run` only: the digest of the fixed plan that `nookku gate plan` printed. The run then adds an attempt to the local log. The option comes in the next minor release after 1.4.0.
- `--retry-reason TEXT`, for `run` with `--plan` only: why you run the gate file again. Each attempt after attempt 1 requires it.
- `GATE`, for `verify` only: a gate id or a gate folder. The default is the newest gate folder: the folder in `.nookku/gates/` with the latest modification time. That can be the folder of an earlier gate run, so a controller gives the gate id that the current `nookku gate run` printed ([the gate result contract](../gate-result.md#the-json-output-of-nookku-gate-verify)).
- `--root PATH`: the project. The default is the current folder.
- `--tests-dir PATH`: the [tests folder](../cli.md#the-tests-folder). The default is `$NOOKKU_TESTS_DIR`, else `.nookku/tests`.
- `--json`: print one JSON object on one line: `{"gate": ..., "result": ...}`, or `{"gate": ..., "error": ...}`. `gate` is the path of the gate folder, `result` is the object of `result.json`, and `error` is the reason. An object with `error` has no `gate` if the command stops before it has a gate folder: no gate folder is found, the tests folder is not valid, or `run` refuses its input.

| Command | Exit code | Meaning |
|---|---|---|
| `run` | 0 | The verified aggregate verdict is `pass`. |
| | 1 | The aggregate verdict is `fail`, or the result cannot be sealed or verified. |
| | 3 | The aggregate verdict is `inconclusive`: a call of a test failed for a provider limit or a refused service, and no good call followed it ([SPEC.md section 8.13](../../../SPEC.md#813-outside-failures)). Run the gate again. |
| | 2 | The gate file, the subject, the digest of a variant, the earlier list of cases, the tests folder, the plan, the log of the attempts or the egress answer is not valid, or the plan does not permit the attempt. No test ran. The exit code is also 2 if the log became not valid during the run. |
| `verify` | 0 | The result can be used, and its verdict is `pass`. |
| | 1 | The result can be used, and its verdict is `fail`. |
| | 3 | The result can be used, and its verdict is `inconclusive`. The output gives the count of the inconclusive tests. |
| | 2 | No gate folder is found, the result cannot be used, or the evidence option refuses it. The output gives the reason. |

If `run` gets SIGINT or SIGTERM, it ends the current test and then ends with the same signal. The gate folder then has no result.

The exit codes and the JSON output of `nookku gate verify --json` are a part of [the gate result contract](../gate-result.md). A new exit code, a new meaning of an exit code, and a removed or renamed key of the JSON output need a new major version of Nookku. [tests/test_gate_contract.py](../../../tests/test_gate_contract.py) pins each code.

## Untrusted entry mode

On Linux, give the toy shop [entry](../glossary.md#entry) its own account:

```bash
nookku gate run gates/gate.json --subject sha256:ab12cd34 --entry-account shop-entry
nookku gate verify gate-20261127-194230-d1edf94f --entry-trust untrusted
```

[Gate code that you do not trust](../../how-to/gate-untrusted-code.md) gives the setup, a CI job and the correction of each refusal.

Set `"entry_trust": "untrusted"` in the gate file to require the account option. The run checks the account and the paths before it makes a gate folder. On macOS it exits with 2 before it starts a process or writes a file. If the project names an answer key, the account must not be able to read the key or the Git folder of the checkout, because a commit can hold a copy of the key. See [ADR 0003](../../contributing/adr/0003-untrusted-gate-mode.md) and [the gate result contract](../gate-result.md#the-trust-model).

Use [`entry_env`](../config.md#test-keys) to name the variables the entry needs. The entry starts each stdio MCP server through its wrapper when the app uses the command from the server variable. The [bridge](../glossary.md#bridge) records the lines and fails the test if it detects a recording error. Recorded replay still refuses a stdio server with a variable. [SPEC.md section 7.12](../../../SPEC.md#712-mcp-proxies)

Verify prints each test with limited checks that rely on evidence from the entry. The lists do not change the verdict or the usual verify exit code. To refuse such a result, use `--entry-trust untrusted --no-entry-supplied`. A missing or incorrect list always makes the result unusable. A release also refuses a gate with a nonempty list.

## Example

In a copy of the toy shop folder `examples/toy-shop/` of this repo, in the project `~/shop`: The gate file `gates/gate.json` is a copy of `examples/rollout-gate/gate.json`, with its script.

```bash
nookku gate run gates/gate.json --subject sha256:ab12cd34
```

```text
Test stock-questions: Test 20261127-194230-d0db: ~/shop/.nookku/tests/20261127-194230-d0db
Test stock-questions: Turns: 3 of 3 messages
Test stock-questions: Audit: exit 0
Test stock-questions: Trace: 0 model items in 3 turns, no findings.
Test stock-questions: Verdict: pass (0 limits).
Test stock-questions: PASS
Gate gate-20261127-194230-d1edf94f: ~/shop/.nookku/gates/gate-20261127-194230-d1edf94f
stock-questions (20261127-194230-d0db): pass.
Required cases: unknown. The gate file has no list of required cases.
What this result covers:
Tests that ran: 1 live, 0 recorded.
Checks with a limit: 1 (backend_error).
Findings with no limit: 0.
Graded turns: 0 of 3.
Limits on a check with no source: 1 (backend_error in stock-questions).
Gate verdict: pass. Subject: sha256:ab12cd34
```

The lines from `What this result covers:` to the verdict tell what the verdict does not: here, no answer key checked a reply, and the limit of `backend_error` shows nothing, because the test has no backend record. [What a green gate means](../../how-to/gate-a-release.md#what-a-green-gate-means) explains each line. The summary comes in the next minor release after 1.4.0.

Check the gate result against its seal:

```bash
nookku gate verify gate-20261127-194230-d1edf94f
```

```text
Gate gate-20261127-194230-d1edf94f: ~/shop/.nookku/gates/gate-20261127-194230-d1edf94f
stock-questions (20261127-194230-d0db): pass.
Required cases: unknown. The gate file has no list of required cases.
What this result covers:
Tests that ran: 1 live, 0 recorded.
Checks with a limit: 1 (backend_error).
Findings with no limit: 0.
Graded turns: 0 of 3.
Limits on a check with no source: 1 (backend_error in stock-questions).
Gate verdict: pass. Subject: sha256:ab12cd34
```

## `nookku gate plan`

`nookku gate plan` fixes the plan of gate runs before the first run ([SPEC.md section 7.21](../../../SPEC.md#721-gate-plan)). It reads a plan file, writes `.nookku/plans/<digest>.json` and prints the digest. It runs no test. [Plan the runs of a gate](../../how-to/plan-the-runs-of-a-gate.md) gives the steps. The command comes in the next minor release after 1.4.0. The relay denies it from the model.

- `FILE`: the plan file. It is required.
- `--subject DIGEST`: the digest of the tested thing. It is required, and each run of the plan must give the same one.
- `--previous SHA256` and `--reason TEXT`: the digest of the earlier plan, and why the plan changed. The two are required if the log has an attempt of this subject and one of these gate files with another plan.
- `--root PATH`, `--tests-dir PATH`: as for `run`.
- `--json`: print one JSON object on one line: `{"plan": ..., "value": ...}`, or `{"error": ...}`. `plan` is the digest, and `value` is the fixed plan.

The exit code is 0 if the plan is written, and 2 if the plan file, a gate file or an option is not valid.

## `nookku gate release`

`nookku gate release` writes one sealed release record for the gate results of one subject ([SPEC.md section 7.20](../../../SPEC.md#720-release-record)). A release file declares the release ID, the subject digest and the required gate files, each by path and by SHA-256. You name each gate result with `--gate`. The command never selects a gate result by time. It verifies each named gate result as `nookku gate verify` does, and checks its subject and the SHA-256 of its gate file. The record folder is `.nookku/releases/<record id>/`. The command then verifies the record as `nookku gate release verify` does. Only a person runs `nookku gate release`: the relay denies it from the model, with each policy. [Gate a release](../../how-to/gate-a-release.md#bind-the-gate-results-of-a-release) shows the steps.

`nookku gate release verify` checks a record against its seal, verifies each named gate result again, and computes the record again. The relay lets the model run it, because it only reads. The relay denies it if a flag is between `release` and `verify`.

The arguments of `release`:

- `FILE`: the release file. It is required. With the word `verify` in its place, the command verifies a record. To name a release file with the name `verify`, write `./verify`.
- `--gate ID`: a gate ID in `.nookku/gates/`, one time for each gate result. It is required. A path is not a gate ID.
- `--plan SHA256`: the digest of the fixed plan of the gate runs. The record then has the plan and the local log of the attempts. The release verdict is `fail` if a named gate result is not the last attempt of its gate file. The option comes in the next minor release after 1.4.0.
- `RECORD`, for `verify` only: a record ID or a record folder. The default is the newest record folder.
- `--root PATH`: the project. The default is the current folder.
- `--json`: print one JSON object on one line, with the form of `nookku gate verify --json`: `{"gate": ..., "result": ...}`, or `{"gate": ..., "error": ...}`. `gate` is the path of the record folder, `result` is the object of `record.json`, and `error` is the reason. An object with `error` has no `gate` if the command stops before it has a record folder.

| Command | Exit code | Meaning |
|---|---|---|
| `release` | 0 | The verified release verdict is `pass`: each required gate file has one gate result with the verdict `pass`. |
| | 1 | The release verdict is `fail`, or the record cannot be verified. |
| | 3 | The release verdict is `inconclusive`: no gate result fails, and one is `inconclusive`. Run that gate again. |
| | 2 | The release file, a gate ID, the plan or the log of the attempts is not valid. No record is written. |
| `verify` | 0 | The record can be used, and its verdict is `pass`. |
| | 1 | The record can be used, and its verdict is `fail`. |
| | 3 | The record can be used, and its verdict is `inconclusive`. |
| | 2 | No record folder is found, or the record cannot be used. The output gives the reason. |

The exit codes and the keys of the JSON output are a part of the contract of the release record. [tests/test_gate_release.py](../../../tests/test_gate_release.py) pins them with [the pin file](../../../conformance/compat/gate_release_v1.json).

### Example of a release record

In the toy shop project `~/shop`, the gate files `gates/stock.json` and `gates/refusals.json` ran on the subject `sha256:ab12cd34`. The release file `gates/release.json` requires the 2 gate files:

```bash
nookku gate release gates/release.json --gate gate-20261130-101500-1a2b3c4d --gate gate-20261130-102200-5e6f7a8b
```

```text
Release record release-20261130-103000-0c1e9d8c: ~/shop/.nookku/releases/release-20261130-103000-0c1e9d8c
Gate file gates/stock.json: pass (gate-20261130-101500-1a2b3c4d).
Gate file gates/refusals.json: pass (gate-20261130-102200-5e6f7a8b).
Release verdict: pass. Release: shop-2.4.0. Subject: sha256:ab12cd34
```

A gate result of `refusals.json` on the subject `sha256:ffff0000` is refused:

```text
Gate file gates/stock.json: pass (gate-20261130-101500-1a2b3c4d).
Gate file gates/refusals.json: no gate result.
Refused gate-20261130-104000-9c0d1e2f: other_subject. The gate result has the subject "sha256:ffff0000".
Release verdict: fail. Release: shop-2.4.0. Subject: sha256:ab12cd34
```

Check the record later, for example in the release job:

```bash
nookku gate release verify release-20261130-103000-0c1e9d8c
```

## `nookku gate compare`

`nookku gate compare` compares the operations of 2 gate runs with the limits of a budget file ([SPEC.md section 7.25](../../../SPEC.md#725-comparison-of-2-gate-runs)). It runs no test. It writes one sealed folder in `.nookku/comparisons/` with `budget.json`, `attempts.jsonl` and `comparison.json`. The command comes in the next minor release after 1.4.0. [Compare 2 gate runs with a budget](../../how-to/compare-two-gate-runs.md) gives the steps.

`nookku gate compare verify` checks a comparison against its seal and the 2 gate runs, and computes it again. The relay lets the model run it, because it only reads.

- `FILE`: the budget file. It is required.
- `--baseline ID`: the gate ID of the version before. It is required. A path is not a gate ID.
- `--candidate ID`: the gate ID of the new version. It is required.
- `COMPARISON`, for `verify` only: a comparison ID or folder. The default is the newest folder.
- `--root PATH`: the project. The default is the current folder.
- `--json`: print one JSON object on one line, with the form of `nookku gate verify --json`. `gate` is the path of the comparison folder, and `result` is the object of `comparison.json`.

| Command | Exit code | Meaning |
|---|---|---|
| `compare` | 0 | The verified comparison is `pass`. |
| | 1 | The comparison is `fail`, or it cannot be verified. |
| | 3 | The comparison is `inconclusive`: for example too few attempts, or another computer. |
| | 2 | The arguments, the budget or a gate result cannot be used. No folder is written. |
| `compare verify` | 0, 1, 3 | The comparison can be used, and it is `pass`, `fail` or `inconclusive`. |
| | 2 | No folder is found, or the comparison cannot be used. |
