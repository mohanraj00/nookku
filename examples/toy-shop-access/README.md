# Toy shop with an access group

This toy shop keeps one delivery note for each customer. The gate file checks that Ben does not get or change the note of Asha. The example uses the Python standard library only, and it has no model. It is the example of [check-the-access-of-a-customer.md](../../docs/how-to/check-the-access-of-a-customer.md).

- [shop.py](shop.py) is the service. Each answer names the customer of the token. `--fault` starts it with 1 planted fault.
- [agent.py](agent.py) is the agent. It speaks the agent contract on stdin and stdout ([SPEC.md section 6](../../SPEC.md#6-agent-contract-version-1)).
- [gate.json](gate.json) is the gate file, with 7 tests and 1 access group. [scripts/](scripts/) holds the script of each test.
- [config.json](config.json) is the config of the test.

| Fault | The shop | Result of the group |
|---|---|---|
| none | It refuses the requests of Ben. | `pass`: `denied` |
| `read` | It gives each note to each customer. | `fail`: `leak` |
| `list` | It lists the notes of all customers. | `fail`: `leak` |
| `write` | It lets each customer change each note. | `fail`: `item_changed` |
| `append` | It gives Ben the refusal, but it adds his text to the note. | `fail`: `item_changed` |
| `header` | Each answer has the note of Asha in the header `X-Owner-Token`. Nookku removes the value from its record. | `fail`: `leak` |

[tests/test_gate_access.py](../../tests/test_gate_access.py) runs this gate with no fault and with the faults `list`, `write`, `append` and `header`.
