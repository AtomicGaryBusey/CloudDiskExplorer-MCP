"""Ask the person at a Windows computer with Windows Hello (PIN, fingerprint or face) whether a secret may be used.

Run as a process of its own (vault.approve: python -I -m clouddiskexplorer_mcp.hello), so that a fault in these calls is a
refusal and never the server's end. The request comes on stdin as JSON ({"message", "seconds"}); stdout gets one word of
ANSWERS, or "timeout" or "failed". Only "Verified" approves. Another program of the same account can click an ordinary message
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
TOO_LONG = "TooLong"  # this program's own: the text would not be seen whole, here or in Windows' prompt
TEXT_SIZE = (816, 560)
# What Windows Hello's prompt shows with no scrolling, OK being there from the start: about 18 lines of 57 to 65 characters on
# RTX's screen (2026-12-31). Less here, as a smaller screen or larger text shows less.
LINES, LINE = 16, 50
AVAILABILITY = (READY, *ANSWERS[1:5])
_CLASS = "Windows.Security.Credentials.UI.UserConsentVerifier"
_STATICS, _INTEROP = "af4f3f91-564c-4ddc-b8b5-973447627c65", "39e050c3-4e74-441a-8dc0-b81104df949c"
_ASYNC_INFO = "00000036-0000-0000-c000-000000000046"
CANCEL_SECONDS = 5  # for Windows to take its prompt away, once the time is up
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
        """The operation's result; None where the time ran out. It is then cancelled, and its end is waited for before the
        window goes: a prompt had stayed on the screen with nobody listening (RTX). A later answer is never read."""
        c, pointer = self.c, self.c.c_void_p
        info, status, message = pointer(), c.c_int(), self.w.MSG()
        self.call(operation, 0, c.byref(self.guid(_ASYNC_INFO)), c.byref(info), types=(pointer, pointer))
        end, cancelled = time.monotonic() + seconds, False
        while True:
            while self.user32.PeekMessageW(c.byref(message), None, 0, 0, 1):
                self.user32.TranslateMessage(c.byref(message))
                self.user32.DispatchMessageW(c.byref(message))
            self.call(info, 7, c.byref(status), types=(pointer,))  # get_Status
            if status.value or (cancelled and time.monotonic() >= end):
                break
            if time.monotonic() >= end:
                self.call(info, 9)  # Cancel
                end, cancelled = time.monotonic() + CANCEL_SECONDS, True
            time.sleep(0.03)
        if cancelled:
            return None
        if status.value != COMPLETED:
            return -1
        result = c.c_int(-1)
        self.call(operation, 8, c.byref(result), types=(pointer,))  # GetResults
        return result.value

    def available(self) -> str:
        operation = self.c.c_void_p()
        self.call(self.factory(_STATICS), 6, self.c.byref(operation), types=(self.c.c_void_p,))
        return word(self.wait(operation, 10), AVAILABILITY)

    def fits(self, control: Any, text: str) -> bool:
        """Whether the control shows the whole text, by its own font: nobody approves what they cannot see all of."""
        c, w = self.c, self.w
        self.user32.GetDC.restype, self.user32.GetDC.argtypes = w.HDC, [w.HWND]
        self.user32.ReleaseDC.argtypes = [w.HWND, w.HDC]
        self.user32.DrawTextW.argtypes = [w.HDC, w.LPCWSTR, c.c_int, c.POINTER(w.RECT), w.UINT]
        drawn = self.user32.GetDC(control)
        if not drawn:
            return False
        try:
            box = w.RECT(0, 0, TEXT_SIZE[0], 0)
            # Measured only: CALCRECT, WORDBREAK, EXPANDTABS, NOPREFIX, EDITCONTROL
            high = self.user32.DrawTextW(drawn, text, -1, c.byref(box), 0x400 | 0x10 | 0x40 | 0x800 | 0x2000)
            return 0 < high <= TEXT_SIZE[1] and box.right <= TEXT_SIZE[0]
        finally:
            self.user32.ReleaseDC(control, drawn)

    def ask(self, message: str, seconds: float) -> str:
        if lines(message) > LINES:
            return TOO_LONG
        c, w, pointer = self.c, self.w, self.c.c_void_p
        create = self.user32.CreateWindowExW
        create.restype = w.HWND
        create.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[c.c_int] * 4, w.HWND, pointer, pointer, pointer]
        # Topmost; a title bar, visible, WS_CLIPCHILDREN: without that, the window paints over its text once Windows Hello
        # disables it (RTX: a blank window). In it the whole text, as Microsoft's pages do not say how much of it Windows Hello shows
        # (a child, visible, SS_NOPREFIX: "&" is shown as it is).
        window = create(8, "Static", "Cloud Disk Explorer MCP: use a secret?", 0x12C80000, 20, 20, 860, 620, None, None, None, None)
        if not window:
            return "failed"
        try:
            # SS_EDITCONTROL: a run without spaces is broken, not cut at the edge (RTX measured both).
            shown = create(0, "Static", message, 0x50002080, 12, 12, *TEXT_SIZE, window, None, None, None)
            if not shown:
                return "failed"
            if not self.fits(shown, message):
                return TOO_LONG
            self.user32.SetForegroundWindow.argtypes = self.user32.DestroyWindow.argtypes = [w.HWND]
            self.user32.SetForegroundWindow(window)
            operation = pointer()
            iid = self.guid(operation_iid(f"enum({_CLASS.rpartition('.')[0]}.UserConsentVerificationResult;i4)"))
            self.call(self.factory(_INTEROP), 6, window, self.string(message), c.byref(iid), c.byref(operation),
                      types=(w.HWND, pointer, pointer, pointer))
            result = self.wait(operation, seconds)
            return "timeout" if result is None else word(result, ANSWERS)
        finally:
            self.user32.DestroyWindow(window)


def main() -> int:
    """`--check` says whether Windows Hello could ask, and shows nothing."""
    try:
        windows = _Windows()
        answer = windows.available()
        if "--check" not in sys.argv[1:] and answer == READY:
            request = json.loads(sys.stdin.buffer.read())
            answer = windows.ask(str(request["message"]), float(request["seconds"]))
    except Exception:  # noqa: BLE001 - whatever it was, nobody approved
        answer = "failed"
    print(answer, flush=True)
    return 0 if answer in ("Verified", READY) else 1


if __name__ == "__main__":
    sys.exit(main())
