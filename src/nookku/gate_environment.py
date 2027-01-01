"""The environment of a gate run in run.json (SPEC.md section 7.25, #872): facts about the computer
that ran the tests. Thus a comparison of 2 gate runs can refuse runs of 2 different computers."""

from __future__ import annotations

import os
import platform

from nookku import __version__

KEY = "environment"
CPU_INFO = "/proc/cpuinfo"


def _cpu() -> str:
    """The model name of the processor, or the name that the platform gives."""
    try:
        with open(CPU_INFO, encoding="utf-8", errors="replace") as f:
            for line in f:
                name, _, value = line.partition(":")
                if name.strip() == "model name":
                    return value.strip()
    except OSError:
        pass
    return platform.processor()


def read() -> dict[str, str | int | None]:
    """The facts of this computer. They have no host name and no user name."""
    return {
        "os": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "cpu": _cpu(),
        "cpus": os.cpu_count(),
        "python": platform.python_version(),
        "nookku": __version__,
    }
