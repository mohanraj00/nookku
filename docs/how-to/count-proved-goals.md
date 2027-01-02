# Count how often a simulated user gets a result

Release: nookku 1.4.0. New after 1.4.0: the command `nookku persona`.

One test with a simulated user shows 1 conversation. To see how often your agent does the work, run a group of personas, each some times. The report counts the goals that the [backend](../reference/commands/run.md#prove-the-goal) record proves. It is no verdict, and it cannot make a [gate run](gate-a-release.md) green.

## Write the group

1. Write 1 persona file for each kind of user, with `proofs`. [Prove the goal](../reference/commands/run.md#prove-the-goal) gives the form.
2. Write the group file next to them, for example `personas/group.json`. The run refuses a persona file outside the folder of the group file:

```json
{"v": 1, "personas": [
 {"name": "broken_teapot", "persona": "broken_teapot.json", "repeats": 10},
 {"name": "no_receipt", "persona": "no_receipt.json", "repeats": 10}
]}
```

## Run it

1. Give the egress answer with [`nookku register`](../reference/commands/register.md). One answer is enough for all runs of the group.
2. Run `nookku persona run personas/group.json --subject <digest>`. Give the commit or the image digest of your agent as the subject.

Each run costs the tokens of your agent and of the simulated user. The group above has 20 runs.

## Read the report

- The first number is the part of the counted runs with a proved goal, with its 95% range. It leaves out each run with a technical stop, for example a limit of a model provider, because such a run says nothing about your agent.
- A crash of your agent stays in the count.
- "Claimed and not proved" is the important number for a false claim: the simulated user believed the reply, and the backend has no such call. Read one of these tests with `nookku transcript <test id>`.
- "Repeated requests" is `unavailable`. No record shows yet which values your agent has ([#895](https://github.com/mohanraj00/nookku/issues/895)).

## Compare 2 versions

Run the same group on the second version, with its own digest. Then compare the 2 reports: `nookku persona compare <id of A> <id of B>`. Each persona gets the difference of the proved part, B minus A, with its 95% range. If the range includes 0, the runs do not show a difference.

Do not change a persona file, the repeats or the `persona_runner` between the 2 runs, or the command refuses the comparison. Start both versions with the same backend data. Nookku does not record that data, so it cannot check it.

## How many runs

Few runs give a wide range. With 5 proved of 10, the range is 23.7% to 76.3% (the Wilson interval of [SPEC.md section 7.24](../../SPEC.md#724-persona-group)). To see a difference of 30 points between 2 versions, plan about 39 counted runs for each persona and each version. This is a planning value from a formula for 50% against 80%, at 95% confidence and 80% power, and not a measurement ([the formula](https://github.com/mohanraj00/nookku/issues/847)). It is advice, and Nookku does not enforce it.

## What the report cannot show

Simulated users are not real users. A proved part of 90% does not say that 90% of your customers get the result. The report shows only how your agent works with these personas, this runner and this prompt. A proof shows only the backend call that it names.
