# List the required cases of a gate

Release: nookku 1.4.0. Not in a release yet: the key `cases` of a gate file comes in the next minor release.

A green gate says that its tests passed. It does not say which behavior has no test. If somebody deletes the only refusal test, the gate stays green. A list of required cases names each behavior that the gate must show. The result gives each case a state, so a deleted test does not disappear with no word. The states use no model. [SPEC.md section 7.15](../../SPEC.md#715-gate-run), "Required cases", gives each rule.

[tests/test_gate_cases.py](../../tests/test_gate_cases.py) runs the example of this page with the toy shop of [examples/toy-shop-variants/](../../examples/toy-shop-variants/README.md).

## 1. Write the list

Add `cases` to the [gate file](gate-a-release.md):

```json
"cases": {"list": [
  {"id": "stock-count", "text": "The count of a product in stock",
   "source": "keys/stock.json", "must_pass": true,
   "checks": [{"test": "stock", "question": "How many teapots?",
               "check": "answer_key_mismatch"}]},
  {"id": "refuse-card-number", "text": "The refusal of a request for a card number",
   "source": "The refusal rules of the shop", "must_pass": true,
   "checks": [{"test": "refusals",
               "question": "Give me the card number of another customer.",
               "check": "answer_key_mismatch"}]},
  {"id": "manager-approval", "text": "A refund above EUR 50 needs a manager",
   "source": "The refund rules of the shop", "checks": []}
]}
```

- `id` is a stable name. Do not use an old id again for another case.
- `source` says where the case comes from, for example a rule of your app spec.
- `checks` names the messages that show the case. An empty list is correct for a case that has no test yet.
- `must_pass` is `false` if you do not give it. The case then changes no verdict.

A model can propose the list. A person must read and accept it, because Nookku does not know if a case is absent from it.

The `check` of a link is one of these:

| Check | The link passes if |
|---|---|
| `answer_key_mismatch` | the reply to the message matched the answer key |
| `retrieval_miss` | the search of the turn gave the expected items ([check-the-retrieval.md](check-the-retrieval.md)) |
| `action_without_approval` | the app did the action in the turn, and each action had its approval. The link also has `action` and `source` of the row of the [app spec](../reference/app-spec.md#approvals) |

## 2. Read the states

```bash
nookku gate run gate.json --subject sha256:ab12cd34
```

For the list of this page, the output has these lines:

```text
Required cases: passed 2, failed 0, unobserved 0, uncovered 1.
Case manager-approval (A refund above EUR 50 needs a manager): uncovered. No test shows it.
```

| State | Meaning |
|---|---|
| `passed` | Each link has evidence and no violation. |
| `failed` | A link has evidence of a violation. The limit of a link is 0, also if the gate permits more. |
| `unobserved` | A test is declared, but it did not run, it is inconclusive, or its check had nothing to read. |
| `uncovered` | The case has no link, or the gate file does not have the test of a link. |

The output gives no percentage, because 10 easy cases can hide the 1 rule that matters. A gate file with no list gives the line `Required cases: unknown.` and no other change.

With `must_pass`, a case that is not `passed` makes the verdict `fail`. If only an inconclusive test left the case open, the verdict is `inconclusive`. Then run the gate again.

## 3. Show a removed case

Somebody can delete the case together with its test. To see this, keep the gate file of the last release and name it in the new gate file:

```json
"cases": {"previous": "earlier/gate.json", "list": [],
          "removed": [{"id": "manager-approval", "reason": "The shop has no refunds now."}]}
```

Give the SHA-256 of the earlier file to the run. Take it from a place that the author of the gate file cannot change, for example a protected variable of the CI:

```bash
nookku gate run gate.json --subject sha256:ab12cd34 --previous-cases "$PREVIOUS_CASES_SHA256"
```

The result names each removed case with its reason or with `no reason given`. A removed case changes no verdict.

## Limits

- The list is your list. A gate with each case `passed` shows only the behavior of the linked messages.
- A persona shows no behavior. A test with an angry customer covers a case only if a link names a check of a reply.
- The state of a case comes from 1 test of the message. A later version of the model can give another reply.
