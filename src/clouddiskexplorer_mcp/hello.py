"""Ask the person at a Windows computer with Windows Hello (PIN, fingerprint or face) whether a secret may be used.

Run as a process of its own (vault.approve: python -I -m clouddiskexplorer_mcp.hello), so that a fault in these calls is a
refusal and never the server's end. The request comes on stdin as JSON ({"message", "seconds"}); stdout gets one word of
ANSWERS, or "timeout" or "failed". Only "Verified" approves. After "timeout" this process stays until the prompt is gone:
no call here takes it away (ask). Another program of the same account can click an ordinary message
box (measured on Windows ARM64, 2026-12-31): it cannot give the PIN, the finger or the face. But a face is recognised with no
act of the person, who then has only to press OK. An ordinary program of the same account could not press it in our tests, by
mouse, Enter key or UI Automation (the same day, Windows 11 ARM64, build 28000): the prompt's process is a little above it. One
run as administrator, or with UIAccess, was not tried.

Windows.Security.Credentials.UI.UserConsentVerifier, by ctypes: IIDs, method order and enum values as in Microsoft's pages and
its windows-rs (read 2026-12-31). The window that the prompt belongs to is made here, as this process has none (Windows 11,
build 22000 and later: an older one has no such call, and that is a refusal too).
"""

from __future__ import annotations

import json
import sys
import textwrap
import time
import unicodedata
import uuid
from typing import Any

ANSWERS = ("Verified", "DeviceNotPresent", "NotConfiguredForUser", "DisabledByPolicy", "DeviceBusy", "RetriesExhausted", "Canceled")
READY = "Available"
TOO_LONG = "TooLong"  # this program's own: the text would not be seen whole in Windows' prompt
TITLE = "Cloud Disk Explorer MCP: use a secret?"
READ = "An AI agent asks to use a secret. Read the request in the prompt of Windows before you approve it."
LATE = "TIME IS UP: this request was refused, and nothing was used. Please close the prompt of Windows (Cancel)."
# What Windows Hello's prompt shows with no scrolling, OK being there from the start: about 18 lines of 57 to 65 characters on
# RTX's screen (2026-12-31). Less here, as a smaller screen or larger text shows less.
LINES, LINE = 16, 50
BUSY = "Busy"  # this program's own: another of these processes still has its prompt on the screen
MUTEX = "Local\\clouddiskexplorer-mcp-hello"  # in this person's session: a server started again, or a second one, sees it too
AVAILABILITY = (READY, *ANSWERS[1:5])
_CLASS = "Windows.Security.Credentials.UI.UserConsentVerifier"
_STATICS, _INTEROP = "af4f3f91-564c-4ddc-b8b5-973447627c65", "39e050c3-4e74-441a-8dc0-b81104df949c"
_ASYNC_INFO = "00000036-0000-0000-c000-000000000046"
COMPLETED = 1  # AsyncStatus: Started, Completed, Canceled, Error


def operation_iid(of: str) -> uuid.UUID:
    """The IID of IAsyncOperation<of>, by the Windows Runtime's rule for a generic interface."""
    return uuid.uuid5(uuid.UUID("11f47ad5-7b73-42c0-abae-878b1e16adee"), f"pinterface({{9fc2b0bb-e446-44e2-aa61-9cab8f636af2}};{of})")


def word(value: Any, words: tuple[str, ...]) -> str:
    return words[value] if type(value) is int and 0 <= value < len(words) else "failed"


def lines(text: str) -> int:
    """About how many lines the text takes in the prompt, rather too many than too few: a wide character counts as two."""
    wide = "".join("xx" if c in "mwMW@%" or ord(c) > 126 else c for c in text if unicodedata.category(c) != "Mn")
    return sum(len(textwrap.wrap(line, LINE, drop_whitespace=False)) or 1 for line in wide.split("\n"))


