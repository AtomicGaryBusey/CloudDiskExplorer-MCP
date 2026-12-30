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


def test_blank_characters_are_escaped_as_cdexp_does():
    """cdexp 572e0f58 escapes them too; an older cdexp shows them as they are."""
    names = ["a\u3164b", "\u115f", "x\u2800", "v\ufe0fw", "\u2764\ufe0f", "1\ufe0f\u20e3", "\uffa0", "g\u034fh", "t\U000e0100"]
    code = "import json, sys; from cdexp import cli; print(json.dumps([cli._printable(n) for n in json.loads(sys.stdin.read())]))"
    done = subprocess.run([str(conftest.CDEXP_PYTHON), "-c", code], input=json.dumps(names), text=True, capture_output=True, timeout=60)
    theirs = json.loads(done.stdout)
    if theirs[0] == names[0]:
        pytest.skip("this cdexp does not escape them")
    assert theirs == [srv._printable(n) for n in names]


def test_a_spoofing_name_gets_display_and_keeps_its_path():
    out = srv._with_display({"_untrusted": srv.UNTRUSTED, "entries": [
        {"path": RLO, "name": "invoice\u202etxt.exe", "kind": "file"},
        {"path": "/clean.txt", "name": "clean.txt", "kind": "file"}]})
    first, second = out["entries"]
    assert first["path"] == RLO  # exact, so it round-trips
    assert first[srv.DISPLAY_KEY] == {"path": "/invoice\\u202etxt.exe", "name": "invoice\\u202etxt.exe"}
    assert srv.DISPLAY_KEY not in second


@pytest.mark.parametrize("key, kept", [("message", True), ("note", True), ("text", True), ("target_path", False),
                                       ("likely_name", False), ("file", False), ("parent_dir", False)])
def test_only_name_fields_are_read(key, kept):
    out = srv._with_display({key: "a\u202eb"})
    assert (srv.DISPLAY_KEY not in out) is kept


def test_an_emoji_sequence_needs_no_display_but_a_lone_joiner_does():
    family = "\U0001F468\u200d\U0001F469\u200d\U0001F467.jpg"
    assert srv.DISPLAY_KEY not in srv._with_display({"name": family})
    assert srv._with_display({"name": "x\u200dy"})[srv.DISPLAY_KEY] == {"name": "x\\u200dy"}


def test_a_table_page_gains_a_display_column():
    out = srv._with_display({"entry_columns": ["path", "kind"], "entries": [[RLO, "file"], ["/b", "dir"]]})
    assert out["entry_columns"] == ["path", "kind", srv.DISPLAY_KEY]
    assert out["entries"] == [[RLO, "file", {"path": "/invoice\\u202etxt.exe"}], ["/b", "dir", None]]
    rows = srv._with_display({"table_columns": ["file", "n"], "rows": [["/ok", 1]]})
    assert rows["table_columns"] == ["file", "n"]  # nothing to show: no column


def test_nested_names_and_a_long_one():
    out = srv._with_display({"rows": [{"path": "/a", "streams": {"x": 1}, "inner": {"target": "t\u202e"}}]})
    assert out["rows"][0]["inner"][srv.DISPLAY_KEY] == {"target": "t\\u202e"}
    long = srv._with_display({"name": "\u200b" * 900})[srv.DISPLAY_KEY]["name"]
    assert len(long) == srv.DISPLAY_MAX and long.endswith(srv.DISPLAY_CUT)


def test_a_display_key_from_evidence_never_suppresses_the_escape():
    """Security review of e27cace: a `display` or `_display` already there (from cdexp's data or evidence) is no reason
    to skip: the server's key is always written, from the name itself."""
    out = srv._with_display({"name": "a\u202e", "display": "x", srv.DISPLAY_KEY: {"name": "forged"}})
    assert out[srv.DISPLAY_KEY] == {"name": "a\\u202e"} and out["display"] == "x"
    assert out[srv.DISPLAY_COLLIDED] == {"name": "forged"}  # security review of 21b8ec0: kept apart, never dropped
    # Security review of 8e1c5fa: a value under the server's key that the server did not write never stays there, even
    # where no name needs escaping (a clean record, or a dict keyed by evidence, a stream named _display): it moves.
    clean = srv._with_display({"name": "a", srv.DISPLAY_KEY: {"name": "forged"}})
    assert clean == {"name": "a", srv.DISPLAY_COLLIDED: {"name": "forged"}}
    streams = srv._with_display({"streams": {"x": 1, srv.DISPLAY_KEY: "evidence"}})["streams"]
    assert streams == {"x": 1, srv.DISPLAY_COLLIDED: "evidence"}
    both = srv._with_display({"name": "a", srv.DISPLAY_KEY: "y", srv.DISPLAY_COLLIDED: "x"})
    assert both == {"name": "a", srv.DISPLAY_COLLIDED: {srv.DISPLAY_COLLIDED: "x", srv.DISPLAY_KEY: "y"}}
    again = srv._with_display(srv._with_display({"name": "a\u202e"}))
    assert again == {"name": "a\u202e", srv.DISPLAY_KEY: {"name": "a\\u202e"}}  # a second pass changes nothing
    t = srv._with_display({"entry_columns": ["path", srv.DISPLAY_KEY], "entries": [["/a\u202e", "forged"], ["/b", "f"]]})
    # The engineering review's D-905: the forged cell is kept apart, never dropped.
    assert t["entries"] == [["/a\u202e", {"path": "/a\\u202e"}, "forged"], ["/b", None, "f"]]
    t2 = srv._with_display({"entry_columns": ["path", "display"], "entries": [["/a\u202e", "x"]]})
    assert t2["entry_columns"] == ["path", "display", srv.DISPLAY_KEY]


