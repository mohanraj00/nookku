"""Measure a second account on a hosted runner (#784, ADR 0003 option A). Do not merge.

The script runs only on a GitHub-hosted runner, because it stops each process of the account."""

import json
import os
import platform
import re
import socket
import stat
import subprocess
import sys
import sysconfig
import time
from pathlib import Path

ACCOUNT = "nookku-entry"
SUDO = ["sudo", "-n", "-u", ACCOUNT, "--"]
LIMIT = 10.0  # the seconds for one stop
RUNS = 10
IMAGE = ("ImageOS", "ImageVersion")

# The programs of the entry account. Each one runs with the system Python.
PROGRAMS = {
    "sleep": "import time; time.sleep(60)",
    "double_fork": (
        "import os, time\n"
        "for _ in range(5):\n"
        "    if os.fork() == 0:\n"
        "        os.setsid()\n"
        "        if os.fork() == 0:\n"
        "            time.sleep(60)\n"
        "        os._exit(0)\n"
        "time.sleep(60)\n"
    ),
    # Each process starts one new process and exits, for 60 seconds at most.
    "fork_chain": (
        "import os, time\n"
        "end = time.time() + 60\n"
        "os.setsid() if os.getpid() != os.getpgid(0) else None\n"
        "while time.time() < end:\n"
        "    if os.fork():\n"
        "        os._exit(0)\n"
    ),
    # A process that sends SIGKILL to each other process of its account.
    "counter_kill": (
        "import os, time\n"
        "end = time.time() + 60\n"
        "while time.time() < end:\n"
        "    try:\n"
        "        os.kill(-1, 9)\n"
        "    except OSError:\n"
        "        pass\n"
    ),
}
if sys.platform == "darwin":
    # Commands that can start the system agents of an account.
    PROGRAMS["agents"] = (
        "import subprocess, time\n"
        "for c in (['defaults', 'read', '-g'], ['security', 'list-keychains'],\n"
        "          ['osascript', '-e', '1'], ['curl', '-sI', 'https://example.com']):\n"
        "    subprocess.run(c, capture_output=True, timeout=20)\n"
        "time.sleep(60)\n"
    )


def uid() -> int:
    import pwd

    return pwd.getpwnam(ACCOUNT).pw_uid


def processes(who: int) -> list[str]:
    """The processes of the account that are not zombies, from the process list."""
    out = subprocess.run(
        ["/bin/ps", "-A", "-o", "pid=,uid=,ruid=,stat=,comm="], capture_output=True, text=True
    ).stdout
    found = []
    for line in out.splitlines():
        pid, effective, real, state, name = line.split(None, 4)
        if str(who) in (effective, real) and not state.startswith("Z"):
            found.append(f"{pid} {name}")
    return found


def stop_all(who: int) -> dict:
    """SIGKILL to each process of the account until 2 lists in sequence are empty."""
    start, empty, rounds, names = time.monotonic(), 0, 0, set()
    while time.monotonic() - start < LIMIT:
        rounds += 1
        subprocess.run([*SUDO, "/bin/kill", "-KILL", "-1"], capture_output=True, cwd="/")
        left = processes(who)
        names |= {p.split(None, 1)[1] for p in left}
        empty = 0 if left else empty + 1
        if empty == 2:
            break
    took = round(time.monotonic() - start, 3)
    return {"ok": empty == 2, "seconds": took, "rounds": rounds, "names": sorted(names)}


def stops(who: int, python: str) -> dict:
    result = {}
    for name, code in PROGRAMS.items():
        rows, before = [], set()
        for _ in range(RUNS):
            null = subprocess.DEVNULL
            argv = [*SUDO, python, "-I", "-S", "-c", code]
            proc = subprocess.Popen(argv, cwd="/", stdin=null, stdout=null, stderr=null)
            time.sleep(8 if name == "agents" else 1)
            seen = processes(who)
            before |= {p.split(None, 1)[1] for p in seen}
            rows.append({**stop_all(who), "before": len(seen)})
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                rows[-1]["sudo_left"] = True
        time.sleep(20)
        result[name] = {
            "runs": len(rows),
            "ok": sum(r["ok"] for r in rows),
            "started": sum(r["before"] > 0 for r in rows),
            "max_seconds": max(r["seconds"] for r in rows),
            "max_rounds": max(r["rounds"] for r in rows),
            "names_before": sorted(before),
            "names_in_stop": sorted({n for r in rows for n in r["names"]}),
            "sudo_left": sum("sudo_left" in r for r in rows),
            "after_20_s": processes(who),
        }
        stop_all(who)
    return result


ACCESS = (
    "import json, os, sys\n"
    "out = []\n"
    "for p in json.load(sys.stdin):\n"
    "    out.append([os.access(p, os.R_OK), os.access(p, os.W_OK), os.access(p, os.X_OK)])\n"
    "print(json.dumps(out))\n"
)


def access(paths: list[str], python: str) -> list[list[bool]]:
    run = subprocess.run(
        [*SUDO, python, "-I", "-S", "-c", ACCESS],
        input=json.dumps(paths),
        capture_output=True,
        text=True,
        cwd="/",
        check=True,
    )
    return json.loads(run.stdout)


def tree(top: str) -> list[str]:
    out = [top]
    for folder, folders, files in os.walk(top):
        out += [os.path.join(folder, n) for n in (*folders, *files)]
    return [p for p in out if not os.path.islink(p)]


