"""Raw timestamps found in evidence bytes, as RFC 3339 UTC: FILETIME, Unix, HFS+, Cocoa, WebKit, DOS.

Agents reading a Recycle Bin $I record, a registry value or a prefetch file meet these as integers or
as little-endian bytes. Arithmetic is on integers, so FILETIME keeps its 100 ns resolution.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import ROUND_FLOOR, Decimal, InvalidOperation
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


def parse(value: str, byte_order: ByteOrder) -> int | Decimal:
    """A decimal or 0x number (a fraction, or e-notation, as an exact Decimal), or (byte_order le/be) hex
    bytes as an unsigned integer."""
    text = value.strip().replace(" ", "")
    if byte_order != "number":
        digits = text[2:] if text[:2].lower() == "0x" else text
        if not digits:
            raise ValueError("no hex bytes")
        return int.from_bytes(bytes.fromhex(digits), "little" if byte_order == "le" else "big")
    if text[:2].lower() == "0x" or text[:3].lower() == "-0x":
        return int(text, 16)
    try:
        return int(text)
    except ValueError:
        try:
            number = Decimal(text)
        except InvalidOperation:  # an ArithmeticError, not a ValueError
            raise ValueError(f"not a number: {value!r}") from None
        if not number.is_finite():
            raise ValueError(f"not a finite number: {value}")
        return number


def convert(value: int | Decimal | float, fmt: TimeFormat) -> dict:
    if fmt == "dos":
        return _dos(int(value))
    scale, epoch = _SCALES[fmt]
    # Exact arithmetic: the value counts units of 1/scale second, a fraction of one unit included.
    seconds_exact = Decimal(value) / scale if not isinstance(value, int) else None
    if seconds_exact is None:
        seconds, fraction = divmod(value, scale)
        digits = _DIGITS[scale]
        frac_text = str(fraction * 10 ** digits // scale).rjust(digits, "0").rstrip("0") if fraction and digits else ""
    else:
        seconds = int(seconds_exact.to_integral_value(rounding=ROUND_FLOOR))
        fraction = seconds_exact - seconds
        # Engineering review D-904: rounded, .9999999999 became 1.000000000 and [2:] dropped the carry (a second
        # early). Cut to nanoseconds instead, as the integer path's // does: never past the true time.
        frac_text = (format(fraction.quantize(Decimal("1e-9"), rounding=ROUND_FLOOR), "f")[2:].rstrip("0")
                     if fraction else "")
    when = epoch + timedelta(seconds=seconds)
    text = when.strftime("%Y-%m-%dT%H:%M:%S")
    return {"utc": text + (f".{frac_text}" if frac_text else "") + "Z"}


def _dos(value: int) -> dict:
    """FAT's packed date and time: date in the high 16 bits, time in the low 16 (as a directory entry's
    time and date words read as one little-endian 32-bit value). Two-second resolution, no time zone."""
    if not 0 <= value <= 0xFFFFFFFF:  # hunt 2, item 5: eight bytes copied where four were meant gave a year past 2107
        raise ValueError("a FAT date and time is one 32-bit value (4 bytes)")
    date, time = value >> 16, value & 0xFFFF
    when = datetime(1980 + (date >> 9), (date >> 5) & 0xF, date & 0x1F, time >> 11, (time >> 5) & 0x3F,
                    (time & 0x1F) * 2)
    return {"local": when.strftime("%Y-%m-%dT%H:%M:%S"),
            "note": "FAT stores local time with no zone: this is the clock of the machine that wrote it"}
