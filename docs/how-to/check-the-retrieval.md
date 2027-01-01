# Check the retrieval of an agent

Release: nookku 1.4.0. New in 1.3.0: the retrieval check.

Many agents answer from content that a search finds. An agent can give a correct reply after a poor search, and a later model then fails on the same question. The retrieval check tells if the search found the content that a question needs. For each question, the [answer key](../reference/app-spec.md#answer-key) gives the expected items, a count `k` and the least count of expected items in the first `k` results. The [trace](../reference/glossary.md#trace) reads the recorded result of the search call. The check uses no model, and it does not use a score that the app reports. [SPEC.md section 7.17](../../SPEC.md#717-answer-key) gives each rule.

The example is the toy shop of [examples/toy-shop-search/](../../examples/toy-shop-search/README.md). It has 2 builds with one script and one key: the build `hosted` searches the title and the text of each help article, and the build `offline` searches only the titles. Each build is a name of the config key `entries`. The results on this page come from that example ([data](../../examples/toy-shop-search/), [method](../../tests/test_example_search.py)).

## 1. Give each question its retrieval rule

An answer of the key file can have `retrieval`:

```json
{
  "source": "the help articles of search_mcp.py of the toy shop search example",
  "version": "1",
  "answers": [
    {
      "question": "Can I return an opened box?",
      "retrieval": {"items": ["returns-2", "returns-5"], "k": 3, "least": 2}
    },
    {
      "question": "Do you ship to Pune?",
      "answer": "shipping-1",
      "retrieval": {"items": ["shipping-1"], "k": 3, "least": 1}
    },
    {
      "question": "How long is the warranty of a teapot?",
      "retrieval": {"items": ["warranty-1", "warranty-3"], "k": 3, "least": 1}
    }
  ]
}
```

| Key | Value |
|---|---|
| `items` | The expected items: 1 or more different strings. An item is the id of a search result, for example the id of an article. |
| `k` | An integer, 1 or more. The check reads the first `k` results of a search call. |
| `least` | An integer from 1 to the count of `items`: the least count of expected items in the first `k` results. |

- An answer can have only `retrieval`, with no `answer` and no `fields`. Then the test checks the search of that question and no value of the reply.
- An answer with `answer` or `fields` and with `retrieval` gets the 2 checks, as the question about Pune.
- A key file with no `retrieval` gives the same result as before.

## 2. Declare the search call

The section `Retrieval` of the [app spec](../reference/app-spec.md#retrieval) declares the search call of the project, one time:

```markdown
## Retrieval

| Search | Source | Results | Id |
|---|---|---|---|
| `mcp__articles__search_articles` | mcp | `output.hits` | `id` |
```

| Column | Value |
|---|---|
| `Search` | The name of the search call, as the trace shows it. |
| `Source` | `session`, `backend`, `otel` or `mcp`. |
| `Results` | The dot path of the ordered list of results in the trace item, for example `output.hits`. |
| `Id` | Optional. The dot path of the id in each element of the list. With no `Id`, the element itself is the id. |

The name of a search call follows its source:

| Source | Name | Example |
|---|---|---|
| `session` | The tool name in the session file of the app's model, or `mcp__<server>__<tool>` for an MCP tool. | `search_articles` |
| `backend` | `<backend> <method> <path>`, from the record of the backend proxy. | `help POST /search` |
| `otel` | The name of the span or of the log record. | `search` |
| `mcp` | `mcp__<server>__<tool>`, from the record of the MCP proxy of the server. | `mcp__articles__search_articles` |

The tool of the example gives this result, and the trace has it as a text in `output`:

```json
{"hits": [{"id": "returns-2", "title": "Return an opened box"}, {"id": "returns-5", "title": "Refund of a return"}]}
```

- The 2 builds must make the search with the same call, so that one row declares it. In the example, each build calls the tool `search_articles` of the same MCP server, with its own index.
- If the key file has a `retrieval` rule and the app spec has no `Retrieval` row, the test does not start.
- A search in the process of the app gives no record. Then each checked turn gets a [finding](../reference/glossary.md#findings) that says that the turn has no search call. Put the search behind a recorded call, for example an MCP server or an HTTP service.

## 3. Set the limit

The check gives the finding `retrieval_miss`. A row of the `Verdict` table makes it fail a test:

```markdown
## Verdict

| Finding | Most |
|---|---|
| `retrieval_miss` | 0 |
```

## 4. Run each build

From a copy of the example folder, with the config of its `README.md`:

```bash
nookku register --file egress.json
```

```bash
nookku run --script script.jsonl --entry hosted --verdict --no-evaluate
```

The build `hosted` passes, and the command exits with 0. Register the egress answer again and run the build `offline`:

```bash
nookku run --script script.jsonl --entry offline --verdict --no-evaluate
```

```text
Turns: 3 of 3 messages
Audit: exit 0
Trace: 3 model items in 3 turns, 1 retrieval_miss.
Verdict: fail. retrieval_miss: 1, the limit is 0.
FAIL: The verdict is fail. Read verdict.json in the test folder.
```

The command exits with 1. `findings.json` of the test has the finding:

```text
"Can I return an opened box?": 1 of 2 expected items in the first 3 results of mcp__articles__search_articles (mcp), and the key needs 2. Not found: ["returns-5"]
```

The offline index gives `returns-5` at position 4, and the key needs it in the first 3 results.

## 5. Read the rows and calculate the recall

`findings.json` has the key `retrieval`, with one row for each checked turn, a pass and a fail. This is row 1 of the build `offline`:

```json
{
 "turn": 1,
 "question": "Can I return an opened box?",
 "k": 3,
 "expected": 2,
 "least": 2,
 "calls": 1,
 "found": 1,
 "missing": ["returns-5"],
 "reason": null,
 "result": "fail"
}
```

The recall at `k` of a test is the sum of `found` divided by the sum of `expected`:

| Build | Question 1 | Question 2 | Question 3 | Recall at 3 | `retrieval_miss` |
|---|---|---|---|---|---|
| `hosted` | 2 of 2 | 1 of 1 | 2 of 2 | 5 of 5 | 0 |
| `offline` | 1 of 2 | 1 of 1 | 1 of 2 | 3 of 5 | 1 |

Question 3 of the build `offline` has 1 of 2 items and no finding, because its rule needs only 1. Thus the rows show a lower recall that the limit does not catch.

## 6. Gate the 2 builds

A [gate run](gate-a-release.md) gives one result for the 2 builds. The gate file of the example has a test for each build, with the same script and the same key:

```json
{
  "v": 1,
  "tests": [
    {"name": "hosted", "script": "script.jsonl", "entry": "hosted", "limits": {"retrieval_miss": 0}},
    {"name": "offline", "script": "script.jsonl", "entry": "offline", "limits": {"retrieval_miss": 0}}
  ],
  "totals": [{"check": "retrieval_miss", "most": 0}]
}
```

```bash
nookku gate run gate.json --subject sha256:ab12cd34
```

```text
hosted (20261211-155057-8d04): pass.
offline (20261211-155100-d4ce): fail. verdict: Verdict: fail. retrieval_miss: 1, the limit is 0.; limits: retrieval_miss: 1, the limit is 0.
Total retrieval_miss in all tests: 1, fail. The limit is 0.
Required cases: unknown. The gate file has no list of required cases.
Problem: The total of retrieval_miss in all tests is 1, the limit is 0.
What this result covers:
Tests that ran: 2 live, 0 recorded.
Checks with a limit: 4 (agent_error, answer_key_mismatch, answer_key_missing, retrieval_miss).
Findings with no limit: 0.
Graded turns: 6 of 6.
Limits on a check with no source: 0.
Gate verdict: fail. Subject: sha256:ab12cd34
```

The command exits with 1. The subject names the thing that the 2 builds come from, for example a commit. If each build has its own digest, use a gate file for each build.

`nookku gate verify` computes the verdict of each test and each limit again from the sealed `manifest.json` and `findings.json` of the test. The [seal](../reference/glossary.md#seal) covers `findings.json`, so the verify fails after a change of a count or of a row.

A test of a gate file with its own key (`answers`) can also have `retrieval` rules in that key file.

## What fails closed

A turn passes only if a search call of the turn has the least count of expected items in its first `k` results. Each other turn gets a finding:

| Case | Text of the finding |
|---|---|
| The turn has no search call. | `no <Search> (<Source>) call in this turn` |
| The call failed. | `the call failed` |
| The record of a backend proxy holds only a part of the result. | `the record holds a cut result` |
| The record has no result, the result is not JSON, or the `Results` path gives no list. | `no list at <Results>` |
| One of the first `k` results has no id. | `result <n> has no id at <Id>` |
| The search gave fewer expected items than `least`. | `<found> of <expected> expected items in the first <k> results` |

- The check reads the first `k` results in the order of the record. A duplicate id keeps its position, and an expected item counts 1 time.
- A list with fewer than `k` results is no finding.
- An id is a string, or an integer as its decimal text. Thus the item `"4471"` matches the id `4471`.
- If a turn has more than one search call, the check uses the call with the highest count.

## Limits

- The check does not compare the query of the search, and it does not show that the reply used the results. The answer key and the citation checks examine the reply.
- A dot path cannot name a key that has a dot. The attributes of a span are in `input` of its trace item. For an `otel` source, put the results in an attribute whose key has no dot, for example `hits`, and use the path `input.hits`.
- A [harness](../reference/glossary.md#harness) can cut a long tool result in its session file with no sign. Then the list can have fewer results than the search gave. Use a `backend` or an `mcp` source for a search with long results.
- In the untrusted mode of a gate run ([gate-untrusted-code.md](gate-untrusted-code.md)), the result always names a limited `retrieval_miss` as evidence that the [entry](../reference/glossary.md#entry) supplies.
