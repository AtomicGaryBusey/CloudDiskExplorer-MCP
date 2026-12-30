"""Backlog items 23 and 11 (2026-11-12): cdexp 34eda16's ls-slack-paged (an ext folder's deleted slack names paged by
offset and limit after its indexed entries, by cdexp itself) and f29c0fd's find-allocated (each file's on-disk bytes:
a hashed diff's excludes take those off, and ls and find give allocated when fields name it)."""
from __future__ import annotations

from urllib.parse import quote

import pytest
from conftest import ToolFailed
from test_adopt1112 import _ls, _slack
from test_r1110b import GIB, _diff_place
from test_r1110c import OPTIONS
from test_round26 import EVIDENCE, _features
from test_round28 import _real_features

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_ls_indexed", "_tool_flags", "_results_read"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


def test_cdexp_declares_both_features():
    real = _real_features(burns=True)
    assert srv.LS_SLACK_PAGED in real and srv.FIND_ALLOCATED in real


# -- item 23: cdexp pages the slack names itself --------------------------------------------------------------------

COUNT_NOTE = ("{n} deleted name(s) from this folder's directory blocks' slack, after its {m} indexed entries; each "
              "names an inode (@N reads it)")


def _paged(monkeypatch, indexed: int, slack: int, note: str | None = None, features=None):
    """cdexp 34eda16's ls: the slack names at the offsets after the indexed entries, within limit, Truncated 1 while
    more follow, and its note on every page reaching past the indexed entries."""
    rows = [{"path": f"/tmp/f{i}", "name": f"f{i}", "kind": "file", "ref": i, "deleted": False} for i in range(indexed)]
    every = rows + _slack(slack)
    asked: list[dict] = []
    info: list[int] = []

    async def get(*segments, params=None):
        assert segments[-1] == "ls"
        asked.append(dict(params))
        at, limit = params["offset"], params["limit"]
        page = every[at:at + limit]
        headers = {"X-Cdexp-Truncated": "1" if at + len(page) < len(every) else "0"}
        if at + limit > indexed and (note or slack):
            headers["X-Cdexp-Note"] = quote(note if note is not None else COUNT_NOTE.format(n=slack, m=indexed))
        return page, headers

    async def feats():
        info.append(1)
        return list(features if features is not None else ["ext-deleted-entries", srv.LS_SLACK_PAGED])

    async def next_calls(*args, **kwargs):
        return {}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features", feats)
    monkeypatch.setattr(srv, "_next_calls", next_calls)
    return asked, info


async def test_paged_by_cdexp_every_entry_comes_once_and_nothing_is_counted(call, monkeypatch):
    asked, _ = _paged(monkeypatch, indexed=5, slack=12)
    seen, offset, out = [], 0, {}
    for _ in range(10):
        if offset is None:
            break
        out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", limit=4, offset=offset)
        seen += [e["path"] for e in out["entries"]]
        offset = out["next_offset"]
    assert seen == [f"/tmp/f{i}" for i in range(5)] + [f"/tmp/{EVIDENCE}{i}" for i in range(12)]
    assert out["total"] == 17
    assert [a["offset"] for a in asked] == [0, 4, 8, 12, 16]
    assert srv._ls_indexed == {}  # the workaround's memory is not used


async def test_an_offset_past_the_indexed_entries_is_cdexps_page_as_given(call, monkeypatch):
    asked, _ = _paged(monkeypatch, indexed=3, slack=6)
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", limit=2, offset=5)
    # cdexp's own offsets: 5 is the third slack name; the workaround would count the folder and skip two more
    assert [e["path"] for e in out["entries"]] == [f"/tmp/{EVIDENCE}2", f"/tmp/{EVIDENCE}3"]
    assert out["next_offset"] == 7 and out["total"] is None
    assert len(asked) == 1


async def test_an_offset_past_every_entry_gives_none_and_ends(call, monkeypatch):
    _paged(monkeypatch, indexed=3, slack=6)
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", limit=4, offset=40)
    assert out["entries"] == [] and out["next_offset"] is None and out["total"] is None


async def test_without_the_feature_the_workaround_still_places_them(call, monkeypatch):
    asked = _ls(monkeypatch, indexed=3, slack=6)  # an older cdexp: every slack name on any page past the indexed
    monkeypatch.setattr(srv, "LS_MAX", 2)
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", limit=2, offset=7)
    assert [e["path"] for e in out["entries"]] == [f"/tmp/{EVIDENCE}4", f"/tmp/{EVIDENCE}5"]
    assert len(asked) > 1  # counted


