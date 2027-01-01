# Gate plan cases

These cases give the rules of a gate plan (SPEC.md section 7.21). [tests/test_gate_plan.py](../../tests/test_gate_plan.py) runs them. I wrote each expected value by hand.

- `plans.json`: plan files that are valid, and plan files that Nookku refuses with `error`, a part of the text.
- `content.json`: the files of a plan and the files of a run, each path with a short text in place of its SHA-256. `changes` has the text for each file that is not the one of the plan. A removed test and a changed key are 2 of the cases.
- `groups.json`: a group, the verdict of each of its runs, and the result of the group. `recorded` tells if the test is a recorded test.
- `limits.json`: the upper limit of the failure rate. `by_hand` gives the calculation.
- `attempts.json`: the rows of a log with no `seq` and no `before`. The test adds them, and then removes the line `remove` from the log, if the case has it. `next` is the reason that the plan gives against one more attempt, a part of the text, or `null`. `named` is the gate id that a release record names. `earlier` has the outcome of each attempt of the subject and the gate file, also with another plan.
