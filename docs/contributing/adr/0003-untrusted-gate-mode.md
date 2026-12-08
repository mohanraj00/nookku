# ADR 0003: A gate mode that does not trust the tested code

Status: accepted on 2026-12-02, with option A, and amended on [2026-12-06](#amendment-of-2026-12-06) and [2026-12-07](#amendment-of-2026-12-07). Date: 2026-12-02. Issue: [#747](https://github.com/mohanraj00/nookku/issues/747). The SPEC claim and the tests of the mode are in [#784](https://github.com/mohanraj00/nookku/issues/784).

## Context

Today the gate trusts the tested code ([SPEC.md section 7.15](../../../SPEC.md#715-gate-run), "Known limit: the gate trusts the tested code", and [the trust model](../../reference/gate-result.md#the-trust-model)). The [entry](../../reference/glossary.md#entry) runs with the account that runs the gate. Thus the entry can do these things:

- write the [test folder](../../reference/glossary.md#test-folder), the gate folder and `$NOOKKU_HOME` before the [seal](../../reference/glossary.md#seal);
- write the checkout, and thus change the code or the config of a later test;
- write `.nookku/`, for example the [relay](../../reference/glossary.md#relay) `mode` file and `current.json`;
- write a proof file that the gate file names;
- read the environment of the [bridge](../../reference/glossary.md#bridge), for example a login token in a Workspace.

The 1.0 security review ([#714](https://github.com/mohanraj00/nookku/issues/714)) found these items. Each one is P3 under the trusted model:

- [#743](https://github.com/mohanraj00/nookku/issues/743) item 1: gate writes follow links.
- #743 item 2: [tap](../../reference/glossary.md#tap) writes follow a linked record file or a linked attachment folder.
- #743 item 3: the [relay mode](../../reference/glossary.md#relay-mode) check reads only the `mode` file.
- [#744](https://github.com/mohanraj00/nookku/issues/744) item 1: a pass proves nothing against a hostile entry.
- #744 item 2: a proof file has the trust of the process that wrote it.
- #744 item 3: in a Workspace, the entry gets the environment of the bridge.

The 6 items have one root cause: the entry and the collectors use one account. This record selects one optional mode that removes that cause. The trusted mode stays the default, with no change.

## What each option must do

All options use the same 2 trust domains:

- **Trusted:** the gate, the bridge, the tap, the backend, model API, MCP and Postgres proxies, the OTLP receiver and the seal.
- **Untrusted:** the entry, each other process that a test starts from the project (a stdio MCP server, a verifier entry), and each child of these processes.

Each option must give these 7 properties:

1. The untrusted domain cannot write the checkout, `.nookku/`, the tests folder, the gate folder, `$NOOKKU_HOME` or the [harness](../../reference/glossary.md#harness) state of the [tester](../../reference/glossary.md#tester).
2. Each test gets a new, empty scratch folder. The entry gets it as `HOME` and as `TMPDIR`. The working folder of the entry is the project folder, which the entry can read and cannot write (property 1).
3. At the end of a test, the bridge copies `app-state/` and the model session files from the scratch folder into the test folder. The copy refuses links and special files, as the seal does. The seal covers the copy, and the record marks these files as entry-supplied.
4. The entry gets only an explicit list of variables: the 2 variables of [SPEC.md section 6.1](../../../SPEC.md#61-environment-of-the-entry), the proxy variables of section 7, the variables that the config names, and the credentials of the test. It does not get the environment of the bridge.
5. At the end of each test, the trusted domain stops each process of the untrusted domain, and it continues only if the stop is proven. The proof has 2 parts: the trusted parent reads the exit status 0 of a kill command that sent SIGKILL to each process of the entry account, and then 2 process lists in sequence show no process of that account. If the proof does not come in the time limit, the gate run fails: the test gets the reason, no later test starts, and the aggregate verdict is never `pass`. Thus a hostile entry can block the gate. On a machine that stays in use, a person with root must then remove its processes. A process that stays alive cannot write the checkout, the evidence or a sealed record.

   Before each test, the mode refuses if the entry account has a process, a cron job, an `at` job or linger. It also refuses if a process can attach to a different process of its account (`ptrace_scope` 0), or if it cannot read this setting. Limit: a job that a running systemd user manager starts is not measured.
6. The gate reads a proof file only if the untrusted domain cannot write the file or a folder of its path. Else the proof check fails.
7. The result names the mode, so a reader can tell the 2 claims apart. #784 gives the field and its SPEC text.

The first version of the mode is for Linux only. On macOS, the kill command also stops itself, so its exit status cannot show that the kill was successful. An entry can also leave a `launchd` job that starts again after the stop. The mode refuses on macOS before it copies a file or starts the entry, and it gives the reason. The trusted mode on macOS does not change.

The claim of the mode: the [tap records](../../reference/glossary.md#tap-record), the proxy records, the [audit](../../reference/glossary.md#audit), the [findings](../../reference/glossary.md#findings) of these records and the verdict come only from bytes that the trusted domain wrote. A change of these bytes by the entry before the seal is not possible, and a change after the seal makes `nookku gate verify` fail.

The mode does not cover these items, with each option:

- The entry-supplied files: OTLP spans, model session files and `app-state/`. A check that reads them, for example a [trace](../../reference/glossary.md#trace) point, keeps the trust of the trusted mode.
- A call of the entry that does not go through a proxy. It is in no record, as today ([limits.md](../../limits.md)). Only option B can block it.
- A fault of the kernel, the container runtime or the sandbox.
- A denial of service, for example a full disk. Then a record write fails, and the test fails closed.

The [evidence rule](../../../SPEC.md#evidence-of-an-untrusted-entry) gives the source rules and the checks that the gate reports.
The entry starts its stdio MCP servers. The bridge writes the [wrapper rows](../../../SPEC.md#712-mcp-proxies), which are evidence from the entry.

## Option A: a second account

The owner of the machine makes one account for the entry, for example `nookku-entry`, one time. One sudo rule lets the gate account run commands as that account. The bridge starts each untrusted process with `sudo -n -u nookku-entry`, with a clean environment. At the end of a test, it stops each process of that account, and it continues only if the stop is proven (property 5). The setup also puts the account in `cron.deny` and `at.deny` and does not enable linger, so the account cannot use cron or `at`. The entry can enable its own linger, so the mode checks this before each test (property 5). One gate run at a time can use the account, and a lock file enforces this.

Only the entry account can read the scratch folder. At the end of a test, after each process of the entry account stopped, the bridge starts a trusted script as the entry account. The script reads the files of property 3 and sends them to the bridge over its stdout. The script gets `/dev/null` as its stdin, because a process of the entry account can open the stdin of such a script for write. The bridge checks each name, each size and the limits, and writes the files itself. If the script cannot read a file, or if a check fails, the test fails. The tap token stays in `current.json` with mode `0600`, so the entry cannot read it.

The trust claim comes from the user IDs of the operating system. The entry account cannot write a file of the gate account, cannot send a signal to its processes and cannot attach a debugger to them.

This option also gives one more control. The gate can refuse an answer key that the entry account can read. [limits.md](../../limits.md) recommends this control today, as a manual step.

Platforms:

- **Local Linux:** yes. Setup: `useradd` and one sudoers line, one time, with root.
- **Local macOS:** not in the first version. The kill command stops itself on macOS, so the stop is not proven, and a `launchd` job of the entry can start again (see property 5 and the macOS limit). The mode refuses on macOS. [#817](https://github.com/mohanraj00/nookku/issues/817) tracks macOS support.
- **CI:** yes on GitHub-hosted Linux runners, because they give sudo with no password. The job adds the setup steps. On a GitHub-hosted macOS runner the mode refuses. A self-hosted Linux runner needs the same setup by its owner.
- **Workspace pod with no root:** no. A process in such a pod cannot change its user ID. In a pod, the gate refuses the mode and gives the reason.

The checkout and each folder of its path must be readable by the entry account, and not writable by it. A folder in the home folder of a user can fail this. The gate checks it at the start and refuses with the path.

Cost:

- **Setup for the user:** on Linux, make the account, add one sudoers line, and put the account in `cron.deny` and `at.deny`; one time, with root.
- **Run time:** one sudo start for each untrusted process and one stop for each test. I did not measure it. #784 measures it.
- **Code:** one runner function that all places that start an untrusted process use (`stdio.py`, `bridge.py`, `mcp_proxy.py`, `verifier.py`), the scratch folder and its copy, the variable list, the checks of the account and the paths at the start, and the owner check of a proof file. No new dependency. This is the smallest option.

Items that it closes: the root cause of #743 items 1 to 3, because the entry cannot make a link or write a file in the folders of the gate. The code fixes of #743 stay useful for the trusted mode, and they stay in #743. It closes #744 item 1 for the records of the trusted domain, #744 item 2 with property 6, and #744 item 3 with property 4.

## Option B: a container or a sandbox of the operating system

The bridge starts each untrusted process in a container (Docker or Podman), or in a sandbox of the operating system (bubblewrap on Linux, `sandbox-exec` on macOS). The checkout is a read-only mount. The scratch folder is the only writable mount. The network can be limited to the proxies.

The trust claim is the claim of option A, plus one item: with the network limit, a call around the proxies is not possible. The claim depends on the container runtime or the sandbox.

Platforms:

- **Local Linux:** yes, with Docker or Podman. Bubblewrap needs user namespaces with no privileges, and some distributions limit them.
- **Local macOS:** only in part. A container runs in a Linux VM (Docker Desktop or Colima), so the entry runs on Linux and reaches the proxies of the host through the VM network. Apple marks `sandbox-exec` as deprecated.
- **CI:** yes on GitHub-hosted Linux runners, which have Docker. No on GitHub-hosted macOS runners, which do not have Docker.
- **Workspace pod with no root:** no. The pod has no container runtime, and a pod with no privileges usually cannot make a user namespace.

Cost:

- **Setup for the user:** an image with the runtime of the app and its harness, pinned by digest, and a container runtime.
- **Run time:** one container start for each test, and the pull or the build of the image. I did not measure it.
- **Code:** a runner for each backend, the mounts, the change of the proxy addresses for the container network, the image pin in the gate file, and a test matrix for each backend. This is the largest option on a local machine.

Items that it closes: the same items as option A.

## Option C: the collectors in a separate pod

The trusted domain leaves the machine or the container of the entry. The gate, the bridge, the tap and the proxies run in a separate container or pod, with a volume that the entry cannot mount. The entry runs in the Workspace container. The 2 sides share only the network and the scratch volume. A small runner in the entry container starts the entry on a request and carries its stdin and stdout over the network. The runner is in the untrusted domain, as the entry is. The tap records the bytes at the trusted side, so this changes no claim.

The trust claim is the claim of option A. The platform gives the boundary: separate containers with separate file systems.

Platforms:

- **Workspace pod with no root:** yes. It needs a Koodam change: a collector container or pod next to the Workspace, a volume that the Workspace container does not mount, and a network policy.
- **CI:** yes on Linux, with a service container.
- **Local:** only with a container runtime, thus with the limits of option B.

Cost:

- **Setup for the user:** a Workspace option in Koodam, or a service container in CI.
- **Run time:** one more network hop for each message. I did not measure it.
- **Code:** the runner and its protocol, the remote start and stop, the transfer of the records, and a new deploy form. It also needs a Koodam issue. This is the largest option.

Items that it closes: the same items as option A.

## Comparison

| | A: second account | B: container or sandbox | C: separate collector pod |
|---|---|---|---|
| Local Linux | yes | yes | with a container runtime |
| Local macOS | no (Linux only) | only in part | with a Linux VM |
| GitHub-hosted Linux runner | yes | yes | yes |
| GitHub-hosted macOS runner | no (Linux only) | no | no |
| Workspace pod with no root | no | no | yes, with a Koodam change |
| Setup for the user | 1 account, 1 sudo rule | 1 image, 1 runtime | 1 Koodam option or 1 CI service |
| Code | smallest | large | largest |
| Blocks calls around the proxies | no | yes, with the network limit | no |

## Recommendation

I recommend option A, for these reasons:

1. It has the smallest code and no new dependency.
2. The boundary is the user ID of the operating system, which is a well-known control.
3. It runs on local Linux and on a GitHub-hosted Linux runner with no container runtime and no new service. The first version is Linux only ([#817](https://github.com/mohanraj00/nookku/issues/817) tracks macOS).
4. It closes the same 6 items as the other options.

A Workspace pod with no root does not get the mode in the first version. The gate refuses the mode there and gives the reason. The runner function is the one place that starts an untrusted process. Thus option C can come later for a Workspace, with the same claim, if a user needs it.

## What the owner decided

The owner accepted this record on 2026-12-02, with option A. Option C is the planned later step for a Workspace pod with no root.

## Amendment of 2026-12-06

The owner accepted 2 changes on 2026-12-06, with the words "Accept both changes". The text above has the changes. The claim of the mode does not change.

1. **The working folder of the entry is the project folder, with read access only.** Before, it was the scratch folder. The scratch folder stays for `HOME` and `TMPDIR`. Reason: the entry runs in the project folder today, so a command such as `python3 agent.py` has a relative path. Nookku also finds the Codex sessions of a test by a working folder in the project. With the scratch folder, such a command does not start, and Nookku does not find these sessions. Property 1 already stops each write to the project folder.
2. **A trusted script sends the files of the entry to the bridge.** Before, the gate account read the scratch folder through a shared group. Reasons:
   - A process that runs does not get a new group, so a shell or a CI runner that started before the setup cannot read the folder.
   - A harness can write a session file that only its owner can read. A group does not help there.
   - The gate account opens no path that the entry made.
   - The setup stays at 1 account and 1 sudo rule, and option C can use the same stream with no shared volume for these files.

   The content of the files is entry-supplied in the 2 forms, so the trust does not change.

## Amendment of 2026-12-07

The owner accepted 2 changes on 2026-12-07 (UTC), with the words "Accept both parts". The text above has the changes. The claim of the mode does not change.

1. **Property 5 now states the proof of a stop and the refusals before a test.** Before, it said only that the trusted domain stops each process. The measurements on the hosted runners showed that a process of the entry account can prevent the stop, and that a process list alone is not a proof: a chain of forks gave an empty list while it ran. The proof is the exit status 0 of the kill command that the trusted parent reads, and 2 empty process lists in sequence. If the stop is not proven, the gate fails and starts no later test, so the aggregate verdict of that run is never `pass`. The mode also refuses before each test if the account has a process, a cron job, an `at` job or linger, or if a process can attach to another process of its account (`ptrace_scope` 0). The entry can enable its own linger, so this check is before each test.
2. **The first version of the mode is for Linux only.** On macOS, the kill command stops itself, so its exit status is not a proof, and a `launchd` job of the entry starts again after the stop (a job came back 1.2 seconds after the stop). The mode refuses on macOS. [#817](https://github.com/mohanraj00/nookku/issues/817) tracks macOS support as a later step.

The mode refuses an account with a range in `/etc/subuid` or `/etc/subgid` because the range can let it run a process under another ID that the stop check does not find.

Each trusted script that runs as the entry account gets `/dev/null` as its stdin, because a process of the entry account can open the stdin of such a script for write.

The measurements are on the hosted runners: [run 2](https://github.com/mohanraj00/nookku/actions/runs/47716623557), [run 3](https://github.com/mohanraj00/nookku/actions/runs/47717665539) and [run 4](https://github.com/mohanraj00/nookku/actions/runs/47721802636). The text of the first amendment stays.

## Consequences

- #784 gives the name of the mode, the field of the result, the SPEC claim of each mode and the tests. The tests show that the entry cannot change a record, the gate folder, `current.json` or a proof file in this mode.
- Option C is the planned later step for a Workspace pod with no root, in [#788](https://github.com/mohanraj00/nookku/issues/788). It uses the same runner function as #784.
- The trusted mode stays the default, with its current claim.