async def test_a_page_cdexp_says_more_follow_is_never_placed_again(call, monkeypatch):
    asked, _ = _paged(monkeypatch, indexed=3, slack=6)

    async def unreadable():
        raise srv.CdexpApiError(500, "boom", "internal")

    monkeypatch.setattr(srv, "_features", unreadable)  # not known: a page with more to follow is cdexp's as given
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", limit=2, offset=5)
    assert [e["path"] for e in out["entries"]] == [f"/tmp/{EVIDENCE}2", f"/tmp/{EVIDENCE}3"]
    assert len(asked) == 1


async def test_features_are_not_asked_for_a_page_with_no_slack_names(call, monkeypatch):
    _, info = _paged(monkeypatch, indexed=5, slack=0)
    srv._journal_looked.add(("lin", "1"))  # its journal asked about before, as once for every volume
    monkeypatch.setattr(srv, "_features_seen", [])  # known since an earlier call (_disk_changed asks where it is not)
    await call("cdexp_ls", disk="lin", volume="1", path="/tmp", limit=10)
    assert info == []


async def test_the_count_note_passes_through_and_is_not_read_as_unread(call, monkeypatch):
    _paged(monkeypatch, indexed=1, slack=33)
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", limit=7, offset=7)
    assert out["note"] == COUNT_NOTE.format(n=33, m=1)
    assert "not_read" not in out


async def test_a_read_error_quoting_the_unread_words_is_not_read_as_unread(call, monkeypatch):
    note = "its directory blocks were not read for deleted names: " + srv.UNREAD_NOTE_WORDS
    _paged(monkeypatch, indexed=1, slack=2, note=note)
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", limit=7)
    assert out["note"] == note and "not_read" not in out


async def test_an_unread_folder_with_a_slack_note_is_still_unread(call, monkeypatch):
    unread = (f"this directory {srv.UNREAD_NOTE_WORDS} (timeout): what it holds is missing from the index, not absent "
              "from the volume; index the volume again to try it again")
    for tail in ("", "; more deleted names than 4096, or directory blocks than 64: the rest are not listed",
                 "; its directory blocks were not read for deleted names: boom"):
        _paged(monkeypatch, indexed=1, slack=2, note=unread + tail)
        out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", limit=7)
        assert out["not_read"] is True, tail


async def test_the_note_is_scrubbed(call, monkeypatch):
    _paged(monkeypatch, indexed=1, slack=2, note="its directory blocks were not read for deleted names: x\x1b[2J")
    monkeypatch.setattr(srv, "_scrub", lambda text: text.replace("x", "[hidden]"))
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", limit=7)
    assert "[hidden]" in out["note"] and "\x1b" not in out["note"]


UNREAD_FORM = (f"this directory {srv.UNREAD_NOTE_WORDS} (timeout): what it holds is missing from the index, not "
               "absent from the volume; index the volume again to try it again")


@pytest.mark.parametrize("note, unread", [
    (COUNT_NOTE.format(n=3, m=0), False),
    ("3 deleted name(s) from this folder's directory blocks' slack, after its indexed entries; each names an inode "
     "(@N reads it)", False),  # before 34eda16 the count named no indexed entries
    (UNREAD_FORM + "; more deleted names than 4096, or directory blocks than 64: the rest are not listed", True),
    (UNREAD_FORM + "; its directory blocks were not read for deleted names: B; C", True),
    (UNREAD_FORM, True),
    ("A; more deleted names than 4096, or directory blocks than 64: the rest are not listed", False),
    # a folder named like the slack note is evidence: only cdexp's note at the end is taken off
    ("/its directory blocks were not read for deleted names: x could not be read when the index was built (y): z; "
     "index the volume again to try it again", False),
])
def test_only_the_slack_note_at_the_end_is_taken_off(note, unread):
    assert srv._unread_in_note(note) is unread


# -- item 11: allocated -------------------------------------------------------------------------------------------------

def _select_rows(monkeypatch, rows):
    asked: list = []

    async def select(disk, volume, pattern, deleted, under, kind, exclude, *rest, extra=None, **kw):
        asked.append(extra)
        return rows, False, True

    monkeypatch.setattr(srv, "_select", select)
    return asked


def _with(monkeypatch, *features):
    base = srv._features

    async def feats():
        return [*(await base() or []), *features]

    monkeypatch.setattr(srv, "_features", feats)


