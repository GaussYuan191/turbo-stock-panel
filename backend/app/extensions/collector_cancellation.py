"""Cooperative cancellation for bounded synchronous I/O inside an extension pull."""

from contextlib import contextmanager
from contextvars import ContextVar
from threading import Event

# asyncio.to_thread copies the parent context. A provider spawning its own threads
# must capture the event before handing the work off to its executor.
current_collector_stop: ContextVar[Event | None] = ContextVar("collector_stop", default=None)


@contextmanager
def collector_run_scope():
    stop = Event()
    token = current_collector_stop.set(stop)
    try:
        yield
    finally:
        # Cancelling asyncio.wait_for cannot stop a synchronous worker by itself.
        stop.set()
        current_collector_stop.reset(token)
