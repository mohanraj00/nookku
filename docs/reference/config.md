# Configuration reference

Release: nookku 1.4.0. New in 0.7.0: the config keys `replay_ignore` and `persona_runner`. New in 1.2.0: the config keys `entry_env` and `citation_required_json`. New in 1.3.0: the config key `citation_evidence`.

Nookku reads its configuration from the file `.nookku/config.json` in your project. The [plugin](glossary.md#plugin) has no options. The test `tests/test_docs.py` checks each key and each default on this page against `Config` in [src/nookku/config.py](../../src/nookku/config.py).

## `.nookku/config.json`

The hooks of the plugin and the [project hooks](glossary.md#project-hooks) read all keys of this file, and the commands of a test read the test keys. One reader applies one rule for `start`, `check`, `init` and the [relay](glossary.md#relay) ([SPEC.md section 7.1](../../SPEC.md#71-configuration)). An unknown key gives the same error in each of them:

```text
.nookku/config.json has unknown keys: ['<key>']. Correct or remove them.
```

The reader also checks the type of each value, as the tables below give it. A value with a wrong type gives one error for each key, in each command. For example:

```text
.nookku/config.json: 'models' must be a list of claude-code, codex
```

`start` and `check` stop, `mode on` keeps [relay mode](glossary.md#relay-mode) off, `init` writes nothing, and in relay mode the relay blocks each prompt.

If the file does not exist, each command has its own result ([SPEC.md section 7.1](../../SPEC.md#71-configuration)):

- `start` and `check` stop with the error `cannot read .nookku/config.json` and exit with 1.
- `mode on` does not switch relay mode on, and tells you to write the file with `nookku init plugin`. If relay mode is already on, it stays on, and the relay blocks each prompt that is not a [control prompt](glossary.md#control-prompt). The prompt `nookku end` switches relay mode off. In the Claude Code plugin, a prompt with an attachment gets the attachment refusal, not the config error.
- `view` and `transcript` use the default value of each key. Thus `view` reads the record `.nookku/relay.jsonl`.
- The guard has no `tap_url` and no `agent_url` to deny, also not the default `tap_url`. During a test, it still denies a call to the [tap](glossary.md#tap) of the test.

`nookku init` writes a new file with each key. In an existing file, it keeps each key and changes only the keys of the flags that you give ([cli.md](commands/init.md)).

### Test keys

`entry_env` is a list of variable names, for example `["SHOP_REGION"]`. In an untrusted gate run, Nookku copies these variables to the [entry](glossary.md#entry). A name that is not set causes a refusal before any test. The [bridge](glossary.md#bridge) also gives the entry its test and proxy variables. The entry gets no `PATH` unless `entry_env` names it. For a command with no slash, the runner searches the supplied `PATH` or the operating system default search path. A command with a slash uses that path. The normal mode ignores `entry_env`. See [the gate command](commands/gate.md#untrusted-entry-mode).

These keys configure a test ([SPEC.md section 7.1](../../SPEC.md#71-configuration)).

| Key | Type | Default | Meaning |
|---|---|---|---|
| `entry` | list of strings | `[]` | The [entry](glossary.md#entry) command, as an argument vector. It runs in the project root. A test needs it. |
| `entry_env` | list of strings | `[]` | The names of the variables to copy to an untrusted entry. |
| `models` | list of strings | `[]` | The [harnesses](glossary.md#harness) that the app uses for its own model sessions: `claude-code`, `codex`, both or none. `nookku check` fails if it does not find a session for each one. |
| `evaluate` | boolean | `true` | `false` stops the [evaluation](glossary.md#evaluation) at the end of a test ([SPEC.md section 9](../../SPEC.md#9-evaluation)). |
| `otel` | boolean | `true` | `false` stops the OTLP receiver of a test ([SPEC.md section 7.5](../../SPEC.md#75-otlp-receiver)). |
| `entries` | object | `{}` | Named commands for a [scripted test](glossary.md#scripted-test) or a [verifier measurement](commands/verifier.md). For example, `{"replay": ["python3", "replay_entry.py"]}` declares the command for `nookku run --entry replay`. `entry` stays the default entry for a test. |
| `structured_entries` | list | `[]` | The entries that accept form answers and actions. Use `null` for the default entry or names from `entries`. See [the entry contract](../../SPEC.md#6-agent-contract-version-1). |
| `check_message` | string | `Hello from nookku check. What can you help me with?` | The one message that `nookku check` sends. It must have a character that is not white space, and no lone surrogate. Set it to a message that your app answers normally, for example a question about a product of the shop. |
| `repeated_reply` | integer | `2` | The count of consecutive turns with the same reply that gives a `repeated_reply` [finding](glossary.md#findings) of the [trace](glossary.md#trace) ([SPEC.md section 8.6](../../SPEC.md#86-findings)). `0` turns the check off. A value of 1 or less than 0 is an error. The manifest of each test records the value. |
| `model_reply_field` | string | empty | The dot path of the client text in a structured model output, for example `reply` or `output.client_text`. The `reply_not_from_model` check of the trace then compares the reply with the value at this path, not with the full model text ([SPEC.md section 8.6](../../SPEC.md#86-findings)). Empty compares the full text. A path with an empty part, for example `output..text`, is an error. The manifest of each test records the value. |
| `model_reply_match` | string | `normalized` | How the `reply_not_from_model` check compares: `exact` (the reply contains the model text, byte for byte), `normalized` (the same after white space and case are normalized) or `off` (no check). The manifest of each test records the value. |
| `citation_field` | string | empty | The dot path of the source locators in the JSON of a reply, for example `sources`. The `citation_not_read` check of the trace then gives a finding for each locator that no tool result of the same turn contains ([SPEC.md section 8.6](../../SPEC.md#86-findings)). The `citation_missing` check uses it too. Empty turns the checks off. A path with an empty part is an error. The manifest of each test records the value. |
| `citation_prefix` | string | empty | A text that the `citation_not_read` and `citation_out_of_scope` checks remove from the start of a locator before the match. For example, with `kb:`, the locator `kb:policy/returns#4` resolves if a tool result contains `policy/returns#4`. The manifest of each test records the value. |
| `citation_scope` | list of strings | `[]` | The source locators that a reply of the test can cite. A string that ends with `*` is a prefix, for example `hours/north/*`. Each other string is one locator. The `citation_out_of_scope` check of the trace then gives a finding for each locator of a reply that is not in the scope ([SPEC.md section 8.6](../../SPEC.md#86-findings)). The check needs `citation_field`. An answer of the [answer key](app-spec.md#answer-key) can give a scope for its question. `[]` gives the test no scope. The manifest of each test records the value. |
| `citation_required` | object | `{}` | The rule of the replies that must have a source locator. Each name is a dot path in the JSON of a reply, and each value is a string, a number or a boolean, for example `{"kind": "answer"}`. The `citation_missing` check of the trace then gives a finding for each reply that the rule takes and that has no locator at `citation_field`: an empty list, an empty string, no value or a value that is not a locator ([SPEC.md section 8.6](../../SPEC.md#86-findings)). `{}` takes each reply with a JSON object. The check needs `citation_field`. The object has 20 names or fewer. The manifest of each test records the value. |
| `citation_required_json` | boolean | `false` | `true` makes each reply that is not a JSON object a `citation_missing` finding, for example a plain text, a JSON list or a JSON string, with any `citation_required` rule ([SPEC.md section 8.6](../../SPEC.md#86-findings)). A plain greeting is then also a finding. A JSON object in a code fence or with text around it is a JSON object for this check, and the check does not examine the text around it. Thus `At 9. {"kind": "chat"}` gives no finding with the `citation_required` rule `{"kind": "answer"}`, and gives a finding with the rule `{}`. `false` does not check such a reply, so an agent that answers in plain text passes a gate that limits `citation_missing`. A gate that depends on this check sets the key. The key needs `citation_field`: `true` with an empty `citation_field` is an error. The manifest of a test records the value only if it is `true`. |
| `citation_evidence` | string | `record` | The evidence that resolves a source locator in the `citation_not_read` check: `record` or `app` ([SPEC.md section 8.6](../../SPEC.md#86-findings), "Citation evidence"). With `record`, only a tool result of a record resolves a locator. With `app`, a tool span of the app in the same turn also resolves it: a span with the attribute `gen_ai.operation.name` of `execute_tool` whose `gen_ai.tool.call.result` contains the locator. A span with an `error.type` or with the status code 2 resolves nothing. Use `app` for an agent that reads its content in its own process, where no proxy records the read. A span is a statement of the app and not a record of a proxy. Thus `findings.json` gives the evidence of each locator in `citations`, and `verdict.json` and the verdict line give the count of the locators that only a span resolved. In an untrusted gate run, `nookku gate verify --no-entry-supplied` refuses a result that depends on such a span. The key needs `citation_field`: `app` with an empty `citation_field` is an error. The manifest of a test records the value only if it is `app`. |
| `transcript_compact` | boolean | `false` | `true` makes `nookku transcript --trace` show a repeated prompt one time. `--compact` and `--no-compact` override it ([cli.md](commands/transcript.md)). |
| `page` | boolean | `true` | `nookku start` starts the [chat page](commands/chat.md) and opens it in the browser. The prompt `nookku end` stops it. `nookku end` in a shell and "End test" on the page keep it, so you can export the test. `false` turns this off, for example for a test in CI or over SSH. A start with `false` still stops the page of the test before ([cli.md](commands/start.md)). |
| `spec` | list of strings | `[]` | The files of the [app spec](app-spec.md), relative to the project root. The evaluation reads them first ([SPEC.md section 9.2](../../SPEC.md#92-evaluation-prompt)). Each path must be a regular file of 1 MiB or less in the project after symlinks resolve, and not in `.nookku/`. The list has 20 paths or fewer, and no 2 paths name the same file. Another path is an error of `init --spec` and of `start` ([app-spec.md](app-spec.md#paths)). |
| `record_limit` | integer | `1048576` | The most bytes of a body that a backend proxy or a model API proxy keeps in its row, 1 MiB by default. Your app and the service always get each byte. A larger response goes into the record cut, with its full size and its SHA-256 ([SPEC.md section 7.6](../../SPEC.md#76-backend-proxies)). |
| `body_limit` | integer or `"stream"` | `67108864` | A positive number sets the request body limit of each backend, model API and HTTP MCP proxy. The proxies share a buffered body budget of 4 times the number. For `Expect: 100-continue`, a proxy reserves a declared body length from that budget before it sends `100 Continue`. With `"stream"`, backend proxies send uploads as they come with the original body framing. Model API and HTTP MCP proxies use the default numeric limit and share its buffered body budget ([SPEC.md section 7.6](../../SPEC.md#76-backend-proxies)). |
| `egress_ignore` | list of strings | `[]` | The hosts that the checks of the Koodam egress spans skip, for example `github.com` and `pypi.org` ([SPEC.md section 8.8](../../SPEC.md#88-egress-spans)). Each host has no white space. The case and a `.` at the end do not matter. The manifest of each test records the value. |
| `replay_ignore` | object | `{}` | The match rules of a replay with `--recorded` ([SPEC.md section 7.10](../../SPEC.md#710-scripted-tests), "Match rules"): an object from a proxy name to the optional lists `body` (dot paths in the JSON of the request body) and `query` (names of query parameters). The match ignores these values, for example `{"orders": {"body": ["request_id"]}}`. Each list has 50 strings at most. The manifest of each recorded replay records the rules. |
| `persona_runner` | string or list of strings | `claude-code` | The runner of a simulated user of `nookku run --persona` ([cli.md](commands/run.md), [SPEC.md section 7.10](../../SPEC.md#710-scripted-tests), "Simulated user"): `"claude-code"` or a declared command, for example `["python3", "/srv/toy-shop/toy_shop_user.py"]`. A declared command gets the prompt on stdin and writes the message on stdout. It starts in a new empty temporary folder, so give an absolute path for each file of the command. It must have no tools, because the prompt holds the replies of the agent. |

Each backend, model API, HTTP MCP and Postgres proxy has a fixed cap of 64 open app connections. The HTTP proxies also cap the sum of the chunk extensions of a request at 65536 bytes. See [the proxy limits](../../SPEC.md#76-backend-proxies).

### Relay keys

These keys configure the relay when there is no entry, for an agent that is an HTTP server ([how-to/http-tap.md](../how-to/http-tap.md)). With an entry, the test gives the [tap](glossary.md#tap) URL, and the kit does not use `tap_url`, the adapter keys or `record`. It still denies model calls to `tap_url` and `agent_url`.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `tap_url` | string | `http://127.0.0.1:8800/` | The URL that receives each message. For the `openai` adapter, give the full `/v1/chat/completions` URL. |
| `agent_url` | string | empty | The agent's own URL. Model calls to it are denied too. |
| `adapter` | string | `json` | `json` or `openai` ([SPEC.md section 4.1](../../SPEC.md#adapters)). |
| `message_field` | string | `text` | `json` adapter: the dot path of the message in the request body. |
| `reply_field` | string | `reply` | `json` adapter: the dot path of the reply in the response body. |
| `openai_model` | string | empty | `openai` adapter: the `model` field of each request. Empty means no `model` field. |
| `openai_stream` | boolean | `false` | `openai` adapter: `true` sends `"stream": true` in each request, for an agent that streams only on request. |
| `record` | string | `.nookku/relay.jsonl` | The [relay record](glossary.md#relay-record), relative to the project. With an entry, each test has its own `relay.jsonl`. |

### Examples

The toy shop with the project hooks:

```json
{"entry": ["python3", "agent.py"], "models": []}
```

The full toy shop, with a stock service and a note model on local ports. The `init` commands of its [README](../../examples/toy-shop-full/README.md#run-it) write this file, with the default of each other key:

```json
{
  "entry": ["uv", "run", "--with", "claude-agent-sdk", "--with", "nookku", "python3", "entry.py"],
  "models": ["claude-code"],
  "spec": ["APP_SPEC.md", "RULES.md"]
}
```

### No egress keys

The file has no `backends` key and no `model_api` key. Nookku 0.5.1 and earlier read these keys. Now the [harness model](glossary.md#harness-model) finds the egress of the agent at each start, and you check its answer ([SPEC.md section 7.11](../../SPEC.md#711-egress-discovery)). A `config.json` with one of these keys gives an error that names them. Remove the keys.

## `.nookku/policy.json`

The [policy file](glossary.md#policy-file) holds the keys that control the guard. The model can change `config.json` for normal app work, so these keys are in a separate file that the model never writes ([SPEC.md section 7.9](../../SPEC.md#79-policy-file)).

- Only a person changes the file, with `nookku policy set KEY VALUE` in a shell ([cli.md](commands/policy.md)). `nookku policy` prints each key with its value.
- The relay denies each model tool call that can write the file, also when no test runs. The deny reason names the file.
- If the file does not exist, each key has its default. Each default is the strict value.
- The manifest of each test records the SHA-256 of the file and the value of each key.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `guard_fields` | list of strings | `path`, `file_path`, `url`, `uri`, `command` | The fields of a tool input that the guard reads, for a tool that is not a shell or a file tool, for example an MCP tool. The other fields are free text. Set it with `nookku policy set guard_fields path,url,command`. |
| `guard_reads` | list of strings | empty | More programs that the read check of the guard accepts, for example `od,hexdump`. The guard does not check the arguments of these programs. A program of the built-in list, for example `sed`, keeps its own check. The deny of `policy.json` does not use this key. Set it with `nookku policy set guard_reads od,hexdump`. Clear it with `nookku policy set guard_reads ""`. |
| `scripts` | `person` or `model` | `person` | Who runs `nookku run --script`. With `model`, the model can run a scripted test. With `person`, the guard denies `nookku run` from the model. Set it with `nookku policy set scripts model`. |
| `control_distance` | whole number, 0 or more | `2` | In relay mode, the relay refuses a message near a [control prompt](glossary.md#control-prompt), for example `nookku stop` or `nookk end`. The value is the largest edit distance to a control prompt that gets the refusal. A message with the first word `nookku` gets it at each value above 0. With relay mode off, the hook also blocks a prompt in this distance, for example `nooku end`, and names the control prompt to type. The value 0 turns off the rule in both modes. Set it with `nookku policy set control_distance 1`. |
| `answer_keys` | list of strings | empty | The [answer keys](app-spec.md#answer-key) that a model tool call may not name: files in the project, or folders with each file in them, for example `keys/stock.json` or `keys`. The guard denies a read and a write, with a test and with no test. A path is relative to the project folder and has no white space and no glob character. The start text of a test names a key file that this key does not protect. Set it with `nookku policy set answer_keys keys/stock.json`. An empty value clears the list. |

The deny of `answer_keys` is best effort. A search of a folder above a key, for example `grep -r` in the project root, does not name the key, and the guard does not deny it. Give the folder of the keys, not only the file, so that a list or a search of that folder is denied too. A glob that matches a key names it. Thus the guard denies a search with the glob `*.json` in a folder above the key `keys/stock.json`, because a search tool uses such a glob in each folder. The guard also denies a shell command that names a key in the body of a here-document. To write a note that names a key, use a file tool. [limits.md](../limits.md) gives what the guard cannot stop.

Add a program to `guard_reads` only if it cannot write a file or start a program with any argument. For example, `fd --exec` and `bat --pager` start a program, and `xxd` writes its second file argument. The model can use each argument of a program in the list. `nookku policy set guard_reads` prints this warning.

Each guard rule that a person can change adds its key here.

## Plugin options

The plugin has no options, so no plugin option can change a policy key. Write `.nookku/config.json` with `nookku init plugin`, and change a key with the flags of `nookku init` ([cli.md](commands/init.md)). Before 0.4.0, the Claude Code plugin had its own options ([#216](https://github.com/mohanraj00/nookku/issues/216)).

## Environment variables

| Variable | Read by | Meaning |
|---|---|---|
| `CLAUDE_CONFIG_DIR` | the [bridge](glossary.md#bridge) | The Claude Code folder with the session files. The default is `~/.claude` ([SPEC.md section 7.3](../../SPEC.md#73-model-sessions)). |
| `CODEX_HOME` | `start`, `mode on`, the bridge | The Codex folder, with its settings and the rollout files. The default is `~/.codex`. Use a full path: with a relative path, the Codex hook gate refuses the test ([SPEC.md section 7.8](../../SPEC.md#78-codex-hook-gate)). |
| `NOOKKU_CLAUDE` | `start`, `mode on` | The `claude` command of the version check. The default is `claude`. If the command is not on `PATH`, the check does not run ([SPEC.md section 7.8](../../SPEC.md#78-codex-hook-gate)). |
| `NOOKKU_CODEX` | `start`, `mode on`, the bridge | The `codex` command of the Codex hook gate. The default is `codex`. If the command is not on `PATH`, the gate does not run ([SPEC.md section 7.8](../../SPEC.md#78-codex-hook-gate)). |
| `NOOKKU_TESTS_DIR` | each command that reads or writes a test, the hooks | The folder of the tests: one folder for each test. It must be an absolute path. The option `--tests-dir` of a command comes first, then this variable, then `.nookku/tests` in the project ([cli.md](cli.md#the-tests-folder), [SPEC.md section 7](../../SPEC.md#7-tests)). The hooks also protect each folder of `.nookku/tests-dirs.json`, so after a test you do not need this variable in the harness. It is not `NOOKKU_TEST_DIR` (below). |
| `NOOKKU_HOME` | the bridge, `verify` | The folder of the copies of the [seals](glossary.md#seal). The default is `~/.nookku` ([SPEC.md section 7.4](../../SPEC.md#74-seal)). |
| `NOOKKU_POD_STARTER`, `NOOKKU_POD_STARTER_TOKEN_FILE`, `NOOKKU_POD_ADDRESS` | `gate run --entry-pod` | The URL of the pod starter, the file with the token of the Workspace, and the IPv4 address of the Workspace pod ([`nookku pod-starter`](commands/pod-starter.md#the-bridge)). The option is new in 1.3.0. |
| `ANTHROPIC_BASE_URL`, `OPENAI_BASE_URL` | the bridge | The upstream URL of each model API proxy, if the egress answer gives none ([SPEC.md section 7.7](../../SPEC.md#77-model-api-proxies)). |

During a test, the bridge also sets variables for the entry. `NOOKKU_TEST_DIR` is the absolute path of the [test folder](glossary.md#test-folder) of this one test, and `NOOKKU_TEST_ID` is the test id. The app can keep its state in `$NOOKKU_TEST_DIR/app-state/`, so that the seal covers it ([SPEC.md section 6.1](../../SPEC.md#61-environment-of-the-entry)). The other variables are the `OTEL_*` variables, `CLAUDE_CODE_ENABLE_TELEMETRY=1`, and the `env` of each backend and each model API of the egress answer ([otlp.py](../../src/nookku/otlp.py), [SPEC.md section 7.5](../../SPEC.md#75-otlp-receiver)).
