# `nookku pod-starter`

Release: nookku 1.3.0. New in 1.3.0: the command `nookku pod-starter`.

```text
nookku pod-starter --namespace NAME --image IMAGE --trusted-image IMAGE --token-file FILE [--listen HOST:PORT] [--cpu QUANTITY] [--memory QUANTITY] [--storage QUANTITY] [--user ID] [--deadline SECONDS] [--api URL] [--api-token-file FILE] [--api-ca-file FILE]
```

Run the pod starter: the service that makes the [entry](../glossary.md#entry) pods of `nookku gate run --entry-pod` ([SPEC.md section 7.15](../../../SPEC.md#a-run-with-the-pod-runner)). The pod starter runs in its own pod. It is the only part with rights on the cluster API: create, read and delete of a pod in 1 namespace. It makes each pod from its own template, and it reads and deletes only a pod that it made. The deploy file [`examples/pod-starter/pod-starter.yaml`](../../../examples/pod-starter/pod-starter.yaml) gives the namespaces, the role, the network policies and the service.

`scripts/proof_entry_pod.py` ran this command in a kind cluster ([results.md](../../results.md#an-untrusted-gate-entry-in-its-own-pod)). The connection of the [bridge](../glossary.md#bridge) to the pod starter has no encryption. A network policy must permit a connection to the pod starter only from the Workspace pod.

| Flag | Default | Meaning |
|---|---|---|
| `--namespace NAME` | required | The namespace of the entry pods. The pod starter makes no call for another namespace. |
| `--image IMAGE` | required | The image of the entry, with its sha256 digest, for example `registry.example/toy-shop-entry@sha256:<digest>`. The image needs `python3`. |
| `--trusted-image IMAGE` | required | The image of the init container of each entry pod and of the probe pod, with its sha256 digest. Give an image that you trust, for example the image of the pod starter: its `python3` waits for the network policy and gives the result of the probe. The image needs `python3`. Do not give the image of the entry. |
| `--token-file FILE` | required | The file with the token of the Workspace. The token has 32 characters or more. Each request needs it. |
| `--listen HOST:PORT` | `0.0.0.0:8080` | The address of the service. |
| `--cpu QUANTITY` | `1` | The CPU limit and request of each container: a number of cores, or millicores such as `500m`. |
| `--memory QUANTITY` | `1Gi` | The memory limit and request of each container, with `Mi` or `Gi`. |
| `--storage QUANTITY` | `1Gi` | The storage limit of each container and the size limit of each volume, with `Mi` or `Gi`. |
| `--user ID` | `65534` | The user ID and the group ID of the pod. The ID 0 is not valid. |
| `--deadline SECONDS` | `3600` | The most deadline of a pod that a request can give, at most 86400. The bridge asks for [3600](../../../src/nookku/runner_pod.py). If the value is smaller, a run refuses before the first test. |
| `--api URL` | the cluster API of the pod | The URL of the cluster API. `http` is valid only for a loopback address, for a test, and `https` is not valid for one. |
| `--api-token-file FILE` | the token file of the service account | The token for the cluster API. The pod starter reads the file for each call. |
| `--api-ca-file FILE` | the CA file of the service account | The certificates that the pod starter trusts for the cluster API. |

A quantity must have the form that the cluster API gives back. For example, `1024Mi` is not valid, because the cluster API gives back `1Gi`.

| Exit code | Meaning |
|---|---|
| 0 | The service stopped with SIGTERM or Ctrl-C. |
| 2 | A value of the config is not valid, a file cannot be read, or the service cannot listen on the address. |

## The bridge

`nookku gate run --entry-pod` reads these variables in the Workspace pod:

| Variable | Meaning |
|---|---|
| `NOOKKU_POD_STARTER` | The URL of the pod starter, in the form `http://HOST:PORT`. |
| `NOOKKU_POD_STARTER_TOKEN_FILE` | The file with the token of the Workspace. The entry does not get this file. |
| `NOOKKU_POD_ADDRESS` | The IPv4 address of the Workspace pod. The default is the local address of a connection to the pod starter. A loopback, link-local, unspecified or multicast address is not valid. |

Before the first test, the run makes 1 probe pod with no entry label. The probe tries to connect for [30 seconds](../../../src/nookku/pod_entry.py). The run starts a test only if this pod cannot connect to the bridge or to the cluster API in the last [10 seconds](../../../src/nookku/pod_entry.py).

A cluster can enforce a network policy late for a new pod. Thus the init container of each entry pod waits until the pod cannot connect to the cluster API for [3 seconds](../../../src/nookku/pod_entry.py). The entry starts only after this wait. If the wait does not end in [30 seconds](../../../src/nookku/pod_entry.py), the test fails. The wait checks 1 address ([SPEC.md section 7.15](../../../SPEC.md#a-run-with-the-pod-runner) gives its limits).

The runner gives the entry no `PATH`. A command with no `/`, for example `python3 agent.py`, finds a program only in `/bin` and `/usr/bin`. Give the full path of the program, for example `/usr/local/bin/python3`, or put the name `PATH` in `entry_env`. The value of `PATH` then comes from the Workspace pod.

## Example

In the pod of the pod starter:

```bash
nookku pod-starter --namespace nookku-entries --image "registry.example/toy-shop-entry@sha256:$DIGEST" --trusted-image "registry.example/nookku@sha256:$NOOKKU_DIGEST" --token-file /var/run/nookku/token
```

```text
nookku pod-starter: listening on 0.0.0.0:8080 for the namespace nookku-entries
```

Stop the service with SIGTERM.
