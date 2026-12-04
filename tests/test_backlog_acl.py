"""Own backlog item 4 (2026-12-03): the private access list's text, as cdexp writes its own (cdexp/private.py). The
creation itself runs only on Windows (tests/test_winfs.py)."""

from __future__ import annotations

import errno

import pytest

from clouddiskexplorer_mcp import winfs


def test_the_private_list_is_cdexps(monkeypatch):
    monkeypatch.setattr(winfs, "_SID", ["S-1-5-21-1-2-3-1001"])
    assert winfs.private_sddl(folder=True) == ("D:P(A;OICI;FA;;;S-1-5-21-1-2-3-1001)(A;OICI;FA;;;SY)"
                                               "(A;OICI;FA;;;BA)")
    assert winfs.private_sddl(folder=False) == "D:P(A;;FA;;;S-1-5-21-1-2-3-1001)(A;;FA;;;SY)(A;;FA;;;BA)"


def test_it_matches_cdexps_own_text():
    import re
    from pathlib import Path
    import conftest
    source = (Path(conftest.CDEXP_SRC) / "cdexp" / "private.py").read_text(encoding="utf-8")
    theirs = re.search(r'return f"(D:P\(A;\{inherit\};FA;;;\{user_sid\(\)\}\)\(A;\{inherit\};FA;;;SY\)'
                       r'\(A;\{inherit\};FA;;;BA\))"', source)
    assert theirs, "cdexp's private access list changed: compare winfs.private_sddl with cdexp/private.py's _sddl"


def test_a_name_is_measured_in_utf16_units():
    # cdexp's review of its port of winfs: an emoji is two UTF-16 units, so len() gave a UNICODE_STRING too short.
    from clouddiskexplorer_mcp import winfs
    assert winfs._utf16_units("case") == 4
    assert winfs._utf16_units("case-\U0001f600") == 7  # one character, two units
    assert winfs._utf16_units("é" * 255) == 255
    with pytest.raises(OSError) as raised:
        winfs._utf16_units("\U0001f600" * 128)  # 128 characters, 256 units
    assert raised.value.errno == errno.ENAMETOOLONG