@pytest.mark.parametrize("key", ["names", "paths", "earlier_names", "unread_paths", "folder", "stream", "filename"])
def test_lists_and_more_name_fields(key):
    """Security review of e27cace: a list of names (a lifecycle's names, unreadable_paths) is read item by item."""
    value = ["/ok", "/b\u202ec"] if key.endswith("s") else "b\u202ec"
    shown = srv._with_display({key: value})[srv.DISPLAY_KEY][key]
    assert shown == ({"1": "/b\\u202ec"} if key.endswith("s") else "b\\u202ec")
    assert srv.DISPLAY_KEY not in srv._with_display({key: ["/ok", 3]})


async def test_a_page_of_spoofing_names_stays_within_its_budget(call, monkeypatch):
    """Security review of e27cace: the escaped forms are counted when a page is fitted, not added after it."""
    name = "\u200b" * 120
    rows = [{"path": f"/{name}{i}", "name": f"{name}{i}", "kind": "file", "ref": i, "deleted": False}
            for i in range(400)]
    _ls(monkeypatch, {}, [], rows=rows)
    for rows_as in ("objects", "table"):
        out = await call("cdexp_ls", disk="ntfs", volume="0", path="/", limit=400, rows_as=rows_as)
        assert srv._sent_bytes(out) <= srv.PAGE_BUDGET + 2000
        assert out.get("next_offset")


async def test_cdexp_ls_gives_display_through_the_tool(call, monkeypatch):
    _ls(monkeypatch, {}, [], rows=[{"path": RLO, "name": "invoice\u202etxt.exe", "kind": "file", "ref": 9,
                                    "deleted": False}, {"path": "/b", "name": "b", "kind": "file", "ref": 10,
                                                         "deleted": False}])
    out = await call("cdexp_ls", disk="ntfs", volume="0", path="/")
    entry = next(e for e in out["entries"] if e["path"] == RLO)
    assert entry[srv.DISPLAY_KEY]["path"] == "/invoice\\u202etxt.exe"
    table = await call("cdexp_ls", disk="ntfs", volume="0", path="/", rows_as="table")
    assert table["entry_columns"][-1] == srv.DISPLAY_KEY


def test_the_instructions_point_at_display():
    assert "`_display`" in srv.INSTRUCTIONS and len(srv.INSTRUCTIONS) < 3896


async def test_a_results_page_of_spoofing_names_stays_within_its_budget(call, monkeypatch):
    from test_round26 import _job
    name = "\u200b" * 120
    _job(monkeypatch, [{"path": f"/{name}{i}", "size": i} for i in range(400)], "journal", [])
    for rows_as in ("objects", "table"):
        out = await call("cdexp_job_results", job_id="1-1", limit=400, rows_as=rows_as)
        assert srv._sent_bytes(out) <= srv.PAGE_BUDGET + 2000
        assert out.get("next_offset")


async def test_any_tool_gets_display_from_the_wrapper(call, monkeypatch):
    """cdexp_stat's entry is fitted by no page helper: the wrapper's pass gives it the escaped form."""
    async def get(*segments, params=None):
        assert segments[-1] == "entry"
        return {"path": RLO, "name": "invoice\u202etxt.exe", "kind": "file", "ref": 9}, {}

    async def nothing(*_a, **_k):
        return {}

    async def no(*_a, **_k):
        return False

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_stat_gaps", no)
    monkeypatch.setattr(srv, "_exfat_unchecked", nothing)
    monkeypatch.setattr(srv, "_udf_folder_pointer", nothing)
    out = await call("cdexp_stat", disk="ntfs", volume="0", path=RLO)
    assert out["entry"]["path"] == RLO
    assert out["entry"][srv.DISPLAY_KEY] == {"path": "/invoice\\u202etxt.exe", "name": "invoice\\u202etxt.exe"}


