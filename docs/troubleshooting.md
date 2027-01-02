# Troubleshooting

Release: nookku 1.4.0. New in 0.7.0: the sealed refusal record of a refused start.

If you see a problem but no error text, find the problem in [Symptoms](#symptoms). If you have an error text, find it in the sections after Symptoms. Each of these sections gives a real error text from the code, its cause and the fix. The source file of each text is in parentheses. A part in angle brackets, for example `<test-id>`, changes from run to run.

First, look in the [test folder](reference/glossary.md#test-folder) `.nookku/tests/<test-id>/`. `bridge.log` has the steps of the [bridge](reference/glossary.md#bridge). `app.log` has the stderr of your [entry](reference/glossary.md#entry) and your app.

## Symptoms

| Symptom | Fix |
|---|---|
| `nookku check` passes, but the replies are wrong. | `check` does not judge the reply. Do the steps in [Make sure that check runs your real app](how-to/connect-your-agent.md#make-sure-that-check-runs-your-real-app). The [entry for this symptom](#nookku-check-passes-but-the-replies-are-wrong) gives the cause. |
| The viewer shows an old test or the check test. | This is correct before the start of a test. The viewer shows the last test, and after `check` this is the check test. When a test starts, the viewer shows a header line with the new test id ([test-your-app.md](how-to/test-your-app.md#start-the-viewer)). If no new header comes, run `nookku status` to see if a test runs ([recover-a-stuck-test.md](how-to/recover-a-stuck-test.md#1-run-status)). |
| `trace` or `verify` shows the check test, not your test. | These commands use the latest test. If you ran `check` after your test, give the id of your test ([read-the-results.md](how-to/read-the-results.md#1-find-the-test-id)). |
| A prompt went to the model in [relay mode](reference/glossary.md#relay-mode). | In relay mode, the [relay](reference/glossary.md#relay) blocks each prompt. Run `nookku status`. If it says `relay mode is off.`, start a test with the prompt `nookku start`. If relay mode is on, the hooks did not run. In Codex, trust the hooks ([In Codex, the model answers my test messages](#in-codex-the-model-answers-my-test-messages)). In Claude Code, install the relay again ([project hooks](how-to/claude-code-project-hooks.md#install), [plugin](how-to/claude-code-plugin.md#install)). |
| Codex does not run the hooks. | Codex runs [project hooks](reference/glossary.md#project-hooks) only after a person trusts them. Do the trust step ([codex.md](how-to/codex.md#install), [In Codex, the model answers my test messages](#in-codex-the-model-answers-my-test-messages)). |
| Each message reaches the agent two times. | The [plugin](reference/glossary.md#plugin) and the project hooks both run. Use one form ([Each message reaches the agent two times](#each-message-reaches-the-agent-two-times)). |
| The app's sessions show in `claude --resume` or `codex resume`. | The app runs its [harness](reference/glossary.md#harness) in the project root. Run it in a subfolder ([The app's sessions show in `claude --resume` or `codex resume`](#the-apps-sessions-show-in-claude---resume-or-codex-resume)). |
| A test does not start. | Find the error text in [Start a test](#start-a-test). |
| The test does not end, or each prompt says that no test runs. | Follow [recover-a-stuck-test.md](how-to/recover-a-stuck-test.md). |
| No `report.md` after the end. | The model writes `report.md` only after the prompt `nookku end`. `nookku end` in a shell, or `/nookku end` in the plugin, ends the test with no [evaluation](reference/glossary.md#evaluation). If `evaluate` is `false` in the configuration, no evaluation starts. If you denied a command of the evaluation, the model can stop. Type the prompt `nookku end` again. If the latest test has no `report.md`, this prompt starts its evaluation. A check test that ended does not count: after `nookku check`, the prompt evaluates the test before it ([SPEC.md section 9.1](../SPEC.md#91-start), [test-your-app.md](how-to/test-your-app.md#7-allow-the-evaluation-commands)). In Codex, the sandbox must let the model write in the project ([codex.md](how-to/codex.md#use)). |
| The [audit](reference/glossary.md#audit) exits with 1 or 2. | Read the [break](reference/glossary.md#break) or the error in `audit.json` ([read-the-results.md](how-to/read-the-results.md#3-read-the-audit)). For each error text, read [Audit, verify and trace](#audit-verify-and-trace). |
| `nookku verify` says `Seal: BROKEN`. | A file of the test folder changed after the end of the test. Do not trust the changed files. Run a new test ([Audit, verify and trace](#audit-verify-and-trace)). |

## Install

### `nookku: error: unrecognized arguments: --entry python3 agent.py`

(argparse, from `nookku init`) **Cause.** You have version 0.1.0 from PyPI. It has no tests and no entry. Check with `nookku --version`.

**Fix.** Run `uv tool upgrade nookku`. The docs are for version 1.4.0.

### `nookku: command not found`

**Cause.** The folder of `uv tool` programs is not on `PATH`.

**Fix.** Run `uv tool update-shell`, then open a new terminal. The plugin runs `nookku` from `PATH`.

## Start a test

### `nookku: .nookku/config.json has no 'entry' command, so the test cannot start`

(config.py, bridge.py) **Cause.** `config.json` has no `entry`, or it is empty. For example, you ran `nookku init claude-code` with no `--entry`. Then `init` ends with the note `Note: .nookku/config.json has no entry, so a test cannot start yet.` `nookku start`, the prompt `nookku start`, `check`, `run` and the `run_script` tool of `nookku mcp` refuse the test. Relay mode stays off.

**Fix.** Write the command that starts your agent: `nookku init <relay> --entry "<command>"`, with the relay that you use (`plugin`, `claude-code` or `codex`). For example, `nookku init claude-code --entry "python3 agent.py"`. The key `entry` is in [reference/config.md](reference/config.md#test-keys). You can also ask the [harness model](reference/glossary.md#harness-model) to run `nookku setup` ([how-to/connect-your-agent.md](how-to/connect-your-agent.md)).

### `nookku: cannot read .nookku/config.json: <reason>`

(config.py) **Cause.** The file does not exist, or it is not valid JSON. `init` gives this error too, and then it writes nothing. `nookku view` and `nookku transcript` use the defaults if the file does not exist. If the file exists and is not valid, they give this error, or the error of the key, and exit with 2. If the config breaks while `nookku view` follows a project with no entry, the view adds `The view reads the config again when it changes.`, shows the error one time and continues to wait. `transcript --trace --compact` and `transcript --trace --no-compact` do not read the config, so they do not give this error.

**Fix.** Correct the JSON. To write a new file, remove the file and run `nookku init`.

### `nookku: .nookku/config.json has unknown keys: ['<key>']. Correct or remove them.`

(config.py) **Cause.** `config.json` has a key that Nookku does not know, for example a key with a typo. `start`, `check` and `init` stop with this error. In relay mode, the relay blocks each prompt with the same error.

**Fix.** Correct the name of the key, or remove it. [reference/config.md](reference/config.md) lists each key.

### `nookku: .nookku/config.json: 'openai_stream' must be true or false`

(config.py) **Cause.** The key `openai_stream` is not a JSON boolean, for example `"true"` or `1`. `start`, `check`, `init` and `mode on` stop with this error. In relay mode, the relay blocks each prompt with it.

**Fix.** Write `true` or `false` with no quotes ([reference/config.md](reference/config.md)).

### `nookku: 'models' must be a list of claude-code, codex`

(bridge.py) **Cause.** `models` has another value, for example `"claude"`.

**Fix.** Use only `claude-code` and `codex`, in a list.

### `nookku: .nookku/config.json: the URL of openai (OPENAI_BASE_URL) must be an http or https URL: ''`

(model_api.py) **Cause.** `model_api` gives an empty URL or a URL that is not `http` or `https`. An empty URL does not fall back to the variable.

**Fix.** Give a full URL, or `null` to take the URL from the variable ([how-to/record-model-calls.md](how-to/record-model-calls.md)).

### `nookku: .nookku/config.json: a backend uses the variable of a model API`

(bridge.py) **Cause.** A backend has `"env": "ANTHROPIC_BASE_URL"` or `"env": "OPENAI_BASE_URL"`, and the model API proxy also records that API.

**Fix.** Remove the backend, or remove that API from `model_api` ([how-to/add-a-backend.md](how-to/add-a-backend.md)).

### `each backend needs the strings 'name', 'env' and 'url'`

(backend.py) **Cause.** A backend object has a missing key, or a key that is not a string. Related texts: `each backend needs its own 'name' and 'env'`, and `backend <name>: 'url' must be an http or https URL`.

**Fix.** Give each backend a unique `name`, a unique `env` and a full `url`.

### `nookku: test <test-id> runs already. End it first.`

(bridge.py) **Cause.** A test runs in this project.

**Fix.** End it with the prompt `nookku end` or with `nookku end` in a shell.

### `hook error: [...]: failed; blocking because onFailure is "block"`

(Claude Code) **Cause.** A nookku hook failed, and Claude Code blocked the prompt or the tool call. Nothing went to the model. After a timeout, the text says `timed out`. With the [project hooks](reference/glossary.md#project-hooks), this also occurs with no test, for example after you delete the Python that `nookku init` wrote into the hook ([SPEC.md section 5](../SPEC.md#5-relays)).

**Fix.** Run `nookku init claude-code` again in a shell. If you do not use Nookku in the project now, remove the hooks with `nookku init --remove claude-code`. If the `nookku` command does not start, install it again.

### `nookku: the Claude Code hooks of nookku are not ready, so nookku refuses the test and does not change relay mode.`

(claude_gate.py) **Cause.** A project hook of `nookku init claude-code` is missing, is there 2 times or is modified, a required hook of the installed plugin is missing or runs another command, a hook file of the installed plugin differs from `hook-hashes.json` of the install, a required hook has no `"onFailure": "block"`, Claude Code is older than 2.1.295, or a settings file has `disableAllHooks: true`. The lines after the error name each problem. Without the prompt hook, a message goes to the model ([SPEC.md section 7.8](../SPEC.md#78-codex-hook-gate)).

**Fix.** Run `nookku init claude-code` again, update the plugin to the version of `nookku --version`, update Claude Code, or remove `disableAllHooks` from the file that the error names. Then start the test again. `.nookku/refusals.jsonl` keeps a row for each refused start.

Each refused start also writes a sealed refusal record in the tests folder. For example, remove the `UserPromptSubmit` hook from `.claude/settings.local.json` of a toy shop project, and start a test:

```text
$ nookku start
nookku: the Claude Code hooks of nookku are not ready, so nookku refuses the test and does not change relay mode. Without the prompt hook, a message goes to the model.
- the project hook UserPromptSubmit is missing.
Run nookku init claude-code again, or install the plugin of this version of nookku, or update Claude Code, or remove disableAllHooks. Then start the test again.
The sealed refusal record is /home/tester/toy-shop/.nookku/tests/refused-20261127-120000-0a1b2c3d. To check its seal, run nookku verify refused-20261127-120000-0a1b2c3d.
$ nookku verify refused-20261127-120000-0a1b2c3d
Refusal record refused-20261127-120000-0a1b2c3d. Seal: intact. No record changed after the end of the test.
```

No test starts. The file `refusal.json` of the record holds the reasons. The record holds the reasons, and the error names its folder. To check that nobody changed the record, run `nookku verify refused-20261127-120000-0a1b2c3d`. The dashboard, the evaluation and the commands for a test do not show the record as a test ([SPEC.md section 7.8](../SPEC.md#78-codex-hook-gate)).

If the error says that the hook files of the plugin differ from `hook-hashes.json` of the install, a person or a tool changed a file in the install folder of the plugin. Install the plugin again, then start the test again.

### `nookku: the Codex hooks of nookku cannot be checked, so nookku refuses the test and does not change relay mode.`

(codex_gate.py) **Cause.** `CODEX_HOME` is a relative path. Codex reads it from its own working folder, so Nookku cannot know which folder Codex uses. With hooks that are not trusted there, a message goes to the model ([SPEC.md section 7.8](../SPEC.md#78-codex-hook-gate)).

**Fix.** Set the full path, for example `export CODEX_HOME="$PWD/codex-home"`. Start Codex with the same path, then start the test again.

### `cannot read the hooks of Codex: codex app-server stopped with exit code 1.`

(codex_gate.py) **Cause.** Codex cannot start, for example because `CODEX_HOME` names a folder that does not exist. In a project with the Codex hooks of `nookku init codex`, Nookku refuses the test. In another project, it starts the test and gives the warning `I did not check the Codex hooks of nookku`.

**Fix.** Run `codex` in a shell to see its error, and correct it. If you do not use Codex in the project now, remove the hooks with `nookku init --remove codex`.

### `nookku: the test did not start:` and `cannot start the entry ['python', 'agent.py']: [Errno 2] No such file or directory: 'python'`

(bridge.py) **Cause.** The first word of the entry is not a program on `PATH`. On macOS, `python` often does not exist.

**Fix.** Use `python3`, or the full path of your app's interpreter, for example `.venv/bin/python`.

### `nookku: the test did not start:` and `the entry exited at start:`

(bridge.py) **Cause.** The entry stopped in its first moments. The lines after the text are the last lines of `bridge.log`. The bridge writes the last lines of `app.log` into `bridge.log`, for example `can't open file '.../agent.py': [Errno 2] No such file or directory`.

**Fix.** The entry runs in the project root. Use a path relative to the root, and run the entry command from the root by hand to see the error.

### `nookku: the test did not start in 30 s:`

(bridge.py) **Cause.** The bridge did not write `current.json` in [30 seconds](../src/nookku/bridge.py), so `start` stopped it. The lines after the text are the last lines of `bridge.log`. The last line names the last step that the bridge did.

**Fix.** Read the lines, and correct the step after the last one. Then start the test again.

### `nookku: the root <path> is inside the state folder <folder>. Run init in the project: nookku init <harness> --root <project>. Nothing was written.`

(kit.py) **Cause.** You ran `init` in `.nookku/` or in a folder below it, for example a test folder. A config or a hook file there does not work, and it changes a sealed test folder ([#148](https://github.com/mohanraj00/nookku/issues/148)).

**Fix.** Run the command that the error gives. It uses the folder above the state folder.

### `nookku: warning: <root> is not the top level of its git work tree, <top>.`

(cli.py) **Cause.** `init` wrote a new config in a folder below the top level of your git work tree. This is correct if your app is in that folder. Else the [harness](reference/glossary.md#harness) does not find the hooks, because it starts in the top level.

**Fix.** If the top level is your project, run `init` again with `--root <top>`, and remove the `.nookku/` folder of `<root>`.

## During a test

If a test does not end or its bridge stopped, follow [how-to/recover-a-stuck-test.md](how-to/recover-a-stuck-test.md).

In relay mode, the relay fails closed in both forms. If it cannot send a message, the message does not go to the model. The relay shows the error and writes it in the [relay record](reference/glossary.md#relay-record) with `ok: false` ([SPEC.md section 5](../SPEC.md#5-relays)).

If the entry returns an error, crashes or does not answer in [240 seconds](../src/nookku/stdio.py), the relay shows the error and records it. After a crash, each later message gets the same error, with the last lines of `app.log`. End the test and start a new one.

### `nookku: relay mode is on, but no test runs. Start one with: nookku start. Nothing was sent.`

(kit.py) **Cause.** Relay mode is on, but the bridge does not run. For example, the computer restarted during a test.

**Fix.** Start a test. Or switch relay mode off: `nookku mode off` with the project hooks.

### `nookku: nothing was sent. The message is near a control prompt. The control prompts are: nookku start, nookku end, nookku status.`

(kit.py) **Cause.** Relay mode is on, and the message looks like a [control prompt](reference/glossary.md#control-prompt) but is not exact. For example, `nookku stop`, `Nookku start`, `nookku  end` (2 spaces) or `nookk end`. The relay did not send the message and wrote no turn, so the agent did not get it ([SPEC.md section 5](../SPEC.md#5-relays)).

**Fix.** Type the exact control prompt, for example `nookku end`. If a real test message gets this refusal, lower the policy key `control_distance` with `nookku policy set control_distance 1`, or turn off the rule with `nookku policy set control_distance 0` ([config.md](reference/config.md)).

### `nookku: did you mean the prompt nookku end? Nothing was sent to the model.`

(kit.py) **Cause.** Relay mode is off, and the prompt is a few edits from a [control prompt](reference/glossary.md#control-prompt), for example `nooku end`. For example, the test ended with "End test" on the chat page, and then a prompt with a typo went to the harness. The hook did not send the prompt to the model, so no tool call ran ([SPEC.md section 5](../SPEC.md#5-relays)). The text names the control prompt that is nearest.

**Fix.** Type the control prompt that the text names, for example `nookku end`. If a real prompt to the model gets this text, lower the policy key `control_distance` with `nookku policy set control_distance 1`, or turn off the rule with `nookku policy set control_distance 0` ([config.md](reference/config.md)).

### `nookku tap: cannot write the record <name>. The error output of the tap gives the cause.`

(tap.py, stdio.py) **Cause.** The [tap](reference/glossary.md#tap) cannot write a row to its record, for example because the disk is full or the folder is not writable. The tap does not send the agent's response, so the relay shows this error and the message has no reply ([SPEC.md section 4.1](../SPEC.md#41-http-mode), [section 4.2](../SPEC.md#42-stdio-mode)). The tap writes the record path and the cause to its error output (stderr), in the line `nookku tap: cannot write the record <path>: <reason>`. In a test with an entry, the tap runs in the bridge, so this line is in `bridge.log`.

**Fix.** Read the error output of `nookku tap`. Correct the cause, for example free disk space. Then send the message again.

### `nookku: nothing was sent. The message has a lone surrogate U+<hex> at character <n>.`

(kit.py) **Cause.** The message has a lone surrogate: one half of a UTF-16 pair. It is not a Unicode scalar value, so a record cannot hold it ([SPEC.md section 2](../SPEC.md#2-record-format)). The relay never changes a message, so it does not send it. It writes no turn, and the message does not go to the model. `<n>` counts code points from 0.

**Fix.** Correct the message at character `<n>`, then send it again.

### `nookku: cannot read the reply: the agent reply has a lone surrogate U+<hex> at character <n>.`

(kit.py) **Cause.** The reply has a lone surrogate: one half of a UTF-16 pair. A record cannot hold it, and the relay never changes a reply, so the relay does not show it. It writes this error as the turn, with `ok: false` ([SPEC.md section 5](../SPEC.md#5-relays)). The tap of nookku refuses such a reply, so `tap_url` in `.nookku/config.json` names a server that is not the tap. `<n>` counts code points from 0.

**Fix.** Set `tap_url` to the URL of `nookku tap`. Then make the app send whole characters. For example, do not cut a reply in the middle of an emoji.

### `nookku: the agent sent an error:`

(bridge.py, core.ts) **Cause.** The entry wrote an `error` line. The text after it is the error of your app. With `serve()`, it is the exception, for example `KeyError: 'order'`.

**Fix.** Read the error and `app.log`. The test continues: send the next message.

### `the agent sent no reply in 240 s, so the tap stopped it`

(stdio.py) **Cause.** The entry did not write a line with the request id in [240 seconds](../src/nookku/stdio.py).

**Fix.** Make the app answer faster, or write an `error` line when it cannot answer. The tap does not restart the entry: end the test and start a new one.

### `the agent printed <n> lines on stdout but no reply line for <id> in 240 s, so the tap stopped it. Use nookku.agent.serve() or write logs to stderr. The first line: '<text>'`

(stdio.py) **Cause.** The entry or your app wrote logs on stdout, and no line with the request id came. `<text>` is the [first 80 bytes](../src/nookku/stdio.py#L307) of the first stray line. `nookku check` says `The entry printed lines on stdout, but no reply line.`

**Fix.** Write logs to stderr. In Python, use `nookku.agent.serve()`, which sends all other output to stderr ([how-to/connect-your-agent.md](how-to/connect-your-agent.md)).

### `the agent exited (code <n>)`

(stdio.py) **Cause.** The entry stopped during the test. Each later message gets the same error, with the last lines of `app.log`.

**Fix.** Read `app.log`. End the test and start a new one.

### `nookku: cannot reach the tap at <url>: <reason>`

(bridge.py, kit.py) **Cause.** The bridge or the tap does not run. With no entry, the tap of `tap_url` does not run.

**Fix.** With an entry, end the test and start a new one. With no entry, start `nookku tap` ([how-to/http-tap.md](how-to/http-tap.md)).

### `nookku: relay mode is on, but the nookku command is not on PATH. Install it with: uv tool install nookku. Nothing was sent.`

(plugins/nookku/hooks/nookku-hook.sh; for a tool call it ends with `The tool call did not run.`) **Cause.** The plugin cannot find the `nookku` command. Relay mode is on, or a test runs, so the plugin blocks the prompt and denies each tool call.

**Fix.** Install the command, or put it on `PATH`. Then open a new terminal and start the harness again.

### `nookku: relay mode is on, but the config is broken: <reason>`

(kit.py) **Cause.** The relay cannot read `config.json`, or the file has an unknown key. The message does not go to the model or to the agent. `<reason>` is the error that `start` and `check` give for the same file.

**Fix.** Correct the file. [reference/config.md](reference/config.md) lists each key.

### `nookku: the hook failed (<error>). Nothing reached the model.`

(kit.py) **Cause.** The relay failed on this prompt. It fails closed, so it blocked the prompt.

**Fix.** Read the error. If it repeats, open an issue with the text.

### `nookku: the hook failed (<error>). The tool call is denied.`

(kit.py) **Cause.** The deny check failed on a model tool call. It fails closed, so it denied the call. The hook denies it if the folder `.nookku/` exists, also when relay mode is off ([SPEC.md section 5](../SPEC.md#5-relays)).

**Fix.** Read the error. If it repeats, open an issue with the text.

### `nookku: only the tester talks to the agent.`

(kit.py) **Cause.** The relay denied a model tool call that names the address of the tap or the agent. This is the purpose of the deny.

**Fix.** None. Talk to the agent through the relay. To read the conversation, the model uses `nookku transcript` or the `transcript` tool.

### `nookku: during a test, only the tap runs the entry.`

(kit.py) **Cause.** The model tried to run the entry during a test.

**Fix.** None. A shell command that only reads the entry, for example `cat entry.py`, can run. But during a test, the relays deny each tool call that names `.nookku`, except a read with a file tool such as `Read` ([SPEC.md section 5](../SPEC.md#5-relays)). Thus `cat .nookku/entry.py` is denied.

### Claude Code does not run as the interactive CLI

(print_mode.py) The relay shows `nookku: nothing was sent. Claude Code does not run as the interactive CLI, and then it can send a prompt to the model API in a title request. Use the interactive CLI, or set CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1 in the environment that starts Claude Code. The fix: https://github.com/mohanraj00/nookku/blob/v<version>/docs/troubleshooting.md#claude-code-does-not-run-as-the-interactive-cli`. `<version>` is the installed version of nookku, so the link opens the docs of that version.

**Cause.** Claude Code does not run as the interactive CLI. For example, it runs as `claude -p`, in an Agent SDK app, or in the panel of an editor extension. Then Claude Code can send the first prompt of a session to the model API in a request that makes the session title. A hook cannot stop this request, so the relay refuses. It did not start a test, did not send the message and wrote no turn. This prompt can be in the title request already. The data is in [limits.md](limits.md) and [SPEC.md section 5](../SPEC.md#5-relays).

**Fix.** Do one of these steps:

1. Run `claude` in a terminal, with no `-p`. The relay accepts the interactive CLI. In an editor, use its integrated terminal.
2. Set `CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1` in the environment that starts Claude Code, for example in your shell profile. Then start Claude Code again. This variable stops the title request ([print mode data](../proofs/spikes/print-mode.json)).

`nookku end` and `nookku status` still run.

### `nookku: the relay does not send attachments. Nothing was sent.`

(kit.py, shown by register.tsx) **Cause.** In relay mode, the Claude Code plugin got a prompt with an attachment or an image. A command hook gets only the text of a prompt, so the project hooks and the Codex plugin cannot refuse it ([limits.md](limits.md)).

**Fix.** Send text only ([#6](https://github.com/mohanraj00/nookku/issues/6)).

### `nookku: the record is invalid: <path>: line <n>: <reason>. Do not trust this record. The view shows the next turns when the record changes and is valid.`

(kit.py) **Cause.** `nookku view` read a relay record with an invalid line. A line changed after the writer wrote it, or another program wrote it. The view shows this error one time and continues to wait. With `--no-follow`, it shows `nookku: <path>: line <n>: <reason>` and exits with 2.

**Fix.** Do not edit a record. Find the program that wrote the line. After the end of the test, run `nookku verify` to see which files changed.

### `nookku: both the nookku plugin and the project hooks of nookku init claude-code are on in Claude Code, so each message would go to the agent two times. Remove one of them: run claude plugin disable --scope local nookku@nookku, or remove the nookku hooks from <file>. A running Claude Code session keeps a plugin that it loaded, so then run /reload-plugins or restart it.`

(claude_gate.py) **Cause.** A Claude Code settings file enables the nookku plugin, and `.claude/settings.local.json` or `.claude/settings.json` has the hooks of `nookku init claude-code`. `start` and `mode on` refuse the test and do not change relay mode ([SPEC.md section 7.8](../SPEC.md#78-codex-hook-gate)).

**Fix.** Keep one form. Run `claude plugin disable --scope local nookku@nookku`, or remove the nookku hooks from `<file>`. `<file>` is the settings file that has the hooks: `.claude/settings.local.json`, `.claude/settings.json`, or in a linked git worktree the local file of the main checkout. If `<file>` is `.claude/settings.local.json` of the project, `nookku init --remove claude-code` removes the hooks. [how-to/choose-a-relay.md](how-to/choose-a-relay.md#switch-from-one-form-to-the-other) gives the steps. If you turned off the plugin, run `/reload-plugins` in each Claude Code session of the project, or restart it. A session keeps a loaded plugin, and nookku cannot see it. Then start the test again.

### Each message reaches the agent two times

**Cause.** The plugin and the project hooks both run in the project. The audit shows `duplicate_send` breaks. Since 0.4.0, `nookku start` refuses such a test, so this occurs only if a form went on after the start, or the plugin came from managed settings or `--plugin-dir`.

**Fix.** Use one form. Remove the Nookku hooks with `nookku init --remove claude-code`, or disable the plugin. [how-to/choose-a-relay.md](how-to/choose-a-relay.md#switch-from-one-form-to-the-other) gives the steps.

### In Codex, the model answers my test messages

**Cause.** Codex did not run the hooks, because nobody trusted them. Codex runs project hooks only after a person trusts them.

**Fix.** Start `codex` in the project and accept the hooks prompt. Trust the hooks again after each change to `.codex/hooks.json` ([how-to/codex.md](how-to/codex.md)).

## End a test

### `nookku: <path> is a record or a state file of nookku. Only nookku writes it. A command may read it. <cause>`

(kit.py) **Cause.** When no test ran, the model tried to write a record or a state file of nookku: a file of a test folder other than `report.md`, `current.json`, `mode`, `relay.jsonl`, `tap.jsonl`, `ending.json`, `tests-dirs.json` or a [seal](reference/glossary.md#seal) copy. Or a command that does not pass the read check ran in `.nookku/`. The relay checks the paths that a call writes, not its text, so a file or a here-document that only names a record is not denied ([SPEC.md section 5](../SPEC.md#5-relays)). For a shell command, `<cause>` names the program or the redirect that failed, for example `"rm" is not a read command.` or `The redirect ">" writes it.`

**Fix.** None for the records. A tool call can change `config.json` and the files of the entry when no test runs. If the evaluation needs a command, use a read program from the list in [SPEC.md section 5](../SPEC.md#5-relays), for example `cat`, `jq` or `sed -n`. If your team uses a read program that is not in the list, add it with `nookku policy set guard_reads <program>` ([config.md](reference/config.md)). If the cause is `The guard cannot parse the command.`, remove each `$(...)`, backquote and bracket from the command.

### `nookku: only a person runs <command>. A model command may not drive a test. To run a scenario, use nookku run --script, if the policy key scripts is model.`

(kit.py) **Cause.** The model ran `nookku start`, `end`, `hook`, `run`, or `mode on` or `off`, in a shell. Only a person starts, ends or drives a test, with a prompt such as `nookku start` ([SPEC.md section 5](../SPEC.md#5-relays)).

**Fix.** Type the control word as a prompt. To let the model run a [scripted test](reference/glossary.md#scripted-test), set `nookku policy set scripts model` in a shell ([config.md](reference/config.md)).

### `nookku: the shell expands a word of this nookku command, so the relay cannot know its subcommand. Only a person drives a test. Write each word of the command as plain text.`

(kit.py) **Cause.** The model ran `nookku` with a subcommand that the shell can change, for example `nookku "$C"`, `` nookku `cat word.txt` `` or `nookku adjudicat*`. The same applies to a word after `nookku mode` and to an argument of `nookku init`. The relay cannot know the subcommand, so it denies the command ([SPEC.md section 5](../SPEC.md#5-relays)).

**Fix.** Write the subcommand as a plain word, for example `nookku audit "$TEST"`. A word after a subcommand that only reads can come from a variable. If the command only names `nookku` in a text, remove each `$(...)` and backquote from the command: the relay reads the text of a command that it cannot parse.

### `nookku: a model command may not import nookku, because a script can drive a test with it. To run a scenario, use nookku run --script, if the policy key scripts is model.`

(kit.py) **Cause.** A model command imports the `nookku` package, for example `python3 -c "import nookku.kit"`. A script that imports the package can relay turns that look like typed turns.

**Fix.** Use the CLI read commands, for example `nookku transcript` or `nookku audit`. To run a scenario, use `nookku run --script` with the policy key `scripts` set to `model`.

### `nookku: a test runs, so a tool call may not name <path> until the test ends. The file tools may read it.`

(kit.py) **Cause.** During a test, the model made a tool call that names a path in `.nookku/`, for example an edit of `config.json` or `cat .nookku/config.json`. A file read with a tool such as `Read` passes.

**Fix.** Wait for the end of the test, or read the file with a file tool.

### `The bridge did not finish its collection. See bridge.log in the folder.`

(bridge.py) **Cause.** The bridge did not write the end time in the manifest. For example, it did not stop in the wait time of `end`.

**Fix.** Read `bridge.log`. Run `nookku trace` to build the [trace](reference/glossary.md#trace) again.

### `The bridge stopped before the end, so end wrote the audit and the seal from the records.`

(bridge.py) **Cause.** The bridge stopped with no end, for example after `kill -9` or a restart, or it did not stop in the wait time of `end`. `end` finished the folder: `killed: true` in `manifest.json`, the trace, `audit.json` and the seal. The test has no copied model sessions.

**Fix.** Read `bridge.log`. To see what to do next, read [recover-a-stuck-test.md](how-to/recover-a-stuck-test.md).

### `FAIL: No claude-code model session was identified.`

(bridge.py, from `nookku check`) **Cause.** `models` names `claude-code`, but the tap found no Claude Code session of a process of the entry. The app does not use Claude Code, or it did not start a session for the check message.

**Fix.** Check `models`. Check that the app starts its session for the first message.

### `FAIL: The claude-code session <id> has no session file.`

(bridge.py) **Cause.** The app turns off its session files, for example with `persistSession: false` in the Agent SDK.

**Fix.** Let the app keep its session files during a test. The trace needs them ([limits.md](limits.md)).

### `FAIL: tap_unparsed: tap line <n>: STDIO stdout: a stray line on stdout: '<text>'. Use nookku.agent.serve() or write logs to stderr.`

(bridge.py, from `nookku check`) **Cause.** The entry or your app wrote a log line on stdout. The reply can still come, but the audit of the check test exits with 2. The audit of each real test also exits with 2.

If the entry wrote 2 or more stray lines, the check gives one line for all of them: `FAIL: tap_unparsed: tap has <count> stray lines on stdout. The first 3: <lines>. Use nookku.agent.serve() or write logs to stderr.`

**Fix.** Write logs to stderr. In Python, use `nookku.agent.serve()` ([how-to/connect-your-agent.md](how-to/connect-your-agent.md)). Then run `nookku check` again.

### `FAIL: <class> break (relay line <n>, tap line <n>). <fix>`

(bridge.py, from `nookku check`) **Cause.** The audit of the check test found a break ([SPEC.md section 3.3](../SPEC.md#33-break-classes)). For example, `injected_input` means that the agent received a message that the check did not send.

**Fix.** Follow the fix in the line. `audit.json` in the test folder has the evidence of each break.

### `FAIL: The audit.json of the test is missing. Read bridge.log in the test folder.`

(bridge.py, from `nookku check`) **Cause.** The bridge did not write the audit at the end of the check test. The check fails closed, because it cannot show that the records agree. The text says `is not valid` if the file is not a valid audit report.

**Fix.** Read `bridge.log` in the test folder. It has the error of the audit.

### `nookku check` passes, but the replies are wrong

**Cause.** `check` does not judge the reply. It passes with any reply line, also a fallback text of your app. For example, the entry starts the app with the wrong interpreter, with no environment file, or in the wrong working folder. Then the app can send its fallback text for each message.

**Fix.** Do the 4 steps in [Make sure that check runs your real app](how-to/connect-your-agent.md#make-sure-that-check-runs-your-real-app).

### The app's sessions show in `claude --resume` or `codex resume`

**Cause.** The harness of your app keeps its session files with the sessions of its working folder. Claude Code writes them to `~/.claude/projects/<folder>/`, with the name of the working folder. `claude --resume` lists the sessions of the current folder, and `codex resume` filters by the working folder in the same way. If your app runs its harness in the project root, each test adds the sessions of the app to your list. Nookku does not change or move these files ([SPEC.md section 7.3](../SPEC.md#73-model-sessions)).

**Fix.** Run the harness of the app in a subfolder of the project, for example `.toy-shop-work/`:

1. Make the subfolder. Add it to `.gitignore` if it must stay out of git.
2. Give the subfolder to the harness of the app. In the Agent SDK, use the `cwd` option. In the Codex SDK, use the `workingDirectory` option of the thread.
3. Run `nookku check`. It must find the model sessions of the app.

A different working folder can change what the harness loads, for example the project settings. Make sure that the app still gives its usual replies.

The test still finds the sessions. The tap identifies a Claude Code session by the process of the entry, and the bridge reads its file in each folder of `~/.claude/projects/`. A Codex session must run in the project folder or below it, so a subfolder is correct ([SPEC.md section 7.3](../SPEC.md#73-model-sessions)).

If your app needs the project root as its working folder, the sessions stay in your list. The test folder keeps a copy of each session file in `sessions/`, so you can remove the original files after the test. Do not remove the file of a session that the app resumes later, because the app cannot then resume it.

## Audit, verify and trace

### `ERROR record_missing: <path>: No such file or directory`

(record.py) **Cause.** A record file does not exist. The audit exits with 2.

**Fix.** Check the paths. The records of a test are in its test folder.

### `ERROR record_invalid: <path>: line <n>: field input_sha256 does not match 'input'`

(record.py) **Cause.** A line of the record changed after the writer wrote it, or another program wrote it. The audit fails closed and exits with 2.

**Fix.** Do not edit a record. Run `nookku verify` to see which files changed after the end of the test.

### `ERROR tap_unparsed: line <n>: STDIO stdout: a stray line on stdout: '<text>'`

(audit.py) **Cause.** The entry wrote a line on stdout that is not a contract line. The tap wrote an `unparsed` row for it. The audit cannot check that row, so it exits with 2.

**Fix.** Write logs to stderr, or use `serve()`. `nookku check` fails with such a line and gives the same fix.

### `Test <id>. Seal: BROKEN. changed: <file>. Do not trust these records.`

(seal.py) **Cause.** A file of the test folder changed after the end of the test. `nookku verify` exits with 2. `nookku trace` and `nookku transcript --trace` show the same text with no `Test <id>.` at the start.

**Fix.** Do not trust the changed files. Run a new test.

### `nookku: the trace was not rebuilt. Seal: BROKEN. ...`

(cli.py) **Cause.** `nookku trace` builds the trace only from sources that agree with the seal.

**Fix.** Run a new test.

### `nookku: no test folder.`, `nookku: no test '<id>'.` or `nookku: no test folder with a manifest.`

(cli.py) **Cause.** The project has no test, or the test id is wrong.

**Fix.** Run `ls .nookku/tests/` and give a test id that exists.

### `nookku: '<text>' is not a test id or a test folder.`

(kit.py) **Cause.** The argument is not a test id, and it is not the path of a folder in `.nookku/tests` of the project.

**Fix.** Give the test id, for example `nookku verify 20261001-120000-ab12`, or the path of the test folder, for example `nookku verify .nookku/tests/20261001-120000-ab12`. If the test is in another project, give the path of its test folder, or give the test id and add `--root` with the path of that project. A relative path starts at the current folder, not at `--root`.

## Gate run

### `nookku: no test started: the probe of the network policy did not pass: the probe container did not end with the reason Error and the exit code 4`

(pod_probe.py) **Cause.** The probe of `nookku gate run --entry-pod` gave no clear result, so the gate starts no test and exits with 2. One cause is a node with a high load: the probe program started no try for more than 1 second in its last 10 seconds. The probe then ends with the exit code 1, because it shows nothing ([SPEC.md section 7.15](../SPEC.md#the-pod-runner)).

**Fix.** Run the gate again. If it gives the same text again, examine the load of the node.
