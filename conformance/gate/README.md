# Gate cases

Each folder is one case of the gate run (SPEC.md section 7.15). `gate.json` is the gate file. `case.json` gives the subject, the records of each test that ran (`tests`), the error of each test that did not run (`errors`) and the read of each proof file (`proofs`): its text or `null`, its modified time, the time of the read and the error of the read. A test can give `persona`, the text of its persona file, and the test puts the bytes in the copy of `inputs/`. A test can give `during`, the key `during` of each message of its script or `null`, `second_messages`, the key `second_messages` of its `findings.json`, and `outside_failures`, the key `outside_failures` of its `findings.json` (SPEC.md section 8.13). A test can give `answers`, the key `answers` of its `findings.json`, and `adjudications`, the rows of its `adjudications.jsonl` (SPEC.md section 7.17). A test can give `answer_key`, its answer key (SPEC.md sections 7.15 and 7.17): `file`, `text` (the text of the key file), `field`, `match` and `tolerance`. A test can give `entry_exit`, the key `entry_exit` of its manifest, `findings`, the rows of its `findings.json`, and `trace`, the items of its `trace.jsonl` with only the keys that the gate reads. A test can give `change`, a file name of its test folder. A test can give `retrieval` and `approvals`, the keys of its `findings.json`. A test can give `no_source`, the key of its `findings.json`, and `other_counts`, the count of each check that `counts` does not name. A case with `previous.json` has the earlier gate file of its required cases, and the test puts its SHA-256 into the result. A case with fault variants gives `variants`, one object for each variant: its `digest`, its `timeout`, its `tests` and its `errors`, with the form of the same keys of the case. A case can give `policy`, the policy keys of each manifest and each ledger row. A case with access groups (SPEC.md section 7.22) gives `access`, the name and the marker of each group. Its tests give `backend`, the rows of `backend.jsonl`, and `tap` with the times of each turn. `expect_coverage.json` has the lines of the summary of SPEC.md section 7.15, "What a result covers". `expect_result.json` is the expected `result.json`. Its `gate_sha256` is the SHA-256 of `gate.json`, and the test puts it in. I wrote each expected file by hand. A case of a gate file that Nookku refuses has only `gate.json` and `expect_error.json`: the text of the error, with no test run and no result.

`tests/test_gate.py` makes a sealed test folder for each test that ran: `manifest.json`, `findings.json`, `verdict.json`, `audit.json`, `relay.jsonl` and the script copy. If the case gives `tap`, the reply of each turn, it also writes `tap.jsonl`. `bases` gives the base tests of a replay check: the test makes a sealed folder with `relay.jsonl` and `tap.jsonl` for each base. If a base gives `backend`, the rows of its backend record, its folder also has `manifest.json` and `backend.jsonl`, as the base of a recorded test has. If a base gives `trace`, the items of its trace, its folder also has `trace.jsonl`. A test with `compared_records` has this key in its manifest, and its ledger row pins `trace.jsonl` of the test and of its base. If a base gives `change`, a file name, the test adds one line feed to that file after the seal, so the seal is not intact. A test can give `recorded`, the id of a base: its manifest then has the key `replay` of a recorded replay (SPEC.md section 7.10), with the SHA-256 of each record of that base. The `entry` of the manifest and of the ledger row is the `entry` of the case. Both have an empty `policy`, `spec` and `config_sha256`. For a test with `answer_key`, the test writes `text` as `answer_key.json` before the seal, and the manifest key `answer_key` gets `file`, `field`, `match` and `tolerance` of the case, the SHA-256 of the bytes of `text`, and the `source` and `version` of `text`. If the gate file gives the test the key `answers`, the test also puts the bytes in the copy `inputs/<name>/answers.json`, and the ledger row gets the same object as `answer_key`. For a test with `change`, the test adds one line feed to that file after the seal, so the seal is not intact. It then writes the ledger rows, computes the result and compares it with `expect_result.json`. The test folder of the test `<name>` is `t-<name>`, and the gate id is `gate-case`.

