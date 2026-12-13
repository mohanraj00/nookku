"""A time limit for the stop of a server in the tests (#852)."""

from __future__ import annotations

import socketserver
import sys
import threading
import traceback
from collections.abc import Callable

# A stop needs some milliseconds. A handler of a server with one thread can need 10 s.
LIMIT = 30.0

Stop = Callable[[socketserver.BaseServer], None]


def stacks() -> str:
    """The stack of each thread of this process."""
    names = {thread.ident: thread.name for thread in threading.enumerate()}
    return "\n".join(
        f"Thread {names.get(ident, ident)}:\n{''.join(traceback.format_stack(frame))}"
        for ident, frame in sys._current_frames().items()
    )


def limited(stop: Stop, limit: float = LIMIT) -> Stop:
    """`BaseServer.shutdown` waits for `serve_forever` with no limit. Return a stop that raises
    an AssertionError after `limit` seconds. The error names the server and gives the stack of
    each thread."""

    def shutdown(self: socketserver.BaseServer) -> None:
        waiter = threading.Thread(target=stop, args=(self,), name="server stop", daemon=True)
        waiter.start()
        waiter.join(limit)
        if waiter.is_alive():
            name = f"{type(self).__module__}.{type(self).__qualname__}"
            raise AssertionError(
                f"the server {name} at {self.server_address} did not stop in {limit:g} s\n"
                f"{stacks()}"
            )

    return shutdown
