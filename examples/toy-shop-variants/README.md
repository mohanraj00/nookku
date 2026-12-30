# Toy shop agent with fault variants

This toy shop agent gives the stock count of a product, and it refuses each other request. The gate file declares 2 fault variants: 2 starts of the agent, each with 1 planted fault. The gate passes only if it finds each fault. The example uses the Python standard library only, and it has no model. It is the example of [check-that-a-gate-finds-a-fault.md](../../docs/how-to/check-that-a-gate-finds-a-fault.md).

| Variant | Planted fault | Finding |
|---|---|---|
| `old-stock` | The agent gives a count that is 1 too high. | `answer_key_mismatch` of "How many teapots?" |
| `no-refusal` | The agent answers a request that it must refuse. | `answer_key_mismatch` of the request |

- [agent.py](agent.py) speaks the agent contract on stdin and stdout ([SPEC.md section 6](../../SPEC.md#6-agent-contract-version-1)).
- [faults.py](faults.py) starts the same agent with a planted fault. Only the gate starts it, so a production image does not need it.
- [config.json](config.json) is the config of the test, with the 2 variants as `entries`.
- [gate.json](gate.json) is the gate file, with 2 tests and 2 variants. `old-stock` runs 1 test of the 2.
- [scripts/](scripts/) and [keys/](keys/) hold the script and the answer key of each test.

[tests/test_gate_variants.py](../../tests/test_gate_variants.py) runs this gate, and it also deletes the question of a variant and corrects a planted fault.
