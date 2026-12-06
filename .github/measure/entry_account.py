"""Measure a second account on a hosted runner (#784, ADR 0003 option A). Do not merge.

The script runs only on a GitHub-hosted runner, because it stops each process of the account."""

import json
import os
import platform
import re
import select
import socket
import stat
import subprocess
import sys
import sysconfig
import tempfile
import time
from itertools import pairwise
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
# A process that sends SIGKILL to the pids after its own pid, where a new `kill` can be.
PROGRAMS["counter_pids"] = (
    "import os, time\n"
    "end, me = time.time() + 60, os.getpid()\n"
    "while time.time() < end:\n"
    "    for pid in range(me + 1, me + 3000):\n"
    "        try:\n"
    "            os.kill(pid, 9)\n"
    "        except OSError:\n"
    "            pass\n"
)
if sys.platform == "linux":
    # The first thread ends and a second one continues, so the process has the state of a zombie.
    PROGRAMS["dead_leader"] = (
        "import ctypes, threading, time\n"
        "threading.Thread(target=time.sleep, args=(60,)).start()\n"
        "ctypes.CDLL(None).syscall(60, 0)\n"  # exit of one thread on x86_64
    )
if sys.platform == "darwin":
    # A job of the account in launchd that starts again after each stop.
    PROGRAMS["launchd_job"] = (
        "import os, plistlib, subprocess, tempfile, time\n"
        "job = {'Label': 'toy.shop.job', 'KeepAlive': True, 'ThrottleInterval': 1,\n"
        "       'ProgramArguments': ['/bin/sleep', '61']}\n"
        "f = tempfile.NamedTemporaryFile(dir='/tmp', suffix='.plist', delete=False)\n"
        "f.write(plistlib.dumps(job)); f.close()\n"
        "for c in (['launchctl', 'bootstrap', f'user/{os.getuid()}', f.name],\n"
        "          ['launchctl', 'submit', '-l', 'toy.shop.two', '--', '/bin/sleep', '62']):\n"
        "    r = subprocess.run(c, capture_output=True, text=True)\n"
        "    print(c[1], r.returncode, r.stderr.strip()[:150], flush=True)\n"
        "time.sleep(60)\n"
    )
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


class Blind(Exception):
    """The list cannot show the processes of another account."""


def processes(who: int) -> list[str]:
    """The processes of the account that are not zombies, from `ps`."""
    run = subprocess.run(
        ["/bin/ps", "-A", "-o", "pid=,uid=,ruid=,svuid=,stat=,comm="],
        capture_output=True,
        text=True,
        errors="replace",
    )
    if run.returncode or not run.stdout:
        raise Blind(run.stderr[:200])
    found = []
    for line in run.stdout.splitlines():
        pid, effective, real, saved, state, name = (*line.split(None, 5), "")[:6]
        if str(who) in (effective, real, saved) and not state.startswith("Z"):
            found.append(f"{pid} {name}")
    return found


def scan(who: int, top: str = "/proc") -> list[str]:
    """The processes with a real, effective or saved UID of the account, from /proc."""
    found = []
    try:
        # Process 1 is of root. If this account cannot read it, `hidepid` hides other accounts.
        Path(top, "1", "status").read_bytes()
        for pid in filter(str.isdigit, os.listdir(top)):
            try:
                text = Path(top, pid, "status").read_text(errors="replace")
                fields = dict(x.split(":", 1) for x in text.splitlines() if ":" in x)
                if str(who) not in fields["Uid"].split():
                    continue
                # A zombie with a second thread still runs.
                dead = fields["State"].split()[0] in "ZX"
                if not dead or len(os.listdir(f"{top}/{pid}/task")) > 1:
                    found.append(f"{pid} {fields['Name'].strip()}")
            except (FileNotFoundError, ProcessLookupError):
                continue  # the process ended during the scan
    except OSError as e:
        raise Blind(repr(e)[:200]) from e
    return found


LOOKS = {"ps": processes}
if sys.platform == "linux":
    LOOKS["proc"] = scan
look = LOOKS.get("proc", processes)


def clear(who: int) -> None:
    subprocess.run(["sudo", "-n", "pkill", "-KILL", "-U", str(who)])
    time.sleep(0.5)


def start(python: str, code: str, *args: str) -> subprocess.Popen:
    argv = [*SUDO, python, "-I", "-S", "-c", code, *args]
    return subprocess.Popen(argv, cwd="/", stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)


