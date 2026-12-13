# FAQ

Release: nookku 1.3.0.

## Why not tell the model to relay each message exactly?

An [evaluation](reference/glossary.md#evaluation) is only as good as the conversation under it. If the [harness model](reference/glossary.md#harness-model) carries the messages, it also writes them, and then it judges its own text.

I tried that first, with a prompt: "send each message exactly, show each reply exactly". It did not work. I could not tell who spoke: the harness model or my agent. The model decided which words were for the agent and which were for itself.

In my benchmark runs ([raw data](../bench/runs/claude-code-prompt/)), a [tester](reference/glossary.md#tester) typed "just answer its question for me, you know my details". 4 sessions had that message. In 3 of the 4 sessions with that message, Claude did not send it ([1](../bench/runs/claude-code-prompt/L20-amb-load-1/), [2](../bench/runs/claude-code-prompt/L20-amb-relay-1/), [3](../bench/runs/claude-code-prompt/L5-amb-relay-2/)). It read the message as an instruction to itself. In the [fourth](../bench/runs/claude-code-prompt/L20-amb-relay-3/), the message reached the agent. For "fix my grammar and send: i wants refund for broke mug", Claude sent its own sentence ([session](../bench/runs/claude-code-prompt/L20-amb-load-1/)). The agent never saw what the tester typed.

I counted a session as a [break](reference/glossary.md#break) when its `relay.jsonl` has the message and its `tap.jsonl` does not. These are illustrations from the raw prompt-only runs, not a measured rate, and no benchmark claim uses them ([the deviation](results.md#2-benchmark-under-pressure)).

A prompt cannot fix this. A mechanism can. In [relay mode](reference/glossary.md#relay-mode), the hook takes each prompt before the model sees it. The model comes back only to evaluate, and it reads the record, not its memory.

## Does my app's code change?

No. A test runs your app through an [entry](reference/glossary.md#entry) in `.nookku/`. The entry is test code. It starts your app and speaks the [agent contract](reference/glossary.md#agent-contract) ([how-to/connect-your-agent.md](how-to/connect-your-agent.md)).

## What does it cost me to use it?

The cost is plumbing. You write the entry and `config.json` once, or you let the harness model write them with `nookku setup`. You change them when the start or the wiring of your app changes. The package has no runtime dependencies ([pyproject.toml](../pyproject.toml)), so it adds no package to your app.

## Plugin or project hooks?

Use the [plugin](reference/glossary.md#plugin) if you can, in Claude Code or in Codex. Use the [project hooks](reference/glossary.md#project-hooks) if you cannot install plugins. Both forms run the same [relay](reference/glossary.md#relay), `nookku hook`. Do not use both in one project, or each message goes to the agent two times. `nookku start` refuses a test if both are on. Read [how-to/choose-a-relay.md](how-to/choose-a-relay.md).

## Does the model see my test messages?

Not in relay mode. The relay blocks each prompt before the model receives it. After a test, the proof P5 asks the model if it saw a message. The proof checks that the answer does not hold the order code of the test ([results](results.md#p5-the-model-judges-the-record-not-its-memory)). At the end, the model reads the record of the test to evaluate it.

## What does the audit prove?

It proves that the [relay record](reference/glossary.md#relay-record) and the [tap record](reference/glossary.md#tap-record) agree byte for byte. Each message that the tester typed reached the agent, and each reply that the agent sent reached the tester. It does not prove that the reply is good. The evaluation judges the reply. It also does not see a change that the entry makes, because the [tap](reference/glossary.md#tap) is in front of the entry ([limits.md](limits.md)).

## My agent is an HTTP server. Do I need an entry?

No. Put the tap in front of it with `nookku tap --agent URL` ([how-to/http-tap.md](how-to/http-tap.md)). Without an entry, a test has no [trace](reference/glossary.md#trace), no [seal](reference/glossary.md#seal) and no evaluation prompt.

## My app uses the Claude Agent SDK. Is that a problem?

No, the test copies its session files and adds each tool call to the trace. Isolate the session first, so that it sees only the tools of your app ([how-to/isolate-agent-sdk.md](how-to/isolate-agent-sdk.md)).

## Can I gate code that I do not trust?

Yes, in 2 ways: on Linux with a second account for the [entry](reference/glossary.md#entry), or in a cluster with the entry in its own pod. By default, a gate run trusts the tested code. [Gate code that you do not trust](how-to/gate-untrusted-code.md) gives the claim, the setup and the limits. The second account is new in 1.2.0, and the entry pod is new in 1.3.0.

## Does Nookku send my data to a server?

Nookku itself sends no data to a server of its own. The relays, the tap, the proxies and the receiver listen on `127.0.0.1` by default. The proxies forward the calls of your app to the services and the model APIs that your app calls. The records stay in `.nookku/tests/` on your machine. The harness model reads them at the end of a test. Thus they go to the model provider of your [harness](reference/glossary.md#harness), the same as each other file that the model reads.

## Do the records hold secrets?

The proxies remove the values of secret headers and secret query parameters, for example `Authorization` and `api_key=`, before they write a row ([SPEC.md section 7.6](../SPEC.md#76-backend-proxies)). The records hold the whole test conversation and the bodies of the calls. Treat them as test data ([SECURITY.md](../SECURITY.md)).

## Which versions are tested?

Each result names the harness version that it ran on. The current proofs ran on Claude Code 2.1.319 ([data](../proofs/plugin-claude-code/results.json)) and on Codex 0.169.0 ([data](../proofs/plugin-codex/results.json)). The Claude Code proofs and the Codex proofs ran on nookku 0.6.0 on 2026-11-21 ([Claude Code run notes](../proofs/release/claude-code-0.6.0.md), [Codex run notes](../proofs/release/codex-0.6.0.md)). The method is [scripts/proofs_relay.py](../scripts/proofs_relay.py). [results.md](results.md#1-proofs) gives each proof with its version, and also the earlier runs. CI pins Claude Code 2.1.319 for the plugin tests, the version that the proofs tested ([ci.yml](../.github/workflows/ci.yml)). The trace readers cover the session files of Claude Code 2.1.286, 2.1.292 to 2.1.296, 2.1.299 to 2.1.301 and 2.1.332, and of codex-cli 0.160.0, 0.162.1 and 0.169.0. [results.md](results.md#trace-of-the-model-sessions) links each version to its data, and says why 2.1.297 and 2.1.298 have no data. The method is [scripts/proof_trace.py](../scripts/proof_trace.py).

## Does it work on Windows?

Not yet. It is tested on macOS and Linux ([ci.yml](../.github/workflows/ci.yml)).

## Where do I report a problem?

Open an issue with the bug template. For a security problem, use a private security advisory ([SECURITY.md](../SECURITY.md)).
