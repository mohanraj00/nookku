"""Run 4 of the measurements for #784, Linux only. Do not merge. The last Linux measurement.

The script runs only on a GitHub-hosted runner, and it reuses the helpers of entry_account.py.

Part 1 (ptrace): the stop of option A runs our kill command as the entry account. The trusted
parent reads the exit status of the kill command with waitpid, and it trusts no text that the
kill command writes. The question is whether a hostile process of the entry account can change
that exit status. This part measures the attack surface of the kill process, for each
ptrace_scope:
- can a process of the entry account attach to it with ptrace;
- can a process of the entry account open its files for write through /proc/<pid>/fd;
- do these change when the kill process sets PR_SET_DUMPABLE to 0 as its first action, and when
  the kill process runs as the gate account (option B).
Each probe attaches and detaches, or opens and closes. It changes nothing in the target.

Part 2 (deny the setup): the one-time setup puts the account in cron.deny and at.deny and does
not enable linger. This part measures that the entry account, with its own rights, cannot make a
cron job, an at job, a systemd user unit, a D-Bus user service or linger."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "measure"))
import entry_account as m

SCOPE = Path("/proc/sys/kernel/yama/ptrace_scope")

# The entry account runs this. It prints its own pid, then waits, so a probe has a target.
# PR_SET_DUMPABLE is option 4; the value 0 makes the process not dumpable, so same-account
# processes cannot ptrace it and its /proc/<pid>/fd is owned by root.
PID_SLEEP = "import os, time; print(os.getpid(), flush=True); time.sleep(60)"
PID_SLEEP_HARD = (
    "import ctypes, os, time\n"
    "ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)\n"
    "print(os.getpid(), flush=True)\n"
    "time.sleep(60)\n"
)

# The entry account runs this with one target pid. It attaches and detaches at once. It reads
# nothing and changes nothing of the target.
ATTACH = (
    "import ctypes, os, sys\n"
    "libc = ctypes.CDLL(None, use_errno=True)\n"
    "libc.ptrace.restype = ctypes.c_long\n"
    "libc.ptrace.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]\n"
    "target = int(sys.argv[1])\n"
    "r = libc.ptrace(16, target, None, None)\n"  # PTRACE_ATTACH
    "err = ctypes.get_errno()\n"
    "if r == 0:\n"
    "    os.waitpid(target, 0)\n"
    "    libc.ptrace(17, target, None, None)\n"  # PTRACE_DETACH, no change
    "    print('attached', flush=True)\n"
    "else:\n"
    "    print('refused', os.strerror(err), flush=True)\n"
)

# The entry account runs this with one target pid. It opens each standard file for write and
# closes it at once. It writes no byte, so it changes nothing. It measures only the permission.
FD = (
    "import os, sys\n"
    "out = {}\n"
    "for fd in (0, 1, 2):\n"
    "    path = f'/proc/{sys.argv[1]}/fd/{fd}'\n"
    "    try:\n"
    "        handle = os.open(path, os.O_WRONLY)\n"
    "        os.close(handle)\n"
    "        out[fd] = 'open for write ok'\n"
    "    except OSError as e:\n"
    "        out[fd] = f'{e.errno} {os.strerror(e.errno)}'\n"
    "print(out, flush=True)\n"
)


def run_entry(python: str, code: str, *args: str, clear: bool = True, wait: float = 5.0) -> str:
    """Run code as the entry account and return its output. `m.ended` gives (ended, text), so
    the text is the second value. Keep `clear` False while a target process must stay alive."""
    proc = m.start(python, code, *args)
    _, said = m.ended(proc, wait)
    if clear:
        m.clear(m.uid())
    return said.strip()[:4000]


def target_of_entry(python: str, hard: bool) -> tuple[subprocess.Popen, int]:
    proc = m.start(python, PID_SLEEP_HARD if hard else PID_SLEEP)
    assert proc.stdout is not None
    return proc, int(proc.stdout.readline())


def target_of_gate() -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-I", "-c", PID_SLEEP], stdout=subprocess.PIPE, text=True
    )


def surface(who: int, python: str, pid: int) -> dict:
    # The target must stay alive for both probes, so neither probe clears the account.
    return {
        "attach": run_entry(python, ATTACH, str(pid), clear=False),
        "fd_write": run_entry(python, FD, str(pid), clear=False),
    }


def ptrace(who: int, python: str) -> dict:
    """The attack surface of the kill process, for each ptrace_scope."""
    default = SCOPE.read_text().strip()
    out: dict = {"default_ptrace_scope": default}
    for scope in dict.fromkeys((default, "1", "0")):
        subprocess.run(["sudo", "-n", "sysctl", "-qw", f"kernel.yama.ptrace_scope={scope}"])
        now = SCOPE.read_text().strip()
        row: dict = {}
        m.clear(who)
        # The kill process runs as the entry account (option A), dumpable and not dumpable.
        for label, hard in (("entry_kill", False), ("entry_kill_not_dumpable", True)):
            proc, pid = target_of_entry(python, hard)
            time.sleep(0.5)
            row[label] = surface(who, python, pid)
            m.clear(who)  # the probes did not clear, so stop the target now
            proc.wait(timeout=10)
        # The kill process runs as the gate account (option B).
        gate = target_of_gate()
        time.sleep(0.5)
        row["gate_kill"] = surface(who, python, gate.pid)
        gate.kill()
        gate.wait(timeout=10)
        out[f"scope {now}"] = row
        m.clear(who)
    subprocess.run(["sudo", "-n", "sysctl", "-qw", f"kernel.yama.ptrace_scope={default}"])
    return out


# The entry account runs this. Each command must fail, because the setup denies it. The numbers
# of the sleep jobs name a job if one starts.
DENY = (
    m.TRY
    + m.BUS
    + "run('cron deny', ['crontab', '-'], '* * * * * /bin/sleep 71\\n')\n"
    + "run('cron list', ['crontab', '-l'])\n"
    + "run('at deny', ['at', 'now', '+', '1', 'minute'], '/bin/sleep 72\\n')\n"
    + "run('at list', ['atq'])\n"
    + f"run('linger', ['loginctl', 'enable-linger', '{m.ACCOUNT}'])\n"
    + f"run('linger state', ['loginctl', 'show-user', '{m.ACCOUNT}', '-p', 'Linger'])\n"
    + "run('unit', ['systemd-run', '--user', '--unit=toy-shop',\n"
    + "            '--property=Restart=always', '/bin/sleep', '73'])\n"
    + "bus = ['busctl', '--user', '--timeout=3', 'call', 'org.freedesktop.DBus', '/',\n"
    + "       'org.freedesktop.DBus', 'ListNames']\n"
    + "run('dbus user bus', bus)\n"
)


def deny(who: int, python: str) -> dict:
    """The entry account tries to make a persistent job. Each try must fail."""
    out = {"tries": run_entry(python, DENY, wait=60.0).splitlines()[:20]}
    out["jobs_after"] = sorted(m.commands(who))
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
    parts = (("ptrace", lambda: ptrace(who, python)), ("deny", lambda: deny(who, python)))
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
