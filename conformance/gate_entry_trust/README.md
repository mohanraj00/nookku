# Cases of the untrusted entry mode

These files give the cases of the untrusted entry mode of a gate run (SPEC.md section 7.15). I wrote each case and each expected value by hand. `tests/test_gate.py` runs the cases of `verify.json` and `evidence.json`, and `tests/test_pod_stop.py` runs the cases of `pod_stop.json`.

## `verify.json`

Each case changes the gate case [`../gate/pass/`](../gate/pass/), or [`../gate/fail/`](../gate/fail/) for `old_fail`, and gives the exit codes of `nookku gate verify`.

| Key | Meaning |
|---|---|
| `name` | The name of the case. |
| `mode` | `true` if the ledger, the result and the manifest of each test record the untrusted mode. |
| `runner` | The runner of the ledger, the result and the manifests: `account` (the default) or `pod`. A manifest of the pod runner also gets a valid `entry_pod`. |
| `manifest_runner` | The runner of the manifest of test 1, if it is not `runner`. Then the check `entry_trust` of test 1 fails. |
| `limits` | The gate limits of test 1. |
| `stored` | The change of the sealed files. `same` and `old`: no change. `missing_mode`, `missing_list`, `invalid_list` and `empty_list` change `result.json`. `other_runner`: `result.json` names the other runner. `trusted_manifest`: the manifest of test 1 has no `entry_trust`. `no_stop`: its `entry_stopped` is `false`. `no_pod_record`: it has no `entry_pod`. `empty_container_id`: the `container_id` of its `entry_pod` is an empty string. |
| `value` | For a case `unknown_*`: the `entry_trust` of `run.json`, and then of `result.json`. For `invalid_verdict_limits`: the `verdict_limits` of the row of test 1. |
| `checks` | The expected `entry_supplied` list of test 1. |
| `exit` | The expected exit code of `nookku gate verify`, and of `nookku gate verify --entry-trust untrusted`. |

## `evidence.json`

Each case gives the source of the evidence of a limited check and `listed`: `true` if the name of the check must be in `entry_supplied` (SPEC.md section 7.15, "Evidence of an untrusted entry").

## `pod_stop.json`

The cases of the stop proof of the pod runner (SPEC.md section 7.15, "The pod runner"). `created`, `container_id` and `read` are the created pod, the seen container ID and the read pod of an entry pod that stopped. With no change, they prove the stop. Each case has `changes`, a list of changes of these 3 values, and `expect`: the reason that the proof gives after the changes, or `null` for a proven stop.

A change has `in` (`created`, `container_id` or `read`) and `path`, the keys and the list positions from the top of that value. With `value`, the change puts the value at the path. With `"remove": true`, it removes the key at the path. An empty `path` replaces the full value.
