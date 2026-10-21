"""Raw timestamps found in evidence bytes, as RFC 3339 UTC: FILETIME, Unix, HFS+, Cocoa, WebKit, DOS.

Agents reading a Recycle Bin $I record, a registry value or a prefetch file meet these as integers or
as little-endian bytes. Arithmetic is on integers, so FILETIME keeps its 100 ns resolution.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

TimeFormat = Literal["filetime", "unix", "unix_ms", "unix_us", "unix_ns", "hfs", "cocoa", "webkit", "dos"]
ByteOrder = Literal["number", "le", "be"]

# Units per second, and the epoch, of each format counted from an epoch.
_SCALES: dict[str, tuple[int, datetime]] = {
    "filetime": (10_000_000, datetime(1601, 1, 1, tzinfo=timezone.utc)),
    "webkit": (1_000_000, datetime(1601, 1, 1, tzinfo=timezone.utc)),
    "unix": (1, datetime(1970, 1, 1, tzinfo=timezone.utc)),
    "unix_ms": (1_000, datetime(1970, 1, 1, tzinfo=timezone.utc)),
    "unix_us": (1_000_000, datetime(1970, 1, 1, tzinfo=timezone.utc)),
    "unix_ns": (1_000_000_000, datetime(1970, 1, 1, tzinfo=timezone.utc)),
    "hfs": (1, datetime(1904, 1, 1, tzinfo=timezone.utc)),
    "cocoa": (1, datetime(2001, 1, 1, tzinfo=timezone.utc)),
}
_DIGITS = {1: 0, 1_000: 3, 1_000_000: 6, 10_000_000: 7, 1_000_000_000: 9}


def parse(value: str, byte_order: ByteOrder) -> int | float:
    """A decimal or 0x number, or (byte_order le/be) hex bytes as an unsigned integer."""
    text = value.strip().replace(" ", "")
    if byte_order != "number":
        raw = bytes.fromhex(text.removeprefix("0x"))
        return int.from_bytes(raw, "little" if byte_order == "le" else "big")
    if text.lower().startswith(("0x", "-0x")):
        return int(text, 16)
    return float(text) if any(c in text for c in ".eE") else int(text)


def convert(value: int | float, fmt: TimeFormat) -> dict:
    if fmt == "dos":
        return _dos(int(value))
    scale, epoch = _SCALES[fmt]
    if isinstance(value, float):  # Cocoa and some Unix values carry fractional seconds
        ticks, scale = round(value * 1_000_000 * scale), scale * 1_000_000
    else:
        ticks = value
    seconds, fraction = divmod(ticks, scale)
    when = epoch + timedelta(seconds=seconds)
    digits = _DIGITS.get(scale, len(str(scale)) - 1)
    text = when.strftime("%Y-%m-%dT%H:%M:%S")
    if fraction and digits:
        text += "." + str(fraction * 10 ** digits // scale).rjust(digits, "0").rstrip("0")
    return {"utc": text + "Z"}


def _dos(value: int) -> dict:
    """FAT's packed date and time: date in the high 16 bits, time in the low 16 (as a directory entry's
    time and date words read as one little-endian 32-bit value). Two-second resolution, no time zone."""
    date, time = value >> 16, value & 0xFFFF
    when = datetime(1980 + (date >> 9), (date >> 5) & 0xF, date & 0x1F, time >> 11, (time >> 5) & 0x3F,
                    (time & 0x1F) * 2)
    return {"local": when.strftime("%Y-%m-%dT%H:%M:%S"),
            "note": "FAT stores local time with no zone: this is the clock of the machine that wrote it"}
