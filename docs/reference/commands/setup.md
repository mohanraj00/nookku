# `nookku setup`

Release: nookku 1.0.0. Not in a release yet: the flag `--node-helper` comes in the next release.

Print the guide that connects a test to the app ([setup.md](../../../src/nookku/setup.md)). A [harness model](../glossary.md#harness-model) reads it. The model gives a summary of the app, asks the [tester](../glossary.md#tester) about the gaps and shows its plan. After the tester says yes, it writes the [entry](../glossary.md#entry), the config and a draft of the [app spec](../app-spec.md) ([how-to/test-your-app.md](../../how-to/test-your-app.md#2-run-the-setup-in-the-harness), [how-to/connect-your-agent.md](../../how-to/connect-your-agent.md)).

With `--node-helper`, the command prints no guide. It writes `helpers/contract.mjs` of the installed package to `.nookku/contract.mjs` in the current folder, for an [entry](../glossary.md#entry) in Node. It makes `.nookku/` if it does not exist, and it replaces an old `contract.mjs`. The setup guide runs it in the build step, so a harness model with no shell access outside the project can get the helper.

| Flag | Default | Meaning |
|---|---|---|
| `--node-helper` | off | Write the Node helper to `.nookku/contract.mjs`, and print no guide. |

| Exit code | Meaning |
|---|---|
| 0 | The guide is printed, or the helper is written. |
| 1 | `--node-helper` cannot write the helper, for example because `.nookku` is a symlink or `.nookku/contract.mjs` is a folder. |

## Example

The command prints the setup guide for the harness model. These are its first lines:

```bash
nookku setup
```

```text
# Nookku setup: connect a test to this app

You configure a Nookku test for the app in this project. In a test, the tester types each message, and Nookku sends it to the app byte for byte. You do not take part in the test. You only write the connection now.

Do these 6 steps in this order: understand, interview, confirm, build, check and hand over. Steps 1 to 3 only read. Do not write, change or remove a file before the tester says yes to the plan of step 3. Do not change the app's code at any step.
...
```
