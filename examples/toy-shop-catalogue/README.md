# Toy catalogue agent with a budget

This toy agent has 2 operations: it looks up the price of a product, and it reserves pieces of a product. It asks a catalogue service for each answer. The example uses the Python standard library only, and it has no model. It is the example of [compare-two-gate-runs.md](../../docs/how-to/compare-two-gate-runs.md).

| Version | Planted fault | What the comparison finds |
|---|---|---|
| `v1`, `v2` | None | `v2` passes against `v1`. |
| `slow` | The service needs 30 ms for a lookup, not 4 ms. | `over_limit` of `lookup` |
| `wrong` | The agent does not ask the service. It is fast, and each price is 1 too high. | `failures` of `lookup` |
| `cut` | The service stops some streams after the status 200. The agent asks again, and each reply is correct. | `failed_calls` of both operations |

- [agent.py](agent.py) speaks the agent contract on stdin and stdout ([SPEC.md section 6](../../SPEC.md#6-agent-contract-version-1)).
- [service.py](service.py) is the catalogue service. Its delays are planted values, not measurements.
- [workload.py](workload.py) writes [scripts/](scripts/) and [keys/](keys/) from the seed `872`: 200 messages for each operation, and the expected answers.
- [gate.json](gate.json) is the gate file, with 1 test for each operation. [config.json](config.json) is the config of `v1`.

[scripts/proof_operation_budgets.py](../../scripts/proof_operation_budgets.py) writes the budget, runs the gate for each version and compares the runs ([results](../../proofs/operation-budgets/results.json)). Its limits are values for this example.
