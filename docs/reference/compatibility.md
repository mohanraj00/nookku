# Compatibility

Release: nookku 1.2.0.

This page tells which Nookku versions read which records. It also gives the rule for a change of the format, the freeze of `verdict.json` version 1, and the upgrade path of an older record ([#579](https://github.com/mohanraj00/nookku/issues/579)).

## Python versions

Nookku supports CPython 3.10 to 3.14 ([pyproject.toml](../../pyproject.toml)). CI runs the tests on each of these versions on Ubuntu, and on 3.10 and 3.14 on macOS. With each version, a reader refuses JSON that nests too deep: the parser of Python 3.10 and 3.11 refuses it from about 1,000 levels, and Nookku refuses it above 10,000 levels on 3.12 to 3.14 ([SPEC.md section 2](../../SPEC.md#2-record-format)).

## The version numbers

Nookku has 5 version numbers:

- **The package version**, for example `1.0.0`. Until 0.3.1, the package name was `verbatim-relay`.
- **The spec version**, on the first line of [SPEC.md](../../SPEC.md). It names the record format: the row versions that a reader of the spec reads ([the rule](#the-spec-version-and-the-row-versions)).
- **The row version**, the field `v` of each row of the [tap record](glossary.md#tap-record) and the [relay record](glossary.md#relay-record) ([SPEC.md section 2](../../SPEC.md#2-record-format)). Each row has its own version, so one record can have rows of 2 or more versions.
- **The `verdict.json` version**, the field `v` of `verdict.json` ([SPEC.md section 7.14](../../SPEC.md#714-verdict)).
- **The gate result version**, the field `v` of `result.json` of a gate run ([SPEC.md section 7.15](../../SPEC.md#715-gate-run)). It is `1`. The matrix does not show it, because it has only one value.

## The matrix

Each row of the table gives the releases with the same values. The data is [matrix.json](../../conformance/compat/matrix.json). The method is [scripts/compat_matrix.py](../../scripts/compat_matrix.py): for each tag `v<version>`, it reads `pyproject.toml`, the first line of `SPEC.md`, the field table of `verdict.json` in `SPEC.md`, and the version constants of `record.py`.

| Nookku | Package | Spec | Rows that it writes | Rows that it reads | `verdict.json` |
|---|---|---|---|---|---|
| 0.1.0 | `verbatim-relay` | `0.1` | `0.1` | `0.1` | none |
| 0.2.0 | `verbatim-relay` | `0.2` | `0.2` | `0.1`, `0.2` | none |
| 0.3.0 | `verbatim-relay` | `0.2` | `0.2`, `0.3` | `0.1`, `0.2`, `0.3` | none |
| 0.3.1 | `verbatim-relay` | `0.3` | `0.2`, `0.3` | `0.1`, `0.2`, `0.3` | none |
| 0.4.0 to 0.5.6 | `nookku` | `0.3` | `0.2`, `0.3` | `0.1`, `0.2`, `0.3` | none |
| 0.5.7 | `nookku` | `0.3` | `0.2`, `0.3` | `0.1`, `0.2`, `0.3` | `1` |
| 0.5.8 to 0.5.9 | `nookku` | `0.3` | `0.2`, `0.3`, `0.4` | `0.1`, `0.2`, `0.3`, `0.4` | `1` |
| 0.6.0 to 0.6.2 | `nookku` | `0.3` | `0.2`, `0.3`, `0.4` | `0.1`, `0.2`, `0.3`, `0.4` | `1`, with the optional `adjudications` and `issues` |
| 0.7.0 | `nookku` | `0.3` | `0.2`, `0.3`, `0.4`, `0.5` | `0.1`, `0.2`, `0.3`, `0.4`, `0.5` | `1`, with the optional `adjudications` and `issues` |
| 1.0.0 to 1.2.0 | `nookku` | `1.0` | `0.2`, `0.3`, `0.4`, `0.5` | `0.1`, `0.2`, `0.3`, `0.4`, `0.5` | `1`, with the optional `adjudications` and `issues` |
| Unreleased | `nookku` | `1.0` | `0.2`, `0.3`, `0.4`, `0.5` | `0.1`, `0.2`, `0.3`, `0.4`, `0.5` | `1`, with the optional `adjudications` and `citation_evidence` and `issues` |

Each row version after `0.2` is for some rows only:

- `0.3` is the row of a failed stream.
- `0.4` is a `stream_part` row or a `websocket_frame` row of the tap record.
- `0.5` is an `exchange` row or a `turn` row with `attachments`.

Each other row has the version `0.2`.

## The formats of 1.1.0

1.1.0 writes and reads the same row versions as 1.0.0. It writes `0.2` to `0.5`, and it reads `0.1` to `0.5`. Thus it is in the row "1.0.0 to 1.2.0" of the matrix, and the spec version stays `1.0`. The other formats keep their versions:

- **`verdict.json`** stays version 1. The pin [verdict_v1.json](../../conformance/compat/verdict_v1.json) does not change.
- **The gate result** stays version 1. 1.1.0 adds 2 optional fields: `totals` of `result.json`, and `recorded` in the `replay` object of a test. It also adds the value `recorded` of `check` and new texts in `problems` ([gate-result.md](gate-result.md#the-change-rule)).
- **The gate file** stays version 1. 1.1.0 adds the optional top keys `groups` and `totals`, and the optional key `recorded` of a `replay` object. Nookku 1.0.0 refuses a gate file with one of these keys and runs no test ([gate-a-release.md](../how-to/gate-a-release.md)).
- **The [finding record](glossary.md#finding-record)** stays format `1.0`. A finding record of an answer key mismatch with 2 or more fields gives the first field that does not match ([SPEC.md section 10.1](../../SPEC.md#101-fields)).

1.1.0 also adds 2 formats, each with the version 1: the release record of `nookku gate release` ([SPEC.md section 7.20](../../SPEC.md#720-release-record), pinned by [gate_release_v1.json](../../conformance/compat/gate_release_v1.json)) and the result of `nookku differential run` ([SPEC.md section 7.19](../../SPEC.md#719-differential-run)). Nookku 1.0.0 has no command that reads them.

## The formats of 1.2.0

1.2.0 writes and reads the same row versions as 1.1.0. It writes `0.2` to `0.5`, and it reads `0.1` to `0.5`. Thus it is in the row "1.0.0 to 1.2.0" of the matrix, and the spec version stays `1.0`. The other formats keep their versions:

- **`verdict.json`** stays version 1. The pin [verdict_v1.json](../../conformance/compat/verdict_v1.json) does not change. In an untrusted gate test, a recording error of a stdio MCP server can add a text to `problems` ([SPEC.md section 7.14](../../SPEC.md#714-verdict)).
- **The gate result** stays version 1. 1.2.0 adds 2 optional fields: `entry_trust` of `result.json`, and `entry_supplied` in each object of `tests`. Both are only in the result of an untrusted run. It also adds the value `entry_trust` of `check` in the checks of a test, and new texts in `problems` ([gate-result.md](gate-result.md#the-change-rule)). The pin [gate_result_v1.json](../../conformance/compat/gate_result_v1.json) gets the optional field `entry_trust`.
- **The gate file** stays version 1. 1.2.0 adds the optional top key `entry_trust`, with the only value `untrusted`. Nookku 1.1.0 refuses a gate file with this key and runs no test ([gate-untrusted-code.md](../how-to/gate-untrusted-code.md)).
- **The gate release record** stays version 1. A row of `gates` has the optional key `entry_trust`, only if the verified gate result has it. The pin [gate_release_v1.json](../../conformance/compat/gate_release_v1.json) gets `optional_gate_keys`.
- **The [finding record](glossary.md#finding-record)** stays format `1.0`.
- **The test manifest** has new keys only for an untrusted gate test: `entry_trust`, `entry_stopped`, `entry_supplied` and `mcp_stdio_error` ([SPEC.md section 7.2](../../SPEC.md#72-start-and-end)). The key `citation_required_json` is in `trace` of the manifest only if its value is `true`, so the manifest of a test that does not use the key is the same as in 1.1.0.

The default of each new config key keeps the behavior of 1.1.0. The config keys `entry_env` and `citation_required_json` are new, and Nookku 1.1.0 refuses a `config.json` with one of them. A result of an untrusted run is not usable with 1.1.0: `nookku gate verify` of 1.1.0 exits with 2. A gate result and a [test folder](glossary.md#test-folder) of the default mode have no new field, so 1.1.0 and 1.2.0 read each other's files, with one exception: `nookku trace` of 1.1.0 ignores `citation_required_json` in a manifest ([upgrade.md](../how-to/upgrade.md#120)).

## The formats after 1.2.0

The code after 1.2.0 is in the row "Unreleased" of the matrix. It writes and reads the same row versions as 1.2.0, and the spec version stays `1.0`. The citation evidence of a tool span ([SPEC.md section 8.6](../../SPEC.md#86-findings), [#819](https://github.com/mohanraj00/nookku/issues/819)) adds these parts:

- **`verdict.json`** stays version 1. It gets the optional field `citation_evidence`, only for a test with the config value `citation_evidence` `app`. The pin [verdict_v1.json](../../conformance/compat/verdict_v1.json) gets this one optional field.
- **`findings.json`** gets the key `no_source` in each test, and the key `citations` only for a test with `citation_evidence` `app`.
- **The test manifest** has `citation_evidence` in `trace` only if its value is `app`. Thus the manifest of a test that does not use the key does not change.

The default of the config key `citation_evidence` is `record`, which keeps each count and each verdict of 1.2.0. Nookku 1.2.0 refuses a `config.json` with this key. For a test folder with `citation_evidence` `app`, `nookku trace` of 1.2.0 ignores the key and gives the [findings](glossary.md#findings) of `record`, and the verdict check of 1.2.0 refuses the `verdict.json`, because it has a field that 1.2.0 does not compute.

## The spec version and the row versions

Spec version 1.0 includes the row versions `0.1` to `0.5`: a reader of this spec reads each of them. 1.0.0 is the first release with this spec version ([#735](https://github.com/mohanraj00/nookku/issues/735)).

The rule, from spec version 1.0:

- A new row version needs a new spec version. The new spec version includes the new row version and each older row version.
- A change of the spec text with no new row version can keep the spec version.

Before 1.0, the spec version stayed `0.3` when 0.5.8 added the row version `0.4` and 0.7.0 added `0.5`. Thus for a release before 1.0.0, use the row versions of the matrix, not the spec version, to find the releases that read a record. [tests/test_compat.py](../../tests/test_compat.py) checks the first line of SPEC.md against the matrix, and fails if a row version changes and the spec version does not.

## The incompatible releases

A reader refuses a row version that it does not know. The [audit](glossary.md#audit) then gives `record_invalid` with an error that names the version. These releases write a row that the release before them cannot read:

| Release | The new rows | The older reader that refuses them |
|---|---|---|
| 0.2.0 | Each row has the version `0.2`. | 0.1.0 reads only `0.1`. It cannot read a record of 0.2.0. |
| 0.3.0 | The row of a failed stream has the version `0.3`. | 0.2.0 refuses a record with a failed stream. |
| 0.5.8 | A tap record of a streamed reply has `stream_part` or `websocket_frame` rows with the version `0.4`. | 0.5.7 and older read only `0.1` to `0.3`. They refuse a tap record of a streamed reply ([upgrade.md](../how-to/upgrade.md#058), [#517](https://github.com/mohanraj00/nookku/issues/517)). |
| 0.7.0 | A row with attachments has the version `0.5`. | 0.6.2 and older refuse a record with an attachment ([upgrade.md](../how-to/upgrade.md#070)). |

A record with none of the new rows has only row versions that the older release reads.

## The rule for a change

Each release reads each row version of each older release. [tests/test_compat.py](../../tests/test_compat.py) checks this rule on the matrix.

A change is incompatible if an older reader can read a new record and give a wrong result. These changes are incompatible:

- a new row type;
- a new field that the audit must check, for example `attachments`;
- a new meaning of a field or of a value, for example a 2xx status with `reply: null`;
- a field that a release removes, or a new type for a field;
- a new rule for a hash or for the order of the rows.

An incompatible change gives the changed rows a new row version, so that an older reader refuses them with an error that names the version. A writer writes the new version only in the rows that change. Each other row keeps its version, so a record with no changed row stays readable for the older release. An incompatible change needs a new row in the matrix, an upgrade step in [upgrade.md](../how-to/upgrade.md), and a conformance case. A change of `SPEC.md` or of the record format is a level 1 change ([docs/STANDARD.md](../STANDARD.md#approvals)).

These changes are compatible, and they keep the row version:

- a new optional field that an older reader can ignore with no wrong result, for example `replied` of 0.6.0. A 0.5.9 audit reads a tap record of 0.6.0 ([upgrade.md](../how-to/upgrade.md#060)).
- a new row version in the reader only, with no change of the writer;
- a change of the docs or of the output of a command, with no change of a file.

## `verdict.json` version 1 is frozen

Version 1 has 6 required fields: `v`, `test`, `verdict`, `limits`, `classes` and `problems`. It has 2 optional fields: `adjudications` and `issues`. 0.5.7 wrote the first version 1. 0.6.0 added the 2 optional fields and kept the version 1. [verdict_v1.json](../../conformance/compat/verdict_v1.json) pins each field, its type, and the fields of each object in `classes`, `adjudications` and `issues`. The test fails if an expected `verdict.json` of the [verdict cases](../../conformance/verdict/) differs from the pin, or if the field table of SPEC.md section 7.14 differs from it.

The rule for a later version:

- Version 1 does not change. Do not add, remove or change a field of version 1.
- A later version only adds optional fields. It keeps each field of version 1, with its type and its meaning, and it gets a new pin file.
- A program that reads version 1 can read a later version if it ignores each field that it does not know.

## The gate result version 1 is frozen

A rollout controller reads `result.json` of a gate run and the copy of its [seal](glossary.md#seal). [The gate result contract](gate-result.md) gives the fields of version 1, the exit codes of `nookku gate run` and `nookku gate verify`, and the rule for a change ([#713](https://github.com/mohanraj00/nookku/issues/713)). The rule is the rule of `verdict.json`: a later release of the same major version only adds optional fields. A field that a release removes or renames, a new type, a new verdict value and a new exit code need a new major version of Nookku and a new value of `v`. [gate_result_v1.json](../../conformance/compat/gate_result_v1.json) pins the fields, and [tests/test_gate_contract.py](../../tests/test_gate_contract.py) checks them.

## The upgrade path of an older record

No tool converts a record to a newer version. A conversion is not necessary, and the [seal](glossary.md#seal) of the [test folder](glossary.md#test-folder) would not agree with the new record ([SPEC.md section 7.4](../../SPEC.md#74-seal)). Do these steps:

1. Keep the record as it is.
2. Read it with the current Nookku, for example with [`nookku audit`](commands/audit.md). Each release reads each older row version (the matrix above).
3. To get the `findings.json` and the `verdict.json` of the current release for an older test, run [`nookku trace`](commands/trace.md). It builds the [trace](glossary.md#trace) again, writes the 2 files again and updates the seal. It uses only sources that agree with the seal. A manifest of 0.5.6 or older has no key `verdict`, so its verdict has no limits.

If an older Nookku must read a newer record, it cannot. Upgrade Nookku on each computer that reads your records, for example a CI job, before it reads a record of a newer release ([upgrade.md](../how-to/upgrade.md)).
