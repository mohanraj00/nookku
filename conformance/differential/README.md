# Differential cases

Each folder is one case of the compare of a differential run (SPEC.md section 7.19). `case.json` gives the messages of the case set, the rule of `run.json`, and each subject in the order of the ledger: its side, its entry, its digest and the reply of each turn (`tap`). A subject that did not start gives `error` in place of `tap`. A subject can give `script`, the messages of the test that it ran, if they are not the case set. A subject can give `tap_after_seal`, the replies of a tap record that replaces the sealed one. `expect_result.json` is the expected `result.json`. The test puts in the `sha256` of the case set, because it is the SHA-256 of the script bytes. I wrote each expected file by hand.

`tests/test_differential_cases.py` makes a sealed test folder `t-<side>` for each subject that started: `manifest.json`, `script.jsonl`, `relay.jsonl` and `tap.jsonl`. It then writes the ledger rows with `differential.subject_row`, reads the evidence with `differential.read_evidence`, computes the result with `differential.compute` and compares it with `expect_result.json`. The differential id is `differential-case`.

| Case | It shows |
|---|---|
| `agree` | 2 subjects with the same number in each turn, in a different form: 12.70 and 12.7. The match `number` compares the values, so the verdict is `pass`. |
| `one_mismatch` | Subject b gives 25.9 in turn 2, and subject a gives 25.4. The tolerance is 0.01, so the result has one mismatch with both values, and the verdict is `fail`. |
| `inside_tolerance` | Subject b gives 12.7001 and 25.409. Each difference is in the tolerance 0.01, so the verdict is `pass`. |
| `no_value` | The reply of subject b in turn 1 is not JSON, so it has no value at the field. No value never matches, so the mismatch gives `null` for b. |
| `full_reply_exact` | A rule with no field and the match `exact`. The reply of subject b has one more space, so the bytes are not the same, and the result has one mismatch. |
| `subject_did_not_start` | Subject b has no test. The result names the error as a problem, and it has no mismatch. |
| `other_case_set` | The test of subject b ran another script. The result has the problem that the test did not run the case set. |
| `changed_tap` | The tap record of subject b changed after the seal. The seal of the test is not intact, so the result has a problem and no compare. |
| `rule_not_canonical` | The rule of `run.json` has the match `Number`. The ledger is not valid, so the result has one problem and no subjects. |
| `sides_swapped` | The ledger gives subject b before subject a. The ledger is not valid, so the result has one problem and no subjects. |
