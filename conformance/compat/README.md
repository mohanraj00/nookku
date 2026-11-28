# Compatibility cases

These files are the data of [the compatibility page](../../docs/reference/compatibility.md) (#579). `tests/test_compat.py` reads them.

| File | It gives |
|---|---|
| `matrix.json` | The versions of each release: the package name, the spec version, the row versions that a writer writes and that a reader reads, and the fields of `verdict.json`. [scripts/compat_matrix.py](../../scripts/compat_matrix.py) writes it from the files at each tag `v<version>`. |
| `verdict_v1.json` | The fields of `verdict.json` version 1 (SPEC.md section 7.14). Each field has a type, and `required` is `false` for an optional field. `objects` gives the fields of each object in `classes`, `adjudications` and `issues`. I wrote this file by hand. Version 1 is frozen: a change to a field or a type of this file is a new version. |