async def test_the_excludes_take_off_what_the_files_hold_on_the_volume(monkeypatch):
    _diff_place(monkeypatch, {("a", "1"): 10 * GIB, ("b", "1"): 10 * GIB})
    _with(monkeypatch, srv.FIND_ALLOCATED)
    asked = _select_rows(monkeypatch, [{"path": "/VM.vmdk", "kind": "file", "size": 8 * GIB, "allocated": GIB}])
    refused = await srv._too_costly("a", "1", "diff", OPTIONS)
    assert refused and f"less the {GIB} and {GIB} bytes" in refused  # a sparse image's size would have started it
    assert asked == [{"allocated": 1}, {"allocated": 1}]


@pytest.mark.parametrize("allocated", [None, True, -5, "8 GiB", 2.5])  # 2026-11-13: decimal text counts
async def test_an_allocated_not_known_takes_nothing_off(monkeypatch, allocated):
    _diff_place(monkeypatch, {("a", "1"): 10 * GIB, ("b", "1"): 10 * GIB})
    _with(monkeypatch, srv.FIND_ALLOCATED)
    _select_rows(monkeypatch, [{"path": "/VM.vmdk", "kind": "file", "size": 8 * GIB, "allocated": allocated}])
    assert await srv._excluded_bytes("a", "1", ["/VM.vmdk"]) == 0


async def test_allocated_is_taken_off_whole(monkeypatch):
    _features(monkeypatch, [srv.FIND_ALLOCATED])
    _select_rows(monkeypatch, [{"path": "/VM.vmdk", "kind": "file", "size": 8 * GIB, "allocated": 9 * GIB},
                               {"path": "/VM.vmdk", "kind": "file", "size": 1, "allocated": 0, "stream": "x"}])
    assert await srv._excluded_bytes("a", "1", ["/VM.vmdk"]) == 9 * GIB


async def test_without_the_feature_the_size_is_taken_off_and_allocated_not_asked(monkeypatch):
    _diff_place(monkeypatch, {("a", "1"): 10 * GIB, ("b", "1"): 10 * GIB})
    asked = _select_rows(monkeypatch, [{"path": "/VM.vmdk", "kind": "file", "size": 8 * GIB, "allocated": GIB}])
    assert f"come to {2 * GIB} and {2 * GIB} bytes" in await srv._too_costly("a", "1", "diff", OPTIONS)
    assert asked == [None, None]
    _select_rows(monkeypatch, [{"path": "/VM.vmdk", "kind": "file", "size": -1}])
    assert await srv._excluded_bytes("a", "1", ["/VM.vmdk"]) == 0


@pytest.mark.parametrize("fields, full, sent", [
    (["allocated"], False, True), (["size", "allocated"], True, True), (["size"], False, False), (None, True, False),
    (None, False, False)])
async def test_allocated_is_asked_for_on_ls_and_find_only_when_fields_name_it(call, monkeypatch, fields, full, sent):
    asked = _ls(monkeypatch, indexed=2, slack=0, features=["find-allocated"])
    kwargs = {"fields": fields} if fields else {}
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", full=full, **kwargs)
    assert (asked[-1].get("allocated") == 1) is sent
    if sent:
        assert all("allocated" in e for e in out["entries"])
    found: list[dict] = []

    async def select(disk, volume, pattern, deleted, under, kind, exclude, with_, utc_offset, extra, notes, whole=False):
        found.append(dict(extra))
        return [], False, True

    monkeypatch.setattr(srv, "_select", select)
    await call("cdexp_find", disk="lin", volume="1", full=full, **kwargs)
    assert (found[-1].get("allocated") == 1) is sent


async def test_allocated_is_refused_without_the_feature(call, monkeypatch):
    _ls(monkeypatch, indexed=2, slack=0, features=["ext-deleted-entries"])
    with pytest.raises(ToolFailed, match="no find-allocated support"):
        await call("cdexp_ls", disk="lin", volume="1", path="/tmp", fields=["allocated"])
    with pytest.raises(ToolFailed, match="no find-allocated support"):
        await call("cdexp_find", disk="lin", volume="1", fields=["allocated"])


def test_the_fields_help_says_what_allocated_costs():
    import typing
    text = typing.get_args(srv.Fields)[1].description
    assert "allocated" in text and "one record read per row" in text and "find-allocated" in text


async def test_the_ls_description_says_cdexp_pages_the_slack_names():
    tools = {t.name: t for t in await srv.mcp.list_tools()}
    assert "34eda16" in tools["cdexp_ls"].description


def test_the_readme_names_both_features():
    from pathlib import Path
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    assert "`ls-slack-paged`" in readme and "`find-allocated`" in readme

