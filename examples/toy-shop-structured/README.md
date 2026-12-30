# Toy shop form and action

This toy shop has no model. Its entry accepts a text message, a delivery form answer and an order confirmation action. The action reads the form in the history of the request. The gate checks its order total with the answer key.

- [config.json](config.json) declares that the default entry accepts structured input.
- [order.jsonl](order.jsonl) sends the form and the action as input objects.
- [agent.py](agent.py) reads the input object directly, according to [the entry contract](../../SPEC.md#6-agent-contract-version-1).
- [gate.json](gate.json) tests the order, and [answer_key.json](answer_key.json) gives the expected total of the action turn.

Copy the example to a new test project and put `config.json` in `.nookku/`. Register an empty egress answer. Protect the key before the gate run with `nookku policy set answer_keys answer_key.json`.

See the [scripted test guide](../../docs/reference/commands/run.md) for how to run and save a test.
