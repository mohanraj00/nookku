# Release record cases

Each folder is one case of the record of `nookku gate release` (SPEC.md section 7.20). `release.json` is the release file. It requires 2 gate files: `gates/stock.json` and `gates/refusals.json`. `case.json` gives `named`, the gate IDs of `--gate` in order, and `gates`, the facts of each named gate result: `result` (the `subject`, `gate_sha256` and `verdict` of the verified result, or `null` if `nookku gate verify` cannot use it), `error` (the reason of the verify, or `null`) and `result_sha256` (`files["result.json"]` of the copy of the gate seal). `expect_record.json` is the expected `record.json`. The test puts in `release_sha256`, because it is the SHA-256 of `release.json`. I wrote each expected file by hand.

`tests/test_gate_release.py` computes the record with `gate_release.compute` and the record id `release-case`, and compares it with `expect_record.json`.

| Case | It shows |
|---|---|
| `pass` | 2 gate results that pass, one for each required gate file. The release verdict is `pass`. |
| `untrusted` | 2 gate results that pass. Only the first one has `entry_trust`, and only its row in `gates` has the same object. The release verdict is `pass`. |
| `untrusted_pod` | The case `untrusted` with the pod runner: the `entry_trust` of the first gate result names the runner `pod`, and its row in `gates` has the same object. The release verdict is `pass`. |
| `fail` | A gate result that fails. The release verdict is `fail`. |
| `inconclusive` | A gate result that passes and one that is inconclusive. The release verdict is `inconclusive`. |
| `fail_and_inconclusive` | A gate result that fails and one that is inconclusive. The release verdict is `fail`. |
| `missing` | Only one named gate result, so `gates/refusals.json` has no gate result. The release verdict is `fail`. |
| `not_verified` | A gate result that `nookku gate verify` cannot use. It is refused with `not_verified`. |
| `other_subject` | A gate result of the subject `sha256:ffff0000`. It is refused with `other_subject`. |
| `other_gate_file` | A gate result of a gate file that the release file does not require. It is refused with `other_gate_file`. |
| `same_gate_file` | 2 gate results of `gates/stock.json`. The second one is refused with `same_gate_file`, and the record uses the first one. |
| `plan_last_attempt` | A plan with 2 attempts of `gates/stock.json` (SPEC.md section 7.21). The first one failed, and the record uses the second one. The release verdict is `pass`. |
| `plan_other_attempt` | The first attempt passed and the last one failed. The record uses the first one, so the release verdict is `fail`. |

In a case with a plan, `case.json` also has `plan`, the fixed plan, and `log`, one row for each attempt: the path of the gate file, the number, the gate ID, the outcome and the reason of the retry. The test makes the log of the attempts from these rows.
