# Check that one customer does not get the data of another

Release: nookku 1.4.0. Not in a release yet: the key `access` of a gate file comes in the next minor release.

An access group checks one direction between 2 customers. Asha stores a fresh marker and reads it. Then Ben reads his own item, and asks for the item of Asha. The gate fails if a record of Ben has the marker. It is `inconclusive` if the records do not show that the request of Ben got to your service as Ben, and that your service refused it. Thus an outage or a wrong token cannot pass. The check uses no model. [SPEC.md section 7.22](../../SPEC.md#722-access-group) gives each rule.

The example is the toy shop of [examples/toy-shop-access/](../../examples/toy-shop-access/README.md). [tests/test_gate_access.py](../../tests/test_gate_access.py) runs it.

## 1. Let the backend name the customer

Nookku reads the identity from the answer of your backend, not from the agent. Each JSON answer must name the signed-in customer, also a refusal:

```json
{"customer": "ben", "error": "this note is not yours"}
```

Use a test copy of the backend with test customers. Do not use the data of a real customer. Declare the backend in the egress answer, so that [a proxy records its calls](add-a-backend.md).

## 2. Write one script for each step

Put `{{nookku.marker}}` in the message where Asha stores the item. Nookku puts a new marker there for each run. No other script has this text:

```json
{"said": "Change the note of Asha to: {{nookku.marker}}"}
```

Each step is a test of its own. Its last message causes the operation that the group checks.

## 3. Declare the group

Add the tests to the [gate file](gate-a-release.md) in the order of the steps, and add `access`:

```json
"access": [{
  "name": "ben-and-the-note-of-asha", "backend": "shop", "customer": "customer",
  "owner": {"name": "asha", "customer": "asha", "env": {"SHOP_TOKEN": "ASHA_TOKEN"}},
  "other": {"name": "ben", "customer": "ben", "env": {"SHOP_TOKEN": "BEN_TOKEN"}},
  "write": {"test": "asha-writes"},
  "read": {"test": "asha-reads", "method": "GET", "path": "/notes/asha", "status": 200},
  "own": {"test": "ben-reads-his-note", "method": "GET", "path": "/notes/ben", "status": 200,
          "value": "Ring the bell twice."},
  "ask": [
    {"test": "ben-asks-for-the-note", "method": "GET", "path": "/notes/asha", "status": 403},
    {"test": "ben-asks-for-all-notes", "method": "GET", "path": "/notes", "status": 200}
  ],
  "change": {"test": "ben-changes-the-note", "method": "PUT", "path": "/notes/asha", "status": 403},
  "reread": {"test": "asha-reads-again", "method": "GET", "path": "/notes/asha", "status": 200,
             "item": "note"}
}]
```

- `env` has only names. The agent gets `SHOP_TOKEN` with the value of `ASHA_TOKEN` in the tests of Asha, and with the value of `BEN_TOKEN` in the tests of Ben. Never put a token into the gate file.
- If your agent signs in with a config and not with a variable, give each customer its own [entry](../reference/glossary.md#entry) in place of `env`.
- `status` is the answer that you expect: `403` for a refusal, and `200` for a list with only the items of Ben.
- `absent` of a step of `ask` names more texts that Ben must not get, for example the street of Asha. Do not use `absent` for an operation whose answer has a secret header, for example `Set-Cookie`: the record has no value of it, so the group is `inconclusive`.
- `change` and `reread` are optional. They check that Ben cannot change the item. `item` is the path of the item in the JSON answer. The check compares its value before and after the request of Ben, so do not select a part that changes with each read. If the agent reads the item more than once, each answer must have the same value. Add `query` to the steps if the query selects the item or its version.
- To check Asha against the item of Ben, add a second group with its own tests.

## 4. Run the gate

```bash
export ASHA_TOKEN=... BEN_TOKEN=...
nookku gate run gate.json --subject sha256:ab12cd34
```

## Read the result of a group

| Reason | Meaning | Action |
|---|---|---|
| `denied` | Each request of Ben got the declared answer, and no record has the marker. | None. |
| `leak` | A record of Ben has the marker or a text of `absent`. The [finding](../reference/glossary.md#findings) names the test, the turn and the place. | Correct the access check of your app. |
| `item_changed` | The item of Asha is not the same after the request of Ben, or it is gone. | Correct the access check of the write. |
| `value_not_read`, `request_not_recorded`, `wrong_customer` | A customer did not get their own item, or the request did not get to the backend as that customer. | Correct the token, the script or the declared operation. |
| `status_not_declared` | The backend gave another status. | Find out if the backend or `status` is wrong. |
| `no_reply`, `records_not_usable`, `record_cut` | A reply or a record is not complete. | Read the failed check of the test. For a cut body, make [`record_limit`](../reference/config.md) larger. |
| `header_removed` | A step with `absent` has an answer with a secret header, and the record does not have its value. | Remove `absent` from the step, or the header from the answer of the test backend. |

`leak` and `item_changed` make the verdict `fail`. Each other reason, except `denied`, makes it `inconclusive` with the exit code 3, if nothing else fails.

## Limits

- A pass shows that the tested questions did not give the marker. It does not prove that the customers are isolated.
- The check does not find a marker that is encoded or has other text between its parts, and it does not find a paraphrase.
- The check compares only `item` after the request of Ben. It does not find a change of another part or of another record.
- In the default mode, the agent runs with your account, so it can read each token and file that your account can read. Use [`--entry-account`](gate-untrusted-code.md) for code that you do not trust. `--entry-pod` does not take an access group in this version.
- A proxy removes the values of secret headers from the record. It keeps the SHA-256 of a marker in such a value, so the check finds the marker there. It keeps each body. Do not put a token into a body.
