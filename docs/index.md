# Docs

Release: nookku 1.4.0.

Nookku is an evaluation harness for vertical AI agents: an agent that does one job in one domain, for example a support agent for a toy shop. You talk to your agent through Claude Code or Codex, and the model stays out of the conversation. An [audit](reference/glossary.md#audit) proves that each message and each reply arrived byte for byte.

The docs have 4 kinds of pages: a tutorial, how-to guides, reference pages and explanations. Start with the tutorial. Then do [Test your own app](how-to/test-your-app.md). Pages for contributors are in a separate section at the end. The test `tests/test_docs.py` checks that each page in `docs/` is on this map. Old pages that moved are not on the map. They keep only the links to their new places.

## Tutorial

Do each step, and learn how the parts work.

- [Get started](getting-started.md): install Nookku, test the toy shop agent in Claude Code, and read the audit, the [findings](reference/glossary.md#findings) and the report.
- [Get started in a cluster](getting-started-cluster.md): test the toy shop agent behind a Service from Claude Code in a Koodam Workspace, and give the egress spans of the test to the [trace](reference/glossary.md#trace).

## Test your app

How-to guides. Each guide does one task. The guides are in the order of the tasks: choose a [relay](reference/glossary.md#relay), connect your app, run a test, read the results, evaluate the app against its spec.

### Choose

- [Choose the plugin or the project hooks](how-to/choose-a-relay.md): select a form of the relay, and an [entry](reference/glossary.md#entry) or the HTTP [tap](reference/glossary.md#tap). Switch from one form to the other.

### Connect your app

- [Test your own app](how-to/test-your-app.md): from the install to the results of a first [test](reference/glossary.md#test), with the expected output of each step.
- [Connect your own agent](how-to/connect-your-agent.md): write the [entry](reference/glossary.md#entry) and the configuration, use `nookku.agent.serve()`, and run `nookku check`.
- [Test a browser app or a device app](how-to/test-a-browser-or-device-app.md): give the URLs of the proxies to an app in a browser page or on a device, and record its calls.
- [Use the HTTP tap](how-to/http-tap.md): put the [tap](reference/glossary.md#tap) in front of an agent that is already an HTTP server.
- [Test a streaming agent](how-to/test-a-streaming-agent.md): join the stream in the entry, or use the HTTP tap with the `openai` adapter.
- [Isolate an Agent SDK session](how-to/isolate-agent-sdk.md): give the app's model only the tools of the app.
- [Add a backend](how-to/add-a-backend.md): record the calls of the app to its HTTP services.
- [Record model calls and OpenTelemetry](how-to/record-model-calls.md): record the direct model calls and the spans and logs of the app.

### Run a test

- [Test an agent with the Claude Code plugin](how-to/claude-code-plugin.md): install the [plugin](reference/glossary.md#plugin), run a test, and read the [evaluation](reference/glossary.md#evaluation) at the end.
- [Test an agent with the project hooks in Claude Code](how-to/claude-code-project-hooks.md): write the [project hooks](reference/glossary.md#project-hooks), and see each reply in the chat and on the [chat page](reference/commands/chat.md).
- [Test an agent in Codex](how-to/codex.md): the plugin, the project hooks and the trust step.
- [Gate a CI job on a verdict](how-to/gate-a-ci-job.md): a GitHub Actions job that runs a [scripted test](reference/glossary.md#scripted-test) with no model and fails on a `fail` verdict, with an example agent that cites its source.
- [Gate a release with a set of tests](how-to/gate-a-release.md): run a declared set of scripted tests, and read one sealed result with the subject digest in CI.
- [Gate code that you do not trust](how-to/gate-untrusted-code.md): on Linux, run the [entry](reference/glossary.md#entry) as a second account that cannot write the records, with a complete CI job. In a cluster, the entry can run in its own pod.
- [Compare 2 builds of an agent on one case set](how-to/compare-two-subjects.md): run one case set on 2 subjects, and see each reply that does not match.
- [Plan the runs of a gate](how-to/plan-the-runs-of-a-gate.md): run a live test more than 1 time, and keep a local log of each attempt.
- [Count how often a simulated user gets a result](how-to/count-proved-goals.md): run a group of personas with repeats, and count the goals that the backend record proves.
- [List the required cases of a gate](how-to/list-the-required-cases.md): name each behavior that the gate must show, and see the cases with no test.
- [Check that a gate finds a fault](how-to/check-that-a-gate-finds-a-fault.md): plant a fault in your app, and require that the gate finds it.
- [Check that one customer does not get the data of another](how-to/check-the-access-of-a-customer.md): test 2 customers with a fresh marker, and read if the second one gets it.
- [Check the retrieval of an agent](how-to/check-the-retrieval.md): give each question its expected search results, and find a search that does not give them in its first `k` results.
- [Gate a rollout on a gate result](how-to/gate-a-rollout.md): the files and the fields that a rollout controller reads, with an example that stops a rollout.

### Read the results

- [Read the results of a test](how-to/read-the-results.md): read the [seal](reference/glossary.md#seal), the audit, the findings, the report and the transcript, and decide the next step.
- [Import a finding record into another test suite](how-to/import-a-finding-record.md): export each confirmed defect as a record with a version, and make a regression case from it in another tool.
- [Measure a verifier on seeded false claims](how-to/measure-a-verifier.md).

### Evaluate against your spec

- [Evaluate your app against its spec](how-to/evaluate-against-your-spec.md): write the app spec, name its files in the config, and read the `tone`, `boundary`, `off_path` and `performance` rows and the `missing_trace_point` finding.

## Troubleshooting

- [Troubleshooting](troubleshooting.md): find the fix from a symptom or from an error text.
- [Recover a stuck test](how-to/recover-a-stuck-test.md): end a test whose [bridge](reference/glossary.md#bridge) stopped, see a stale `current.json`, and start a new test.

## Maintain Nookku

- [Upgrade](how-to/upgrade.md): upgrade the CLI, the package and the plugin, trust the Codex hooks again, and do the special step of a release.
- [Remove](how-to/remove.md): remove the project hooks, the plugin, the test files and the package.

## Reference

Look up a fact.

- [CLI](reference/cli.md): the list of each command. Each command has a page with its flags, its exit codes and an example.
  - Commands of a test: [`start`](reference/commands/start.md), [`register`](reference/commands/register.md), [`end`](reference/commands/end.md), [`status`](reference/commands/status.md), [`check`](reference/commands/check.md), [`run`](reference/commands/run.md), [`script`](reference/commands/script.md), [`replay`](reference/commands/replay.md), [`gate`](reference/commands/gate.md), [`differential`](reference/commands/differential.md), [`persona`](reference/commands/persona.md), [`adjudicate`](reference/commands/adjudicate.md), [`evaluation`](reference/commands/evaluation.md), [`mode`](reference/commands/mode.md), [`chat`](reference/commands/chat.md).
  - Commands that read a test: [`dashboard`](reference/commands/dashboard.md), [`view`](reference/commands/view.md), [`transcript`](reference/commands/transcript.md), [`audit`](reference/commands/audit.md), [`trace`](reference/commands/trace.md), [`faults`](reference/commands/faults.md), [`verifier`](reference/commands/verifier.md), [`export`](reference/commands/export.md), [`finding`](reference/commands/finding.md), [`verify`](reference/commands/verify.md).
  - Commands that install or connect: [`init`](reference/commands/init.md), [`policy`](reference/commands/policy.md), [`setup`](reference/commands/setup.md), [`tap`](reference/commands/tap.md), [`pod-starter`](reference/commands/pod-starter.md).
  - Internal commands: [`hook`](reference/commands/hook.md), [`mcp`](reference/commands/mcp.md), [`mcp-stdio`](reference/commands/mcp-stdio.md), [`bridge`](reference/commands/bridge.md).
- [API](reference/api.md): each route of the read-only API of `nookku dashboard`, with its JSON keys.
- [Configuration](reference/config.md): each key of `.nookku/config.json` and each environment variable.
- [App spec](reference/app-spec.md): the parts of the spec that the evaluation reads, with the toy shop as the example.
- [Records and files](reference/records.md): each file of a test, with links to its format in SPEC.md.
- [Attachments and images](reference/attachments.md): the form of an attachment in the records, the audit classes, and the [harness](reference/glossary.md#harness) surfaces that can carry one.
- [The gate result contract](reference/gate-result.md): version 1 of the result of a gate run for a rollout controller, with the fields, the exit codes, the JSON Schema and the rule for a change.
- [Compatibility](reference/compatibility.md): the record versions that each release writes and reads, the rule for a change, the freeze of `verdict.json` version 1, and the upgrade path of an older record.
- [Glossary](reference/glossary.md): each term of the docs, with a link to its section in SPEC.md.
- [SPEC.md](../SPEC.md): the specification of the records, the audit, the tap, the relays, the [agent contract](reference/glossary.md#agent-contract), the tests, the [trace](reference/glossary.md#trace) and the evaluation.
- [Provenance](PROVENANCE.md): the code from other projects that a part of the repo uses, with its pin and its license.
- [Method and results](results.md): the proofs and the benchmark, with links to the data.
- [Nookku 0.6.0 announcement](announcements/0.6.0.md): the text of the announcement, with the data and the method for each number.

## Explanation

Understand why it works as it does.

- [Architecture](architecture.md): the relays, the taps, the bridge, the proxies, the audit, the trace and the evaluation, with diagrams of the data flow, one turn, the test lifecycle and the trace.
- [Limits](limits.md): what Nookku does not do or prove.
- [FAQ](faq.md): why a mechanism and not a prompt, what it costs, and other questions.
- [Worked evaluations](evaluation-example.md): 2 tests of the toy shop, the model's reports and what the model got wrong.

## Project

- [README](../README.md): the summary on one screen.
- [Logo](assets/logo/README.md): the logo files, the colours, and what the two eyes mean.
- [CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md): how we treat each other.
- [SECURITY.md](../SECURITY.md): how to report a security problem.
- [Security review for 1.0](security/review-1.0.md): the scope, the trust model and the findings of the 1.0 review.
- [CHANGELOG.md](../CHANGELOG.md): the changes in each release.

## Contribute to Nookku

Pages for people who change the code of Nookku. You do not need them to test your app. Each page after the review rules is in `docs/contributing/`.

- [CONTRIBUTING.md](../CONTRIBUTING.md): how to work on this repo.
- [Project standard](STANDARD.md): the shared build, review, approval and CI rules. It is an exact copy of version 3.
- [Review rules](REVIEW.md): the review request texts and the design of the Claude review workflow.
- [Code quality](contributing/code-quality.md): the rules of the code in this repo, and the check that enforces each rule.
- [ADR 0001: One core, one plugin](contributing/adr/0001-one-core-one-plugin.md): why one Python core and one plugin serve Claude Code and Codex, and what the spikes measured.
- [ADR 0002: Seeded faults, persona sets, answer keys and verifiers](contributing/adr/0002-seeded-faults-personas-answer-keys-verifiers.md): the proposed design of #546 to #549, for the owner to decide.
- [ADR 0003: A gate mode that does not trust the tested code](contributing/adr/0003-untrusted-gate-mode.md): the options for #747, their platforms and their cost. The owner chose a second account.
- [ADR 0004: Test an agent whose model and content reads run in one process](contributing/adr/0004-in-process-agent.md): the options for #808, their trust claims and the results of today. The owner chose a tool span of the app as opt-in evidence.
- [Codex display spike](contributing/codex-display.md): the plugin display mechanisms, the CLI measurements and the desktop check.
- [Run the proofs](contributing/run-the-proofs.md): run the proofs again after a change to a [relay](reference/glossary.md#relay) or for a new [harness](reference/glossary.md#harness) version.
- [Proof gaps](contributing/proof-gaps.md): the tutorial, plugin load and egress proof fixes and their results.
