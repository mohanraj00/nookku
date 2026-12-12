# Toy shop agent with a search

This toy shop support agent answers from the help articles that a search finds. It has 2 builds with one script and one answer key. The key has a retrieval rule for each question, so a test checks the results of the search, not only the reply. The example uses the Python standard library only, and it has no model. It is the example of [check-the-retrieval.md](../../docs/how-to/check-the-retrieval.md).

| Build | Index of the search |
|---|---|
| `hosted` | the title and the text of each article |
| `offline` | the title of each article only, as a small index of a device |

- [agent.py](agent.py) speaks the agent contract on stdin and stdout ([SPEC.md section 6](../../SPEC.md#6-agent-contract-version-1)). Its argument selects the build. `source` of a reply is the id of the first article of the result.
- [search_mcp.py](search_mcp.py) is the stdio MCP server with the tool `search_articles`. Its result is an ordered list of articles, each with an `id`.
- [config.json](config.json) is the config of the test, with the 2 builds.
- [egress.json](egress.json) is the egress answer of the 2 builds ([SPEC.md section 7.11](../../SPEC.md#711-egress-discovery)).
- [APP_SPEC.md](APP_SPEC.md) declares the answer key, the search call (`Retrieval`) and the `Verdict` table. [keys/answers.json](keys/answers.json) is the answer key.
- [script.jsonl](script.jsonl) is the script of 3 messages.
- [gate.json](gate.json) is a gate file with a test for each build.

## Run it

From a copy of this folder, run these commands:

```bash
mkdir .nookku && cp config.json .nookku/config.json
```

```bash
nookku register --file egress.json
```

```bash
nookku run --script script.jsonl --entry hosted --verdict --no-evaluate
```

The last command exits with 0. To test the build `offline`, register the egress answer again and give `offline` to `--entry`. That command exits with 1. The search of the offline build gives the article `returns-5` at position 4, and the key needs it in the first 3 results.

[tests/test_example_search.py](../../tests/test_example_search.py) checks these results.