class _Windows:
    """The calls, on the thread that made this: it also runs the window's messages while it waits."""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self.c, self.w = ctypes, wintypes
        self.combase = ctypes.OleDLL("combase")  # a failed HRESULT raises OSError
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.combase.RoInitialize(0)  # single-threaded: this thread pumps the messages

        class Guid(ctypes.Structure):
            _fields_ = [("bytes", ctypes.c_byte * 16)]
        self.Guid = Guid

    def guid(self, iid: Any) -> Any:
        return self.Guid.from_buffer_copy(uuid.UUID(str(iid)).bytes_le)

    def string(self, text: str) -> Any:
        made = self.c.c_void_p()
        self.combase.WindowsCreateString(self.c.c_wchar_p(text), len(text.encode("utf-16-le")) // 2, self.c.byref(made))
        return made

    def call(self, of: Any, slot: int, *args: Any, types: tuple[Any, ...] = ()) -> None:
        """The method at `slot` of the object's table (IUnknown has 0 to 2, IInspectable 3 to 5)."""
        pointer = self.c.c_void_p
        table = self.c.cast(self.c.cast(of, self.c.POINTER(pointer))[0], self.c.POINTER(pointer))
        self.c.WINFUNCTYPE(self.c.HRESULT, pointer, *types)(table[slot])(of, *args)

    def factory(self, iid: str) -> Any:
        made = self.c.c_void_p()
        self.combase.RoGetActivationFactory(self.string(_CLASS), self.c.byref(self.guid(iid)), self.c.byref(made))
        return made

    def wait(self, operation: Any, seconds: float) -> int | None:
        """The operation's result; None where the time ran out (it goes on)."""
        c, pointer = self.c, self.c.c_void_p
        info, status, message = pointer(), c.c_int(), self.w.MSG()
        self.call(operation, 0, c.byref(self.guid(_ASYNC_INFO)), c.byref(info), types=(pointer, pointer))
        end = time.monotonic() + seconds
        while True:
            while self.user32.PeekMessageW(c.byref(message), None, 0, 0, 1):
                self.user32.TranslateMessage(c.byref(message))
                self.user32.DispatchMessageW(c.byref(message))
            self.call(info, 7, c.byref(status), types=(pointer,))  # get_Status
            if status.value:
                break
            if time.monotonic() >= end:
                return None
            time.sleep(0.03)
        if status.value != COMPLETED:
            return -1
        result = c.c_int(-1)
        self.call(operation, 8, c.byref(result), types=(pointer,))  # GetResults
        return result.value

    def alone(self) -> bool:
        """Whether no other process of this program is at work; if so, it is this one until it ends."""
        kernel32 = self.c.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = self.w.HANDLE
        kernel32.CreateMutexW.argtypes = [self.c.c_void_p, self.w.BOOL, self.w.LPCWSTR]
        self.c.set_last_error(0)
        made = kernel32.CreateMutexW(None, False, MUTEX)  # never closed: Windows does that as this process ends
        return bool(made) and self.c.get_last_error() != 183  # ERROR_ALREADY_EXISTS

    def available(self) -> str:
        operation = self.c.c_void_p()
        self.call(self.factory(_STATICS), 6, self.c.byref(operation), types=(self.c.c_void_p,))
        return word(self.wait(operation, 10), AVAILABILITY)

    def ask(self, message: str, seconds: float) -> str:
        if lines(message) > LINES:
            return TOO_LONG
        c, w, pointer = self.c, self.w, self.c.c_void_p
        create = self.user32.CreateWindowExW
        create.restype = w.HWND
        create.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[c.c_int] * 4, w.HWND, pointer, pointer, pointer]
        # Windows Hello needs a window of ours, disables it and lies over its middle (RTX). So that one is small, in the middle of
        # the screen, and what we say is in another, a strip at the top. The request itself is in Windows' prompt only, whole
        # (LINES). Both topmost, with a title bar, visible; SS_WHITERECT, or a window draws its title as text too.
        across, down = self.user32.GetSystemMetrics(0), self.user32.GetSystemMetrics(1)
        strip = create(8, "Static", TITLE, 0x12C80006, max(0, (across - 860) // 2), 0, 860, 80, None, None, None, None)
        if not strip:
            return "failed"
        window = None
        try:
            shown = create(0, "Static", READ, 0x50000080, 12, 12, 820, 24, strip, None, None, None)
            window = create(8, "Static", TITLE, 0x12C80006, max(0, (across - 300) // 2), max(0, (down - 60) // 2), 300, 60,
                            None, None, None, None)
            if not shown or not window:
                return "failed"
            self.user32.SetForegroundWindow.argtypes = self.user32.DestroyWindow.argtypes = [w.HWND]
            self.user32.SetWindowTextW.argtypes = [w.HWND, w.LPCWSTR]
            self.user32.SetForegroundWindow(window)
            operation = pointer()
            iid = self.guid(operation_iid(f"enum({_CLASS.rpartition('.')[0]}.UserConsentVerificationResult;i4)"))
            self.call(self.factory(_INTEROP), 6, window, self.string(message), c.byref(iid), c.byref(operation),
                      types=(w.HWND, pointer, pointer, pointer))
            result = self.wait(operation, seconds)
            if result is not None:
                return word(result, ANSWERS)
            # Cancelling ends this side only: Windows' prompt stays until the person closes it (RTX, live). So the refusal is
            # given now, the window says so, and this process ends with the prompt: the server asks nothing meanwhile.
            print("timeout", flush=True)
            for told in (strip, shown):
                self.user32.SetWindowTextW(told, LATE)
            self.wait(operation, float("inf"))  # whatever it gives: never read
            return ""
        finally:
            for made in filter(None, (window, strip)):
                self.user32.DestroyWindow(made)


def main() -> int:
    """`--check` says whether Windows Hello could ask, and shows nothing."""
    try:
        windows = _Windows()
        asks = "--check" not in sys.argv[1:]
        answer = windows.available() if not asks or windows.alone() else BUSY
        if asks and answer == READY:
            request = json.loads(sys.stdin.buffer.read())
            answer = windows.ask(str(request["message"]), float(request["seconds"]))
    except Exception:  # noqa: BLE001 - whatever it was, nobody approved
        answer = "failed"
    if answer:
        print(answer, flush=True)
    return 0 if answer in ("Verified", READY) else 1


if __name__ == "__main__":
    sys.exit(main())
