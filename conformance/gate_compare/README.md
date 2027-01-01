# Gate comparison cases

These cases give the rules of `nookku gate compare` (SPEC.md section 7.25). [tests/test_gate_compare.py](../../tests/test_gate_compare.py) runs them. I wrote each expected value by hand. The times are test values, not measurements.

- `cases.json`: `environment`, `operation` and `baseline` are the default values of each case. A case has the attempts of each operation in `candidate`, and the changes of the default values. `by_hand` gives the calculation.
  - A list in `baseline` and `candidate` is one run. A number is the time of a correct reply in seconds. `null` is a message with no exchange. An object has `seconds`, and can have the `status`, the `error`, the `answer` of the key and the `calls` of the backend, each with its seconds, its status and its error. `null` in place of a run is a test that did not run.
  - `earlier` has the outcomes of the earlier attempts of the plan. `gates` has the gate verdicts. `other` changes the environment of a run, and `change` changes its gate file or its answer key.
  - `expect` has the verdict, the reasons of the 2 runs, and for each operation its verdict, its reasons, the results of the candidate and the verdict of each limit. `seconds` and `baseline_seconds` are the bounds of the first limit.
- `ranks.json`: the ranks of the lower and the upper bound of a percentile.
