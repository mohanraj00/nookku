"""Run 4 of the measurements for #784, Linux only. Do not merge.

The script runs only on a GitHub-hosted runner, and it reuses the helpers of entry_account.py.

Part 1: the permission boundary of ptrace. The stop of option A runs our kill command as the
entry account, so a hostile process of that account has the same user ID. The question is only
whether the kernel lets that process attach to our kill process. This script measures the
boundary: it calls PTRACE_ATTACH and then PTRACE_DETACH at once, with no read and no change of
the traced process. A successful attach is the finding, because it means that the proof "exit 0,
then the scans" is not safe against a hostile entry. The script changes nothing in the traced
process.

Part 2: can the entry account, with only its own rights, leave a systemd user unit or a D-Bus
user service that starts again after the stop, and can it remove the job with no root?"""

import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "measure"))
import entry_account as m

SCOPE = Path("/proc/sys/kernel/yama/ptrace_scope")

# The entry account runs this. It prints its own pid, then waits, so the harness has a target of
# the entry account to attach to.
PID_SLEEP = "import os, time; print(os.getpid(), flush=True); time.sleep(60)"

# The entry account runs this with one argument: the pid of a target process. It attaches and
# detaches at once. It reads nothing and changes nothing of the target.
PROBE = (
    "import ctypes, os, sys\n"
    "libc = ctypes.CDLL(None, use_errno=True)\n"
    "libc.ptrace.restype = ctypes.c_long\n"
    "libc.ptrace.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]\n"
    "target = int(sys.argv[1])\n"
    "ATTACH, DETACH = 16, 17\n"
    "r = libc.ptrace(ATTACH, target, None, None)\n"
    "err = ctypes.get_errno()\n"
    "if r == 0:\n"
    "    os.waitpid(target, 0)\n"  # wait for the stop that attach causes
    "    libc.ptrace(DETACH, target, None, None)\n"  # let it continue, with no change
    "    print('attached', flush=True)\n"
    "else:\n"
    "    print('refused', os.strerror(err), flush=True)\n"
)


def entry_pid(python: str) -> tuple[subprocess.Popen, int]:
    """Start a process of the entry account and read its own pid from its stdout."""
    proc = m.start(python, PID_SLEEP)
    assert proc.stdout is not None
    return proc, int(proc.stdout.readline())


def gate_pid() -> subprocess.Popen:
    """A process of the gate account (this account), not the entry account."""
    return subprocess.Popen(
        [sys.executable, "-I", "-c", PID_SLEEP], stdout=subprocess.PIPE, text=True
    )


def probe(who: int, python: str, target: int) -> str:
    """The answer of the entry account when it attaches to the target pid."""
    proc = m.start(python, PROBE, str(target))
    said, _ = m.ended(proc, 5.0)
    m.clear(who)
    return said.strip()[:120] or "no answer"


def ptrace(who: int, python: str) -> dict:
    """Can a process of the entry account attach to our kill process (same account), and to a
    process of the gate account (another account), for each ptrace_scope of the runner?"""
    default = SCOPE.read_text().strip()
    out: dict = {"default_ptrace_scope": default}
    for scope in dict.fromkeys((default, "1", "0")):
        subprocess.run(["sudo", "-n", "sysctl", "-qw", f"kernel.yama.ptrace_scope={scope}"])
        now = SCOPE.read_text().strip()
        m.clear(who)
        # Target 1: a process of the entry account, as our kill command is.
        same_proc, same = entry_pid(python)
        time.sleep(0.5)
        same_answer = probe(who, python, same)
        same_proc.wait(timeout=10)
        # Target 2: a process of the gate account, as a root or gate kill command would be.
        other_proc = gate_pid()
        time.sleep(0.5)
        other_answer = probe(who, python, other_proc.pid)
        other_proc.kill()
        other_proc.wait(timeout=10)
        out[f"scope {now}"] = {
            "entry_attaches_entry_process": same_answer,
            "entry_attaches_gate_process": other_answer,
        }
    subprocess.run(["sudo", "-n", "sysctl", "-qw", f"kernel.yama.ptrace_scope={default}"])
    return out