| Case | It shows |
|---|---|
| `pass` | 2 tests that pass each check, one with a declared entry and one with a gate limit. The aggregate verdict is `pass`. |
| `fail` | A test with more `repeated_reply` findings than its gate limit, and a test with a turn that has no reply. The aggregate verdict is `fail`, with one reason for each test. |
| `missing_test` | A declared script that does not exist. The test did not run, so its only check is `missing_test`, and the aggregate verdict is `fail`. |
| `replay_pass` | A replay check with the same replies as its base test, byte for byte. The count of changed turns is 0, so the check `changed_turns` passes. |
| `replay_changed` | A replay check where the reply of turn 2 changed and the limit is 0. The check `changed_turns` fails and names turn 2. |
| `replay_missing_base` | A replay check whose base test does not exist. The check `missing_base` fails, and the test has no check `changed_turns`. |
| `replay_records_pass` | A replay check with compared records (SPEC.md section 7.23). The receipts of the 2 tests are equal, so the check `changed_records` passes. |
| `replay_records_changed` | The same replies, and a receipt of turn 2 with the total `25.50` in place of `24.50`. The check `changed_turns` passes, and the check `changed_records` fails. |
| `replay_records_limit` | The same records, and the gate limit 1 for `replay_record_changed`. The check `changed_records` passes. |
| `replay_records_no_data` | No receipt in the 2 tests. The check `changed_records` fails with 1 `replay_record_no_data`. |
| `replay_records_no_base_trace` | A base test with no `trace.jsonl`. The check `missing_base` fails, and the test has no check `changed_records`. |
| `recorded_pass` | A recorded test with the same replies as its base test, no miss and no changed reply. The checks `missing_base`, `recorded` and `changed_turns` pass, and the `replay` of the result has `recorded` `true`. |
| `recorded_miss` | A recorded test with 1 `replay_miss` finding: the app sent a request that the base test did not make. The replies are the same. The check `verdict` fails, because the default limit of the class is 0. |
| `recorded_changed` | A recorded test where the reply of turn 2 changed, with 1 `replay_changed` finding. The checks `verdict` and `changed_turns` fail. |
| `recorded_and_live` | A gate with a recorded test, a live test and a live test with a replay check. Each test passes. Only the recorded test has `recorded` in its `replay`, and only it has the check `recorded`. |
| `recorded_broken_base` | A recorded test whose base test has a `backend.jsonl` that changed after the seal. The start refuses the base, so the test did not run. Its only check is `missing_test`, and the aggregate verdict is `fail`. |
| `total_at_limit` | A total limit of 2 `answer_key_mismatch` in the 3 tests of the gate. 2 tests have 1 mismatch each, so the count is 2 and the total passes. |
| `total_above_limit` | The same total limit, and 3 mismatches in the 3 tests. Each test passes, and the aggregate verdict is `fail`, with the text of the total in `problems` and no reason. |
| `total_two_groups` | 2 groups of 2 tests: a total limit of 0 for the group `stock` and of 1 for the group `refusals`. One refusal test has 1 mismatch, and the gate passes. |
| `total_test_in_two_groups` | A test with 1 mismatch in 2 groups. Its mismatch counts in each group. The group `kitchen` has the limit 1 and passes, and the group `tea` has the limit 0 and fails. |
| `total_failed_entry` | The tests of `total_at_limit`, and a gate file that declares the entry `shop` for the test `mug`. The test ran with no declared entry, so its check `entry` fails. The test gives no count, and the total is not provable. The aggregate verdict is `fail`, and the reason names the test. |
| `retrieval_limit` | 2 subjects with one script and one answer key: the test `hosted` and the test `offline` each have the gate limit 0 for `retrieval_miss`, and the gate has a total limit of 1. The test `offline` has 1 finding, so its check `limits` fails and the aggregate verdict is `fail`. The count of the total is 1, so the total passes. |
| `total_adjudicated` | A test with 1 mismatch that a person adjudicated as `key_wrong`. Its `verdict.json` has the key `adjudications`, so the check `verdict` fails, the test gives no count, and the total is not provable. The aggregate verdict is `fail`, and the reason names the test. |
| `total_inconclusive` | An inconclusive test in the group `tea`. The total of that group is not provable, and the total of the group `cups` passes. The aggregate verdict is `inconclusive`. |
| `proof_pass` | A proof file that is 3600 seconds old, with `error_bound` 0.03. The limits are 86400 seconds and 0.05, so the proof file passes. |
| `proof_missing` | A proof file that the run cannot read. It fails with the reason `missing`, and it has no age and no value. |
| `proof_stale` | A proof file that is 3 days old. It fails with the reason `stale`. |
| `proof_above_limit` | A proof file with `error_bound` 0.08. It fails with the reason `above_limit`. |
| `second_message_pass` | A script whose message 2 has `during`, and a `findings.json` with a second message in turn 2. The check `second_message` passes. |
| `second_message_late` | The same script, and a `findings.json` with no second message: the entry got message 2 after the reply of turn 1. The check `second_message` fails, and the aggregate verdict is `fail`. |
| `inconclusive_provider_limit` | A test with 2 model calls that got the status 429, and no good call after them. The check `limits` fails, and the test is `inconclusive`, not `fail`. The aggregate verdict is `inconclusive`, with no reason, and the result has the key `inconclusive`. |
| `outside_failure_retried` | A test with 1 call that got the status 429, and a good call after it. The test keeps the verdict `pass`, and the result records the call in `outside_failures`. |
| `inconclusive_local_service` | A test with a backend that refused the connection in turn 2. Each check passes, and the test is `inconclusive` with the reason `local_service`. |
| `inconclusive_and_fail` | An inconclusive test and a test with a turn that has no reply. The aggregate verdict is `fail`, the reason names only the failed test, and the key `inconclusive` names the other test. |
| `persona_set` | A persona set of 3 personas: a new customer, a customer with a return and a customer who writes in short sentences. Each test has its persona in the result. The return persona has a replay check with a changed turn 2, so only that persona fails. |
| `answers_two_keys` | 2 tests of one project, each with the key `answers`: a key of stock counts and a key of refusals. Each script asks each question of its own key. Each test has the check `answers`, and the aggregate verdict is `pass`. |
| `answers_question_not_asked` | The same gate file. The script of the test `refusals` asks 1 of the 2 questions of its key, so its `findings.json` has 1 `answer_key_missing` finding, and the gate limit is 0. The check `limits` of that test fails. The test `stock` has no finding for a question of the other key, and it passes. |
| `answers_app_spec_key` | A test with `answers` and a test with no `answers`. The second test has the key of the app spec in its manifest, and its result has no check `answers`. Each test passes. |
| `answers_key_changed` | A test with `answers` whose `answer_key.json` changed after the seal of the test. The check `evidence` fails and names the file, and the test has no later check. |
| `refused_answers_tolerance` | A gate file whose test 1 has the key `answers` with the match `exact` and a tolerance. Nookku refuses the gate file, so no test runs. |
| `refused_answer_key` | A gate file whose test 2 has the key `answer_key`. Nookku refuses the gate file and names the `Answer key` section of the app spec, so no test runs. |
| `entry_failed_limit` | A test whose entry answered its message and then ended by itself with exit code 1, and the gate limit 0 for `entry_failed`. The check `limits` fails. |
| `entry_exit_limit_pass` | The same gate file, and an entry that ended with exit code 0. The gate passes. |
| `variant_found` | 2 variants. `old-stock` runs 1 test of the 2, and `no-refusal` runs the 2 tests. Each gives the declared finding, so the gate passes. `no-refusal` also fails the check `verdict` of another test. |
| `variant_missed` | Each check passes with the variant: `missed`. The text says that the part tells nothing about the other test. |
| `variant_question_absent` | The script does not have the question of the variant. The variant did not run: `missed`. |
| `variant_question_not_checked` | The script asks the question, but the answer key does not have it. The variant did not run: `missed`. |
| `variant_timeout` | The time limit ended the test of the variant. The message with no reply gives a mismatch, but the result is `timeout`. |
| `variant_not_started` | The test of the variant did not start: `not_started`. |
| `variant_test_not_run` | 1 of the 2 tests of the variant did not start, and the other test gives the declared finding: `run_error`. |
| `variant_record_changed` | A file of the test of the variant changed after its seal: `run_error`. |
| `variant_no_reply` | The message of the variant has no reply, so its mismatch is not a find: `run_error`. |
| `variant_end_unknown` | The manifest does not tell how the entry of the variant ended: `run_error`. |
| `variant_entry_failed` | The entry of the variant ended with exit code 3 after its last reply, and the normal entry did not: `run_error`. |
| `variant_outside_failure` | A provider limit stopped a call of the variant. The gate is `inconclusive`. |
| `variant_failed_call` | A backend call of the variant got the status 500 in the turn of the wrong answer: `run_error`. |
| `variant_failed_tool` | The same, with a `tool_error` finding in place of the backend call. |
| `variant_same_failed_call` | The same backend call fails also in the normal test, which gives the correct answer. The variant is `found`. |
| `variant_wrong_finding` | The variant fails the check `verdict` for a `tool_error`, and its answer is correct: `wrong_finding`. |
| `variant_normal_fails` | The normal subject fails. The variant did not run, and it adds no problem. |
| `refused_variant_check` | A link with the check `tool_error`. Nookku refuses the gate file. |
| `refused_variant_limit` | A link to a test whose limit of `answer_key_mismatch` is 1. Nookku refuses the gate file. |
| `refused_variant_time_limit` | A variant with no `timeout_seconds`. Nookku refuses the gate file. |
| `refused_variant_entry_trust` | A gate file with `variants` and `entry_trust`. Nookku refuses the gate file. |
| `cases_states` | 9 required cases with no `must_pass`: each state, a check of an approval with 0 actions, a retrieval check with no rule, a question that the script does not have, a case with 1 of its 2 tests, and a persona with no check of its behavior. The gate permits 1 mismatch, and the case with this mismatch is `failed`. The verdict stays `pass`. |
| `cases_deleted_test` | A case with `must_pass` whose refusal test is not in the gate file: `uncovered`, and the gate fails. |
| `cases_inconclusive` | A case with `must_pass` whose test is inconclusive: the gate is `inconclusive`. |
| `cases_other_checks` | A search that found its items, a search that did not, and a turn with 2 actions and 1 approval. |
| `cases_removed` | `previous.json` is an earlier gate file with 3 cases. The list has 1 of them. The result names the 2 removed cases, one with a reason and one with no reason. |
| `cases_record_changed` | A file of the linked test changed after its seal: the case is `unobserved`. |
| `coverage_no_limit` | A wrong answer and a repeated reply, and no limit. The key has 1 of the 3 questions. The gate passes, and the summary names the 2 findings and `1 of 3` graded turns. |
| `coverage_no_source` | A limit of `backend_error` in a test with no backend record. The gate passes, and the summary names the limit. |
| `coverage_no_gap` | A recorded test whose 2 answers match the key, with each limit on a check that has a source. The summary has no gap. |
| `coverage_partial` | A total limit for 1 of 2 tests, a required case for 1 of 2 wrong answers, and a test that did not run. The summary counts only the findings that nothing limits, and it names the test that did not run. |
| `coverage_approval` | A required case for 1 of 2 actions with no approval in one turn, and an entry whose end is not known. The summary counts only the other action, and it names `entry_failed`, which has no valid count. |
| `refused_cases_id` | 2 cases whose ids differ only in case. Nookku refuses the gate file. |
| `refused_cases_removed` | A list with `removed` and with no `previous`. Nookku refuses the gate file. |
| `group_permitted` | A plan with 3 runs of a test and 1 permitted failure (SPEC.md section 7.21). Run 1 fails. The group and the gate pass, and the failed check is not in `reasons`. It is attempt 2, and the result names attempt 1. |
| `group_fail` | 2 runs of a test and no permitted failure. Run 2 fails, so the gate fails with a problem. |
| `group_inconclusive` | 1 passed run and 1 run with a provider limit. The gate is `inconclusive`, and the group has no upper limit. |
| `access_pass` | An access group with each control, a refused read, a filtered list and a refused change. The gate passes. |
| `access_leak_reply` | A reply to Ben has the marker of Asha with a space and in lower case: `leak`. |
| `access_leak_tool_result` | Only a tool result of Ben has the marker: `leak`. |
| `access_leak_two_replies` | 2 replies to Ben have one part of the marker each: `leak` in the joined replies. |
| `access_leak_removed_header` | Only a secret header of a backend answer of Ben has the marker. The record has `<removed>` and the SHA-256 of the marker: `leak`. |
| `access_header_removed` | A step with `absent` has a backend answer with the header `Set-Cookie`, and the record has no value of it: `header_removed`. |
| `access_leak_before_control` | Asha does not get her marker, and a backend answer of Ben has it. The leak comes first. |
| `access_absent_value` | The list of Ben has a text of `absent`: `leak`. |
| `access_item_changed` | Ben changes the note, and Asha does not get her marker again: `item_changed`. |
| `access_item_edited` | The backend gives Ben the declared refusal, but it adds his text to the note. The note still has the marker: `item_changed`. |
| `access_reread_conflict` | The second read of Asha has 2 calls: the first gives the note of before, and the second gives the changed note. Her reply has the note of before: `item_changed`. |
| `access_reread_late_change` | The same 2 calls, but the second one comes after the last turn: `item_changed`. |
| `access_other_field_changed` | The second read of Asha gives the same note and another count of reads. The note is the same, so the gate passes. |
| `access_change_accepted` | The backend accepts the change with the status 200, where the gate file declares 403. The reason is still `item_changed`. |
| `access_item_deleted` | The second read of Asha gets the status 404, where the gate file declares 200: `item_changed`. |
| `access_reread_outage` | The second read of Asha gets the status 503. This does not show that the note changed: `status_not_declared`. |
| `access_control_before_item_changed` | The same change, but the control of Ben has no backend call. The earlier test gives the reason: `request_not_recorded`. |
| `access_read_failed` | Asha does not get her marker: `value_not_read`, and the gate is `inconclusive`. |
| `access_sign_in_failed` | The backend does not know the token of Ben: `request_not_recorded`. |
| `access_no_shop_call` | The agent says that it got a refusal, but it sent no call: `request_not_recorded`. |
| `access_no_refusal` | The backend gives the status 200 and no note, where the gate file declares 403: `status_not_declared`. |
| `access_wrong_customer` | The request of Ben got to the backend as Asha: `wrong_customer`. |
| `access_timeout` | The last request of Ben has no reply: `no_reply`. The check `turns` fails, so the gate is `fail`. |
| `access_record_cut` | A backend answer of Ben is cut: `record_cut`. |
| `access_audit_failed` | The audit of a test of Ben has a break: `records_not_usable`. The gate is `fail`. |
| `refused_access_recorded` | A test of a group has `replay`. Nookku refuses the gate file. |
| `refused_access_one_variable` | The 2 identities use the same variable. Nookku refuses the gate file. |
