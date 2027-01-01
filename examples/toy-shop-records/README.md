# Toy shop receipts

This toy shop has no model. Its agent sends an OpenTelemetry span `receipt` for each step of an order. Version `v2` has a planted defect: it charges 25.50 in place of 24.50, and its reply is the same as the reply of `v1`. Only the compare of the receipts finds the defect.

- [APP_SPEC.md](APP_SPEC.md) declares the receipt in the table [`Compared records`](../../docs/reference/app-spec.md#compared-records).
- [agent.py](agent.py) has the 2 versions, and [config.json](config.json) gives each one an entry.
- [order.jsonl](order.jsonl) has the messages, and [egress.json](egress.json) says that the agent has no backend.
- [gate.json](gate.json) tests `v2` against a base test of `v1`.

Copy this folder to a new project, and run `v1` to make the base test:

```bash
mkdir .nookku && cp config.json .nookku/config.json
nookku register --file egress.json
nookku run --script order.jsonl --entry v1 --no-evaluate
```

Then replay the script with `v2`. `BASE_TEST` is the test id that the first run printed:

```bash
nookku replay order.jsonl --base BASE_TEST --entry v2 --recorded --verdict
```

The exit code is 1, and the output has these lines:

```text
Replay of test BASE_TEST: 0 of 3 turns changed.
Compared records: 1 findings.
Turn 3: replay_record_changed: receipt (otel): item 1: total: "24.50" in the base test BASE_TEST, "25.50" in this test
```

For a gate run, put the test id into `gate.json`, register the egress answer again, and run `nookku gate run gate.json --subject sha256:ab12cd34`. The check `changed_records` fails.

[tests/test_replay_records.py](../../tests/test_replay_records.py) runs these steps.
