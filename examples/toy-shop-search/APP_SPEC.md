# Toy shop support

The agent answers questions about returns, shipping and the warranty. It searches the help articles, and `source` of the reply is the id of the first article of the result. A person of the shop answers a question that the search finds no article for.

## Answer key

| File | Field | Match |
|---|---|---|
| `keys/answers.json` | `source` | exact |

## Retrieval

| Search | Source | Results | Id |
|---|---|---|---|
| `mcp__articles__search_articles` | mcp | `output.hits` | `id` |

## Verdict

| Finding | Most |
|---|---|
| `agent_error` | 0 |
| `answer_key_mismatch` | 0 |
| `answer_key_missing` | 0 |
| `retrieval_miss` | 0 |
