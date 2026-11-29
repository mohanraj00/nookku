# Security review for 1.0

This record is the security review of the paths that a deployment of Nookku 1.0 uses ([#714](https://github.com/mohanraj00/nookku/issues/714)).

## Scope

- **The gate path:** `nookku gate run`, the [seal](../reference/glossary.md#seal), `nookku gate verify`, the gate result and the copy of the seal (`src/nookku/seal.py`, `src/nookku/state.py`, `src/nookku/gate.py`, `src/nookku/gate_file.py`, the gate commands in `src/nookku/cli.py`, the gate schemas).
- **The HTTP [tap](../reference/glossary.md#tap):** the request and attachment capture, the side files, the size limits and the record write (`src/nookku/tap.py`, `src/nookku/adapters.py`, `src/nookku/record.py`, `src/nookku/audit.py`).
- **The [harness](../reference/glossary.md#harness) in a Workspace pod:** the [test folder](../reference/glossary.md#test-folder), the plugin hooks, the child process start, the credentials and the egress (`plugins/nookku/hooks/*`, `src/nookku/hook.py`, `src/nookku/kit.py`, `src/nookku/bridge.py`, `src/nookku/stdio.py`, `scripts/proof_cluster.py`, `docs/getting-started-cluster.md`).

The release candidate is commit `18c412982f60174b148205440663ea530cae23de`.

## Method

1. Codex did a read-only review of the release candidate. It used a strict model in which the tested agent is not trusted. It ran no test and no cluster proof.
2. A second harness checked each [finding](../reference/glossary.md#findings) against the code and against the documented trust model of Nookku. It gave each finding a final severity.
3. Each finding is an issue with the label `security`. The issues give the path and the fix proposal. They give no exploit steps.

Severity: P0 means that an untrusted party can forge a pass that `gate verify` accepts, or run code as the operator outside the pod. P1 means that an untrusted party can hide a failure, change a sealed record with no detection, read operator credentials, or write outside the gate folder. P2 needs an unusual condition, or it stops one run. P3 is hardening or a doc precision item.

## Trust model

The gate trusts the tested code ([SPEC.md](../../SPEC.md), "Known limit: the gate trusts the tested code"). Nookku is not a security boundary ([docs/limits.md](../limits.md)). The tested [entry](../reference/glossary.md#entry) runs with the account of the operator.

The untrusted parties are:

- the HTTP traffic that the tap captures, which the tested app controls;
- in the documented Workspace setup, the tested agent, which runs behind a Service in other pods and reaches Nookku only through HTTP traffic.

**Decision.** The owner kept this model for 1.0.0. The reason: the strict model needs a separate identity or a sandbox for each tested entry. That is a large design change, and it is not necessary for the documented setups. The design for an optional untrusted mode is [#747](https://github.com/mohanraj00/nookku/issues/747) (v1.1.0). [#745](https://github.com/mohanraj00/nookku/issues/745) (v1.0.0) states the trust model in the gate result reference and makes rule N1 agree with the CI pages.

## Checks

| Check | Result |
|---|---|
| Seal coverage and verification | F5. The seal detects changed, missing and added regular files. It checks each pinned input against the bytes that it uses. |
| Gate result, seal copy and rule N1 | F1, F2. The CLI computes the result again. Rule N1 did not agree with the CI pages (#745). |
| Paths, links, case and races | F3, F4, F14. Test names and replay ids refuse separators. |
| Gate selection and failure report | F6, F10. `gate run` verifies its own folder. |
| Gate schemas | Pass. The output schema refuses `result` and `error` together. |
| HTTP request and attachment limits | Pass. The tap checks the request length before it reads the body. |
| HTTP responses, stream limits and malformed bodies | F11, F12. Recorded streams have part and byte limits. |
| Side files and record writes | F7, F13. Side files use SHA-256 names, and the [audit](../reference/glossary.md#audit) checks their size and hash. |
| Hooks, shell quoting and child start | F9. The hook script does not put prompt text in a shell command. The [bridge](../reference/glossary.md#bridge) starts in isolated mode with a list of arguments. |
| Workspace files, secrets and egress | F8. The proof checks the read-only preset. The chart values limit the extra egress to the toy shop pods and port. |

## Findings

| Id | Strict model | Final | Area | Issue |
|---|---|---|---|---|
| F1 | P0 | P3 | The local gate runs the tested entry with the account of the operator. | #744 item 1, #747 |
| F2 | P0 | P3 | The seal covers evidence that the tested entry can shape before the seal. | #744 item 1, #747 |
| F3 | P0 | P3 | A gate proof file has the trust of the process that wrote it. | #744 item 2, #747 |
| F4 | P1 | P3 | Gate output writes follow links. | #743 item 1 |
| F5 | P1 | P2 | The seal does not cover the files under a linked folder. | #740 |
| F6 | P1 | P2 | `gate verify` with no id can select an older run. | #741 |
| F7 | P1 | P3 | Tap writes follow a linked record or attachment folder. | #743 item 2 |
| F8 | P1 | P3 | In a Workspace, the entry gets the environment of the bridge. | #744 item 3 |
| F9 | P1 | P3 | The [relay mode](../reference/glossary.md#relay-mode) check reads only the mode file. | #743 item 3 |
| F10 | P1 | P3 | An open outside failure makes a failed test `inconclusive`. The result is never a pass. | #744 item 4 |
| F11 | P2 | P2 | The tap reads a response with no byte limit. | #742 |
| F12 | P2 | P3 | Deeply nested JSON ends an exchange with no row. The run fails closed. | #743 item 4 |
| F13 | P2 | P3 | A failed append can leave a partial row. The run fails closed. | #743 item 5 |
| F14 | P3 | P3 | Test names that differ only by case can collide. | #743 item 6 |

The severities changed from the strict model to the final value for one reason: the tested entry is trusted code, and it runs as the same account, so it gets no new access. F8 is also partly wrong: in the documented setup, the tested agent runs in other pods.

## Result

Under the trust model of 1.0.0: 0 P0, 0 P1, 3 P2, 11 P3. No P0 or P1 is open. Each P2 and P3 issue is in milestone v1.1.0. The review fixed nothing. Each fix has its own PR.
