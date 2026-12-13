"""The tries of the runner to connect (SPEC.md section 7.15, "The probe" and "The wait for the
network policy"), with a toy network and a toy clock. Each constant has its real value."""

from __future__ import annotations

import errno
import inspect
import itertools
import types
from collections.abc import Callable
from typing import Any

import pytest

from nookku import pod_entry, pod_probe

BRIDGE, API = ("10.244.1.5", 40001), ("10.96.0.1", 443)


class Network:
    """`rule` gives the time when a try connects: it gets the address and the start of the try.
    None is a try with no result, as for a dropped packet, and "refused" is an error. `pauses`
    gives the seconds in which the program does not run, from a time. `slow` gives the seconds
    that the start of each try takes. `jump` gives the number of a read of the clock, and the
    program does not run for 5 seconds before this read."""

    def __init__(self, rule: Callable[[Any, float], float | str | None]) -> None:
        self.rule, self.now = rule, 0.0
        self.pauses: dict[float, float] = {}
        self.slow, self.jump, self.reads = 0.0, 0, 0
        self.starts: list[tuple[Any, float]] = []
        self.open: set[Try] = set()
        self.most = 0

    def monotonic(self) -> float:
        self.reads += 1
        if self.reads == self.jump:
            self.now += 5.0
        return self.now

    def select(self, read: Any, write: list[Try], error: Any, left: float) -> Any:
        assert left >= 0 and set(write) == self.open
        ends = [one.end for one in write if one.end is not None]
        self.now = max(self.now, min([*ends, self.now + left]))
        for start in [start for start in self.pauses if start <= self.now]:
            self.now += self.pauses.pop(start)
        return [], [one for one in write if one.end is not None and one.end <= self.now], []


class Try:
    def __init__(self, network: Network) -> None:
        self.network, self.end, self.failed = network, None, 0

    def setblocking(self, value: bool) -> None:
        assert value is False

    def connect_ex(self, address: Any) -> int:
        net = self.network
        net.starts.append((address, net.now))
        when = net.rule(address, net.now)
        net.now += net.slow
        if when == "unreachable":
            return errno.ENETUNREACH
        if when == "refused":
            when, self.failed = net.now, errno.ECONNREFUSED
        self.end: Any = when
        net.open.add(self)
        net.most = max(net.most, len(net.open))
        return errno.EINPROGRESS

    def getsockopt(self, *args: Any) -> int:
        return self.failed

    def close(self) -> None:
        self.network.open.discard(self)


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Any]:
    def use(
        what: str, rule: Any, slow: float = 0.0, jump: int = 0, **pauses: float
    ) -> tuple[Any, Network]:
        net = Network(rule)
        net.slow, net.jump = slow, jump
        net.pauses = {float(at[1:]): seconds for at, seconds in pauses.items()}
        toy = types.SimpleNamespace(
            socket=lambda *args: Try(net), AF_INET=0, SOCK_STREAM=0, SOL_SOCKET=0, SO_ERROR=0
        )
        monkeypatch.setattr(pod_entry, "socket", toy)
        monkeypatch.setattr(pod_entry, "select", types.SimpleNamespace(select=net.select))
        monkeypatch.setattr(pod_entry, "time", types.SimpleNamespace(monotonic=net.monotonic))
        monkeypatch.setenv(pod_entry.HOST, BRIDGE[0])
        monkeypatch.setenv(pod_entry.PORT, str(BRIDGE[1]))
        monkeypatch.setenv(pod_entry.API_HOST, API[0])
        monkeypatch.setenv(pod_entry.API_PORT, str(API[1]))
        return getattr(pod_entry, what)(), net

    return use


def _until(end: float, then: Any = None) -> Callable[[Any, float], Any]:
    """A policy that is active from a time."""
    return lambda address, start: start + 0.001 if start < end else then


@pytest.mark.parametrize("then", [None, "refused", "unreachable"])
def test_the_wait_ends_after_3_seconds_with_no_connection(
    then: Any, run: Callable[..., Any]
) -> None:
    active, net = run("settle", _until(0.5, then))
    assert active is True
    assert 3.4 <= net.now <= 3.8
    assert {address for address, _ in net.starts} == {API}
    # A new try starts each 0.1 seconds, also while earlier tries have no result.
    times = [start for _, start in net.starts]
    assert all(0.09 < b - a < 0.11 for a, b in itertools.pairwise(times))
    assert pod_entry.SETTLE == 3.0


def test_a_policy_that_is_active_from_the_start_also_needs_the_quiet_time(
    run: Callable[..., Any],
) -> None:
    active, net = run("settle", _until(0.0))
    assert active is True and 3.0 <= net.now <= 3.2


