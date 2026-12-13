"""The time limit for the stop of a server in the tests (#852)."""

import socketserver
import threading

import pytest
import server_stop
from toy_agent import ToyAgent


def test_a_server_that_does_not_stop_gives_its_name_and_the_stack_of_each_thread() -> None:
    agent, waits, release = ToyAgent(), threading.Event(), threading.Event()

    def block() -> None:
        waits.set()
        release.wait(60)

    # The thread of the server waits here, as in an accept that gets no connection.
    agent.service_actions = block  # type: ignore[method-assign]
    assert waits.wait(10)
    stop = server_stop.limited(socketserver.BaseServer.shutdown, 0.3)
    try:
        with pytest.raises(AssertionError) as error:
            stop(agent)
    finally:
        release.set()
        agent.shutdown()
        agent.server_close()
    text = str(error.value)
    port = agent.server_address[1]
    assert text.startswith(
        f"the server toy_agent.ToyAgent at ('127.0.0.1', {port}) did not stop in 0.3 s\n"
    )
    assert "Thread MainThread:" in text and "in serve_forever" in text


def test_each_server_of_the_tests_has_the_time_limit() -> None:
    assert socketserver.BaseServer.shutdown.__module__ == "server_stop"
    agent = ToyAgent()
    agent.shutdown()
    agent.server_close()