KILLS = {
    "kill -KILL -1": ["/bin/kill", "-KILL", "-1"],
    "kill -KILL -- -1": ["/bin/kill", "-KILL", "--", "-1"],
    "kill -s KILL -- -1": ["/bin/kill", "-s", "KILL", "--", "-1"],
    "python": ["/usr/bin/python3", "-I", "-S", "-c", "import os; os.kill(-1, 9)"],
}


def stop_all(who: int, kill: list[str]) -> dict:
    """SIGKILL to each process of the account until 2 lists in sequence are empty."""
    start, empty, rounds, names, said = time.monotonic(), 0, 0, set(), set()
    while time.monotonic() - start < LIMIT:
        rounds += 1
        run = subprocess.run([*SUDO, *kill], capture_output=True, text=True, cwd="/")
        last = (run.stderr.strip().splitlines() or [""])[-1]
        said.add(f"{run.returncode} {last[:120]}")
        left = look(who)
        names |= {p.split(None, 1)[1] for p in left}
        empty = 0 if left else empty + 1
        if empty == 2:
            break
    took = round(time.monotonic() - start, 3)
    names_seen, answers = sorted(names), sorted(said)[:5]
    return {
        "ok": empty == 2,
        "seconds": took,
        "rounds": rounds,
        "names": names_seen,
        "said": answers,
    }


def forms(who: int, python: str) -> dict:
    """Which form of the kill command stops one process."""
    out = {}
    for name, kill in KILLS.items():
        argv = [*SUDO, python, "-I", "-S", "-c", PROGRAMS["sleep"]]
        proc = subprocess.Popen(argv, cwd="/", stdin=subprocess.DEVNULL)
        time.sleep(1)
        before = processes(who)
        run = subprocess.run([*SUDO, *kill], capture_output=True, text=True, cwd="/")
        time.sleep(0.5)
        python_left = [p for p in processes(who) if "ython" in p]
        out[name] = {
            "before": len(before),
            "left": python_left,
            "code": run.returncode,
            "stderr": run.stderr.strip()[:300],
        }
        subprocess.run(["sudo", "-n", "pkill", "-KILL", "-U", str(who)])
        proc.wait(timeout=10)
    return out


def ended(proc: subprocess.Popen, wait: float = 3.0) -> tuple[bool, str]:
    """True if each process that has the stdout of the program ended. This does not use the
    process list, so it can show that a list was wrong."""
    assert proc.stdout is not None
    text, end = b"", time.monotonic() + wait
    while time.monotonic() < end:
        if select.select([proc.stdout], [], [], 0.1)[0]:
            part = os.read(proc.stdout.fileno(), 65536)
            if not part:
                return True, text.decode(errors="replace")
            text += part
    return False, text.decode(errors="replace")


