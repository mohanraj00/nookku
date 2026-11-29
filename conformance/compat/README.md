# Compatibility cases

These files are the data of [the compatibility page](../../docs/reference/compatibility.md) (#579) and of [the gate result contract](../../docs/reference/gate-result.md) (#713). `tests/test_compat.py` and `tests/test_gate_contract.py` read them.

| File | It gives |
|---|---|
| `matrix.json` | The versions of each release: the package name, the spec version, the row versions that a writer writes and that a reader reads, and the fields of `verdict.json`. [scripts/compat_matrix.py](../../scripts/compat_matrix.py) writes it from the files at each tag `v<version>`. |
| `verdict_v1.json` | The fields of `verdict.json` version 1 (SPEC.md section 7.14). Each field has a type, and `required` is `false` for an optional field. `objects` gives the fields of each object in `classes`, `adjudications` and `issues`. I wrote this file by hand. Version 1 is frozen: a change to a field or a type of this file is a new version. |
| `gate_result_v1.json` | The fields of `result.json` of a gate run, version 1 (SPEC.md section 7.15). Each field has a type, and `required` is `false` for an optional field. `controller` gives the fields that a rollout controller reads. `reasons` gives the 2 forms of an object in `reasons`, `seal_copy` gives the field of the copy of the seal, `rule` gives the 4 steps of the rule of the controller, `verify_json` gives the 2 forms of the JSON output of `nookku gate verify`, and `exit_codes` gives the exit code of each outcome of `nookku gate run` and `nookku gate verify`. I wrote this file by hand. Version 1 is frozen: a change to a field, a type, a verdict value or an exit code of this file is a new version. |
