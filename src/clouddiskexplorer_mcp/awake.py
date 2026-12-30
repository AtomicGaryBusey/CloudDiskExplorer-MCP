"""Hold off the computer's idle sleep while a call works for more than a minute (macOS only, as yet).

A long byte search, hash or range export runs in this process, not as a job of cdexp's, so cdexp's own hold does not cover it. The hold is
/usr/bin/caffeinate -i: idle sleep alone, so the display may go dark, and a closed lid or a person's own choice still sleeps. It ends with
the call, and with this server however that ends (-w). It is never a reason for a call to fail.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys

AFTER = 60.0  # seconds: a shorter call never starts a process
CAFFEINATE = "/usr/bin/caffeinate"
HERE = sys.platform == "darwin"

_calls = 0
_timer: asyncio.TimerHandle | None = None
_holder: subprocess.Popen[bytes] | None = None


def _hold() -> None:
    global _holder
    try:
        _holder = subprocess.Popen([CAFFEINATE, "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass  # the call goes on, as it would without a hold


def begin() -> None:
    """A call begins. The first of those under way starts the minute; pair each begin with one end."""
    global _calls, _timer
    _calls += 1
    if _calls == 1 and HERE:
        _timer = asyncio.get_running_loop().call_later(AFTER, _hold)


def end() -> None:
    """A call ends. The last of those under way lets the computer sleep again."""
    global _calls, _timer, _holder
    _calls -= 1
    if _calls:
        return
    if _timer is not None:
        _timer.cancel()
        _timer = None
    if _holder is not None:
        _holder.kill()
        _holder.wait()  # it was killed: this only collects it
        _holder = None