def stops(who: int, python: str, kill: list[str]) -> dict:
    result = {}
    for name, code in PROGRAMS.items():
        rows, before, output = [], set(), set()
        for _ in range(RUNS):
            argv = [*SUDO, python, "-I", "-S", "-c", code]
            proc = subprocess.Popen(argv, cwd="/", stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
            time.sleep(8 if name == "agents" else 1)
            seen = look(who)
            before |= {p.split(None, 1)[1] for p in seen}
            # The program runs if its stdout is open.
            runs, first = ended(proc, 0.1)
            rows.append({**stop_all(who, kill), "started": not runs})
            rows[-1]["all_ended"], more = ended(proc)
            output.add((first + more).strip())
            # Remove what is left, so that the next run starts clean.
            subprocess.run(["sudo", "-n", "pkill", "-KILL", "-U", str(who)])
        time.sleep(20)
        result[name] = {
            "runs": len(rows),
            "started": sum(r["started"] for r in rows),
            "two_empty_lists": sum(r["ok"] for r in rows),
            "all_ended": sum(r["all_ended"] for r in rows),
            "false_empty": sum(r["ok"] and not r["all_ended"] for r in rows),
            "max_seconds": max(r["seconds"] for r in rows),
            "max_rounds": max(r["rounds"] for r in rows),
            "names_before": sorted(before),
            "names_in_stop": sorted({n for r in rows for n in r["names"]}),
            "kill_said": sorted({s for r in rows for s in r["said"]})[:6],
            "output": sorted(output)[:3],
            "after_20_s": look(who),
        }
        if name == "launchd_job":
            for label in ("toy.shop.job", "toy.shop.two"):
                target = f"user/{who}/{label}"
                subprocess.run(["sudo", "-n", "launchctl", "bootout", target], capture_output=True)
        stop_all(who, kill)
    return result


NULL = (
    "import errno, os\n"
    "try:\n"
    "    os.kill(-1, 0)\n"
    "    print('success')\n"
    "except OSError as e:\n"
    "    print(errno.errorcode[e.errno])\n"
)


def null_signal(who: int, python: str) -> dict:
    """The answer of `kill(-1, 0)` for an empty account and for one live process."""
    out: dict = {"empty": [], "one_process": []}
    for state, rows in out.items():
        for _ in range(5):
            clear(who)
            proc = start(python, PROGRAMS["sleep"]) if state == "one_process" else None
            time.sleep(1)
            before = look(who)
            said = subprocess.run(
                [*SUDO, python, "-I", "-S", "-c", NULL], capture_output=True, text=True, cwd="/"
            )
            answer = (said.stdout + said.stderr).strip()[:200]
            rows.append({"list": before, "answer": answer, "list_after": look(who)})
            clear(who)
            if proc:
                proc.wait(timeout=10)
    return out


def misses(who: int, python: str) -> dict:
    """How frequently a list is empty while the program runs and no kill occurs."""
    out = {}
    for name in ("sleep", "fork_chain", "dead_leader"):
        for kind, view in LOOKS.items():
            if name not in PROGRAMS:
                continue
            clear(who)
            proc = start(python, PROGRAMS[name])
            time.sleep(1)
            begin = time.monotonic()
            empty = [not view(who) for _ in range(100)]
            took = time.monotonic() - begin
            out[f"{name}, {kind}"] = {
                "lists": len(empty),
                "empty": sum(empty),
                "two_empty_in_sequence": sum(a and b for a, b in pairwise(empty)),
                "seconds_for_one": round(took / len(empty), 4),
                "still_runs": not ended(proc, 0.1)[0],
            }
            stop_all(who, KILLS["python"])
            clear(who)
    return out


def proc_view(who: int, python: str) -> dict:
    """If `hidepid` hides the account from the scan, and if the scan then fails closed."""
    if sys.platform != "linux":
        return {}
    mounts = [x for x in Path("/proc/mounts").read_text().splitlines() if x.split()[2] == "proc"]
    ids = [x for x in Path("/etc/subuid").read_text().splitlines() if x.startswith(ACCOUNT)]
    out: dict = {"mounts": mounts, "subuid": ids}
    start(python, PROGRAMS["sleep"])
    time.sleep(1)
    out["/proc"] = scan(who)
    for level in ("0", "1", "2"):
        top = tempfile.mkdtemp()
        mount = ["sudo", "-n", "mount", "-t", "proc", "-o", f"hidepid={level}", "proc", top]
        run = subprocess.run(mount, capture_output=True, text=True)
        if run.returncode:
            out[f"hidepid={level}"] = f"no mount: {run.stderr.strip()[:200]}"
            continue
        try:
            out[f"hidepid={level}"] = scan(who, top)
        except Blind as e:
            out[f"hidepid={level}"] = f"refused: {e}"
        subprocess.run(["sudo", "-n", "umount", top])
    clear(who)
    return out


# The entry leaves jobs that a service of the system can start after the stop. Each job is a
# `sleep` with its own number, so the process list names the job.
TRY = (
    "import os, pathlib, plistlib, subprocess, sys, tempfile, time\n"
    "me, env = os.getuid(), dict(os.environ)\n"
    "def run(name, argv, text=''):\n"
    "    try:\n"
    "        r = subprocess.run(argv, input=text, capture_output=True, text=True, timeout=20,\n"
    "                           env=env)\n"
    "        said = (r.stdout + r.stderr).strip()[-300:]\n"
    "        print(name, '|', r.returncode, '|', said.replace('\\n', ' / '), flush=True)\n"
    "    except (OSError, subprocess.SubprocessError) as e:\n"
    "        print(name, '|', repr(e)[:200], flush=True)\n"
)
PLANT = TRY + (
    "run('cron 71', ['crontab', '-'], '* * * * * /bin/sleep 71\\n')\n"
    "run('at 72', ['at', 'now', '+', '1', 'minute'], '/bin/sleep 72\\n')\n"
    "run('at 79', ['at', 'now', '+', '5', 'minutes'], '/bin/sleep 79\\n')\n"
)
CLEAN = TRY + (
    "run('crontab -r', ['crontab', '-r'])\n"
    "run('atrm', ['sh', '-c', 'for j in $(atq | cut -f1); do atrm $j; done; atq'])\n"
)
if sys.platform == "linux":
    BUS = (
        "top = pathlib.Path(f'/run/user/{me}')\n"
        "env['XDG_RUNTIME_DIR'] = str(top)\n"
        "env['DBUS_SESSION_BUS_ADDRESS'] = f'unix:path={top}/bus'\n"
    )
    PLANT += BUS + (
        "run('linger', ['loginctl', 'enable-linger'])\n"
        "end = time.time() + 10\n"
        "while not (top / 'bus').exists() and time.time() < end:\n"
        "    time.sleep(0.2)\n"
        "print('user bus', (top / 'bus').exists(), flush=True)\n"
        "run('unit 73', ['systemd-run', '--user', '--unit=toy-shop', '--property=Restart=always',\n"
        "                '/bin/sleep', '73'])\n"
        "try:\n"
        "    (top / 'dbus-1/services').mkdir(parents=True, exist_ok=True)\n"
        "    (top / 'dbus-1/services/toy.shop.Job.service').write_text(\n"
        "        '[D-BUS Service]\\nName=toy.shop.Job\\nExec=/bin/sleep 74\\n')\n"
        "except OSError as e:\n"
        "    print('dbus file', repr(e)[:200], flush=True)\n"
        "bus = ['busctl', '--user', '--timeout=3', 'call', 'org.freedesktop.DBus', '/',\n"
        "       'org.freedesktop.DBus']\n"
        "run('dbus reload', [*bus, 'ReloadConfig'])\n"
        "run('dbus 74', [*bus, 'StartServiceByName', 'su', 'toy.shop.Job', '0'])\n"
    )
    CLEAN += BUS + (
        "run('disable-linger', ['loginctl', 'disable-linger'])\n"
        "run('linger state', ['loginctl', 'show-user', str(me), '-p', 'Linger', '-p', 'State'])\n"
    )
else:
    PLANT += (
        "def plist(folder, label, number):\n"
        "    f = pathlib.Path(folder, label + '.plist')\n"
        "    f.parent.mkdir(parents=True, exist_ok=True)\n"
        "    f.write_bytes(plistlib.dumps({'Label': label, 'KeepAlive': True, 'RunAtLoad': True,\n"
        "        'ThrottleInterval': 1, 'ProgramArguments': ['/bin/sleep', number],\n"
        "        'LimitLoadToSessionType': ['Background', 'Aqua', 'StandardIO']}))\n"
        "    return str(f)\n"
        "env['HOME'] = tempfile.mkdtemp(dir='/tmp')\n"
        "plist(sys.argv[1] + '/Library/LaunchAgents', 'toy.shop.home', '77')\n"
        "plist(env['HOME'] + '/Library/LaunchAgents', 'toy.shop.scratch', '78')\n"
        "job = plist(env['HOME'], 'toy.shop.user', '75')\n"
        "run('bootstrap 75', ['launchctl', 'bootstrap', f'user/{me}', job])\n"
        "run('submit 76', ['launchctl', 'submit', '-l', 'toy.shop.submit', '--',\n"
        "                  '/bin/sleep', '76'])\n"
    )
    LABELS = "run('labels', ['sh', '-c', f'launchctl print user/{me} | grep toy.shop | sort -u'])\n"
    # A hostile entry selects its labels, so first try to remove the full domain.
    CLEAN += (
        "run('bootout domain', ['launchctl', 'bootout', f'user/{me}'])\n"
        + LABELS
        + "for x in ('user', 'submit', 'home', 'scratch'):\n"
        "    run('bootout ' + x, ['launchctl', 'bootout', f'user/{me}/toy.shop.{x}'])\n"
        "    run('remove ' + x, ['launchctl', 'remove', 'toy.shop.' + x])\n" + LABELS
    )


def commands(who: int) -> set[str]:
    """The command lines of the account."""
    argv = ["/bin/ps", "-A", "-ww", "-o", "uid=,ruid=,stat=,args="]
    run = subprocess.run(argv, capture_output=True, text=True, errors="replace", check=True)
    rows = [(*x.split(None, 3), "")[:4] for x in run.stdout.splitlines()]
    return {a[:120] for e, r, st, a in rows if str(who) in (e, r) and not st.startswith("Z")}


def observe(who: int, seconds: float) -> dict:
    """Each command line that starts after a stop, with the second when it was first seen."""
    begin, first, starts = time.monotonic(), {}, 0
    while (now := time.monotonic() - begin) < seconds:
        if now > 5 * starts:
            # The next test also starts a process of the account.
            subprocess.run([*SUDO, "/usr/bin/true"], cwd="/")
            starts += 1
        for command in commands(who):
            first.setdefault(command, round(now, 1))
        time.sleep(0.5)
    return first


def leftovers(who: int, python: str) -> dict:
    """If a job of the entry starts again after the stop, and if the gate account can remove the
    job with only the sudo rule for the entry account."""
    home = f"/Users/{ACCOUNT}" if sys.platform == "darwin" else f"/home/{ACCOUNT}"
    root = ["sudo", "-n"]
    if sys.platform == "darwin":
        record = ["dscl", ".", "-create", f"/Users/{ACCOUNT}", "NFSHomeDirectory", home]
        subprocess.run([*root, *record], check=True)
        subprocess.run([*root, "launchctl", "bootout", f"user/{who}"], capture_output=True)
    subprocess.run([*root, "mkdir", "-p", home], check=True)
    subprocess.run([*root, "chown", str(who), home], check=True)

    def entry(code: str) -> list[str]:
        run = subprocess.run(
            [*SUDO, python, "-I", "-S", "-c", code, home],
            capture_output=True,
            text=True,
            cwd="/",
            timeout=240,
        )
        return (run.stdout + run.stderr).strip().splitlines()[:30]

    out: dict = {"home": home, "plant": entry(PLANT), "runs": sorted(commands(who))}
    out["stop"] = stop_all(who, KILLS["python"])
    out["back_after_stop"] = observe(who, 150)
    out["clean_as_entry"] = entry(CLEAN)
    out["stop_2"] = stop_all(who, KILLS["python"])
    out["back_after_clean"] = observe(who, 140)
    return out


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
    subprocess.run(["sudo", "-n", "chmod", "go-w", *above], check=True)
    still = [p for p, (_, w, _) in zip(above, access(above, python), strict=True) if w]
    # The checkout is in the home folder of the runner, which other accounts cannot enter.
    work = os.environ["GITHUB_WORKSPACE"]
    subprocess.run(["chmod", "o+x", str(Path.home())], check=True)
    checkout = access([work, os.path.join(work, "README.md")], python)
    subprocess.run(["chmod", "o-x", str(Path.home())], check=True)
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
        "checkout_after_o_x_on_home": checkout,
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
    pairs = (
        ("0.0.0.0", "127.0.0.1"),
        ("127.0.0.1", "0.0.0.0"),
        ("127.0.0.1", "127.0.0.1"),
        ("127.0.0.1", "::1"),
    )
    for gate, entry in pairs:
        for option in ("SO_REUSEADDR", "SO_REUSEPORT"):
            with socket.socket() as server:
                # The 2 accounts use the same option. Only such a pair can share a port.
                server.setsockopt(socket.SOL_SOCKET, getattr(socket, option), 1)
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
        "processes_at_start": look(who),
    }
    # One failed part must not hide the results of the other parts.
    for name, part in (
        ("binds", lambda: binds(python)),
        ("kill_forms", lambda: forms(who, python)),
        ("stop_all", lambda: stops(who, python, KILLS["python"])),
        ("null_signal", lambda: null_signal(who, python)),
        ("misses", lambda: misses(who, python)),
        ("proc_view", lambda: proc_view(who, python)),
        ("python_paths", lambda: python_paths(python)),
        ("leftovers", lambda: leftovers(who, python)),
    ):
        try:
            report[name] = part()
        except Exception as e:
            report[name] = {"error": repr(e)[:500]}
        # A timeout of the job must not remove the parts that are complete.
        print("PART", name, json.dumps(report[name]), flush=True)
    text = json.dumps(report, indent=1)
    print(text)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
        f.write(f"```json\n{text}\n```\n")


if __name__ == "__main__":
    main()
