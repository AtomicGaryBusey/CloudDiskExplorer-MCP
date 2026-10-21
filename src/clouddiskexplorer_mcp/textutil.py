"""Bytes from a disk, as text an agent can read: encoding detection, a strings view, and search.

Evidence is often UTF-16 (Windows logs, registry strings) or a Windows code page, and a read is cut at
max_bytes, which can split a UTF-8 character. Strict UTF-8-or-base64 turned all of that into base64.
"""

from __future__ import annotations

import base64
import re
from typing import Iterator, Literal

Encoding = Literal["auto", "utf-8", "utf-16le", "utf-16be", "cp1252", "latin-1", "base64", "hex", "strings"]

# Bytes cp1252 leaves undefined; text in that code page does not contain them.
_CP1252_UNDEFINED = frozenset(b"\x81\x8d\x8f\x90\x9d")
_TEXT_CONTROLS = frozenset(b"\t\n\r\x0c")
STRINGS_MAX = 2000


def _utf8(data: bytes) -> str | None:
    """UTF-8, allowing a character cut off at the end of the read."""
    for cut in range(4):
        try:
            return data[: len(data) - cut].decode("utf-8") if cut else data.decode("utf-8")
        except UnicodeDecodeError as exc:
            if exc.start < len(data) - 3:  # an error before the last few bytes: not UTF-8
                return None
    return None


def _looks_utf16le(data: bytes) -> bool:
    """UTF-16LE text in mostly Latin script: a zero high byte in most pairs, and few zero low bytes."""
    pairs = len(data) // 2
    if pairs < 2:
        return False
    high_zero = sum(1 for i in range(1, pairs * 2, 2) if data[i] == 0)
    low_zero = sum(1 for i in range(0, pairs * 2, 2) if data[i] == 0)
    if high_zero < 0.6 * pairs or low_zero > 0.1 * pairs:
        return False
    # Little-endian integers of small values have the same shape: require the text to read as text.
    return _readable(data[: pairs * 2].decode("utf-16-le", errors="replace"))


def _readable(text: str) -> bool:
    """Text a person would call text: at least 90% printable characters or whitespace."""
    return sum(1 for c in text if c.isprintable() or c in "\t\r\n\x0c") >= 0.9 * len(text)


def _mostly_text(data: bytes) -> bool:
    """Single-byte text in a Windows code page: no NULs, no undefined bytes, hardly any controls."""
    if not data or 0 in data:
        return False
    controls = sum(1 for b in data if (b < 0x20 and b not in _TEXT_CONTROLS) or b == 0x7F or b in _CP1252_UNDEFINED)
    return controls <= len(data) // 100


