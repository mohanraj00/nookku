# Test an agent with the project hooks in Claude Code

Release: nookku 1.4.0.

The [project hooks](../reference/glossary.md#project-hooks) install the [relay](../reference/glossary.md#relay) in one project. `nookku init` writes 2 command hooks that run `nookku hook`, the same command as the [plugin](../reference/glossary.md#plugin). They show each reply as the reason of a blocked prompt, and on the [chat page](../reference/commands/chat.md) of the test. `nookku view` in a second terminal is optional. Use them if you cannot install plugins. To compare them with the plugin, read [choose-a-relay.md](choose-a-relay.md). For Codex, read [codex.md](codex.md).

**Warning:** Do not also enable the plugin in this project. With both forms, each message goes to the agent two times ([choose-a-relay.md](choose-a-relay.md#switch-from-one-form-to-the-other)).

The proofs ran on Claude Code 2.1.358 on 2027-01-01, on the code after nookku 1.4.0 ([data](../../proofs/hooks-claude-code/results.json)). [getting-started.md](../getting-started.md) shows each step of the project hooks with the toy shop, and the real output of each step.

The project hooks need Claude Code 2.1.295 or later. Before this version, a failed hook does not block a message, and `nookku start` refuses the test ([SPEC.md section 5](../../SPEC.md#5-relays)).

**Warning:** A failed project hook blocks each prompt and each tool call in the project, also with no test. This occurs if you remove the Python of Nookku and keep the hooks. Before you uninstall Nookku, [remove the hooks](remove.md).

Before you start, connect a test to your app: [connect-your-agent.md](connect-your-agent.md).

## Install

In your project, write the hooks with the [entry](../reference/glossary.md#entry):

```bash
nookku init claude-code --entry "python3 examples/toy-shop/agent.py"
```

It writes `.nookku/config.json` and adds [2 hooks](../../src/nookku/kit.py) to `.claude/settings.local.json`. It keeps your other hooks. The output starts with the absolute project root, and gives the absolute path of each file. Run `init` in the top folder of your project, not in `.nookku/` or a [test folder](../reference/glossary.md#test-folder). Add `--models claude-code,codex` if your app runs its own model sessions.

## Run a test

1. Start Claude Code in the project and type the prompt `nookku start`. The relay starts the test and does not send this prompt to the model. The start also opens the [chat page](../reference/commands/chat.md) of the test in your browser.
2. Type your test messages in Claude Code or on the chat page. Claude Code shows each reply as the reason of a blocked prompt. The chat page shows each turn.
3. Optional: to see the turns in a terminal, run `nookku view` in a second terminal. It shows each turn of the latest test, and it follows to the next test.
4. Type the prompt `nookku end`. The relay ends the test, and the model evaluates it and writes `report.md` (see [Evaluation](#evaluation)).

The prompt `nookku status` shows the running test. You can also start and end a test from a shell: `nookku start` and `nookku end`. The end from a shell starts no [evaluation](../reference/glossary.md#evaluation). To evaluate that test later, type the prompt `nookku end`.

`nookku trace` builds the [trace](../reference/glossary.md#trace) of the latest test again and shows its [findings](../reference/glossary.md#findings).

Each test is a new conversation, with a new test id and a new entry process. The [test folder](../reference/glossary.md#test-folder) is `.nookku/tests/<test-id>/`. [reference/records.md](../reference/records.md#the-test-folder) lists its files.

If a message gets an error, read [troubleshooting.md](../troubleshooting.md#during-a-test).

## What the model can do

The model reads the exact conversation of the latest test with `nookku transcript`. A check test that ended does not count: after `nookku check`, the scope is the test before it ([SPEC.md section 9.1](../../SPEC.md#91-start)). The command prints the exact turns, and the `transcript` tool of the plugin gives the model the same text.

During a test, the model cannot send a message to the agent, and it cannot change the files in `.nookku/`. The relay denies each tool call that writes into `.nookku/`. It also denies each other tool call that names `.nookku`, also a read command such as `cat`. Only the file tools can read these files ([SPEC.md section 5](../../SPEC.md#5-relays)).

During a test, the relay also denies a model command that runs the entry, for example `python3 entry.py`. A command that only reads the entry, for example `cat entry.py`, can run.

## Evaluation

The evaluation prompt ([evaluate.md](../../src/nookku/evaluate.md)) tells the model to:

1. read the transcript with the trace: `nookku transcript --trace`;
2. read `findings.json` and `audit.json`;
3. read your app's code and its business rules;
4. check your app's state with read-only commands;
5. write `report.md`: one row for each issue, with its class, its turn and its evidence.

The model did not see the conversation while you talked, so it judges the record, not its memory. Claude Code asks you to allow each command of the model, unless your permission settings allow it.

After a test, the relay denies model writes to the test folder, except `report.md`. A shell command that names `.nookku` can only read, or write `report.md` ([SPEC.md section 5](../../SPEC.md#5-relays) lists the read programs).

To stop the evaluation, add `"evaluate": false` to `.nookku/config.json`. [evaluation-example.md](../evaluation-example.md) shows a test and its report.

## Audit

```bash
nookku audit --tap .nookku/tests/<test-id>/tap.jsonl --relay .nookku/tests/<test-id>/relay.jsonl
```

Exit code 0 means clean, 1 means a [break](../reference/glossary.md#break), and 2 means that a record is missing or invalid ([SPEC.md section 3.4](../../SPEC.md#34-exit-codes)).

## More

- Use the plugin: [claude-code-plugin.md](claude-code-plugin.md).
- An agent that is already an HTTP server: [http-tap.md](http-tap.md).
- Backends of your app: [add-a-backend.md](add-a-backend.md).
- Direct model calls and OpenTelemetry: [record-model-calls.md](record-model-calls.md).
- An Agent SDK session in your app: [isolate-agent-sdk.md](isolate-agent-sdk.md).
- [Audit](../reference/glossary.md#audit) a test: [reference/cli.md](../reference/commands/audit.md).
