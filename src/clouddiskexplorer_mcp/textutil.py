"""Bytes from a disk, as text an agent can read: encoding detection, a strings view, and search.

Evidence is often UTF-16 (Windows logs, registry strings) or a Windows code page, and a read is cut at
max_bytes, which can split a UTF-8 character. Strict UTF-8-or-base64 turned all of that into base64.
"""

from __future__ import annotations

import base64
import pickle
import queue
import re
import struct
import subprocess
import sys
import threading
import time
from collections import Counter
from typing import Any, Iterator, Literal

Encoding = Literal["auto", "utf-8", "utf-16le", "utf-16be", "cp1252", "latin-1", "base64", "hex", "strings"]

# Bytes cp1252 leaves undefined; text in that code page does not contain them.
_CP1252_UNDEFINED = frozenset(b"\x81\x8d\x8f\x90\x9d")
# \x1b: ANSI colour in logs; \x02 \x03 \x0f \x16 \x1d \x1f: IRC bold, colour, reset, reverse, italic, underline
_TEXT_CONTROLS = frozenset(b"\t\n\r\x0c\x1b\x02\x03\x0f\x16\x1d\x1f")
STRINGS_MAX = 2000
UTF16_MIN_BYTES = 32


def _part(data: bytes) -> dict:
    return {"count": len(data), "hex": data.hex()}


def _utf8(data: bytes, inside: bool = False) -> dict | None:
    """UTF-8 as {"encoding", "data"}, allowing only a character cut off by the end of the read (trailing_bytes), and,
    where the read starts inside a file (`inside`), the end of a character begun before it (leading_bytes): at most 3
    continuation bytes with text after them. Any other bad byte gives None."""
    body, lead = data, 0
    if inside:
        while lead < 3 and data[lead:lead + 1] and data[lead] & 0xC0 == 0x80:
            lead += 1
        body = data[lead:]
        if not body:
            return None
    end = len(body)
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        if exc.reason != "unexpected end of data":
            return None
        end = exc.start  # the decoder stops at the first fault, so all before it is good
        text = body[:end].decode("utf-8")
    return {"encoding": "utf-8", "data": text, **({"leading_bytes": _part(data[:lead])} if lead else {}),
            **({"trailing_bytes": _part(body[end:])} if end < len(body) else {})}


def _utf16_halves(data: bytes, codec: str, inside: bool) -> tuple[int, int]:
    """(start, end) of data's whole UTF-16 characters: without a last odd byte, a first half of a surrogate pair at the
    end, and, where the read starts inside a file, a second half at the start."""
    high = 1 if codec == "utf-16-le" else 0
    end = len(data) // 2 * 2
    start = 2 if inside and end > 2 and 0xDC <= data[high] <= 0xDF else 0
    if end and 0xD8 <= data[end - 2 + high] <= 0xDB:
        end -= 2
    return start, end


def _utf16_parts(out: dict, data: bytes, start: int, end: int) -> dict:
    """`out` with the bytes the text leaves out: UTF-16 is read in pairs, so say what a last odd byte was."""
    if start:
        out["leading_bytes"] = _part(data[:start])
    if len(data) - end == 1:
        out["trailing_byte"] = data[end:].hex()
    elif end < len(data):
        out["trailing_bytes"] = _part(data[end:])
    return out


def boundary(data: bytes, at: int, encoding: str) -> int:
    """Where to end a page of `data` read in `encoding` and cut at `at`: `at`, or the start of the character that goes on
    past it. Never 0, so a page always gives something."""
    if encoding == "utf-8":
        for back in range(1, min(3, at - 1) + 1):
            byte = data[at - back]
            if byte & 0xC0 != 0x80:
                return at - back if byte >= (0xC2, 0xE0, 0xF0)[back - 1] and byte <= 0xF4 else at
    elif encoding in ("utf-16le", "utf-16be"):
        return _utf16_halves(data[:at], {"utf-16le": "utf-16-le"}.get(encoding, "utf-16-be"), False)[1] or at
    return at


def tail_skip(data: bytes, encoding: Encoding, offset: int) -> int:
    """How many bytes of `data`, a file's last ones from `offset`, come before its first whole character. A file's UTF-16
    has its characters at even offsets."""
    if len(data) < 2 or encoding not in ("auto", "utf-8", "utf-16le", "utf-16be"):
        return 0
    found, odd = decode(data, encoding, offset), 0
    if offset % 2:
        even = decode(data[1:], encoding, offset + 1)
        if even["encoding"].startswith("utf-16"):
            found, odd = even, 1
    return odd + found.get("leading_bytes", {}).get("count", 0)


def _readable(text: str) -> bool:
    """Text a person would call text: at least 90% printable characters or whitespace (NBSP included)."""
    return sum(1 for c in text if c.isprintable() or c.isspace() or (ord(c) < 0x20 and ord(c) in _TEXT_CONTROLS)
               ) >= 0.9 * len(text)


def _latin_shape(data: bytes, zero_at: int) -> bool:
    """UTF-16 in mostly Latin script: a zero high byte (at zero_at parity) in most pairs, few zero low bytes."""
    pairs = len(data) // 2
    if pairs < 2:
        return False
    high_zero = sum(1 for i in range(zero_at, pairs * 2, 2) if data[i] == 0)
    low_zero = sum(1 for i in range(1 - zero_at, pairs * 2, 2) if data[i] == 0)
    return high_zero >= 0.6 * pairs and low_zero <= 0.1 * pairs


def latin_shape(data: bytes) -> bool:
    return _latin_shape(data, 1) or _latin_shape(data, 0)


_BETWEEN_WORDS = frozenset(c.encode("utf-16-be") for c in " \n\r\u3002\uff0c")
_IN_EAST_ASIAN = re.compile("[\u3000-\u3003\u3005-\u30ff\u4e00-\u9fff\uac00-\ud7a3\uff01-\uff5e\n\r -~]")  # not U+3004: a Cyrillic "a" in the other order


