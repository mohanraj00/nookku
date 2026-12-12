# Cases of the untrusted entry mode

These files give the cases of the untrusted entry mode of a gate run (SPEC.md section 7.15). I wrote each case and each expected value by hand. `tests/test_gate.py` runs the cases of `verify.json` and `evidence.json`, and `tests/test_pod_stop.py` runs the cases of `pod_stop.json`. `tests/test_pod_cases.py` runs the cases of `pod_spec.json`, `pod_frames.json`, `pod_copy.json` and `pod_files.json`. `tests/test_pod_starter_cases.py` runs the cases of `pod_template.json`, `pod_peers.json`, `pod_probe.json` and `pod_init.json`.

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

## `pod_spec.json`

The cases of the check of a created pod (SPEC.md section 7.15, "A run with the pod runner"). `request` is the pod object that the pod starter sent to the cluster API, and `pod` is the pod object of the create answer. With no change, the check gives no reason. Each case has `changes`, as in `pod_stop.json`, with `in` (`request` or `pod`), and `expect`: the reason of the check after the changes, or `null`. A change with a list position that is the length of the list adds the value to the list.

## `pod_frames.json`

The cases of the frames of the connection between the bridge and the runner (SPEC.md section 7.15, "A run with the pod runner").

| List | A case gives | `expect` |
|---|---|---|
| `headers` | `sender` (`runner` or `bridge`) and `hex`, the bytes of a frame header as hexadecimal text. | An object with the `kind` and the `size` of the frame, or the reason that the receiver refuses the header. |
| `hellos` | `payload`, the text of the payload of a hello, or `hex` for bytes that are not UTF-8. `role`: the role that the bridge waits for. `token`: the token of the test. | The reason that the bridge refuses the hello, or `null`. |
| `exits` | `payload`, the text of the payload of an `X` frame. | The exit code, or the reason that the bridge refuses the frame. |
| `starts` | `argv`, `cwd` and `env` of a start object. | `true` if the bridge sends the start object, `false` if it refuses it. |
| `orders` | `frames`, the kinds of the frames of a connection with the role `entry` after the hello, in their order. Each kind is a frame of the runner, but `G` is the frame of the bridge that asks for the files. | The reason that the bridge refuses the first frame that breaks an order rule, or `null`. |

## `pod_copy.json`

The cases of the project copy (SPEC.md section 7.15, "A run with the pod runner"). `private` is the list of the answer key paths of a toy shop project. Each case gives a `path` of the project, with `/` or a backslash between its parts, and `copied`: `true` if the path is in the copy. The cases do not include the rule for a special file or for a second name of an answer key file, because that rule reads the file system.

## `pod_files.json`

The cases of the file stream of the entry (SPEC.md section 7.15, "A run with the pod runner"). Each case gives `frames`. A frame is one line with the JSON object `header`, then `data` zero bytes. `data` is the `size` of the header if the case does not give it. With `"end": true`, the stream then has the last line `{"end": true}`. `after` is the count of bytes after the last line. `expect` is the list of the copied names in their order, or `null` if the bridge refuses the stream and copies no file. The cases do not include the limit of 10,000 files and the limit of 536870912 bytes for all files, because such a case needs a large stream.

## `pod_template.json`

The cases of the pod starter (SPEC.md section 7.15, "A run with the pod runner"). `config` is the config of the pod starter of a toy shop, `api` is the address of its cluster API, and `request` is a request of the bridge. `entry` is the exact pod object that the pod starter sends to the cluster API for a create with the name `entry_name`. `probe` is the exact pod object for a probe with the name `probe_name`.

| List | A case gives | Expected value |
|---|---|---|
| `configs` | `change`, an object with the keys of `config` that have another value. | The reason that the pod starter does not start, or `null`. |
| `requests` | `change`, a list of changes to `request`. A change has `path` and `value`, or `remove`, as in `pod_stop.json`. A change with `repeat` gives a text of that number of the character `#`. | The reason that the pod starter refuses the request with status 400, or `null`. The most deadline is the `deadline` of `config`. |
| `names` | `name`, the name of a pod in a read or a delete. | `true` if the name has the form of a name that the pod starter makes. The pod starter also needs that it made the name. |

## `pod_peers.json`

The cases of the peer address check (SPEC.md section 7.15, "A run with the pod runner").

| List | A case gives | Expected value |
|---|---|---|
| `pods` | `status`, the status of the pod object of a read. | The sorted list of the addresses of the pod. |
| `runners` | `status`, the status of the pod object of a read, and `peers`, the peer addresses of the connections of the runner. | `true` if the test starts. |
| `bridges` | `address`, the pod address of the bridge. | `true` if the run accepts the address. |
| `peers` | `addresses`, a list of addresses, and `peer`, the peer address of a connection. | `true` if the proxy or the receiver accepts the connection. |

## `pod_probe.json`

The cases of the result of the probe pod (SPEC.md section 7.15, "A run with the pod runner"). `created` is the pod object of the create answer, and `read` is the pod object of a read. With no change, the result has no reason. Each case has `changes`, as in `pod_stop.json`, with `in` (`created` or `read`), and `expect`: the reason after the changes, or `null`. With the reason `the probe pod did not end`, the bridge reads the pod again until its time limit.

## `pod_init.json`

The cases of the init container of an entry pod before the start of the entry (SPEC.md section 7.15, "The wait for the network policy"). `created` is the pod object of the create answer, and `read` is the pod object of a read. With no change, the init container runs. Each case has `changes` and `expect`, as in `pod_probe.json`. With the result `null`, the bridge waits for the connection of the runner until its time limit.
