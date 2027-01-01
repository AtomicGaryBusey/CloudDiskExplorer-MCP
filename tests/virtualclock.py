"""A clock for tests of waits: time passes only while the event loop has nothing to do but wait, and then at once.

With the real clock a test of short waits also measures the computer: a pause of 0.1 s of the process failed eight tests of
test_stall.py (2027-01-01). Here a pause changes nothing, and a wait of 30 s takes none. Real work in another thread
(asyncio.to_thread) is waited for, and takes no time by this clock. Not for a test that talks to a real server."""

from __future__ import annotations

import asyncio
import time


def install(monkeypatch, *modules_clocks) -> None:
    """In a running loop: time.monotonic, which the loop's own timers go by too, and each (module, name) given, are the
    virtual clock until the test ends."""
    loop = asyncio.get_running_loop()
    now = [time.monotonic()]
    working = [0]  # threads at work
    select, run = loop._selector.select, loop.run_in_executor

    def clock() -> float:
        return now[0]

    def virtual(timeout=None):
        if timeout is None or timeout <= 0:
            return select(timeout)
        if working[0]:  # a thread is at work: its end comes before any timer
            return select(None)
        events = select(0)
        if not events:
            now[0] += timeout
        return events

    def tracked(executor, func, *args):
        future = run(executor, func, *args)
        working[0] += 1
        future.add_done_callback(lambda _: working.__setitem__(0, working[0] - 1))
        return future

    monkeypatch.setattr(loop._selector, "select", virtual)
    monkeypatch.setattr(loop, "run_in_executor", tracked)
    monkeypatch.setattr(time, "monotonic", clock)
    for module, name in modules_clocks:
        monkeypatch.setattr(module, name, clock)
