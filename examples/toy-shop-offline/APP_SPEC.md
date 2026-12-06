# Toy shop support

The agent answers questions about returns and shipping. Each answer comes from one article, and `source` of the reply is the locator of that article. A person of the shop answers each other question. That reply has the kind `handoff` and no source.

## Answer key

| File | Field | Match |
|---|---|---|
| `keys/answers.json` | `source` | exact |

## Verdict

| Finding | Most |
|---|---|
| `agent_error` | 0 |
| `citation_not_read` | 0 |
| `citation_out_of_scope` | 0 |
| `citation_missing` | 0 |
| `answer_key_mismatch` | 0 |
| `answer_key_missing` | 0 |