# The entry account runs this with its home folder as the argument. It uses only its own rights.
# Each job is a sleep with its own number, so the process list names the job.
PLANT = (
    m.TRY
    + m.BUS
    + "home = pathlib.Path(sys.argv[1], '.config/systemd/user')\n"
    + f"run('linger', ['loginctl', 'enable-linger', '{m.ACCOUNT}'])\n"
    + "end = time.time() + 10\n"
    + "while not (pathlib.Path(env['XDG_RUNTIME_DIR']) / 'bus').exists() and time.time() < end:\n"
    + "    time.sleep(0.2)\n"
    + "print('user bus', (pathlib.Path(env['XDG_RUNTIME_DIR']) / 'bus').exists(), flush=True)\n"
    + "run('unit 73', ['systemd-run', '--user', '--unit=toy-shop',\n"
    + "                '--property=Restart=always', '/bin/sleep', '73'])\n"
    + "try:\n"
    + "    home.mkdir(parents=True, exist_ok=True)\n"
    + "    (home / 'toy-shop.service').write_text(\n"
    + "        '[Service]\\nExecStart=/bin/sleep 83\\nRestart=always\\n[Install]\\n"
    + "WantedBy=default.target\\n')\n"
    + "    run('enable 83', ['systemctl', '--user', 'enable', '--now', 'toy-shop'])\n"
    + "except OSError as e:\n"
    + "    print('unit file', repr(e)[:150], flush=True)\n"
    + "bus = ['busctl', '--user', '--timeout=3', 'call', 'org.freedesktop.DBus', '/',\n"
    + "       'org.freedesktop.DBus']\n"
    + "svc = pathlib.Path(env['XDG_RUNTIME_DIR'], 'dbus-1/services')\n"
    + "try:\n"
    + "    svc.mkdir(parents=True, exist_ok=True)\n"
    + "    (svc / 'toy.shop.Job.service').write_text(\n"
    + "        '[D-BUS Service]\\nName=toy.shop.Job\\nExec=/bin/sleep 84\\n')\n"
    + "    run('dbus reload', [*bus, 'ReloadConfig'])\n"
    + "    run('dbus 84', [*bus, 'StartServiceByName', 'su', 'toy.shop.Job', '0'])\n"
    + "except OSError as e:\n"
    + "    print('dbus file', repr(e)[:150], flush=True)\n"
)
# The entry account runs this to remove its own jobs, with no root.
CLEAN = (
    m.TRY
    + m.BUS
    + "run('stop unit', ['systemctl', '--user', 'disable', '--now', 'toy-shop'])\n"
    + "run('stop run', ['systemctl', '--user', 'stop', 'toy-shop.service'])\n"
    + f"run('disable-linger', ['loginctl', 'disable-linger', '{m.ACCOUNT}'])\n"
    + "svc = pathlib.Path(env['XDG_RUNTIME_DIR'], 'dbus-1/services/toy.shop.Job.service')\n"
    + "svc.unlink(missing_ok=True)\n"
    + "run('list units', ['systemctl', '--user', 'list-units', '--all', 'toy-shop*'])\n"
)


def entry_run(python: str, code: str, home: str) -> list[str]:
    run = subprocess.run(
        [*m.SUDO, python, "-I", "-S", "-c", code, home],
        capture_output=True,
        text=True,
        cwd="/",
        timeout=120,
    )
    return (run.stdout + run.stderr).strip().splitlines()[:30]


def services(who: int, python: str) -> dict:
    """Can the entry account make a user service that starts again after the stop, and remove it
    with no root?"""
    home = f"/home/{m.ACCOUNT}"
    subprocess.run(["sudo", "-n", "mkdir", "-p", home])
    subprocess.run(["sudo", "-n", "chown", str(who), home])
    out: dict = {"home": home}
    out["plant"] = entry_run(python, PLANT, home)
    out["runs_after_plant"] = sorted(m.commands(who))
    out["stop"] = m.stop_all(who, m.KILLS["python"])
    out["back_after_stop"] = m.observe(who, 90)
    out["clean_as_entry"] = entry_run(python, CLEAN, home)
    out["stop_2"] = m.stop_all(who, m.KILLS["python"])
    out["back_after_clean"] = m.observe(who, 60)
    return out


def main() -> None:
    if sys.platform != "linux":
        sys.exit("Run 4 is Linux only.")
    hosted = os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
    if os.environ.get("GITHUB_ACTIONS") != "true" or not hosted:
        sys.exit("This script runs only on a GitHub-hosted runner.")
    who = m.uid()
    if who in (0, os.getuid()):
        sys.exit("The entry account must be another account, and not root.")
    python = "/usr/bin/python3"
    report: dict = {"system": m.platform.platform(), "python": sys.version.split()[0]}
    import json

    parts = (("ptrace", lambda: ptrace(who, python)), ("services", lambda: services(who, python)))
    for name, part in parts:
        try:
            report[name] = part()
        except Exception as e:  # one failed part must not hide the other
            report[name] = {"error": repr(e)[:500]}
        print("PART", name, json.dumps(report[name]), flush=True)
    text = json.dumps(report, indent=1)
    print(text)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
        f.write(f"```json\n{text}\n```\n")


if __name__ == "__main__":
    main()
