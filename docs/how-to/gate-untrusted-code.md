# Gate code that you do not trust

Release: nookku 1.3.0. New in 1.2.0: the option `--entry-account`. New in 1.3.0: the option `--entry-pod`.

By default, a [gate run](gate-a-release.md) trusts the tested code. The [entry](../reference/glossary.md#entry) runs with the account of the gate, so it can change a record before the [seal](../reference/glossary.md#seal). This page shows the untrusted entry mode: on Linux, the gate runs the entry as a second account that cannot write the records. [ADR 0003](../contributing/adr/0003-untrusted-gate-mode.md) gives the reasons for this design.

If the gate runs in a Workspace pod with no root, it cannot use a second account. Then [run the entry in its own pod](#run-the-entry-in-its-own-pod). Each other section of this page is for the second account, if it does not name the pod.

The example is [examples/toy-shop-docs/](../../examples/toy-shop-docs/), a toy shop agent with an answer key. The CI job `entry-account` of Nookku ([ci.yml](../../.github/workflows/ci.yml)) makes the account on `ubuntu-24.04` and `ubuntu-latest`, and runs the [tests of the mode](../../tests/test_gate_untrusted_linux.py) with it.

## What the mode claims

- The [tap records](../reference/glossary.md#tap-record), the proxy records, the [findings](../reference/glossary.md#findings) and the verdict are files that the gate account writes. The entry cannot write them before or after the seal.
- The entry cannot write the checkout, the gate file, the scripts, `.nookku/` or the folder of the seal copies. It also cannot write the Python and the packages of the gate.
- The entry cannot read `.nookku/`, the tests folder or a named answer key.
- Each test starts only after the gate proves that each process of the account stopped. If the proof fails, the gate run fails.
- The result names the mode, so `nookku gate verify` can require it.

## What the mode does not claim

- **Data from the entry stays data from the entry.** Model session files, OpenTelemetry spans and stdio MCP rows come from processes of the entry account. The gate lists each limited check that depends on such data in `entry_supplied` ([the evidence rule](../../SPEC.md#evidence-of-an-untrusted-entry)).
- **The entry is not in a sandbox.** It can use the network, and it can read each file that all accounts can read. A call that does not go through a proxy is in no record.
- **The mode does not check the gate file.** Review each change of the gate file, a script, the app spec or the workflow in the tested commit. A [release file](gate-a-release.md#bind-the-gate-results-of-a-release) pins the SHA-256 of each gate file.
- **The mode protects only the gate run.** Tested code that another step runs with the gate account can change the records. An install, a build or a unit test of the app is such a step. Put it in another job.

## What you need

- Linux with systemd. On macOS the gate refuses the mode and starts no test ([#817](https://github.com/mohanraj00/nookku/issues/817)).
- Root access for the setup, with `sudo`. A GitHub-hosted Linux runner has it. The gate itself runs with your usual account, the gate account.
- `/usr/bin/python3`, `/usr/bin/sudo`, `/usr/bin/crontab`, `/usr/bin/atq` and `/usr/bin/loginctl`. The gate uses these paths.
- A host that lets `sudo` change the account. A container with `no_new_privs` does not, and the gate refuses the mode there.
- A new account that only the entry uses. One gate run at a time can use it.

## Prepare the host

The commands use the account name `nookku-entry`. Do steps 1 to 4 one time for each host, with the gate account. On a GitHub-hosted runner, do them in each job, because each job gets a new machine.

### 1. Install cron, at and acl

```bash
sudo apt-get update -qq && sudo apt-get install -y -qq acl at cron
```

Reason: before each test, the gate asks `crontab` and `atq` if the account has a job. If a command is missing, the gate cannot know the answer, and it refuses. The package `acl` has the command `setfacl`, which gives a right to one account only.

### 2. Make a new system account

```bash
sudo useradd --system --no-create-home --shell /usr/sbin/nologin nookku-entry
```

- Use `--system`. On `ubuntu-24.04` and `ubuntu-latest`, a normal `useradd` also gave the account a range of subordinate IDs in `/etc/subuid` and `/etc/subgid` (the job `entry-account`: [log 1](https://github.com/mohanraj00/nookku/actions/runs/48153189700/job/147785611658), [log 2](https://github.com/mohanraj00/nookku/actions/runs/48153189700/job/147785612049)). With such a range, the account can possibly run a process under another ID, and the stop check does not find that process. Thus the gate refuses an account with a range.
- Use a new account, not an old one. The next step stops only new cron and `at` jobs. A job that existed before can still run. The gate does not see it, because `crontab` and `atq` do not list the jobs of a denied account.
- Give the account no more rights: no group such as `docker`, and no sudo rule of its own. The gate refuses an account that can use `sudo` or write the Docker socket.

### 3. Deny cron and at

```bash
echo nookku-entry | sudo tee -a /etc/cron.deny /etc/at.deny
```

Reason: a job of cron or `at` can start a process after the gate proved the stop.

If `/etc/cron.allow` or `/etc/at.allow` exists, the system uses that file and not the deny file. Make sure that the account is not in it:

```bash
grep -sx nookku-entry /etc/cron.allow /etc/at.allow
```

The command must print nothing. Also, do not enable linger for the account. With linger, systemd can run processes of an account that is not logged in.

### 4. Add the sudo rule

```bash
rule="$(mktemp)"
echo "$(id -un) ALL=(nookku-entry) NOPASSWD: /usr/bin/python3" > "$rule"
if sudo --version | grep -q '^Sudo version'; then
  echo "Defaults:nookku-entry listpw=never" >> "$rule"
fi
sudo visudo -cf "$rule"
sudo install -m 0440 -o root -g root "$rule" /etc/sudoers.d/nookku-entry
```

- The first line lets the gate account run `/usr/bin/python3` as the entry account, with no password. The gate starts the entry, the checks and the stop with this one command. The rule gives no root access.
- The second line is only for the sudo of sudo.ws, for example on `ubuntu-24.04`. The gate asks sudo for the rights of the entry account. Without the line, this sudo asks for a password first, so the gate cannot read the rights, and it refuses. The line lets the entry account list its own rules. It gives the account no other right. sudo-rs does not need the line. The job `entry-account` ([ci.yml](../../.github/workflows/ci.yml)) adds it only for the sudo of sudo.ws. On `ubuntu-latest`, the job had sudo-rs 0.2.13 and no such line, and the tests of the mode passed ([log](https://github.com/mohanraj00/nookku/actions/runs/48153189700/job/147785612049)).
- `visudo -cf` checks the file before the install. A sudoers file with an error can block `sudo`.

### 5. Check ptrace_scope

```bash
cat /proc/sys/kernel/yama/ptrace_scope
```

The value must be `1`, `2` or `3`. With `0`, a process can attach to another process of its account, so the entry can attack the command that stops it. Then the gate refuses. If the value is `0` or the file does not exist, ask the administrator of the host to set `kernel.yama.ptrace_scope` to `1`.

## Set the file rights

Do these steps in each new checkout, after `nookku init` and `nookku register` and before the gate run. Run them in the project folder.

1. Let the entry account pass through your home folder, if the checkout is in it:

   ```bash
   setfacl -m u:nookku-entry:x "$HOME"
   ```

   The entry must read the checkout. The command gives the right only to the entry account. Do not use `chmod o+x` here: it gives the right to each account of the host. With this right, the entry account cannot list your home folder, but it can read a file there that all accounts can read. Keep each secret in a file that only you can read.

2. Remove the write access to the Python of the gate:

   ```bash
   base="$("$(uv tool dir)/nookku/bin/python" -I -c 'import sys; print(sys.base_prefix)')"
   case "$base" in /usr) ;; *) sudo chmod -R go-w "$base" ;; esac
   ```

   Reason: an account that can change this Python can run its code as the gate. The gate also checks each folder above a path. Thus a Python below a folder that all accounts can write does not work, also after this command. On the hosted Linux runner that I measured, the Python of `actions/setup-python` was in such a place: all accounts could write `/opt` ([run 1](https://github.com/mohanraj00/nookku/actions/runs/47715172680)). Use the Python that `uv` selects.

3. Remove the write access to the packages of the gate and to the checkout:

   ```bash
   chmod -R go-w "$(uv tool dir)" .
   ```

   Reason: `uv` makes its `.lock` files with write access for all accounts, for example `.venv/.lock` in a project. The gate refuses one such file in the checkout. If you run `uv` in the checkout again, do this step again.

4. Make the state folder, the Git folder and the answer key private:

   ```bash
   chmod go-rwx .nookku .git keys/sources.json
   ```

   - `.nookku/` holds the config, the tests folder and the gate results. If you use `--tests-dir` or `NOOKKU_TESTS_DIR`, also make that folder private.
   - An answer key is a file that the [app spec](../reference/app-spec.md#answer-key) names, or a path in the policy key [`answer_keys`](../reference/config.md#nookkupolicyjson). Name each one in this command.
   - With a named answer key, `.git` must be private too, because a commit or the index can hold a copy of the key. With no answer key, the entry can read `.git`, but it must not write it.
   - Use a clone with its own objects. With a named key, the gate refuses a clone that borrows objects, for example from `git clone --shared`.

5. Make the folder of the seal copies private:

   ```bash
   home="${NOOKKU_HOME:-$HOME/.nookku}"
   mkdir -p "$home" && chmod go-rwx "$home"
   ```

   If you do not set `NOOKKU_HOME`, the folder is `~/.nookku`. The commands work for the two cases.

## Give the entry its variables

The entry does not get the environment of the gate. It gets the variables of the test and the proxies, and `HOME`, `TMPDIR` and `NOOKKU_TEST_DIR`, which name a new, empty scratch folder. Name each other variable in the config key [`entry_env`](../reference/config.md#test-keys), for example with `nookku init plugin --entry "python3 agent.py" --entry-env SHOP_REGION`. Do not name a variable with a secret that the tested code must not have.

The entry also gets no `PATH`, unless `entry_env` names it. Without it, a command with no slash, such as `python3`, comes from the default folders of the system. The entry runs in the project folder and cannot write there. Your app must write its files to `NOOKKU_TEST_DIR` or `TMPDIR`.

## Use a local service

If the app calls a service on the same host, the gate checks who listens at its address before and after each test. The address must have exactly one possible listening socket, the socket must not belong to the entry account, and it must stay the same. Else the gate cannot show that the answers came from outside the entry. Then each limited check that needs this service is in `entry_supplied`.

- With Docker, publish the port on one address, for example `127.0.0.1:5432:5432`. The short form `5432:5432` can listen on all IPv4 addresses and on all IPv6 addresses. These are 2 possible sockets for one address.
- Give `127.0.0.1` and not `localhost` in the address of the service. `localhost` can also name `::1`, and the gate must connect to each address of the name.
- Start the service before the gate run, and do not restart it during the run.

## Run the gate

Set `"entry_trust": "untrusted"` in the gate file. Then a run without the account starts no test. This is `gate.json` of the example:

```json
{"v": 1, "entry_trust": "untrusted", "tests": [{"name": "sources", "script": "script.jsonl"}]}
```

Run the gate with the name of the account:

```bash
nookku gate run gate.json --subject "sha256:ab12cd34" --entry-account nookku-entry
```

Start the gate with the `nookku` command. Do not use `python -m nookku` in the checkout: `-m` puts the checkout on the import path of the gate, so a file of the tested code can run as the gate. For the same reason, do not put the checkout in `PYTHONPATH`. Do not use `uv run nookku` in the checkout, because `uv run` can build and install the project.

## Verify the result

```bash
nookku gate verify <gate id> --entry-trust untrusted --no-entry-supplied
```

- `--entry-trust untrusted` refuses a result of the default mode. Without this option, the command also accepts such a result.
- A result names its runner in `entry_trust.runner`. This guide gives the runner `account`. `--entry-trust untrusted` also accepts a result with the runner `pod` ([SPEC.md section 7.15](../../SPEC.md#the-pod-runner)). To require one runner, compare `entry_trust.runner` in the output of `nookku gate verify --json`.
- `--no-entry-supplied` refuses a result with a limited check that depends on data from the entry. The output names each test and its checks. The 3 limits of the example read only the [tap](../reference/glossary.md#tap) and the answer key, so they are never in the list. With the config key [`citation_evidence`](../reference/config.md#test-keys) `app`, a tool span of the app resolves a locator of `citation_not_read`. A span comes from the entry, so the list then names `citation_not_read` for each test that has a locator with no trusted result, and this flag refuses the result.
- If you must limit a check such as `tool_error`, its name is always in the list. Then omit `--no-entry-supplied`, and read the list as "the entry gave this data". `nookku gate release` refuses a gate result with such a list.

The exit code is 0 only for a result that can be used and has the verdict `pass` ([the exit codes](../reference/commands/gate.md)).

## A complete CI job

Put this file in `.github/workflows/agent-gate.yml` in the repo of your app. Change the entry, the app spec, the gate file and the answer key to the ones of your app.

```yaml
name: agent-gate

on:
  pull_request:

permissions:
  contents: read

jobs:
  gate:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          # The entry can read the checkout. Keep no token in it.
          persist-credentials: false
      - uses: astral-sh/setup-uv@1db35dd8eee11c5894872e0b383ae6c406cf738d # v10.4.0
      - name: Install Nookku
        run: uv tool install --python 3.12 nookku
      - name: Install cron, at and acl
        run: sudo apt-get update -qq && sudo apt-get install -y -qq acl at cron
      - name: Make the entry account
        run: |
          sudo useradd --system --no-create-home --shell /usr/sbin/nologin nookku-entry
          echo nookku-entry | sudo tee -a /etc/cron.deny /etc/at.deny
          for file in /etc/cron.allow /etc/at.allow; do
            if grep -sqx nookku-entry "$file"; then echo "The account is in $file"; exit 1; fi
          done
          echo "$(id -un) ALL=(nookku-entry) NOPASSWD: /usr/bin/python3" > "$RUNNER_TEMP/rule"
          if sudo --version | grep -q '^Sudo version'; then
            echo "Defaults:nookku-entry listpw=never" >> "$RUNNER_TEMP/rule"
          fi
          sudo visudo -cf "$RUNNER_TEMP/rule"
          sudo install -m 0440 -o root -g root "$RUNNER_TEMP/rule" /etc/sudoers.d/nookku-entry
      - name: Write the config
        run: nookku init plugin --entry "python3 agent.py" --spec APP_SPEC.md
      - name: Register the egress answer
        # The example agent calls no service. Give the services of your agent here.
        run: |
          echo '{"model_apis": [], "backends": [], "mcp_servers": [], "databases": [], "other": []}' \
            | nookku register
      - name: Set the file rights
        run: |
          setfacl -m u:nookku-entry:x "$HOME"
          base="$("$(uv tool dir)/nookku/bin/python" -I -c 'import sys; print(sys.base_prefix)')"
          case "$base" in /usr) ;; *) sudo chmod -R go-w "$base" ;; esac
          chmod -R go-w "$(uv tool dir)" .
          chmod go-rwx .nookku .git keys/sources.json
          mkdir -m 700 "$RUNNER_TEMP/nookku-home"
          echo "NOOKKU_HOME=$RUNNER_TEMP/nookku-home" >> "$GITHUB_ENV"
      - name: Run the gate
        run: nookku gate run gate.json --subject "git:$GITHUB_SHA" --entry-account nookku-entry
      - name: Require the untrusted mode
        # The checkout is new and the run passed, so the newest gate folder is the one of this run.
        run: nookku gate verify --entry-trust untrusted --no-entry-supplied
      - name: Keep the records
        if: always()
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
        with:
          name: nookku-gate
          path: |
            .nookku/gates/
            .nookku/tests/
            ${{ runner.temp }}/nookku-home/seals/
          include-hidden-files: true
```

The job has no step that runs the tested code with the gate account. Keep it so. If your app needs packages, put them in a folder that the entry account can read and cannot write. The install must run no code of the tested commit.

## Run the entry in its own pod

The option `--entry-pod` is the pod form of the mode. It is new in 1.3.0. Its proof ran in a kind cluster ([results.md](../results.md#an-untrusted-gate-entry-in-its-own-pod)). The gate, the [bridge](../reference/glossary.md#bridge), the [tap](../reference/glossary.md#tap) and the proxies run in the Workspace pod, with no root and no right on the cluster API. The entry of each test runs in a new pod. A small service, the [pod starter](../reference/commands/pod-starter.md), makes and deletes that pod. [SPEC.md section 7.15](../../SPEC.md#a-run-with-the-pod-runner) gives each rule.

### Deploy the pod starter

You need a cluster that enforces network policies, and a person who can make namespaces, a role and network policies in it. You also need 2 images, each with its sha256 digest:

- **The image of the entry pods.** It has the programs that your app needs, and `python3` with the standard library and the module `ctypes`. It does not need Nookku. The gate sends the project folder to each entry pod.
- **The image of the pod starter.** It has Nookku. The example file also uses it as the trusted image (`--trusted-image`), for the probe pod and for the init container of each entry pod. Use an image that you trust and that has no tested code, because its `python3` gives the result of the probe and waits for the network policy.

Do these steps:

1. Copy [`examples/pod-starter/pod-starter.yaml`](../../examples/pod-starter/pod-starter.yaml).
2. Replace the marked places:

   | Place | Value |
   |---|---|
   | `registry.example/nookku@sha256:...`, 2 times | The image of the pod starter. The second place is the trusted image. |
   | `registry.example/toy-shop-entry@sha256:...` | The image of the entry pods. |
   | `toy-shop-workspace`, in 2 network policies | The namespace of the Workspace pod and its label `app.kubernetes.io/name`. |
   | `192.0.2.1/32` and the port `6443` below it | The address and the port of the cluster API. `kubectl get endpointslices -n default` shows them. |

3. Apply the file: `kubectl apply -f pod-starter.yaml`.
4. Make the token, and put it in a Secret of the 2 namespaces. Use the namespace of your Workspace in place of `toy-shop-workspace`:

   ```bash
   token="$(mktemp)"
   openssl rand -hex 32 > "$token"
   for space in nookku-pod-starter toy-shop-workspace; do
     kubectl create secret generic nookku-pod-starter-token -n "$space" --from-file=token="$token"
   done
   rm "$token"
   ```

   The token gives the right to make an entry pod. Give it only to the Workspace pod and to the pod starter.
5. Mount the Secret in the Workspace pod, for example at `/var/run/nookku`.

### Set the variables of the Workspace

| Variable | Value |
|---|---|
| `NOOKKU_POD_STARTER` | The URL of the pod starter. For the example file, it is `http://nookku-pod-starter.nookku-pod-starter.svc:8080`. |
| `NOOKKU_POD_STARTER_TOKEN_FILE` | The path of the file with the token, for example `/var/run/nookku/token`. |
| `NOOKKU_POD_ADDRESS` | The IPv4 address of the Workspace pod. Set it only if the default is not correct. The default is the local address of a connection to the pod starter. |

The entry pod gets only the variables of the test and of `entry_env`, as the second account does. Without `PATH` in that list, a command with no slash comes from `/bin` or `/usr/bin` of the image. Some images have `python3` in another folder, for example `/usr/local/bin`. Thus give the full path of the command in the image: `nookku init plugin --entry "/usr/local/bin/python3 agent.py"`.

### Run the gate in the Workspace

```bash
nookku gate run gate.json --subject "sha256:ab12cd34" --entry-pod
nookku gate verify <gate id> --entry-trust untrusted --no-entry-supplied
```

The gate needs no second account, no sudo rule and no file rights for the entry, because the entry has no file system of the Workspace. The copy of the project for the entry pod has no `.nookku/`, no `.git`, no tests folder and no named answer key.

Before the first test, the gate makes a probe pod with no entry label. The probe tries to connect to the bridge and to the cluster API for [30 seconds](../../src/nookku/pod_entry.py). If a connection is successful in the last [10 seconds](../../src/nookku/pod_entry.py), the gate refuses the run.

A cluster can enforce a network policy late for a new pod. Thus the init container of each entry pod waits until the pod cannot connect to the cluster API for [3 seconds](../../src/nookku/pod_entry.py). The entry starts only after this wait, so each test takes at least 3 seconds more.

### What the result shows

- `entry_trust` of the result is `{"mode": "untrusted", "runner": "pod"}`. `--entry-trust untrusted` accepts the 2 runners, so compare `entry_trust.runner` if you must have the pod.
- `manifest.json` of each test has `"entry_stopped": true` only after the proof of the stop. `entry_pod` gives the UID of the pod, the image with its digest and the container ID.
- `bridge.log` of each test gives the number of connections that each proxy refused, because they did not come from the entry pod. If a number is not 0, the test fails.
- Each row of a backend, model API, MCP or Postgres proxy is data from the entry for the evidence rule, because the gate does not observe the targets of the proxies in this form. Thus a limit such as `backend_error` is always in `entry_supplied`, and `--no-entry-supplied` refuses the result.

### If a run with the pod refuses

A refusal before the first test starts with `nookku: no test started:` and exits with 2, as for the second account.

| Text | What to do |
|---|---|
| `the pod runner needs a pod starter`, or `needs the token of the pod starter` | Set the variable that the text names. |
| `cannot connect to the pod starter of NOOKKU_POD_STARTER` | Examine the URL, the pod of the pod starter and the policy `workspace-to-pod-starter`. The labels of the Workspace pod and of its namespace must be the labels of the policy. |
| `the pod starter gave the status 401` | The Workspace and the pod starter have different tokens. The pod starter reads its token at its start, so start it again after a change. |
| `the pod starter gave the status 502` | The cluster API refused the call or did not answer. Examine the address in the policy `pod-starter-to-cluster-api`, the role and the Pod Security level of the namespace. |
| `the pod runner needs an IPv4 address of the Workspace pod` | Set `NOOKKU_POD_ADDRESS` to the address of the Workspace pod. |
| `a pod with no entry label connected to the bridge` | The cluster does not enforce the policy `default-deny` of the entry namespace. Apply the policies, or use a network that enforces them. |
| `a pod with no entry label connected to the cluster API` | A policy limits the connections to the Workspace, but no policy limits the entry namespace. Apply the policies of the file. |
| `the pod runner cannot run the stdio MCP server <name>` | Use the second account for this project, or an HTTP MCP server. |
| `the entry pod is not the pod of the request: <reason>` | An admission step of the cluster changes the pod. The reason names the first difference. Remove that step for the entry namespace. |
| `the network policy was not active for the entry pod in the time limit` | The pod connected to the cluster API until the end of the wait of [30 seconds](../../src/nookku/pod_entry.py), so the entry did not start. Make sure that the policy `default-deny` stays in the entry namespace during the run. If the cluster API runs on the node of the entry pods, a policy does not reliably stop this connection: run the entry pods on another node. |
| `the init container did not end with the exit code 0` | The runner could not connect to the bridge in [30 seconds](../../src/nookku/pod_entry.py), or it could not write the project copy. Examine the policy `entry-to-workspace` and the storage limit of the pod starter. |
| `the runner did not connect with the role project` (or `entry`) | Examine the events of the entry namespace. Two possible causes: the node cannot pull the image, or the image has no `python3`. |
| `the stop of the entry pod is not proven: <reason>` | The gate cannot show that each process of the entry stopped. The verdict is not `pass`. Examine the node, then run the gate again. |
| `a connection did not come from an address of the entry pod` | Another pod connected to a proxy of the Workspace during the test. Add a policy that permits connections to the Workspace only from the pods that need them and from the entry namespace. |

### Limits of the pod form

- **The entry can connect to each port of the Workspace pod.** The ports of the proxies change for each test, so the policy permits each port. Do not run another service in the Workspace pod that trusts its network, for example an SSH server with a password.
- **The connections between the pods have no encryption.** They carry the token of the Workspace, the project copy, the variables of the entry and the calls of the app. The network of the platform must prevent that another party reads or changes them.
- **The wait for the network policy checks 1 address, the cluster API.** Nookku does not detect a policy that is late only for another address. A cluster API that gives no answer also looks like an active policy.
- **Nookku does not detect a policy that a person removes or changes during a run.** An entry that runs can then connect to other addresses.
- **A policy does not reliably stop a connection of a pod to its own node.** Examples are the kubelet, a service in the host network, a DNS cache of the node and the metadata address of a cloud. Nookku does not detect this.
- **No stdio MCP server.** The gate refuses a project with such a server in its egress answer.
- **The gate trusts the image of `--trusted-image`.** If that image has tested code, the code can give a false result of the probe and can end the wait for the network policy early.
- **The platform is trusted.** The claim depends on the cluster API, the kubelet, the container runtime, the kernel of the node, the pod starter and each person with rights on the entry namespace.

## If the gate refuses

This section is for the second account. For `--entry-pod`, see [If a run with the pod refuses](#if-a-run-with-the-pod-refuses).

Before the first test, a refusal starts with `nookku: no test started:`, makes no gate folder and exits with 2. The gate checks the account again before each test. A refusal there, or a failed stop or copy, fails that test, starts no later test and exits with 1.

### The account and the host

| Text | What to do |
|---|---|
| `the gate file requires --entry-account or --entry-pod` | Add `--entry-account nookku-entry` to the command. |
| `the second-account runner needs Linux. Use a Linux host` | Run the gate on Linux. |
| `the entry account does not exist. Create it on the Linux host` | Do [step 2](#2-make-a-new-system-account), or correct the name. |
| `use an entry account other than root or the gate account` | Give the name of the new account. |
| `another run holds the entry account lock` | Wait for the end of the other gate run. |
| `cannot lock the entry account. Check the gate home folder` | Make sure that `~/.nookku` is a folder of the gate account, and that no other account can write it. |
| `cannot use the entry account. Set a readable, nonzero ptrace_scope` | See [step 5](#5-check-ptrace_scope). |
| `the entry account needs sudo. Use a Linux host that permits sudo` | Install `sudo`. If the gate runs in a container with `no_new_privs`, run it on a host or a VM. |
| `the entry account has a range in /etc/subuid.` (or `/etc/subgid`) | Make a new account with `--system`. |
| `cannot check the subordinate IDs in /etc/nsswitch.conf.` | The host reads the ranges from another source. Set `subid` to `files`, or use another host. |
| `the entry account has live process IDs [...]. Stop them first` | Stop these processes with root. Use the account only for the gate. |
| `the entry account is not stopped. Remaining process IDs: [].` | With an empty list, the sudo rule is missing or wrong. Do [step 4](#4-add-the-sudo-rule). |
| `the entry account is not stopped. Remaining process IDs: [...].` | A process prevented the stop. Stop the processes with root, or discard the machine. |

### The jobs and the rights of the account

| Text | What to do |
|---|---|
| `the entry account has a cron job. Remove the job`, or `has an at job` | Make a new account. Deny cron and `at` before its first use. |
| `the entry account has linger enabled. Disable linger` | Run `loginctl disable-linger nookku-entry` with root. An entry can enable linger for its own account, so also examine the tested code. |
| `cannot check cron jobs. Check crontab access`, or `cannot check at jobs. Check atq access` | Do [step 1](#1-install-cron-at-and-acl). |
| `cannot check linger. Check loginctl access` | Use a host with systemd and its login manager. |
| `the entry account can use sudo. Remove its sudo rights` | Remove each sudo rule of the entry account, also a rule of its groups. |
| `cannot check the sudo rights of the entry account.` | Add the line `Defaults:nookku-entry listpw=never` of [step 4](#4-add-the-sudo-rule). |
| `the entry account can write the Docker socket. Remove its access` | Remove the account from the group of the socket. |
| `cannot check access to the Docker socket. Check the socket path` | Examine `/var/run/docker.sock`. |

### The files

| Text | What to do |
|---|---|
| `the entry account cannot read '<path>'. Give it read access` | Give read access to the project folder. For each folder above it that the account cannot pass, run `setfacl -m u:nookku-entry:x <folder>`. |
| `the entry account can write '<path>'. Remove that access` | Run `chmod go-w` on the path that the text names. It can be a folder above the file. |
| `the entry account can read '<path>'. Remove that access` | Run `chmod go-rwx` on the path. |
| `the Git folder <path> borrows objects from another folder` | Make a clone with its own objects. |
| `cannot check the Git paths without the git command` | Install `git`. |
| `invalid Git pointer <path>`, `Git cannot use the metadata at <path>` or `Git gave no clear core.hooksPath` | Make a new clone. |
| `the variable <name> of entry_env is not set` | Set the variable in the step of the gate run, or remove it from `entry_env`. |
| `the replay has no player for the stdio MCP server <name>` | Run this test live. The mode has no recorded replay of a stdio server. |
| `cannot clear scratch record '<path>'. Check it as the gate account` | Read the record. It names one path in `/tmp`. With root, remove the item at that path and do not follow a link. Then run the gate again. |

### The test and the verify

| Text | What to do |
|---|---|
| `the entry did not start` | Read the lines of `app.log` in the output. Two possible causes: the command is not in the default folders, or the entry tries to write the project folder. |
| `invalid entry file stream. Check the scratch files and copy limits` | Let the app write only regular files in `app-state/`, with no links. The copy takes [64 MiB for each file, 512 MiB in total and 10,000 files](../../src/nookku/entry_probe.py) at most. |
| `The result does not record the required entry mode untrusted.` | The gate ran in the default mode. Run it again with `--entry-account`. |
| `Test <name>: entry-supplied checks: <checks>.` | See [Verify the result](#verify-the-result). For a local service, see [Use a local service](#use-a-local-service). |
| `--no-entry-supplied requires --entry-trust untrusted.` | Give the 2 options together. |

If the text is not in these tables, it names the part that gave no clear answer. The gate does not continue without a clear answer.

## Limits

- **Files outside the scratch folder stay.** The gate removes the scratch folder of each test. It does not remove a file that the entry writes to `/tmp`, `/dev/shm` or another folder that all accounts can write. Thus a test can leave data there for a later test.
- **A systemd user manager is not measured.** The gate checks cron, `at` and linger. I did not measure a job that a running systemd user manager of the account starts.
- **A hostile entry can block the gate.** It can prevent the stop, enable linger, or put a link in place of its scratch folder. Then this run or the next run refuses, and a person with root must clean the host. The entry gets no pass from this. A machine that you discard after each job does not have this problem.
- **The entry can read the questions.** The scripts, the gate file and the app spec are in the checkout. The gate protects them only from a write.
- **The gate does not find each copy of an answer key.** It checks the named key and the Git folder of the checkout. It does not find a copy in another checkout, or on a Git server that the entry can read.
- **Linux only, and root for the setup.** [#817](https://github.com/mohanraj00/nookku/issues/817) tracks macOS. In a Workspace pod with no root, [run the entry in its own pod](#run-the-entry-in-its-own-pod) ([#788](https://github.com/mohanraj00/nookku/issues/788)).
- **The kernel and sudo are trusted.** The mode depends on the accounts of the operating system. A fault there is outside its claim.