def decode(data: bytes, encoding: Encoding = "auto", base_offset: int = 0) -> dict:
    """{"encoding": what was used, "data": text} or, for "strings", {"encoding": "strings", "strings": [...]}."""
    if encoding == "strings":
        found = list(strings(data, base_offset=base_offset))
        out: dict = {"encoding": "strings", "strings": found[:STRINGS_MAX]}
        if len(found) > STRINGS_MAX:
            out["strings_total"] = len(found)
        return out
    if encoding == "base64":
        return {"encoding": "base64", "data": base64.b64encode(data).decode("ascii")}
    if encoding == "hex":
        return {"encoding": "hex", "data": data.hex()}
    if encoding != "auto":
        codec = {"utf-16le": "utf-16-le", "utf-16be": "utf-16-be"}.get(encoding, encoding)
        return {"encoding": encoding, "data": data.decode(codec, errors="replace")}
    if data.startswith(b"\xef\xbb\xbf"):
        text = _utf8(data[3:])
        if text is not None:
            return {"encoding": "utf-8", "bom": True, "data": text}
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        codec = "utf-16-le" if data[:2] == b"\xff\xfe" else "utf-16-be"
        body = data[2: 2 + (len(data) - 2) // 2 * 2]
        return {"encoding": codec.replace("-le", "le").replace("-be", "be"), "bom": True,
                "data": body.decode(codec, errors="replace")}
    # Before UTF-8: ASCII text in UTF-16LE is valid UTF-8 too (a NUL after every character), while real
    # UTF-8 text almost never has a NUL in every other byte.
    if _looks_utf16le(data):
        return {"encoding": "utf-16le", "data": data[: len(data) // 2 * 2].decode("utf-16-le", errors="replace")}
    text = _utf8(data)
    if text is not None and _readable(text):
        return {"encoding": "utf-8", "data": text}
    if _mostly_text(data):
        return {"encoding": "cp1252", "data": data.decode("cp1252", errors="replace")}
    return {"encoding": "base64", "data": base64.b64encode(data).decode("ascii")}


_ASCII_RUN = re.compile(rb"[\x20-\x7e\t]{4,}")
_UTF16_RUN = re.compile(rb"(?:[\x20-\x7e\t]\x00){4,}")


def strings(data: bytes, min_length: int = 4, base_offset: int = 0) -> Iterator[dict]:
    """Printable ASCII runs and UTF-16LE runs of at least min_length characters, in offset order."""
    ascii_run = _ASCII_RUN if min_length == 4 else re.compile(rb"[\x20-\x7e\t]{%d,}" % min_length)
    utf16_run = _UTF16_RUN if min_length == 4 else re.compile(rb"(?:[\x20-\x7e\t]\x00){%d,}" % min_length)
    found = [(m.start(), "ascii", m.group().decode("ascii")) for m in ascii_run.finditer(data)]
    found += [(m.start(), "utf-16le", m.group().decode("utf-16-le")) for m in utf16_run.finditer(data)]
    for offset, kind, text in sorted(found):
        yield {"offset": base_offset + offset, "encoding": kind, "text": text}


def needles(pattern: str, encodings: list[str], case_sensitive: bool, regex: bool) -> list[tuple[str, re.Pattern]]:
    """One compiled bytes pattern per encoding. Case folding covers ASCII letters (re.IGNORECASE on bytes)."""
    flags = 0 if case_sensitive else re.IGNORECASE
    out = []
    for encoding in encodings:
        codec = {"utf-16le": "utf-16-le"}.get(encoding, encoding)
        if regex:
            if encoding != "utf-8":
                raise ValueError("regex searches only the utf-8 (and ASCII) form; use a literal for utf-16le")
            out.append((encoding, re.compile(pattern.encode("utf-8"), flags)))
        else:
            out.append((encoding, re.compile(re.escape(pattern.encode(codec)), flags)))
    return out


def preview(window: bytes, encoding: str) -> str:
    """Context around a match, readable: UTF-16LE decoded, anything else with non-printables as '.'."""
    if encoding == "utf-16le":
        return window[: len(window) // 2 * 2].decode("utf-16-le", errors="replace")
    return "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in window)


class Searcher:
    """Matches across a stream fed in chunks, including matches that straddle two chunks."""

    def __init__(self, patterns: list[tuple[str, re.Pattern]], context: int, max_matches: int, overlap: int = 4096):
        self.patterns, self.context, self.max_matches = patterns, context, max_matches
        self.overlap = max(overlap, context * 2)
        self.buffer = b""
        self.start = 0  # stream offset of buffer[0]
        self.matches: list[dict] = []
        self._seen: set[tuple[int, str]] = set()

    @property
    def full(self) -> bool:
        return len(self.matches) >= self.max_matches

    def feed(self, chunk: bytes, final: bool = False) -> None:
        self.buffer += chunk
        # Matches starting in the last `overlap` bytes wait for the next chunk, unless this is the end.
        limit = len(self.buffer) if final else max(0, len(self.buffer) - self.overlap)
        for encoding, pattern in self.patterns:
            for m in pattern.finditer(self.buffer):
                if m.start() >= limit or self.full:
                    break
                key = (self.start + m.start(), encoding)
                if key in self._seen:
                    continue
                self._seen.add(key)
                before = self.buffer[max(0, m.start() - self.context): m.start()]
                after = self.buffer[m.end(): m.end() + self.context]
                self.matches.append({"offset": self.start + m.start(), "encoding": encoding,
                                     "match": preview(m.group(), encoding),
                                     "before": preview(before, encoding), "after": preview(after, encoding)})
        if not final and len(self.buffer) > self.overlap:
            drop = len(self.buffer) - self.overlap
            self.buffer = self.buffer[drop:]
            self.start += drop
        self.matches.sort(key=lambda found: found["offset"])
