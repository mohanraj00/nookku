# Upgrade Nookku

Release: nookku 1.4.0.

This page upgrades the CLI, the package in your app's environment, the Claude Code [plugin](../reference/glossary.md#plugin) and the Codex hooks. Some releases need a special step. Read the section of each release from your version to the new version in [Releases with a special step](#releases-with-a-special-step). [CHANGELOG.md](../../CHANGELOG.md) lists all changes.

The output on this page is the real output of each step. I used the toy shop project of [getting-started.md](../getting-started.md) on macOS. The output of steps 2 and 5 comes from nookku 0.4.0. The output of the [0.3.0](#030) section comes from verbatim-relay 0.3.0 and Claude Code 2.1.294. I shortened the paths of the folders to `.../`. The test id and the times are different on your machine.

## 1. End each running test

End each running test before you upgrade. A new version can read the `current.json` of an old test as no test, and then it does not stop the old [bridge](../reference/glossary.md#bridge) (see [0.3.0](#030)).

In each project that uses Nookku, run:

```bash
nookku status
```

If the line names a test, end it:

```bash
nookku end
```

If the line names no test and [relay mode](../reference/glossary.md#relay-mode) is on, follow [recover-a-stuck-test.md](recover-a-stuck-test.md).

## 2. Upgrade the CLI and the package

If you installed the CLI from PyPI, run:

```bash
uv tool upgrade nookku
```

If you installed it from the repo, install it again:

```bash
uv tool install --force git+https://github.com/mohanraj00/nookku
```

Check the version:

```bash
nookku --version
```

```text
nookku 0.4.0
```

The hooks of the kit use the Python and library folder of the CLI install in isolated mode. If you install the CLI in a new place or the hook command changes in a release, run `nookku init` again.

If your [entry](../reference/glossary.md#entry) imports `nookku`, for example to use `serve()`, upgrade the package in your app's environment too ([connect-your-agent.md](connect-your-agent.md#in-python-use-serve)). With uv, run:

```bash
uv sync --upgrade-package nookku
```

If your version constraint excludes the new version, change the constraint first, for example with `uv add --dev "nookku>=0.3"`. Then check the version with the interpreter of the entry:

```bash
.venv/bin/python -m nookku --version
```

```text
nookku 0.4.0
```

## 3. Update the plugin

If you use the plugin in Claude Code, update the marketplace and the plugin:

```bash
claude plugin marketplace update nookku
claude plugin update nookku@nookku
```

The second command names the new version, or says that the plugin is already at the latest version. Restart Claude Code to load the new version. `claude plugin list` shows the version of `nookku@nookku`.

If you use the plugin in Codex, update the marketplace, then add the plugin again:

```bash
codex plugin marketplace upgrade nookku
codex plugin add nookku@nookku
```

The second command installs the version of the updated marketplace. In the Codex spike, these 2 commands moved the installed plugin from 1.0.0 to 1.0.1, then to 1.0.2 ([data](../../proofs/spikes/codex-plugin.json), `installation`, [method](../../scripts/spike_codex_plugin.py)). `codex plugin list` shows the installed version.

Restart Codex to load the new version. Do this step before step 4. If the plugin script of a release changes, the gate refuses the old plugin: its script SHA-256 is not the SHA-256 of the new CLI ([SPEC.md section 7.8](../../SPEC.md#78-codex-hook-gate)). A trust step does not correct this.

Each hook of the plugin, its MCP server and `/nookku` run the `nookku` command from `PATH`. Upgrade the CLI and the plugin to the same version. The plugin has no options: it reads `config.json`. If you set plugin options before 0.4.0, set the same keys with `nookku init plugin` ([reference/cli.md](../reference/commands/init.md)).

## 4. Trust the Codex hooks again

If you use Codex, with the plugin or with the [project hooks](../reference/glossary.md#project-hooks), start `codex` in the project. Type `/hooks`, check the 2 nookku hooks and trust them.

Do not skip this step. If Codex does not trust the hooks, it does not run them, and the model answers your test messages. `nookku start` refuses a test until you trust them ([SPEC.md section 7.8](../../SPEC.md#78-codex-hook-gate)) ([troubleshooting.md](../troubleshooting.md#in-codex-the-model-answers-my-test-messages)). You must trust a hook again after each change to it, for example after a new `nookku init` or a new plugin version ([codex.md](codex.md#install)).

## 5. Run `check`

`check` needs a fresh egress answer ([cli.md](../reference/commands/register.md)). If you have none, type the prompt `nookku start` first, or run `nookku register` with the answer.

```bash
nookku check
```

```text
Test 20261011-185044-0f7c: .../toy-shop/.nookku/tests/20261011-185044-0f7c
Reply: Which item is this about: the mug or the teapot?
Audit: exit 0
PASS
```

`check` runs a short test with one message through the new version, and exits with 0 if it passes ([reference/cli.md](../reference/commands/check.md)). If it fails, each FAIL line gives the cause and the fix ([troubleshooting.md](../troubleshooting.md#end-a-test)).

## Releases with a special step

### Unreleased

A [tap record](../reference/glossary.md#tap-record) or a [relay record](../reference/glossary.md#relay-record) gets the row version `"0.6"` only for a [structured input](../reference/commands/run.md). Without structured input, the row versions do not change, and no step is necessary.

Nookku 1.4.0 and older refuse a record with a `"0.6"` row and a script with a structured input. Upgrade each computer that runs such a script or reads its record. If your entry reads the input lines itself, it must read input version 2 before you add it to `structured_entries` ([config.md](../reference/config.md)).

If you use Claude Code, these steps are necessary. Without them, `nookku start` refuses each test:

1. Update Claude Code to 2.1.295 or later. Before this version, a failed hook does not block the prompt ([data](../../proofs/hook-timeout/claude-code.json), [method](../../scripts/proof_hook_timeout.py)).
2. If you use the plugin, upgrade the CLI first, then [the plugin](#3-update-the-plugin). Nookku 1.4.0 refuses the new plugin, and the new CLI refuses the plugin of 1.4.0.
3. If you use the [project hooks](../reference/glossary.md#project-hooks), run `nookku init claude-code` again in each project.

If you use the plugin in Codex, its hook script changes. Update the plugin, then [trust the hooks again](#4-trust-the-codex-hooks-again).

If you set `CODEX_HOME`, give it a full path. `nookku start` now refuses a relative path, because it cannot check the Codex hooks with one ([SPEC.md section 7.8](../../SPEC.md#78-codex-hook-gate)).

### 1.4.0

No record changes its row version, and the commands of the project hooks do not change ([compatibility.md](../reference/compatibility.md#the-formats-of-140)). A step is necessary if you keep or verify gate results. If none of these cases applies to you, no step is necessary:

- **A gate result or a release record of another version.** 1.4.0 computes 1 more class for each test, so 1.3.0 and 1.4.0 refuse the gate results of each other. `nookku gate verify` then exits with 2, also for a gate file with no new key ([results and method](../../proofs/release/claude-code-1.4.0.md#the-gate-comparison-with-130)). Do these steps:
  1. Before the upgrade, verify each gate result that you still need with 1.3.0, and write its release record with 1.3.0.
  2. Upgrade each computer that runs or verifies a gate at the same time, for example each CI job.
  3. If 1.4.0 must verify a gate result of 1.3.0, run the gate again with 1.4.0.
- **A file with a new key.** Nookku 1.3.0 runs no test of a gate file with `variants`, with a limit of `entry_failed`, or with an answer key that has the match `absent`. It does not know the option `--variant`. Upgrade each computer that uses such a file or this option.
- **A program that stops `nookku run --script` or `nookku gate run`.** The test of 1.4.0 ends with its program, also after SIGKILL. In 1.3.0, the entry continued. If your job used the entry after such a stop, start the entry apart from the test.

### 1.3.0

No record changes its row version, and the commands of the project hooks do not change ([compatibility.md](../reference/compatibility.md#the-formats-of-130)). A step is necessary if you keep or verify gate results. If none of these cases applies to you, no step is necessary:

- **A gate result or a release record of another version.** 1.3.0 computes 1 more class for each test, so 1.2.0 and 1.3.0 refuse the gate results of each other. `nookku gate verify` then exits with 2, also for a gate file with no new key ([results and method](../../proofs/release/claude-code-1.3.0.md#the-gate-comparison-with-120)). Do these steps:
  1. Before the upgrade, verify each gate result that you still need with 1.2.0, and write its release record with 1.2.0.
  2. Upgrade each computer that runs or verifies a gate at the same time, for example each CI job.
  3. If 1.3.0 must verify a gate result of 1.2.0, run the gate again with 1.3.0.
- **The verdict of an older test.** The [API](../reference/api.md) of 1.3.0 gives no verdict for a test of 1.2.0. To get it, run `nookku trace <test id>` with 1.3.0. Do not do this for a test of a gate result that you still need. The command writes `findings.json` again, and then no version can verify that gate result.
- **A file with a new key.** Nookku 1.2.0 runs no test of a gate file with the test key `answers` or with a limit of `retrieval_miss`. It starts no test with the config key `citation_evidence`, also with the value `record`. It does not know the option `--entry-pod`. Upgrade each computer that uses such a file or this option.
- **A `retrieval` rule in an answer key.** If an answer has a value and a `retrieval` rule, 1.2.0 does not check the rule and gives no message. If an answer has only the rule, the test does not start. Use such a key file only with 1.3.0.
- **A reader of [finding records](../reference/glossary.md#finding-record).** A finding record of an answer key mismatch has the version `1.1`. Nookku 1.2.0 reads it. If your own reader accepts only the text `1.0`, change it to accept each `1.<minor>` ([import-a-finding-record.md](import-a-finding-record.md#5-pin-the-version)).

### 1.2.0

No record changes its version, and the commands of the project hooks do not change ([compatibility.md](../reference/compatibility.md#the-formats-of-120)). A test, a gate run and a gate result of the default mode have the same form as in 1.1.0. A gate folder of 1.1.0 verifies with 1.2.0 and gives the same exit code and output. If none of these cases applies to you, no step is necessary:

- **The untrusted entry mode.** The mode is new, and it runs only on Linux ([gate-untrusted-code.md](gate-untrusted-code.md)). It adds the option `nookku gate run --entry-account`, the options `--entry-trust` and `--no-entry-supplied` of `nookku gate verify`, the option `--entry-env` of `nookku init`, the gate file key `entry_trust` and the config key `entry_env`. Nookku 1.1.0 refuses each of these. It exits with 2 on an unknown option, and it refuses a gate file or a `config.json` with an unknown key. Upgrade each computer that runs or verifies such a gate, for example a CI job.
- **A result of an untrusted run.** A result of an untrusted run has the new field `entry_trust` and the new list `entry_supplied` in each test. Nookku 1.1.0 cannot use such a result: `nookku gate verify` exits with 2, and `nookku gate release` refuses it. A release record of 1.2.0 has `entry_trust` in the row of such a gate. Verify each gate result and each release record with 1.2.0. A gate result with no `entry_trust` field keeps its old exit code and output.
- **A config key that 1.1.0 refuses.** If `.nookku/config.json` has `entry_env` or `citation_required_json`, also with the value `false`, Nookku 1.1.0 refuses the file and starts no test. Do not share such a file with a computer that has 1.1.0. If a test with `citation_required_json` set to `true` has a [trace](../reference/glossary.md#trace) built by 1.1.0, 1.1.0 ignores the key, so build the trace with 1.2.0.
- **Replies that are not a JSON object.** The default of `citation_required_json` is `false`, and then each [finding](../reference/glossary.md#findings) stays as it was. If you set it to `true`, each reply that is not a JSON object, also a plain greeting, is a `citation_missing` finding. Set it only after you check that each reply must cite, or set a limit that accepts the greetings ([config.md](../reference/config.md#test-keys)).
- **Children of the entry.** When the entry exits, the [tap](../reference/glossary.md#tap) now sends SIGKILL to each other process of its process group. Before, such a child continued after the test. If the entry starts a helper that must live longer than the entry, for example a stock service, start it outside the entry or give it its own session. A child with its own session or process group is not in the group ([SPEC.md section 4.2](../../SPEC.md#42-stdio-mode)).

### 1.1.0

No record changes its version, and the commands of the project hooks do not change ([compatibility.md](../reference/compatibility.md#the-formats-of-110)). If none of these cases applies to you, no step is necessary:

- **A gate file with a new key.** If a gate file has the top key `groups` or `totals`, or the key `recorded` in a `replay` object, upgrade each computer that runs it, for example a CI job. Nookku 1.0.0 refuses such a gate file and runs no test ([gate-a-release.md](gate-a-release.md)).
- **Test names that differ only in case.** `nookku gate run` refuses a gate file with 2 test names that are equal when you ignore case, for example `Refund` and `refund`. Give each such test a different name.
- **A symbolic link in a [test folder](../reference/glossary.md#test-folder).** The [seal](../reference/glossary.md#seal) refuses a symbolic link or a special file in the test folder. For such a folder, `nookku verify` gives the cause and exits with 2, also for a folder that 1.0.0 sealed. The seal of 1.0.0 did not cover such an entry ([SPEC.md section 7.4](../../SPEC.md#74-seal)).

### 0.7.0

The [tap record](../reference/glossary.md#tap-record) and the [relay record](../reference/glossary.md#relay-record) get the record version `"0.5"` for a row with attachments. The command of a project hook does not change. This change needs a step:

- **The test key `answer_key` of a gate file.** `nookku gate run` refuses a gate file with the key `answer_key` in a test, and exits with 2. In 0.6.2 and older, such a test always failed. Remove the key from each test of your gate files, and declare the answer key in the `Answer key` section of the app spec ([gate-a-release.md](gate-a-release.md#limits)). `nookku gate verify` cannot use a gate folder of 0.6.2 or older with the key. Run the gate again with 0.7.0.

If no gate file has the key, no step is necessary.

### 0.6.2

No record changes its version. This change needs a step:

- **The command of a project hook.** A [project hook](../reference/glossary.md#project-hooks) of `nookku init` now starts the Python of the install in isolated mode, with the library folder of the install. Python omits the project folder and the user site from its import path ([#704](https://github.com/mohanraj00/nookku/issues/704)). `nookku start` refuses a test if a project hook has the command of an older version. Run `nookku init` again for each [harness](../reference/glossary.md#harness) that has project hooks:

  ```sh
  nookku init claude-code
  nookku init codex
  ```

  If you use Codex, trust the hooks again ([step 4](#4-trust-the-codex-hooks-again)). If you use only the plugin, no step is necessary.

### 0.6.1

No record changes its version. A 0.6.0 [audit](../reference/glossary.md#audit) reads a [tap record](../reference/glossary.md#tap-record) of 0.6.1. These changes need a step or change what you see:

- **Exit code 3 of a gate run.** `nookku gate run` and `nookku gate verify` exit with 3 if a test is inconclusive: a call failed for a provider limit or a refused service, and no good call followed it. In 0.6.0, such a test failed, and the command exited with 1. If a CI job or a rollout controller reads the exit code, make it accept 3, for example with a new run of the gate ([gate-a-release.md](gate-a-release.md#read-the-result-in-a-ci-job-or-a-rollout-controller), [#671](https://github.com/mohanraj00/nookku/issues/671)). A gate folder of 0.6.0 still verifies.
- **Timeout of a plugin hook.** `nookku start` and `nookku mode on` refuse a test if a required hook of the Claude Code plugin has a timeout that is not a whole number of at least the timeout of this version. If you changed a timeout in the plugin files, update the plugin ([step 3](#3-update-the-plugin), [#642](https://github.com/mohanraj00/nookku/issues/642)).
- **`async` in a Codex hook.** The Codex hook gate gives a required nookku hook with `"async": true` the state `modified`, and refuses the test. Remove the key, or run `nookku init codex` again. Then trust the hooks again ([codex.md](codex.md#install), [#643](https://github.com/mohanraj00/nookku/issues/643)).
- **Approvals with the value null.** If the key `approvals` of `manifest.json` is null, the [trace](../reference/glossary.md#trace) gives 1 `action_without_approval` [finding](../reference/glossary.md#findings). In 0.6.0, it gave no finding ([#640](https://github.com/mohanraj00/nookku/issues/640)).
- **Size of a new `report.md`.** `nookku evaluation add` refuses a new `report.md` larger than 1 MiB ([#644](https://github.com/mohanraj00/nookku/issues/644)).

Do the steps above. This new command is optional:

- To write each confirmed defect of a test or a gate run as a [finding record](../reference/glossary.md#finding-record), run `nookku finding export` ([cli.md](../reference/commands/finding.md), [import-a-finding-record.md](import-a-finding-record.md)).

### 0.6.0

No record changes its version. A 0.5.9 [audit](../reference/glossary.md#audit) reads a [tap record](../reference/glossary.md#tap-record) of 0.6.0. These changes need a step or change what you see:

- **Check of the Claude Code hooks.** `nookku start` and `nookku mode on` refuse a test if a project hook of `nookku init claude-code` is missing or changed, if a required plugin hook is missing or runs another command, or if `disableAllHooks` is true. If you changed a nookku hook of your project, run `nookku init claude-code` again. Update the plugin to the version of `nookku --version` ([step 3](#3-update-the-plugin)). A plugin of another version gives a warning. The refusal and its fix are in [troubleshooting.md](../troubleshooting.md#nookku-the-claude-code-hooks-of-nookku-are-not-ready-so-nookku-refuses-the-test-and-does-not-change-relay-mode) ([#554](https://github.com/mohanraj00/nookku/issues/554)).
- **New [findings](../reference/glossary.md#findings) in the verdict.** The [trace](../reference/glossary.md#trace) has 4 new finding classes: `replay_changed`, `replay_miss`, `action_without_approval` and `call_cut`. A class with no `Verdict` row has no limit, so a test that passes in 0.5.9 still passes. The trace now has 33 checks.
- **The field `replied`.** An exchange row of `tap.jsonl` can have the optional field `replied`, only for a second message in a [scripted test](../reference/glossary.md#scripted-test) ([SPEC.md section 2.1](../../SPEC.md#21-tap-record)).

Do the step above. These new commands and options are optional, and with no value a test works as in 0.5.9:

- To replay a test with the responses of its base test and no outside call, give `--recorded` to `nookku replay` ([cli.md](../reference/commands/replay.md)).
- To record the decision of a person for a mismatch with an answer key, run `nookku adjudicate` ([cli.md](../reference/commands/adjudicate.md)).
- To keep the answer keys out of reach of the model, run `nookku policy set answer_keys PATH` ([cli.md](../reference/commands/policy.md)).
- To find an action with no approval, add an `Approvals` section to the app spec ([app-spec.md](../reference/app-spec.md#approvals)).
- To send a second message during a turn, give a script row the key `during` ([cli.md](../reference/commands/run.md)).
- To record the issue rows of an [evaluation](../reference/glossary.md#evaluation), run `nookku evaluation import` or `nookku evaluation add` ([cli.md](../reference/commands/evaluation.md)).
- To serve a read-only API of the runs, run `nookku dashboard` ([api.md](../reference/api.md)).
- To read the spans of an ingress proxy, give `--ingress FILE` to `nookku trace` ([cli.md](../reference/commands/trace.md)).

### 0.5.9

No record changes its format. These changes need a step or change what you see:

- **Egress answer with an `other` part.** Each `other` part of the egress answer now needs the key `record`: `driver` or `none`. An answer with no `record` for an other part is refused, as for a database. If your registered answer has an `other` part, register the answer again. Give `record: driver` for a part whose client has OpenTelemetry instrumentation, for example pika or kafka-python. Give `record: none` for a part that you do not record ([SPEC.md section 7.11](../../SPEC.md#711-egress-discovery), [#513](https://github.com/mohanraj00/nookku/issues/513)).
- **New [findings](../reference/glossary.md#findings) in the verdict.** The [trace](../reference/glossary.md#trace) has 4 new finding classes: `citation_not_read`, `answer_key_mismatch`, `answer_key_missing` and `other_without_span`. A `Verdict` row can limit each class. A class with no row has no limit, so a test that passes in 0.5.8 still passes. The trace now has 29 checks. The config keys `citation_field` and `citation_prefix` and the app spec section `Answer key` are optional. With no value, a test works as in 0.5.8 ([app-spec.md](../reference/app-spec.md), [config.md](../reference/config.md)).
- **`nookku chat --stop`.** The command sends a signal only if the holder of `.nookku/page.lock` is a `nookku chat` page server of this project. Else it prints the pid and sends no signal ([#487](https://github.com/mohanraj00/nookku/issues/487), [#609](https://github.com/mohanraj00/nookku/issues/609)).
- **Test key in a Koodam Workspace.** If the folder `/etc/koodam/test-gateway/` has a key, a test uses it, and the entry gets the key in `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`. A folder with only some files stops the start ([SPEC.md section 7.16](../../SPEC.md#716-gateway-key-of-a-test)).

Do the steps above. These new commands and options are optional, and with no value a test works as in 0.5.8:

- To run a declared set of tests as one gate, use `nookku gate run FILE --subject DIGEST` and `nookku gate verify` ([gate-a-release.md](gate-a-release.md), [gate-a-ci-job.md](gate-a-ci-job.md)). A gate file can declare a `replay` base for a test and `proofs` files. An older Nookku refuses a gate file with the key `proofs`.
- To run a test with a simulated user, give `--persona FILE` to `nookku run` ([cli.md](../reference/commands/run.md)).
- To check that each check of the trace finds its seeded fault, run `nookku faults` in a checkout of the repo ([cli.md](../reference/commands/faults.md)).

### 0.5.8

This release changes the record format of the [tap](../reference/glossary.md#tap). If an HTTP tap gets a streamed reply, `tap.jsonl` has `stream_part` or `websocket_frame` rows with the version `"0.4"`. Nookku 0.5.7 and older read only the versions 0.1 to 0.3, so they cannot [audit](../reference/glossary.md#audit) such a record. Upgrade each computer that reads your [tap records](../reference/glossary.md#tap-record), for example a CI job, before you read a record of 0.5.8. Nookku 0.5.8 reads each older record ([SPEC.md section 2](../../SPEC.md#2-record-format), [#517](https://github.com/mohanraj00/nookku/issues/517)).

Do the steps above. These new options are optional, and with no value a test works as in 0.5.7:

- To test a WebSocket agent, give a `ws://` or `wss://` URL to `nookku tap --agent` ([http-tap.md](http-tap.md), [cli.md](../reference/cli.md)).
- To compare the proxy calls with the spans of your app, give `--openinference FILE` to `nookku trace` ([cli.md](../reference/commands/trace.md), [#516](https://github.com/mohanraj00/nookku/issues/516)).
- To send a test to an OpenTelemetry collector, give `--otlp-file FILE` or `--otlp-endpoint URL` to `nookku trace` ([cli.md](../reference/commands/trace.md), [#515](https://github.com/mohanraj00/nookku/issues/515)).
- To stream large uploads through a backend proxy, set `body_limit` to `"stream"` ([config.md](../reference/config.md), [#479](https://github.com/mohanraj00/nookku/issues/479)).

Each proxy now accepts 64 open app connections. If your app keeps more connections open at the same time, it gets status 503 or SQLSTATE `53300`, and the record has the refusal ([limits.md](../limits.md), [#506](https://github.com/mohanraj00/nookku/issues/506)).

### 0.5.7

No special step is necessary. Do the steps above.

Two new options are for CI and for a gateway. Each is optional, and with no value a test works as in 0.5.6:

- To fail a CI job on the [findings](../reference/glossary.md#findings) of a test, add a `Verdict` table to your [app spec](../reference/app-spec.md#verdict) and give `--verdict` to `nookku run` or `nookku trace`. Then a `fail` verdict gives exit 1. Without `--verdict`, the exit codes do not change ([SPEC.md section 7.14](../../SPEC.md#714-verdict), [#514](https://github.com/mohanraj00/nookku/issues/514)).
- If the clock of your LiteLLM gateway is different from the clock of the test computer, give `--gateway-skew SECONDS` to `nookku trace --gateway` ([cli.md](../reference/commands/trace.md), [#509](https://github.com/mohanraj00/nookku/issues/509)).

If your app spec already has a section with the heading `Verdict`, the bridge now reads its first table as limits. If the bridge cannot read that table as limits, the verdict of each test is `fail`, and `nookku run` prints it. Give the section another heading ([app-spec.md](../reference/app-spec.md#verdict)).

The guard now protects a tests folder outside `.nookku/` after the end of its test, also with no `NOOKKU_TESTS_DIR` in the [harness](../reference/glossary.md#harness). It reads the folders from `.nookku/tests-dirs.json`, and the start of a 0.5.7 test writes this file. A test that 0.5.6 started is not in the file. To protect its folder, set `NOOKKU_TESTS_DIR` for the harness, as in 0.5.6 ([cli.md](../reference/cli.md#the-tests-folder), [#507](https://github.com/mohanraj00/nookku/issues/507)).

### 0.5.6

No special step is necessary. Do the steps above.

Three new options are for a test in a cluster. Each is optional, and with no value a test works as in 0.5.5:

- To keep the tests outside the project, for example on a mounted volume, set `NOOKKU_TESTS_DIR` to an absolute path, or give `--tests-dir PATH` to a command. Set the variable for the [harness](../reference/glossary.md#harness) too, because the [relay](../reference/glossary.md#relay) gets no option ([cli.md](../reference/cli.md#the-tests-folder), [#457](https://github.com/mohanraj00/nookku/issues/457)).
- To read the egress spans of Koodam, run `nookku trace --egress FILE`. The new config key `egress_ignore` lists the hosts that the checks skip ([config.md](../reference/config.md), [#491](https://github.com/mohanraj00/nookku/issues/491)).
- To read the spend logs of a LiteLLM gateway, run `nookku trace --gateway SOURCE --key-alias ALIAS` ([cli.md](../reference/commands/trace.md), [#459](https://github.com/mohanraj00/nookku/issues/459)).

The proxies of a test now share one budget for request bodies, 4 times `body_limit`. If your app sends many large bodies at the same time and gets status 503, set `body_limit` to a larger value ([SPEC.md section 7.6](../../SPEC.md#76-backend-proxies), [#484](https://github.com/mohanraj00/nookku/issues/484)).

### 0.5.5

Stop each chat page of 0.5.4 before you upgrade. A page server of 0.5.4 holds a `flock` on `page.lock`, and 0.5.5 uses a POSIX record lock:

- On Linux, 0.5.5 cannot see the lock of 0.5.4. Then `nookku chat --stop` and `nookku status` do not find the old page server.
- On macOS, the lock of 0.5.4 blocks the new page server, and `--stop` sends no signal to the old one.

In each project with an open chat page, run:

```bash
nookku chat --stop
```

If you started the page with `nookku chat` in a shell, you can press Ctrl-C in that shell. Then do the steps above ([SPEC.md section 5](../../SPEC.md#5-relays), [#454](https://github.com/mohanraj00/nookku/issues/454)).

The page server of `nookku chat` now stops after 15 idle minutes. To keep it, add `--no-idle-stop` ([cli.md](../reference/commands/chat.md)).

The proxies refuse a request body above 64 MiB. If your app sends a longer body to a backend or a model API, set `body_limit` in `.nookku/config.json` to a larger whole number of bytes ([config.md](../reference/config.md), [#453](https://github.com/mohanraj00/nookku/issues/453)).

### 0.5.4

No special step is necessary. Do the steps above.

To use the new [app spec](../reference/app-spec.md):

1. Write the spec file, for example `APP_SPEC.md` in the project root. [app-spec.md](../reference/app-spec.md) gives its parts.
2. Run `nookku init <harness> --spec APP_SPEC.md`, with the [harness](../reference/glossary.md#harness) form of the project (`codex`, `claude-code` or `plugin`).

A second `init` keeps the other keys of `.nookku/config.json`. The change to `config.json` does not change the hooks, so Codex needs no new trust. The next test reads the spec ([SPEC.md section 7.1](../../SPEC.md#71-configuration), [#315](https://github.com/mohanraj00/nookku/issues/315)).

### 0.5.3

Do the steps above. Three changes need more care:

1. The egress answer needs the key `record` for each database: `proxy` (the Postgres proxy) or `driver` (the driver [trace](../reference/glossary.md#trace) of the app). Only a Postgres database with a variable can have `proxy`. A start does not use an answer of 0.5.2, so the first prompt `nookku start` after the upgrade gives the discovery task again. Check the lines of the new answer, and type `nookku start` again in the next 30 minutes ([SPEC.md section 7.11](../../SPEC.md#711-egress-discovery), [#441](https://github.com/mohanraj00/nookku/issues/441)).
2. The register step of the discovery task changed. The [harness model](../reference/glossary.md#harness-model) writes the answer to `.nookku/egress.json` with its file tool, and runs `nookku register --file .nookku/egress.json`. A valid answer removes the file. If a script of yours gives `nookku register` an answer, add `record` to each database of the answer ([SPEC.md section 7.11](../../SPEC.md#711-egress-discovery), [#449](https://github.com/mohanraj00/nookku/pull/449)).
3. For a database with `record: driver`, the harness model adds the OpenTelemetry instrumentation of the driver to your agent and tells you the change. Read the change before you start the test. `nookku replay` of a test of 0.5.2 with a database needs a new answer, because the old answer has no `record` ([SPEC.md section 7.11](../../SPEC.md#711-egress-discovery)).

The page server that `nookku start` starts now stops after 15 idle minutes. To stop a page server yourself, run `nookku chat --stop` ([cli.md](../reference/commands/chat.md)).

### 0.5.2

Do the steps above. Three changes need more care:

1. Remove the keys `backends` and `model_api` from each `.nookku/config.json`. Nookku 0.5.2 refuses a config that has them, and the error names the keys. `nookku init` writes nothing while the keys are there. In your scripts, remove the flags `--backend` and `--model-api` of `nookku init` ([config.md](../reference/config.md#no-egress-keys), [#423](https://github.com/mohanraj00/nookku/issues/423)).
2. The first prompt `nookku start` of each project starts no test. The [harness model](../reference/glossary.md#harness-model) reads the code of the app and runs `nookku register` with the egress answer. Check the lines of the answer, and type `nookku start` again in the next 30 minutes. A script that runs `nookku start` in a shell must run `nookku register` first ([SPEC.md section 7.11](../../SPEC.md#711-egress-discovery), [getting-started.md](../getting-started.md)).
3. The model API proxy records only the model APIs of the answer. In 0.5.1, it recorded both APIs by default. If a model API of your agent is not in the report, check the answer ([SPEC.md section 7.11](../../SPEC.md#711-egress-discovery)).

### 0.5.1

Do the steps above. Three changes need more care:

1. Stop each chat page of 0.5.0 before you install 0.5.1. In 0.5.0, the page of a test stops at the end of the test, so end each running test. Stop each page of `nookku page` with Ctrl-C in its terminal. A `page.json` of 0.5.0 has no `pid_start`, so 0.5.1 sends no signal to that server. If the page of a test still runs, the prompt `nookku end` and the next start print `kill <pid>`, and that start opens no page. Stop the server with that command, and then start the test again ([#397](https://github.com/mohanraj00/nookku/issues/397)).
2. Use `nookku chat` in place of `nookku page` in your scripts and docs. The old name still works and prints a note, but it goes away in a later release ([cli.md](../reference/commands/chat.md), [#394](https://github.com/mohanraj00/nookku/issues/394)).
3. The [chat page](../reference/commands/chat.md) now continues after `nookku end` in a shell, `/nookku end` and "End test". The prompt `nookku end` and the next start stop it. If a script of yours expects the page to stop at each end, stop it with the prompt `nookku end` ([#391](https://github.com/mohanraj00/nookku/issues/391)).

### 0.5.0

Do the steps above. Two changes need more care:

1. End each running test with the CLI of 0.4.3 before you install 0.5.0. A test that 0.4.3 started has no token in `current.json`, and the stdio [tap](../reference/glossary.md#tap) of 0.5.0 accepts a request only with its token ([#346](https://github.com/mohanraj00/nookku/issues/346)).
2. If a script of yours starts `nookku tap --cmd`, set the variable `NOOKKU_TAP_TOKEN` to a random value of 43 characters or more, or read the token that the tap writes to stderr at start. Send the token in the header `X-Nookku-Token` with each `POST` ([cli.md](../reference/commands/tap.md)). `nookku start` does this for you.

`nookku start` now also starts the [chat page](../reference/commands/chat.md) and opens it in your browser. To turn this off, set the config key [`page`](../reference/config.md#test-keys) to `false`.

### 0.4.0

verbatim-relay is now Nookku ([#181](https://github.com/mohanraj00/nookku/issues/181)). The package, the CLI, the module and the plugin have new names, so the steps 2 and 3 above do not apply. Do these steps in their place.

If you upgrade the old package with `uv tool upgrade verbatim-relay`, you get `verbatim-relay` 0.4.0. Its command does nothing: it prints one line with the link to this section and exits with 1 ([the test](../../tests/test_redirect.py)). If a project still has the hooks of 0.3.x, each hook event stops with exit 2 and this line, so no prompt goes to the model. Run `nookku init` in the project to replace the hooks.

1. End each running test with the old CLI:

   ```bash
   verbatim-relay end
   ```

2. Remove the old CLI and install the new CLI:

   ```bash
   uv tool uninstall verbatim-relay
   uv tool install nookku
   ```

3. In each project, run one `nookku` command, for example `nookku status`. The command moves `.verbatim-relay/` to `.nookku/`, with each test and each [seal](../reference/glossary.md#seal), and prints the 2 folders. If `config.json` has a `record` path in `.verbatim-relay/`, the command changes it to the same file in `.nookku/`.

4. If `.verbatim-relay/` and `.nookku/` both exist, each command stops with exit 1 and names the 2 folders. Each hook event is blocked. Keep one folder: move the tests that you need into `.nookku/tests/`, then remove `.verbatim-relay/`.

5. If you use the project hooks (the hook kit of 0.3), run `nookku init` again with the same [harness](../reference/glossary.md#harness) and flags. It replaces the hooks that verbatim-relay wrote. In Codex, trust the hooks again (step 4 above).

6. If you use the Claude Code plugin, remove the old plugin and its marketplace, then install the new plugin:

   ```bash
   claude plugin uninstall verbatim-relay@verbatim-relay
   claude plugin marketplace remove verbatim-relay
   claude plugin marketplace add mohanraj00/nookku
   claude plugin install nookku@nookku
   ```

   Then run `nookku init plugin` one time in each project. The plugin has no options now, so it reads each key from `.nookku/config.json`, and in a project with no config file, `/nookku start` keeps relay mode off. `init` keeps each key of an existing file. If you set plugin options before, give the same keys as flags ([reference/cli.md](../reference/commands/init.md)).

   The plugin now also works in Codex ([codex.md](codex.md#install)). If you used the project hooks in Codex, you can change to the plugin ([choose-a-relay.md](choose-a-relay.md#from-the-project-hooks-to-the-plugin)).

7. If your entry imports the package, change `verbatim_relay` to `nookku` in the import, for example `from nookku.agent import serve`. Then change the package in your app's environment:

   ```bash
   uv remove --dev verbatim-relay
   uv add --dev nookku
   ```

8. If you set `VERBATIM_RELAY_HOME`, set `NOOKKU_HOME` in its place. `verify` still reads the seal copies of old tests from `~/.verbatim-relay/seals/`, or from `VERBATIM_RELAY_HOME` if it is set.

Then run `check` (step 5 above).

### 0.3.0

**A test that 0.2.0 started.** `current.json` now needs `pid_start`, the start time of the bridge ([#44](https://github.com/mohanraj00/nookku/issues/44)). 0.3.0 treats a test that 0.2.0 started as not running. `status` names no test, and `end` removes `current.json` but sends no signal to the old bridge. The old bridge and its entry continue to run.

I made this state with 0.3.0: I started a test and removed `pid_start` from its `current.json`. Then `status` and `end` printed:

```text
relay mode is on.
```

```text
No test runs. Relay mode is off.
```

Find the old bridge:

```bash
ps -A -o pid=,command= | grep '[v]erbatim_relay bridge'
```

```text
38282 .../bin/python -m verbatim_relay bridge --root .../toy-shop --test 20261007-224554-4b17
```

Stop it with SIGTERM, the default signal of `kill`:

```bash
kill 38282
```

On SIGTERM, the bridge ends the test as `end` does: it stops the entry, and writes the [trace](../reference/glossary.md#trace), the [audit](../reference/glossary.md#audit) and the seal. The bridge of 0.2.0 does the same ([bridge.py of 0.2.0](https://github.com/mohanraj00/nookku/blob/v0.2.0/src/verbatim_relay/bridge.py#L514)). In my run, the [test folder](../reference/glossary.md#test-folder) then had `audit.json` and `seal.json`:

```bash
nookku verify 20261007-224554-4b17
```

```text
Test 20261007-224554-4b17. Seal: intact. No record changed after the end of the test.
```

Do not use `kill -9` on the bridge. With SIGKILL, the bridge cannot write the audit and the seal ([recover-a-stuck-test.md](recover-a-stuck-test.md#4-learn-what-a-stale-currentjson-is)).

**Unknown keys in `config.json`.** `start`, `check` and `init` now stop at an unknown key, for example a key with a typo ([#89](https://github.com/mohanraj00/nookku/issues/89)). Before, `start` accepted it. With the key `evaluation` in place of `evaluate`, `check` printed this text and exited with 1:

```text
nookku: .nookku/config.json has unknown keys: ['evaluation']. Correct or remove them.
```

Correct the name of the key, or remove it. [reference/config.md](../reference/config.md) lists each key.