def _utf16_order(data: bytes) -> str | None:
    """The order of the bytes of UTF-16 text that has no mark and not the shape of Latin text. In one language the high bytes of the
    letters are few and the low ones many, whatever the text says: so no single character decides ("0" in one order is a wide space in
    the other, 2027-01-02). Where that is not clear (short Chinese or Korean), the order with more East Asian characters. None: big-endian
    by that, but its spaces and stops are at the odd bytes, as in little-endian text that is read one byte out of step."""
    data = data[:len(data) // 2 * 2]
    first, second = (sum(n * n for n in Counter(data[at::2]).values()) for at in (0, 1))
    if max(first, second) < 1.5 * min(first, second):
        big, little = (len(_IN_EAST_ASIAN.findall(data.decode(codec, "replace"))) for codec in ("utf-16-be", "utf-16-le"))
        first, second = (big, little) if big != little else (first, second)
    if first <= second:
        return "utf-16-le"
    here = sum(data[i:i + 2] in _BETWEEN_WORDS for i in range(0, len(data), 2))
    between = sum(data[i:i + 2][::-1] in _BETWEEN_WORDS for i in range(1, len(data) - 1, 2))
    return "utf-16-be" if here >= between else None


def _one_script(body: bytes, codec: str) -> bool:
    """Most characters from one region of Unicode: the high bytes of 90% of code units within a
    128-wide window (Cyrillic all 0x04, CJK 0x4E-0x9F), which random bytes seldom are."""
    highs = sorted(body[1::2] if codec == "utf-16-le" else body[0::2])
    need = max(1, int(len(highs) * 0.9))
    return any(highs[i + need - 1] - highs[i] < 128 for i in range(len(highs) - need + 1))


_EAST_ASIAN = re.compile("[\u3000-\u30ff\u4e00-\u9fff\uac00-\ud7a3\uff01-\uff5e]")


def _east_asian(text: str) -> bool:
    """Korean, Chinese or Japanese with ASCII between: a space after each Korean word, names and numbers, whose zero byte is far from
    the others' high bytes."""
    other = [c for c in text if c > "\x7f"]
    return len(_EAST_ASIAN.findall(text)) >= 0.9 * len(other)


def _short_script(text: str) -> bool:
    """A few characters after a byte order mark: their high bytes lie so near together that random ones would seldom (1 in 1,000)."""
    highs = [ord(c) >> 8 for c in text if c > "\x7f"]
    return bool(highs) and min(1.0, (max(highs) - min(highs) + 1) / 128) ** (len(highs) - 1) < 0.001


def _utf16(data: bytes, codec: str, strict_shape: bool, inside: bool = False, marked: bool = False) -> dict | None:
    """UTF-16 text as {"encoding", "data"} and the parts of characters left out at its ends, if the bytes decode cleanly and read as text. Without the Latin zero-byte shape
    (Cyrillic, CJK) the bar is higher: no NUL characters and 95% readable, since binary seldom decodes
    without a lone surrogate and seldom reads as text."""
    start, end = _utf16_halves(data, codec, inside)
    body = data[start:end]
    try:
        text = body.decode(codec)
    except UnicodeDecodeError:
        return None
    out = _utf16_parts({"encoding": codec.replace("-16-", "-16"), "data": text}, data, start, end)
    if strict_shape:
        return out if _readable(text) else None
    if "\x00" in text or not (_one_script(body, codec) or _east_asian(text)):
        return None
    if len(body) < UTF16_MIN_BYTES and not (marked and _short_script(text)):
        return None
    # Single-byte text (ASCII, cp1252) decodes as printable CJK too; real UTF-16 outside Latin script
    # has few bytes in the printable ASCII range, single-byte text mostly such bytes. Hiragana (U+3040-309F) has them too: its high
    # byte is "0", and no single-byte text has a "0" after so many of its letters.
    if sum("\u3040" <= c <= "\u309f" for c in text) < 0.3 * len(text) and sum(1 for b in body if 0x20 <= b < 0x7F or b in (9, 10, 13)) >= 0.8 * len(body):
        return None
    return out if sum(1 for c in text if c.isprintable() or c.isspace()) >= 0.95 * len(text) else None


def _mostly_text(data: bytes) -> bool:
    """Single-byte text in a Windows code page: no NULs, no undefined bytes, hardly any controls."""
    if not data or 0 in data or any(b in _CP1252_UNDEFINED for b in data):
        return False  # undefined bytes would be replaced, changing the evidence without saying so
    controls = sum(1 for b in data if (b < 0x20 and b not in _TEXT_CONTROLS) or b == 0x7F)
    return controls <= len(data) // 100


def decode(data: bytes, encoding: Encoding = "auto", base_offset: int = 0, strings_min_length: int = 4,
           inside: bool = False) -> dict:
    """{"encoding": what was used, "data": text} or, for "strings", {"encoding": "strings", "strings": [...]}. Bytes of
    a character that `data` holds only in part are left out of the text and given: leading_bytes (only where base_offset
    or `inside` says that something comes before `data`), trailing_bytes, trailing_byte."""
    inside = inside or base_offset > 0
    if encoding == "strings":
        found = list(strings(data, strings_min_length, base_offset))
        out: dict = {"encoding": "strings", "strings": found[:STRINGS_MAX]}
        if len(found) > STRINGS_MAX:
            out["strings_total"] = len(found)
        return out
    if encoding == "base64":
        return {"encoding": "base64", "data": base64.b64encode(data).decode("ascii")}
    if encoding == "hex":
        return {"encoding": "hex", "data": data.hex()}
    if encoding != "auto":
        if encoding == "utf-8" and (whole := _utf8(data, inside)) is not None:
            return whole
        codec = {"utf-16le": "utf-16-le", "utf-16be": "utf-16-be"}.get(encoding)
        if codec:
            start, end = _utf16_halves(data, codec, inside)
            return _utf16_parts({"encoding": encoding, "data": data[start:end].decode(codec, errors="replace")},
                                data, start, end)
        return {"encoding": encoding, "data": data.decode(encoding, errors="replace")}
    # Zero fill after text (file slack, preallocated logs) is set aside, not counted against the text.
    body = data.rstrip(b"\x00")
    padding = len(data) - len(body)
    if padding and len(body) % 2 and data[len(body):len(body) + 1] == b"\x00":
        body = data[: len(body) + 1]  # UTF-16LE text keeps the zero high byte of its last character
        padding -= 1
    out = _auto(body, inside) if body else {"encoding": "base64", "data": ""}
    if padding and out["encoding"] != "base64":
        out["trailing_zero_bytes"] = padding
    elif padding:
        out = {"encoding": "base64", "data": base64.b64encode(data).decode("ascii")}
    return out


def _auto(data: bytes, inside: bool) -> dict:
    if data.startswith(b"\xef\xbb\xbf"):
        out = _utf8(data[3:])
        if out is not None:
            return {**out, "bom": True}
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        le = data[:2] == b"\xff\xfe"
        codec = "utf-16-le" if le else "utf-16-be"
        # A BOM followed by binary is not text: outside the Latin shape, the bar of the shapeless path.
        out = _utf16(data[2:], codec, strict_shape=_latin_shape(data[2:], 1 if le else 0), marked=True)
        if out is not None:
            return {**out, "bom": True}
    # Before UTF-8: ASCII text in UTF-16 is valid UTF-8 too (a NUL beside every character), while real
    # UTF-8 text almost never has a NUL in every other byte.
    for codec, zero_at in (("utf-16-le", 1), ("utf-16-be", 0)):
        if _latin_shape(data, zero_at):
            out = _utf16(data, codec, strict_shape=True, inside=inside)
            if out is not None:
                return out
    out = _utf8(data, inside)
    if out is not None and _readable(out["data"]):
        return out
    # UTF-16LE in other scripts (Cyrillic, CJK) has no zero bytes to recognise it by; try it before
    # cp1252, which would otherwise read it as mojibake.
    order = _utf16_order(data)
    out = _utf16(data, order, strict_shape=False, inside=inside) if order else None
    if out is not None:
        return out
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


_PRINTABLE = bytes(range(0x20, 0x7F)) + b"\t"


def strings_end(data: bytes) -> tuple[int, bool]:
    """Where to end a page of strings of `data` that goes on after its last byte: the start of a run still open there
    (however short), so that the next page gives it whole; and whether a run open there fills `data` and is cut all the
    same (between two characters)."""
    size = len(data)
    start = len(data.rstrip(_PRINTABLE))
    split = False
    for end in (size, size - 1):  # a UTF-16LE run ending with a whole character, or with the first byte of one
        if end < size and data[end] not in _PRINTABLE:
            continue
        at = end
        while at >= 2 and data[at - 1] == 0 and data[at - 2] in _PRINTABLE:
            at -= 2
        split = at == 0 and 0 < end < size
        start = min(start, at)
    return (start, False) if start else (size - split, True)


REGEX_SPAN = 4096        # a regex match is found exactly if it is at most this long
REGEX_RUNAWAY = 1 << 20  # a regex still growing after this much is taken as it stands
MATCH_PREVIEW = 1024     # characters of one match shown; a longer one is cut, with its length
DISTINCT_KEYS = 10_000   # distinct match texts counted one by one; matches of texts first seen after are `other`
DISTINCT_KEY = 256       # bytes of a match that make its key: longer matches are told apart by these only


LITERALS_MAX = 64  # literals in one search
GROUPS_MAX = 32  # capture groups in a regex searched with groups
GROUPS_BUDGET = 4096  # characters of one match's group previews in all; past it they are cut, with groups_cut


class Needle:
    def __init__(self, encoding: str, pattern: re.Pattern, length: int | None, literals: list[bytes] | None = None,
                 case_sensitive: bool = True):
        self.encoding, self.pattern, self.length = encoding, pattern, length  # length None: a regex
        # A list of literals (each in this encoding's bytes): `which` tells the one re's alternation chose for a match.
        # At one offset that is the first in the list that matches there, so the first whose bytes equal the match's
        # (ASCII case folded unless case_sensitive, as re.IGNORECASE folds bytes).
        self.literals, self.case_sensitive = literals, case_sensitive
        self.first: dict[bytes, int] = {}
        for i, literal in enumerate(literals or []):
            self.first.setdefault(self.fold(literal), i)

    def fold(self, data: bytes) -> bytes:
        """data with its ASCII letters folded, as the needle matches them (unchanged where case_sensitive). In UTF-16LE
        a character is folded, not a byte: engineering review D-1005 (a CJK code unit's low byte is not a letter)."""
        if self.case_sensitive:
            return data
        if self.encoding == "utf-16le":
            return _utf16_fold(data)
        return data.lower()  # utf-8 and latin-1: bytes.lower() folds ASCII bytes only, as re.IGNORECASE on bytes

    def which(self, matched: bytes) -> int:
        return self.first[self.fold(matched)]


def _utf16_fold(data: bytes) -> bytes:
    text = data[: len(data) // 2 * 2].decode("utf-16-le", "surrogatepass")
    return "".join(c.lower() if "A" <= c <= "Z" else c for c in text).encode("utf-16-le", "surrogatepass")


def _utf16_literal(text: str) -> bytes:
    """A literal's UTF-16LE pattern with each ASCII letter in either case, every other character as its own bytes.
    Engineering review D-1005 (validated 2026-12-15): re.IGNORECASE on the bytes also folded a code unit's low byte
    where it is an ASCII letter's, so a case-insensitive search for one CJK character matched another (U+4E61 and
    U+4E41: 61 4E and 41 4E)."""
    parts = []
    for c in text:
        if c.isascii() and c.isalpha():
            parts.append(b"(?:" + re.escape(c.lower().encode("utf-16-le")) + b"|"
                         + re.escape(c.upper().encode("utf-16-le")) + b")")
        else:
            parts.append(re.escape(c.encode("utf-16-le", "surrogatepass")))
    return b"".join(parts)


def needles(pattern: str | list[str], encodings: list[str], case_sensitive: bool, regex: bool,
            multiline: bool = False, dotall: bool = False) -> list[Needle]:
    """One compiled bytes pattern per encoding. Case folding covers ASCII letters (re.IGNORECASE on bytes).
    latin-1 is raw bytes: each character U+0000 to U+00FF is the one byte of that value ("\u00d0\u00cf" is D0 CF).
    For a regex: multiline makes ^ and $ match at each line, dotall makes . match a newline too.

    A list of literals is one alternation per encoding of each literal's bytes in that form, escaped, in the list's
    order: its matches are exactly re.finditer's over that alternation (the leftmost; at one offset the first literal
    in the list that matches there, not the longest), and each Needle's `which` tells the literal of a match."""
    many = not isinstance(pattern, str)
    literals = [pattern] if isinstance(pattern, str) else list(pattern)
    if many:
        if regex:
            raise ValueError("a list of patterns is for literals: with regex, write one alternation with |")
        if not 1 <= len(literals) <= LITERALS_MAX or not all(literals):
            raise ValueError(f"a list of patterns holds 1 to {LITERALS_MAX} texts, none of them empty")
    flags = (0 if case_sensitive else re.IGNORECASE) | (re.MULTILINE if regex and multiline else 0) \
        | (re.DOTALL if regex and dotall else 0)
    out = []
    for encoding in encodings:
        codec = {"utf-16le": "utf-16-le"}.get(encoding, encoding)
        if regex:
            if encoding != "utf-8":
                raise ValueError("regex searches only the utf-8 (and ASCII) form, and any byte as \\xNN; for "
                                 "utf-16le or latin-1 use a literal, or a list of literals")
            out.append(Needle(encoding, re.compile(literals[0].encode("utf-8"), flags), None))
        else:
            if encoding == "latin-1" and any(ord(c) > 0xFF for literal in literals for c in literal):
                raise ValueError("latin-1 takes characters U+0000 to U+00FF only, each one byte (\\u00d0 for D0)")
            encoded = [literal.encode(codec) for literal in literals]
            if encoding == "utf-16le" and not case_sensitive:  # D-1005: each character folded, never a byte
                compiled = re.compile(b"|".join(_utf16_literal(literal) for literal in literals),
                                      flags & ~re.IGNORECASE)
            else:
                compiled = re.compile(b"|".join(re.escape(e) for e in encoded), flags)
            # The longest literal is what a match can need to arrive before it is decided (the Searcher's hold).
            out.append(Needle(encoding, compiled, max(map(len, encoded)), encoded if many else None, case_sensitive))
    return out


_ESCAPES = {0x09: "\\t", 0x0A: "\\n", 0x0D: "\\r", 0x5C: "\\\\"}


def preview(window: bytes, encoding: str) -> str:
    """Context around a match, readable and unambiguous: UTF-16LE decoded with controls escaped,
    anything else as printable ASCII with every other byte escaped (\\r, \\n, \\t, \\xNN), so a
    trailing CR never looks like a '.' that is part of the text."""
    if encoding == "utf-16le":
        text = window[: len(window) // 2 * 2].decode("utf-16-le", errors="replace")
        return "".join(c if c.isprintable() and c != "\\" else _ESCAPES.get(ord(c), f"\\x{ord(c):02x}")
                       if ord(c) < 0x100 else f"\\u{ord(c):04x}" if not c.isprintable() else c for c in text)
    return "".join(chr(b) if 0x20 <= b < 0x7F and b != 0x5C else _ESCAPES.get(b, f"\\x{b:02x}") for b in window)


# Security review V1 (2026-12-04): Python's re cannot be interrupted, so a regex that backtracks for long ran past a
# search's max_seconds. A regex search with a deadline matches in a child process instead (MatchProcess): it holds
# each needle's live finditer (so re's own rules from one match to the next stay exact) and answers in batches of
# spans; the parent waits for each answer only until the deadline plus MATCH_MARGIN, then kills the child and raises
# MatchTimeout. Searcher.feed then restores its state as it was before the feed, so a search stops exactly before
# that chunk (resume and next_start as at a stop between chunks).
MATCH_MARGIN = 0.5  # seconds past the deadline a match may still take before its process is killed
MATCH_BATCH = 1024  # spans in one answer from the child
# Security review V1's conditions (Codex review of the worker plan): bounded workers, memory and messages, and a child
# that cannot outlive this server. A live child holds one of MATCH_WORKERS_MAX slots (waiting for one counts against the
# deadline); messages each way are refused past MATCH_MESSAGE_MAX; the child limits its own CPU time to its deadline
# plus the margin (POSIX RLIMIT_CPU: the kernel ends it even if this server is gone) and its address space to
# MATCH_MEMORY_MAX where the platform enforces it (Linux); on Windows a Job Object kills it when this server's handle
# closes, with the same memory and CPU-time limits.
MATCH_WORKERS_MAX = 4
MATCH_MESSAGE_MAX = 32 << 20
MATCH_MEMORY_MAX = 1 << 30
_match_slots = threading.BoundedSemaphore(MATCH_WORKERS_MAX)


class MatchTimeout(Exception):
    """A regex match did not end by the search's deadline: its process was killed."""


class MatchFailed(Exception):
    """The match process ended or could not be started."""


# The child: python -I -c, importing nothing of this package (so no __main__ of the caller is re-run). Messages each
# way are a 4-byte length and a pickle: first the patterns [(source, flags)], then ("start", index, buffer, pos) or
# ("more",); each answer is (spans, done), spans [(start, end, groups' spans)], at most MATCH_BATCH of them. Or
# ("search", index, texts), answered ([whether re.search finds it in each text], True): cdexp_job_results' where.
_CHILD = r"""
import pickle, re, struct, sys
def get():
    head = sys.stdin.buffer.read(4)
    if len(head) < 4:
        sys.exit(0)
    size = struct.unpack('>I', head)[0]
    if size > %(most)d:
        sys.exit(3)
    return pickle.loads(sys.stdin.buffer.read(size))
def put(value):
    data = pickle.dumps(value)
    sys.stdout.buffer.write(struct.pack('>I', len(data)) + data)
    sys.stdout.buffer.flush()
cpu, memory = get()
if sys.platform != 'win32':
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        if sys.platform.startswith('linux'):
            resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    except Exception as exc:  # any failure to set a limit: refused, never matched without it
        put((False, type(exc).__name__ + ': ' + str(exc)[:200]))
        sys.exit(4)
put((True, ''))
compiled = [re.compile(p, f) for p, f in get()]
found = iter(())
while True:
    message = get()
    if message[0] == 'search':
        put(([compiled[message[1]].search(t) is not None for t in message[2]], True))
        continue
    if message[0] == 'start':
        found = compiled[message[1]].finditer(message[2], message[3])
    batch, done = [], False
    for _ in range(%(batch)d):
        m = next(found, None)
        if m is None:
            done = True
            break
        batch.append((m.start(), m.end(), m.regs[1:]))
    put((batch, done))
"""


def _windows_job(proc: Any, cpu_seconds: int, memory: int) -> Any:
    """On Windows, a Job Object holding proc, killed when its handle closes (this server ending included), with a
    memory limit and a CPU-time limit; None elsewhere. Where it cannot be made, MatchFailed (security review V1: a
    required cap that cannot be installed ends the request before any pattern is sent)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_ulonglong) for n in ("r", "w", "o", "rb", "wb", "ob")]

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class EXTENDED(ctypes.Structure):
            _fields_ = [("Basic", BASIC), ("Io", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel32.SetInformationJobObject.restype = wintypes.BOOL
        kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
        info = EXTENDED()
        # KILL_ON_JOB_CLOSE 0x2000, PROCESS_MEMORY 0x100, PROCESS_TIME 0x2; times in 100 ns units
        info.Basic.LimitFlags = 0x2000 | 0x100 | 0x2
        info.Basic.PerProcessUserTimeLimit = cpu_seconds * 10_000_000
        info.ProcessMemoryLimit = memory
        if not (kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
                and kernel32.AssignProcessToJobObject(job, wintypes.HANDLE(int(proc._handle)))):
            error = ctypes.get_last_error()
            kernel32.CloseHandle(job)
            raise OSError(error, "the Job Object's limits could not be set")
        return job
    except (OSError, AttributeError, ValueError) as exc:
        raise MatchFailed(f"the match process's limits could not be set: {exc}") from None


def _close_job(job: Any) -> None:
    if job:
        import ctypes
        ctypes.WinDLL("kernel32").CloseHandle(job)


class _Span:
    """What Searcher.feed reads of a match object, for a match made in the child."""
    __slots__ = ("_a", "_b", "regs", "_buffer")

    def __init__(self, a: int, b: int, groups: tuple, buffer: bytes) -> None:
        self._a, self._b, self._buffer = a, b, buffer
        self.regs = ((a, b), *groups)

    def start(self) -> int:
        return self._a

    def end(self) -> int:
        return self._b

    def group(self) -> bytes:
        return self._buffer[self._a:self._b]


CLOSE_WAIT = 0.2  # seconds close() waits for a killed child before leaving its reaping to a thread
_MEMORY_POLL = 0.05  # macOS: seconds between reads of the child's memory (no kernel cap there; security review V1)


def _footprint(pid: int) -> int:
    """macOS: the most a process's phys_footprint has been, or is (proc_pid_rusage, RUSAGE_INFO_V4; libproc's public API), in bytes. Apple
    gives an unprivileged process no hard memory cap on its child (RLIMIT_AS and RLIMIT_DATA are refused or not
    enforced; jetsam limits are private), so this is read and the child killed past MATCH_MEMORY_MAX. The most it has been, because memory taken
    and freed between two reads was not seen (2026-12-24: a loaded machine, one run of the tests). Raises OSError."""
    import ctypes
    global _libproc
    if _libproc is None:
        _libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        _libproc.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    buffer = ctypes.create_string_buffer(512)
    if _libproc.proc_pid_rusage(pid, 4, buffer) != 0:
        raise OSError(ctypes.get_errno(), "proc_pid_rusage failed")
    # ri_phys_footprint, after ri_uuid[16] and 7 64-bit fields; ri_lifetime_max_phys_footprint, after 28
    return max(struct.unpack_from("<Q", buffer, at)[0] for at in (72, 240))


_libproc: Any = None


class MatchProcess:
    """A child process that runs a search's regex matches, given up at one fixed instant: `deadline` (time.monotonic)
    plus MATCH_MARGIN. Every wait of the child's life (a slot, its start, each message sent, each answer) counts
    against that instant; close() ends it without waiting for it."""

    def __init__(self, patterns: list[re.Pattern], deadline: float) -> None:
        self.patterns = [(p.pattern, p.flags) for p in patterns]
        self.deadline = deadline  # time.monotonic
        # Security review V1: one immutable hard deadline (a margin started on the first late call could be extended).
        self.hard = deadline + MATCH_MARGIN
        self.proc: Any = None
        self.job: Any = None
        self.closed = False
        self.killed = {"memory": False}  # shared with the watch thread, which holds no reference to this matcher
        self.answers: queue.Queue = queue.Queue()

    def _wait(self) -> float:
        """Seconds this matcher may still wait: until the hard deadline, 0 once it has passed."""
        return max(0.0, self.hard - time.monotonic())

    def _acquire(self) -> None:
        """A slot for one request (MATCH_WORKERS_MAX at once, over every search): held while its answers come, so
        the cap bounds matching under way; an idle child holds none."""
        if not getattr(self, "slot", False):
            if not _match_slots.acquire(timeout=self._wait()):
                raise MatchTimeout()
            self.slot = True

    def _limits(self) -> tuple[int, int]:
        """The child's CPU seconds (its deadline plus twice the margin, whole, at least 1) and memory bytes."""
        return max(1, int(self.deadline + 2 * MATCH_MARGIN - time.monotonic()) + 1), MATCH_MEMORY_MAX

    def _start(self) -> None:
        if self.closed or self._wait() <= 0:
            raise MatchTimeout()
        try:
            proc = subprocess.Popen([sys.executable, "-I", "-c",
                                     _CHILD % {"batch": MATCH_BATCH, "most": MATCH_MESSAGE_MAX}],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError as exc:
            raise MatchFailed(f"the match process could not start: {exc.strerror or exc}") from None
        self.proc = proc
        if self.closed:  # closed (a cancelled call) while it started: it is ended now, not at its deadline
            self.close()
            raise MatchTimeout()
        cpu, memory = self._limits()
        try:
            self.job = _windows_job(proc, cpu, memory)
            if sys.platform == "darwin":
                if _footprint(proc.pid) > memory:  # readable and under the cap, or refused before any pattern
                    raise MatchFailed(f"the match process was over its memory limit ({memory} bytes) at its start")
                # The watch must not hold this matcher: a matcher no one holds is collected, and __del__ ends its
                # child (a watch holding it leaked one child per search).
                threading.Thread(target=type(self)._watch, args=(proc, memory, self.killed), daemon=True).start()
        except (MatchFailed, OSError) as exc:
            self.close()
            raise MatchFailed(f"the match process's limits could not be set: {exc}") from None
        threading.Thread(target=self._read, args=(proc.stdout, self.answers), daemon=True).start()
        self._send((cpu, memory))
        ok, why = self._answer()
        if not ok:
            self.close()
            raise MatchFailed(f"the match process's limits could not be set: {why}")
        self._send(self.patterns)

    @staticmethod
    def _watch(proc: Any, memory: int, killed: dict) -> None:
        """macOS: kill the child once its footprint passes `memory`, or once it cannot be read."""
        while proc.poll() is None:
            try:
                over = _footprint(proc.pid) > memory
            except OSError:
                over = proc.poll() is None
            if over:
                killed["memory"] = True
                try:
                    proc.kill()
                except OSError:
                    pass
                return
            time.sleep(_MEMORY_POLL)

    def _release(self) -> None:
        if getattr(self, "slot", False):
            self.slot = False
            _match_slots.release()

    @staticmethod
    def _read(pipe: Any, answers: queue.Queue) -> None:
        try:
            while True:
                head = pipe.read(4)
                if len(head) < 4:
                    break
                size = struct.unpack(">I", head)[0]
                if size > MATCH_MESSAGE_MAX:
                    break  # refused: the child is ended as one that died
                answers.put(pickle.loads(pipe.read(size)))
        except (OSError, ValueError, pickle.UnpicklingError, EOFError):
            pass
        answers.put(None)  # the child ended

    def _send(self, value: Any) -> None:
        """Write one message, within the hard deadline: the write runs in a thread of its own, since a pipe whose
        reader is busy blocks it; past the deadline the child is ended (which ends the write) and MatchTimeout."""
        data = pickle.dumps(value)
        if len(data) > MATCH_MESSAGE_MAX:
            self.close()
            raise MatchFailed(f"a message to the match process was over {MATCH_MESSAGE_MAX} bytes")
        proc, failed = self.proc, []

        def write() -> None:
            try:
                proc.stdin.write(struct.pack(">I", len(data)) + data)
                proc.stdin.flush()
            except (OSError, ValueError):
                failed.append(True)

        writer = threading.Thread(target=write, daemon=True)
        writer.start()
        writer.join(self._wait())
        if writer.is_alive():
            self.close()
            raise MatchTimeout()
        if failed:
            self.close()
            raise MatchFailed(self._ended())

    def _ended(self) -> str:
        if self.killed["memory"]:
            return f"the match process passed its memory limit ({MATCH_MEMORY_MAX} bytes) and was ended"
        return "the match process ended"

    def _answer(self) -> tuple[Any, Any]:
        try:
            answer = self.answers.get(timeout=self._wait())
        except queue.Empty:
            self.close()
            raise MatchTimeout() from None
        if answer is None:
            why = self._ended()
            self.close()
            raise MatchFailed(why)
        if sys.platform == "darwin" and self.proc is not None:
            # The watch polls; an answer is also a moment to look, so work done between two polls is caught here.
            try:
                over = _footprint(self.proc.pid) > MATCH_MEMORY_MAX
            except OSError:
                over = True
            if over:
                self.killed["memory"] = True
                why = self._ended()
                self.close()
                raise MatchFailed(why)
        return answer

    def finditer(self, index: int, buffer: bytes, pos: int) -> Iterator[_Span]:
        self._acquire()
        try:
            if self.proc is None:
                self._start()
            self._send(("start", index, buffer, pos))
            while True:
                batch, done = self._answer()
                for a, b, groups in batch:
                    yield _Span(a, b, groups, buffer)
                if done:
                    return
                self._send(("more",))
        finally:  # done, given up, or left by the caller (Searcher breaks off at an undecided match)
            self._release()

    def __del__(self) -> None:
        # A search that ended normally drops its matcher: end the child (it also ends when its stdin closes).
        proc = getattr(self, "proc", None)
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        _close_job(getattr(self, "job", None))
        self._release()

    def search(self, index: int, texts: list) -> list[bool]:
        """Whether pattern `index` is found in each text (re.search), within the deadline as finditer's answers."""
        self._acquire()
        try:
            if self.proc is None:
                self._start()
            self._send(("search", index, texts))
            return self._answer()[0]
        finally:
            self._release()

    def close(self) -> None:
        """End the child at once. It is killed here and waited for at most CLOSE_WAIT; reaping it past that and
        closing its pipes is a thread's, so a cancelled call's close never blocks the event loop longer."""
        self.closed = True
        if self.proc is not None:
            proc, self.proc = self.proc, None
            if proc.poll() is None:
                try:
                    proc.kill()
                except OSError:
                    pass
            self.answers = queue.Queue()
            job, self.job = self.job, None

            try:  # a killed child is gone within milliseconds: at most CLOSE_WAIT here, the rest in the thread
                proc.wait(CLOSE_WAIT)
            except subprocess.TimeoutExpired:
                pass

            def reap() -> None:
                try:
                    proc.wait(30)
                except subprocess.TimeoutExpired:
                    pass
                for pipe in (proc.stdin, proc.stdout):
                    try:
                        pipe.close()
                    except (OSError, ValueError):
                        pass
                _close_job(job)

            threading.Thread(target=reap, daemon=True).start()
        self._release()


COUNT_OFFSETS = 20  # count_only: how many of the first matches' offsets are kept, per encoding


class Searcher:
    """Non-overlapping matches over a stream fed in chunks, the same as re.finditer over the whole
    stream would give (for regex matches up to REGEX_SPAN long), in offset order across encodings.

    A match is accepted only once no earlier match can still be incomplete: it must start at least the
    longest needle's length (REGEX_SPAN for a regex) before the end of what has arrived, and have its
    context after it. Everything not yet decided stays in the buffer, with `context` bytes before it.

    Each needle's search state is a position and whether an empty match is barred there (the last match
    ended there empty): re.finditer then allows a non-empty match at that position but no empty one, so
    `|b` over `xbbx` finds the empty match at 1, then `b` at 1. `state()` gives it and `resume` takes it
    back, so that a later search goes on exactly where this one stopped.
    """

    def __init__(self, needles_: list[Needle], context: int, max_matches: int, origin: int = 0,
                 search_from: int | None = None, resume: dict[str, tuple[int, bool]] | None = None,
                 align: int = 1, bound: int | None = None, count_only: bool = False, distinct: bool = False,
                 groups: bool = False, matcher: MatchProcess | None = None):
        """origin: the offset of the stream's first byte. search_from (default origin): where matches may start;
        the bytes before it are history only, for the context and a regex's lookbehind or \\b. resume: a state
        per encoding (as `state()` gives it, each at or after origin) in place of search_from.

        align: only matches whose stream offset is a multiple of it are kept (and counted towards max_matches);
        the others are still found, and consumed as re.finditer consumes them, so the kept ones are exactly
        `[m for m in re.finditer(...) if m.start() % align == 0]`. bound (an offset, such as a range's end):
        `at_bound` records per encoding the search state where re.finditer first gets to it, kept match or not
        (the start state of the first match at or after it, or the end of one that starts before it and ends
        after it), so that a later search can go on from there although no kept match marks it. count_only:
        keep no match, only `counts` per encoding of the kept ones that start before bound (so the Searcher is
        never full). A search going on after them resumes from at_bound, or else from state(): no count ends past
        bound without at_bound recording it.

        distinct (with count_only): also count each distinct match text (its bytes, the first DISTINCT_KEY of a
        longer one) per encoding, with the offset of its first match, in `distinct` {(encoding, bytes): [count,
        first offset, longest length]}; once DISTINCT_KEYS texts are held, a match of a text not among them is
        counted in `other` (per encoding) instead. groups: each kept match also has `groups`, its capture
        groups' previews (None for a group that did not take part)."""
        self.needles, self.context, self.max_matches = needles_, context, max_matches
        self.matcher = matcher  # security review V1: regex matches in a child process, given up at its deadline
        self.align, self.bound, self.count_only = align, bound, count_only
        self.at_bound: dict[str, tuple[int, bool]] = {}
        self.counts = {n.encoding: 0 for n in needles_}
        # Round r1224, item 7: the first counted matches' offsets, COUNT_OFFSETS per encoding (flat: feed's saved state
        # copies a list's items, not lists inside it).
        self.counted_at: list[tuple[int, str]] = []
        # For a list of literals: counted matches per literal (its pattern_index), all encodings together.
        literals = next((len(n.literals) for n in needles_ if n.literals is not None), None)
        self.pattern_counts: list[int] | None = None if literals is None else [0] * literals
        self.distinct: dict[tuple[str, bytes], list[int]] | None = {} if distinct else None
        self.other = {n.encoding: 0 for n in needles_}
        if groups and any(n.pattern.groups > GROUPS_MAX for n in needles_):
            raise ValueError(f"groups gives at most {GROUPS_MAX} capture groups: use (?:...) for the others")
        self.groups = groups
        self.hold = max((n.length or REGEX_SPAN) for n in needles_)
        self.buffer = b""
        self.start = origin                              # stream offset of buffer[0]
        first = origin if search_from is None else search_from
        self.initial = {n.encoding: (resume or {}).get(n.encoding, (first, False)) for n in needles_}
        self.next = {e: pos for e, (pos, _) in self.initial.items()}  # stream offset each needle searches from next
        self.barred = {e: barred for e, (_, barred) in self.initial.items()}  # no empty match at next
        self.matches: list[dict] = []
        self.states: list[tuple[int, bool]] = []  # per match: the state from which a search finds it first
        self.lost: dict[str, tuple[int, bool]] = {}  # per encoding: the state of its first match beyond max_matches
        self.overflow = False  # a match was found beyond max_matches
        # History kept before the next search position: the context, and for a regex enough for a
        # lookbehind or \b to see what precedes it.
        self.history = max(context, REGEX_SPAN if any(n.length is None for n in needles_) else 0)

    def _tally(self, encoding: str, key: bytes, offset: int, length: int) -> None:
        held = self.distinct.get((encoding, key))
        if held is not None:
            held[0] += 1
            held[2] = max(held[2], length)
        elif len(self.distinct) < DISTINCT_KEYS:
            self.distinct[(encoding, key)] = [1, offset, length]
        else:
            self.other[encoding] += 1

    def _groups(self, spans: tuple[tuple[int, int], ...], encoding: str) -> dict[str, Any]:
        """A kept match's capture groups (spans into the buffer; (-1, -1) for a group that did not take part) as
        previews, each at most MATCH_PREVIEW characters and all of them together at most GROUPS_BUDGET: past it a
        group is cut (to nothing, once the budget is spent), and groups_cut says so."""
        shown: list[str | None] = []
        left, cut = GROUPS_BUDGET, False
        for a, b in spans:
            if a < 0:
                shown.append(None)
                continue
            # At most 4 bytes make one character of a preview: these bytes give MATCH_PREVIEW characters or more.
            text = preview(self.buffer[a: min(b, a + 4 * MATCH_PREVIEW)], encoding)
            if b - a > 4 * MATCH_PREVIEW or len(text) > min(MATCH_PREVIEW, left):
                text, cut = text[:min(MATCH_PREVIEW, left)], True
            left -= len(text)
            shown.append(text)
        return {"groups": shown, **({"groups_cut": True} if cut else {})}

    @property
    def full(self) -> bool:
        return len(self.matches) >= self.max_matches  # count_only keeps none, so is never full

    def state(self, encoding: str) -> tuple[int, bool]:
        """Where the needle of this encoding searches next, and whether an empty match is barred there."""
        return self.next[encoding], self.barred[encoding]

    def feed(self, chunk: bytes, final: bool = False) -> None:
        if self.matcher is None:
            return self._feed(chunk, final)
        # Security review V1: a match given up at the deadline leaves this feed undone, and the state as before it.
        saved = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                 for k, v in self.__dict__.items() if k not in ("needles", "matcher")}
        distinct = {k: list(v) for k, v in self.distinct.items()} if self.distinct is not None else None
        try:
            return self._feed(chunk, final)
        except MatchTimeout:
            self.__dict__.update(saved)
            self.distinct = distinct
            raise

    def _feed(self, chunk: bytes, final: bool = False) -> None:
        if self.full:
            self.overflow = self.overflow or bool(chunk)
            return
        self.buffer += chunk
        end = self.start + len(self.buffer)
        limit = end if final else end - self.hold - self.context  # starts at or before this are decidable
        found = []
        room = self.max_matches - len(self.matches)  # matches this feed can still keep
        for needle in self.needles:
            pos, barred = self.state(needle.encoding)
            kept = 0  # this needle's matches decided in this feed (kept ones only, with align)
            if pos > end:  # still in the history before where this needle searches from (re would clamp pos)
                continue
            waiting = False
            # finditer applies re.finditer's own rules from one match to the next, empty matches included.
            matches = (needle.pattern.finditer(self.buffer, pos - self.start)
                       if self.matcher is None or needle.length is not None else
                       self.matcher.finditer(self.needles.index(needle), self.buffer, pos - self.start))
            for m in matches:
                s, e = self.start + m.start(), self.start + m.end()
                if barred and s == e == pos:
                    continue  # finditer goes on with what re.finditer finds after that empty match
                regex_waits = needle.length is None and e + self.context > end and not final
                if (s > limit or regex_waits) and not (needle.length is None and end - s > REGEX_RUNAWAY):
                    # undecided: search again from here when more has arrived. For a list of literals, also from
                    # any earlier position a longer literal could still match at once more has arrived (a short
                    # one found at s says nothing of them): those from the end less the longest literal, plus one.
                    if needle.length is not None:
                        s = min(s, max(pos, end - needle.length + 1))
                    pos, barred, waiting = s, barred and s == pos, True
                    break
                if self.bound is not None and needle.encoding not in self.at_bound and (s >= self.bound
                                                                                        or e > self.bound):
                    self.at_bound[needle.encoding] = (s, barred and s == pos) if s >= self.bound else (e, False)
                if s % self.align:
                    pass  # not kept, but consumed: finditer goes on after it
                elif self.count_only:
                    if self.bound is None or s < self.bound:
                        self.counts[needle.encoding] += 1
                        if self.counts[needle.encoding] <= COUNT_OFFSETS:
                            self.counted_at.append((s, needle.encoding))
                        if self.pattern_counts is not None and needle.literals is not None:
                            self.pattern_counts[needle.which(m.group())] += 1
                        if self.distinct is not None:
                            self._tally(needle.encoding, m.group()[:DISTINCT_KEY], s, e - s)
                else:
                    # Only spans, and only for as many matches as can still be kept (with one more, which says that
                    # one was left out and where): a group's bytes are copied only for a match that is kept.
                    if kept < room:
                        found.append((s, needle.encoding, m.start(), m.end(), barred and s == pos,
                                      m.regs[1:] if self.groups else None))
                    elif kept == room:
                        found.append((s, needle.encoding, m.start(), m.end(), barred and s == pos, None))
                    kept += 1
                pos, barred = e, e == s
            if not waiting:  # nothing more in what has arrived; a match can only start this near the end
                low = end if final else end - (needle.length - 1 if needle.length else REGEX_SPAN)
                if low > pos:
                    pos, barred = low, False
            self.next[needle.encoding], self.barred[needle.encoding] = pos, barred
        by_encoding = {n.encoding: n for n in self.needles}
        for s, encoding, a, b, barred, captured in sorted(found, key=lambda f: f[:5]):
            if self.full:
                self.overflow = True
                self.lost.setdefault(encoding, (s, barred))
                continue
            before_from = max(0, a - self.context)
            if encoding == "utf-16le" and (a - before_from) % 2:
                before_from += 1  # keep UTF-16 code units aligned with the match
            after = self.buffer[b: b + self.context]
            if encoding == "utf-16le":
                after = after[: len(after) // 2 * 2]
            shown = preview(self.buffer[a:b], encoding)
            match = {"offset": s, "encoding": encoding, "length": b - a, "match": shown[:MATCH_PREVIEW],
                     "before": preview(self.buffer[before_from:a], encoding), "after": preview(after, encoding)}
            if by_encoding[encoding].literals is not None:
                match["pattern_index"] = by_encoding[encoding].which(self.buffer[a:b])
            if captured is not None:
                match.update(self._groups(captured, encoding))
            if len(shown) > MATCH_PREVIEW:
                match["match_cut"] = True  # read the rest with cdexp_read_file at offset, for length bytes
            self.matches.append(match)
            self.states.append((s, barred))
        # Keep everything still undecided, and the context before it.
        # (Never past what has arrived: buffer[0] must stay at self.start while the stream is short of next.)
        keep_from = max(self.start, min(min(self.next.values()) - self.history, end))
        self.buffer = self.buffer[keep_from - self.start:]
        self.start = keep_from


# D-1003: characters that str.isprintable() takes and that show as nothing or as a blank (Unicode's Default_Ignorable_Code_Point,
# the blank Braille pattern, two empty signs), so that two names look the same, or a name looks empty.
BLANK = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180d\u180f\u2800\u3164\ufe00-\ufe0f\uffa0\U00016fe4\U0001d159\U000e0100-\U000e01ef]")
