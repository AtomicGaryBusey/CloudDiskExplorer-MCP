from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from clouddiskexplorer_mcp.timeconv import convert, parse

UTC = timezone.utc


def _iso(when: datetime) -> str:
    """The reference rendering, from datetime itself (microsecond resolution)."""
    text = when.strftime("%Y-%m-%dT%H:%M:%S")
    if when.microsecond:
        text += f".{when.microsecond:06d}".rstrip("0")
    return text + "Z"


@pytest.mark.parametrize("ticks", [1, 10, 128317410373281280, 131000000000000000, 0x01D9F00000000000])
def test_filetime_agrees_with_datetime(ticks):
    expected = datetime(1601, 1, 1, tzinfo=UTC) + timedelta(microseconds=ticks // 10)
    got = convert(ticks, "filetime")["utc"]
    if ticks % 10:  # below a microsecond, datetime cannot say; the seventh digit is ours
        assert got.startswith(_iso(expected).rstrip("Z")) and got.endswith(f"{ticks % 10}Z")
    else:
        assert got == _iso(expected)


def test_filetime_from_evidence_bytes():
    # Tracy's drive, $IIJCV9H's deletion FILETIME. An evaluation agent decoded it by hand as 16:23:48.75Z,
    # matching the folder's exFAT btime; but exFAT keeps 10 ms, and the FILETIME itself says 48.752.
    for value, order in [("0x01CD5EB862C28100", "number"), ("0081c262b85ecd01", "le"), ("01cd5eb862c28100", "be")]:
        assert convert(parse(value, order), "filetime")["utc"] == "2012-07-10T16:23:48.752Z"


@pytest.mark.parametrize("fmt, value, epoch, unit_us", [
    ("unix", 1093453543, datetime(1970, 1, 1, tzinfo=UTC), 1_000_000),
    ("unix_ms", 1093453543123, datetime(1970, 1, 1, tzinfo=UTC), 1_000),
    ("unix_us", 1093453543123456, datetime(1970, 1, 1, tzinfo=UTC), 1),
    ("hfs", 3_300_000_000, datetime(1904, 1, 1, tzinfo=UTC), 1_000_000),
    ("cocoa", 600_000_000, datetime(2001, 1, 1, tzinfo=UTC), 1_000_000),
    ("webkit", 13_041_321_600_123_456, datetime(1601, 1, 1, tzinfo=UTC), 1),
])
def test_epoch_formats_agree_with_datetime(fmt, value, epoch, unit_us):
    assert convert(value, fmt)["utc"] == _iso(epoch + timedelta(microseconds=value * unit_us))


def test_fractional_seconds():
    assert convert(parse("600000000.5", "number"), "cocoa")["utc"] == _iso(
        datetime(2001, 1, 1, tzinfo=UTC) + timedelta(seconds=600000000.5))
    assert convert(parse("1093453543", "number"), "unix_ns")["utc"].startswith("1970-01-01T00:00:01.")


def test_dos_is_local_time_without_a_zone():
    date = ((2004 - 1980) << 9) | (8 << 5) | 19
    time = (16 << 11) | (50 << 5) | (36 // 2)
    out = convert((date << 16) | time, "dos")
    assert out["local"] == "2004-08-19T16:50:36" and "no zone" in out["note"]


def test_bad_values_are_errors_not_guesses():
    with pytest.raises(ValueError):
        parse("not a number", "number")
    with pytest.raises(ValueError):
        convert(0, "dos")  # month 0 does not exist


# -- from the review of 16e5419 -------------------------------------------------------------------

from decimal import Decimal


@pytest.mark.parametrize("value, fmt, unit", [
    ("1700000000000.5", "unix_ms", Decimal("0.001")),
    ("1.7e12", "unix_ms", Decimal("0.001")),
    ("1.33e17", "filetime", Decimal("1e-7")),
    ("1.335e16", "webkit", Decimal("1e-6")),
    ("1093453543123456.25", "unix_us", Decimal("1e-6")),
])
def test_fractional_values_are_in_the_formats_own_units(value, fmt, unit):
    epoch = {"filetime": datetime(1601, 1, 1, tzinfo=UTC), "webkit": datetime(1601, 1, 1, tzinfo=UTC)}.get(
        fmt, datetime(1970, 1, 1, tzinfo=UTC))
    seconds = Decimal(value) * unit
    whole = int(seconds)
    expected = (epoch + timedelta(seconds=whole)).strftime("%Y-%m-%dT%H:%M:%S")
    fraction = format((seconds - whole).quantize(Decimal("1e-9")), "f")[2:].rstrip("0")
    assert convert(parse(value, "number"), fmt)["utc"] == expected + (f".{fraction}" if fraction else "") + "Z"


@pytest.mark.parametrize("value, order", [("0x", "le"), ("  ", "be"), ("", "le"), ("nan", "number"), ("1e", "number")])
def test_empty_or_bad_input_is_an_error(value, order):
    with pytest.raises(ValueError):
        parse(value, order)


def test_hex_prefix_in_any_case():
    assert parse("0X0100", "le") == 1 and parse("0x0100", "be") == 256