def test_a_try_that_connects_late_starts_the_quiet_time_again(run: Callable[..., Any]) -> None:
    """A try of the time 1 gets no answer and connects at the time 3.5. All other tries after
    the time 0.9 get no result."""

    def rule(address: Any, start: float) -> float | None:
        if start < 0.9:
            return start + 0.001
        return 3.5 if start < 1.05 else None

    active, net = run("settle", rule)
    assert active is True and 6.5 <= net.now <= 6.8


def test_a_policy_that_is_never_active_ends_the_wait_at_its_limit(
    run: Callable[..., Any],
) -> None:
    active, net = run("settle", _until(99.0))
    assert active is False and 30.0 <= net.now <= 30.3
    # 1 connection each 2.9 seconds is sufficient.
    active, net = run("settle", lambda address, start: start if start % 2.9 < 0.1 else None)
    assert active is False and 30.0 <= net.now <= 30.3


def test_a_pause_of_the_program_is_not_a_quiet_time(run: Callable[..., Any]) -> None:
    active, net = run("settle", _until(0.5), t1=5.0)
    # The pause ends at the time 6, and the quiet time starts there.
    assert active is True and 9.0 <= net.now <= 9.3


def test_one_long_step_is_not_a_quiet_time(
    monkeypatch: pytest.MonkeyPatch, run: Callable[..., Any]
) -> None:
    """On a slow computer, 1 step can be longer than the short quiet time of the toy cluster."""
    monkeypatch.setattr(pod_entry, "SETTLE", 0.05)
    active, net = run("settle", _until(99.0))
    assert active is False and 30.0 <= net.now <= 30.3


@pytest.mark.parametrize("slow", [0.05, 0.12, 0.4, 0.8])
def test_a_slow_program_reads_the_result_of_each_try(slow: float, run: Callable[..., Any]) -> None:
    """The start of a try can take longer than the time between 2 tries."""
    active, net = run("settle", _until(99.0), slow=slow)
    assert active is False and 30.0 <= net.now <= 31.0
    active, net = run("settle", _until(5.0), slow=slow)
    assert active is True and net.now >= 8.0 - slow
    # The probe starts 2 tries in each step.
    assert run("probe", _until(99.0), slow=slow / 2)[0] == 0
    only_api = run("probe", lambda to, at: at + 0.001 if to == API else None, slow=slow / 2)
    assert only_api[0] == pod_entry.REACHED
    assert run("probe", _until(5.0), slow=slow / 2)[0] == pod_entry.BLOCKED


def test_a_pause_at_any_read_of_the_clock_is_not_a_quiet_time(run: Callable[..., Any]) -> None:
    reads = run("settle", _until(99.0))[1].reads
    for jump in range(1, reads + 1):
        assert run("settle", _until(99.0), jump=jump)[0] is False, jump
    reads = run("settle", _until(0.5))[1].reads
    for jump in range(1, reads + 1):
        active, net = run("settle", _until(0.5), jump=jump)
        assert active is True and net.now >= 3.0, jump


def test_the_number_of_open_tries_has_a_limit(run: Callable[..., Any]) -> None:
    code, net = run("probe", lambda address, start: None)
    assert code == pod_entry.BLOCKED
    assert net.most == 2 * pod_entry.TRIES
    # The oldest try at the limit is older than the quiet time.
    assert pod_entry.TRIES * pod_entry.TRY > pod_entry.SETTLE


@pytest.mark.parametrize(
    ("bridge", "api", "code"),
    [
        (0.0, 0.0, 4),
        (0.5, 0.5, 4),
        (19.5, 19.5, 4),
        (20.5, 0.5, 0),
        (99.0, 99.0, 0),
        (0.0, 20.5, 5),
        (0.5, 99.0, 5),
    ],
)
def test_the_result_of_the_probe_comes_from_its_last_10_seconds(
    bridge: float, api: float, code: int, run: Callable[..., Any]
) -> None:
    def rule(address: Any, start: float) -> float | None:
        return start + 0.001 if start < (bridge if address == BRIDGE else api) else None

    found, net = run("probe", rule)
    assert found == code
    assert 30.0 <= net.now <= 30.3
    assert pod_entry.BLOCKED == pod_probe.BLOCKED_EXIT
    assert pod_entry.REACHED == pod_probe.API_EXIT


def test_a_probe_that_did_not_run_in_its_last_seconds_shows_nothing(
    run: Callable[..., Any],
) -> None:
    assert run("probe", _until(0.5), t25=3.0)[0] == 1
    # A pause before the last 10 seconds does not change the result.
    assert run("probe", _until(0.5), t5=3.0)[0] == pod_entry.BLOCKED


def test_the_runner_has_each_constant_1_time() -> None:
    """The toy cluster changes these values in the text of the runner."""
    text = inspect.getsource(pod_entry)
    for name in ("TRY", "GAP", "SETTLE", "SETTLE_LIMIT", "PROBE_CONNECT", "PROBE_RESULT"):
        assert text.count(f"\n{name} = ") == 1
