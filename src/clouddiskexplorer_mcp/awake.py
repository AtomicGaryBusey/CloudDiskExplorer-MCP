"""Hold off the computer's idle sleep while a call works for more than a minute (macOS and Windows).

A long byte search, hash or range export runs in this process, not as a job of cdexp's, so cdexp's own hold (cdexp/awake.py) does not cover
it. Idle sleep alone is held off: the display may go dark, and a closed lid or a person's own choice still sleeps. It ends with the call,
and with this server however that ends. CDEXP_ALLOW_SLEEP=1 turns it off, here as in cdexp. It is never a reason for a call to fail. Linux
is left alone, as cdexp leaves it: a desktop's idle sleep is its session manager's.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys

AFTER = 60.0  # seconds: a shorter call asks for nothing
ALLOW_SLEEP_ENV = "CDEXP_ALLOW_SLEEP"
CAFFEINATE = "/usr/bin/caffeinate"
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
PLATFORM = sys.platform

_calls = 0
_timer: asyncio.TimerHandle | None = None
_holder: subprocess.Popen[bytes] | None = None
_asked = False  # of Windows


def _ask_windows(state: int) -> int:
    """The state asked for before this. Windows ties it to the thread that asks: always the event loop's here, which stays."""
    import ctypes

    ask = ctypes.WinDLL("kernel32").SetThreadExecutionState
    ask.argtypes, ask.restype = [ctypes.c_uint32], ctypes.c_uint32
    return ask(state)


def _hold() -> None:
    global _holder, _asked
    if PLATFORM == "win32":
        _ask_windows(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        _asked = True
        return
    try:  # -w: it ends with this process
        _holder = subprocess.Popen([CAFFEINATE, "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass  # the call goes on, as it would without a hold


def begin() -> None:
    """A call begins. The first of those under way starts the minute; pair each begin with one end."""
    global _calls, _timer
    _calls += 1
    if _calls == 1 and PLATFORM in ("darwin", "win32") and os.environ.get(ALLOW_SLEEP_ENV) != "1":
        _timer = asyncio.get_running_loop().call_later(AFTER, _hold)


def end() -> None:
    """A call ends. The last of those under way lets the computer sleep again."""
    global _calls, _timer, _holder, _asked
    _calls -= 1
    if _calls or _timer is None:
        return
    _timer.cancel()
    _timer = None
    if _asked:
        _ask_windows(ES_CONTINUOUS)
        _asked = False
    if _holder is not None:
        _holder.kill()
        _holder.wait()  # it was killed: this only collects it
        _holder = None