def python_paths(python: str) -> dict:
    """If the entry account can read or write the Python of setup-python and its folders."""
    binary = os.path.realpath(sys.executable)
    parents = [str(p) for p in Path(binary).parents]
    lib = sysconfig.get_paths()["stdlib"]
    named = [binary, *parents, lib, os.environ["GITHUB_WORKSPACE"], str(Path.home())]
    rows = {}
    for path, (r, w, x) in zip(named, access(named, python), strict=True):
        info = os.stat(path)
        mode = stat.filemode(info.st_mode)
        rows[path] = {"mode": mode, "owner": info.st_uid, "entry": f"r={r} w={w} x={x}"}
    prefix = os.path.realpath(sys.base_prefix)
    every = tree(prefix)
    can = [p for p, (_, w, _) in zip(every, access(every, python), strict=True) if w]
    subprocess.run(["sudo", "-n", "chmod", "-R", "go-w", prefix], check=True)
    after = [p for p, (_, w, _) in zip(every, access(every, python), strict=True) if w]
    above = [str(p) for p in Path(prefix).parents]
    still = [p for p, (_, w, _) in zip(above, access(above, python), strict=True) if w]
    start = subprocess.run(
        [*SUDO, binary, "-I", "-c", "import json; print('ok')"],
        capture_output=True,
        text=True,
        cwd="/",
    )
    return {
        "paths": rows,
        "prefix": prefix,
        "items": len(every),
        "writable": len(can),
        "writable_after_chmod": len(after),
        "folders_above_still_writable": still,
        "entry_runs_this_python": (start.stdout + start.stderr).strip()[:300],
    }


BIND = (
    "import socket, sys, time\n"
    "family = socket.AF_INET6 if ':' in sys.argv[1] else socket.AF_INET\n"
    "s = socket.socket(family)\n"
    "s.setsockopt(socket.SOL_SOCKET, getattr(socket, sys.argv[3]), 1)\n"
    "try:\n"
    "    s.bind((sys.argv[1], int(sys.argv[2])))\n"
    "    s.listen()\n"
    "except OSError as e:\n"
    "    print('refused', e.errno, flush=True)\n"
    "    sys.exit()\n"
    "print('bound', flush=True)\n"
    "s.settimeout(5)\n"
    "try:\n"
    "    c, _ = s.accept()\n"
    "    c.sendall(b'entry')\n"
    "    c.close()\n"
    "except OSError:\n"
    "    pass\n"
)


def binds(python: str) -> list[dict]:
    """If the entry account can take connections of a port that the gate account listens on."""
    out = []
    for gate, entry in (("0.0.0.0", "127.0.0.1"), ("127.0.0.1", "0.0.0.0"), ("127.0.0.1", "::1")):
        for option in ("SO_REUSEADDR", "SO_REUSEPORT"):
            with socket.socket() as server:
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                server.bind((gate, 0))
                server.listen()
                port = server.getsockname()[1]
                argv = [*SUDO, python, "-I", "-S", "-c", BIND, entry, str(port), option]
                proc = subprocess.Popen(argv, stdout=subprocess.PIPE, text=True, cwd="/")
                assert proc.stdout is not None
                said = proc.stdout.readline().strip()
                with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
                    client.settimeout(2)
                    try:
                        taken = client.recv(5) == b"entry"
                    except OSError:
                        taken = False
                proc.wait(timeout=20)
            out.append(
                {"gate": gate, "entry": entry, "option": option, "bind": said, "taken": taken}
            )
    return out


def main() -> None:
    hosted = os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
    if os.environ.get("GITHUB_ACTIONS") != "true" or not hosted:
        sys.exit("This script runs only on a GitHub-hosted runner.")
    who = uid()
    if who in (0, os.getuid()):
        sys.exit("The entry account must be another account, and not root.")
    # The first Python that the entry account can run.
    tried = {}
    for python in ("/usr/bin/python3", os.path.realpath(sys.executable)):
        argv = [*SUDO, python, "-I", "-S", "-c", "print(1)"]
        run = subprocess.run(argv, capture_output=True, text=True, cwd="/")
        tried[python] = (run.stdout + run.stderr).strip()[:300]
        if run.stdout.strip() == "1":
            break
    else:
        sys.exit(f"The entry account can run no Python: {tried}")
    times = []
    for _ in range(20):
        start = time.monotonic()
        subprocess.run([*SUDO, "/usr/bin/true"], check=True, cwd="/")
        times.append(time.monotonic() - start)
    report = {
        "system": platform.platform(),
        "image": " ".join(os.environ.get(n, "") for n in IMAGE),
        "python": sys.version.split()[0],
        "sudo": re.sub(
            r"\n.*", "", subprocess.run(["sudo", "-V"], capture_output=True, text=True).stdout
        ),
        "sudo_start_seconds": {
            "median": round(sorted(times)[10], 4),
            "max": round(max(times), 4),
            "runs": len(times),
        },
        "tried_python": tried,
        "processes_at_start": processes(who),
    }
    # One failed part must not hide the results of the other parts.
    for name, part in (
        ("binds", lambda: binds(python)),
        ("stop_all", lambda: stops(who, python)),
        ("python_paths", lambda: python_paths(python)),
    ):
        try:
            report[name] = part()
        except Exception as e:
            report[name] = {"error": repr(e)[:500]}
    text = json.dumps(report, indent=1)
    print(text)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
        f.write(f"```json\n{text}\n```\n")


if __name__ == "__main__":
    main()
