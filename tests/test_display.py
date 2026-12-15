"""A name holding characters that hide or reorder text gets an escaped `display` form beside it (owner decision,
2026-12-14, from Windows x64's Unicode check of the 20261214b pair: `path` stays exact, `display` is what a person
sees)."""
from __future__ import annotations

import json
import subprocess

import pytest

import clouddiskexplorer_mcp.server as srv
import conftest
from test_unread_slack import _ls

RLO = "/invoice\u202etxt.exe"
NAMES = [
    RLO, "a\u200bb", "\ufeffbom", "line\nbreak", "tab\tx", "nul\x00", "esc\x1b[31m", "plain name.txt", "café",
    "\U0001F468\u200d\U0001F469\u200d\U0001F467", "x\u200dy", "\u200d\U0001F468", "\U0001F468\u200d",
    "lone\ud83d", "astral\U000e0001", " sep", "ok/中文/ünï",
]


def test_printable_is_cdexps_own():
    """The same escaping as cdexp's cli._printable, character for character, run in cdexp's own Python."""
    code = ("import json, sys; from cdexp import cli; "
            "print(json.dumps([cli._printable(n) for n in json.loads(sys.stdin.read())]))")
    try:
        done = subprocess.run([str(conftest.CDEXP_PYTHON), "-c", code], input=json.dumps(NAMES), text=True,
                              capture_output=True, timeout=60)
    except OSError as exc:
        pytest.skip(f"cdexp's Python not runnable: {exc}")
    if done.returncode:
        pytest.skip(f"cdexp's _printable not importable: {done.stderr[-300:]}")
    assert json.loads(done.stdout) == [srv._printable(n) for n in NAMES]


def test_a_spoofing_name_gets_display_and_keeps_its_path():
    out = srv._with_display({"_untrusted": srv.UNTRUSTED, "entries": [
        {"path": RLO, "name": "invoice\u202etxt.exe", "kind": "file"},
        {"path": "/clean.txt", "name": "clean.txt", "kind": "file"}]})
    first, second = out["entries"]
    assert first["path"] == RLO  # exact, so it round-trips
    assert first["display"] == {"path": "/invoice\\u202etxt.exe", "name": "invoice\\u202etxt.exe"}
    assert "display" not in second


@pytest.mark.parametrize("key, kept", [("message", True), ("note", True), ("text", True), ("target_path", False),
                                       ("likely_name", False), ("file", False), ("parent_dir", False)])
def test_only_name_fields_are_read(key, kept):
    out = srv._with_display({key: "a\u202eb"})
    assert ("display" not in out) is kept


def test_an_emoji_sequence_needs_no_display_but_a_lone_joiner_does():
    family = "\U0001F468\u200d\U0001F469\u200d\U0001F467.jpg"
    assert "display" not in srv._with_display({"name": family})
    assert srv._with_display({"name": "x\u200dy"})["display"] == {"name": "x\\u200dy"}


def test_a_table_page_gains_a_display_column():
    out = srv._with_display({"entry_columns": ["path", "kind"], "entries": [[RLO, "file"], ["/b", "dir"]]})
    assert out["entry_columns"] == ["path", "kind", "display"]
    assert out["entries"] == [[RLO, "file", {"path": "/invoice\\u202etxt.exe"}], ["/b", "dir", None]]
    rows = srv._with_display({"table_columns": ["file", "n"], "rows": [["/ok", 1]]})
    assert rows["table_columns"] == ["file", "n"]  # nothing to show: no column


def test_nested_names_and_a_long_one():
    out = srv._with_display({"rows": [{"path": "/a", "streams": {"x": 1}, "inner": {"target": "t\u202e"}}]})
    assert out["rows"][0]["inner"]["display"] == {"target": "t\\u202e"}
    long = srv._with_display({"name": "\u200b" * 900})["display"]["name"]
    assert len(long) == srv.DISPLAY_MAX and long.endswith(srv.DISPLAY_CUT)


def test_a_display_already_there_is_left_alone():
    assert srv._with_display({"name": "a\u202e", "display": "cdexp's"}) == {"name": "a\u202e", "display": "cdexp's"}


async def test_cdexp_ls_gives_display_through_the_tool(call, monkeypatch):
    _ls(monkeypatch, {}, [], rows=[{"path": RLO, "name": "invoice\u202etxt.exe", "kind": "file", "ref": 9,
                                    "deleted": False}, {"path": "/b", "name": "b", "kind": "file", "ref": 10,
                                                         "deleted": False}])
    out = await call("cdexp_ls", disk="ntfs", volume="0", path="/")
    entry = next(e for e in out["entries"] if e["path"] == RLO)
    assert entry["display"]["path"] == "/invoice\\u202etxt.exe"
    table = await call("cdexp_ls", disk="ntfs", volume="0", path="/", rows_as="table")
    assert table["entry_columns"][-1] == "display"


def test_the_instructions_point_at_display():
    assert "`display`" in srv.INSTRUCTIONS and len(srv.INSTRUCTIONS) < 3896
