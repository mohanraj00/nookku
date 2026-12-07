# Offline toy shop agent

This toy shop support agent has builds that give the same replies. One script and one answer key test each build. It uses the Python standard library only, and its model is a function with fixed answers. It is the example of [ADR 0004](../../docs/contributing/adr/0004-in-process-agent.md).

| Build | Model | Read of an article |
|---|---|---|
| `hosted` | a model API over HTTP | an article service over HTTP |
| `offline` | in the process | a SQLite file, in the process |
| `offline-spans` | in the process | a SQLite file, in the process, with 2 OpenTelemetry spans for each read |
| `offline-mcp` | in the process | a SQLite file, in a stdio MCP server |

- [agent.py](agent.py) speaks the agent contract on stdin and stdout ([SPEC.md section 6](../../SPEC.md#6-agent-contract-version-1)). Its argument selects the build. `source` of a reply is the locator of the article.
- [toy_model.py](toy_model.py) is the fake model.
- [articles.sql](articles.sql) holds the articles as text. [articles.py](articles.py) makes `articles.db` from it and reads an article.
- [services.py](services.py) runs the model API and the article service of the hosted build on one local port.
- [articles_mcp.py](articles_mcp.py) is the MCP server of the build `offline-mcp`.
- [config.json](config.json) is the config of the test, with the 4 builds and the citation keys.
- [egress/](egress/) holds the egress answer of each build ([SPEC.md section 7.11](../../SPEC.md#711-egress-discovery)).
- [APP_SPEC.md](APP_SPEC.md) declares the answer key and the `Verdict` table. [keys/answers.json](keys/answers.json) is the answer key.
- [script.jsonl](script.jsonl) is the script of 4 messages.

## Run it

From a copy of this folder, run these commands:

```bash
python3 articles.py
```

```bash
mkdir .nookku && cp config.json .nookku/config.json
```

```bash
nookku register --file egress/offline.json
```

```bash
nookku run --script script.jsonl --entry offline --verdict --no-evaluate
```

The last command exits with 1. The 3 citations are correct, but the verdict has 3 `citation_not_read` findings, because no record holds a read in the process of the agent. For another build, register its egress answer and give its name to `--entry`. The build `offline-spans` gives the same 3 findings. The builds `hosted` and `offline-mcp` exit with 0.

For the build `hosted`, first start the 2 services in another terminal:

```bash
python3 services.py
```

[tests/test_example_offline.py](../../tests/test_example_offline.py) checks these results.