def test_a_long_list_of_names_is_capped_in_all():
    """Security review of 21b8ec0: only the names that need it, by place, and at most DISPLAY_LIST_MAX in all."""
    names = ["\u200b" * 100 + str(i) for i in range(50)]
    shown = srv._with_display({"names": names})[srv.DISPLAY_KEY]["names"]
    texts = [v for k, v in shown.items() if k != "more"]
    assert sum(len(t) for t in texts) <= srv.DISPLAY_LIST_MAX
    assert shown["more"] == 50 - len(texts) > 0
    assert shown["0"] == "\\u200b" * 100 + "0"


def test_fit_counts_the_escaped_forms():
    """Security review of 21b8ec0: every paged path fits with the escaped forms counted (_fit and _table_fit)."""
    rows = [{"path": "/" + "\u200b" * 120 + str(i)} for i in range(400)]
    kept = srv._fit(rows, 20_000, rows=True)
    assert srv._sent_bytes(kept) <= 20_000 + 2000 and srv.DISPLAY_KEY in kept[0]
    n = srv._table_fit(rows, 20_000)
    assert srv._sent_bytes(srv._as_table({"rows": srv._with_display(rows[:n])})) <= 20_000 + 2000


@pytest.mark.parametrize("key", ["streams", "by_folder", "unread_directories"])
def test_a_dicts_keys_that_are_names_are_escaped_by_place(key):
    """Backlog (2026-12-14): names that are a dict's keys (an entry's streams, find's by_folder, a diff's unread
    directories) get their escaped forms by their place among the keys."""
    value = {"/ok": 1, "/b\u202ec": 2}
    out = srv._with_display({key: value})
    assert out[key] == value and out[srv.DISPLAY_KEY] == {key: {"keys": {"1": "/b\\u202ec"}}}
    assert srv.DISPLAY_KEY not in srv._with_display({key: {"/ok": 1}})
    assert srv._with_display(out) == out  # a second pass changes nothing
    assert srv.DISPLAY_KEY not in srv._with_display({"other": value})  # only the dicts known to be keyed by names


@pytest.mark.parametrize("blank", ["\u034f", "\u115f", "\u1160", "\u17b4", "\u17b5", "\u180b", "\u180d", "\u180f", "\u2800", "\u3164",
                                   "\ufe00", "\ufe0e", "\ufe0f", "\uffa0", "\U00016fe4", "\U0001d159", "\U000e0100", "\U000e01ef"])
def test_a_character_that_shows_as_nothing_is_escaped(blank):
    """D-1003: it counts as printable, and "report<blank>.doc" looks like "report.doc" beside it."""
    assert blank.isprintable()
    escaped = f"\\u{ord(blank):04x}" if ord(blank) <= 0xFFFF else f"\\U{ord(blank):08x}"
    out = srv._with_display({"path": f"/report{blank}.doc", "name": blank})
    assert (out["path"], out["name"]) == (f"/report{blank}.doc", blank)  # exact, so they round-trip
    assert out[srv.DISPLAY_KEY] == {"path": f"/report{escaped}.doc", "name": escaped}


@pytest.mark.parametrize("name", ["\u2764\ufe0f.png", "\u2600\ufe0e", "\u00a9\ufe0f", "\u2122\ufe0f 2026", "1\ufe0f\u20e3.txt", "#\ufe0f\u20e3",
                                  "\U0001F3F3\ufe0f\u200d\U0001F308.jpg", "\u2934\ufe0f", "\u3297\ufe0f", "\ud55c\uae00", "\u2801\u2803"])
def test_an_emojis_own_selector_and_plain_text_need_no_display(name):
    assert srv.DISPLAY_KEY not in srv._with_display({"name": name})


@pytest.mark.parametrize("name, shown", [
    ("1\ufe0f.txt", "1\\ufe0f.txt"),                       # a digit and no keycap: it looks like 1.txt
    ("\u2764\ufe0f\ufe0f", "\u2764\ufe0f\\ufe0f"),           # a second selector
    ("\u2764\ufe00", "\u2764\\ufe00"),                    # no emoji selector
    ("\u845b\U000e0100", "\u845b\\U000e0100"),
])
def test_a_selector_that_is_no_emojis_is_escaped(name, shown):
    assert srv._printable(name) == shown
