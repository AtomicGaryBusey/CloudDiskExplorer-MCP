"""Backlog items 35 and 34 (2026-11-12): cdexp 52aa865's unread-flag (X-Cdexp-Unread on ls and find, "unread": true
on a 404 under a folder the index build could not read) and ls-slack-counts (X-Cdexp-Indexed, X-Cdexp-Slack-Names and
X-Cdexp-Slack-State on an ext folder's pages past its indexed entries). Item 35 is the automated security review of
832862c (MEDIUM): a folder named to hold "; its directory blocks were not read for deleted names: " made the slack
note's match start inside the path, so not_read was never set."""
from __future__ import annotations

import pytest
from conftest import ToolFailed
from test_r1110 import _find
from test_round26 import _features
from test_slack_allocated import COUNT_NOTE, _paged

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError
from urllib.parse import quote


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_ls_indexed", "_tool_flags", "_results_read"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


SLACK_UNREAD = "its directory blocks were not read for deleted names"
CAP = "more deleted names than 4096, or directory blocks than 64: the rest are not listed"
REST = (" could not be read when the index was built ({why}): what it holds is missing from the index, not absent from "
        "the volume; index the volume again to try it again")


def unread(folder: str = "this directory", why: str = "timeout") -> str:
    """cdexp's cli.unread_note, as it writes it."""
    return folder + REST.format(why=why)


TAILS = ["", "; " + CAP, f"; {SLACK_UNREAD}: boom", f"; {SLACK_UNREAD}: a; b", f"; {SLACK_UNREAD}: x; {CAP}",
         f"; {SLACK_UNREAD}: " + "e" * 200, f"; {SLACK_UNREAD}: a\nb", f"; {SLACK_UNREAD}: ",
         f"; {SLACK_UNREAD}: " + COUNT_NOTE.format(n=1, m=1).replace("; ", "")]

# Folder names (evidence) holding cdexp's own words in several positions. Each first one failed before this change.
CRAFTED = [
    f"/a; {SLACK_UNREAD}: b",  # the review's: the slack note's match began inside the path
    f"/{SLACK_UNREAD}: b",
    f"/a; {CAP}",
    "/a; " + COUNT_NOTE.format(n=3, m=1),
    "/a" + REST.format(why="t") + f"; {SLACK_UNREAD}: ",  # a folder named like a whole unread note and a cut
    f"/x/; {SLACK_UNREAD}: /y; {SLACK_UNREAD}: z",
    f"/a\n; {SLACK_UNREAD}: \n",
    "/",
    "/" + "; " * 40,
]


@pytest.mark.parametrize("folder", CRAFTED)
@pytest.mark.parametrize("tail", TAILS)
def test_no_folder_name_hides_the_unread_note(folder, tail):
    assert srv._unread_in_note(unread(folder) + tail) is True
    assert srv._unread_in_note(unread("this directory", why=folder) + tail) is True  # a why quoting a path


@pytest.mark.parametrize("folder", CRAFTED[:7])
@pytest.mark.parametrize("tail", ["", "; " + CAP])
async def test_an_unread_folder_with_a_crafted_name_is_not_read_on_ls(call, monkeypatch, folder, tail):
    # the review's case: before this change _before_slack_note cut the note at the "; " inside the folder's name (it
    # failed for CRAFTED[0], [5] and [6] with no slack note after the folder's)
    _paged(monkeypatch, indexed=1, slack=2, note=unread(folder) + tail)
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", limit=7)
    assert out["not_read"] is True


@pytest.mark.parametrize("note", [
    COUNT_NOTE.format(n=3, m=1),
    CAP,
    f"{SLACK_UNREAD}: " + unread("/a"),  # a read error quoting a whole unread note
    f"{SLACK_UNREAD}: q; " + unread("/a"),
    f"{SLACK_UNREAD}: q; " + unread("/a") + "; " + CAP,
    "a deleted directory whose first cluster is in use again; a live directory starts there now: " + unread("/x"),
    "a deleted directory whose first cluster is in use again; a live directory starts there now: " + unread("/x")
    + "; " + CAP,
    unread("x"),  # neither a path nor "this directory"
    unread("this directory") + " ",
    unread("/a") + ";" + CAP,
    unread("/a") + "; " + CAP + " ",
    unread("/a")[:-1],
    "/a" + srv.UNREAD_TAIL,  # no "could not be read" before the why
    "this directory was odd" + srv.UNREAD_TAIL,
    unread("/a") + f"; {SLACK_UNREAD}: " + "e" * 201,  # cdexp cuts its read error at 200 characters
    unread("/a") + f"; {SLACK_UNREAD}" + "x",
    "/a could not be read when the index was built: what it holds is missing from the index, not absent from the "
    "volume; index the volume again to try it again",  # no why
])
def test_a_note_that_is_not_cdexps_unread_note_is_not_read_as_one(note):
    assert srv._unread_in_note(note) is False


def test_a_long_note_is_read_in_linear_time():
    import time
    note = unread("/" + "; " * 20000) + "; " + CAP
    began = time.perf_counter()
    assert srv._unread_in_note(note) is True
    assert time.perf_counter() - began < 1


# -- the flag (unread-flag) -----------------------------------------------------------------------------------------

def _ls(monkeypatch, headers: dict, features: list[str], rows=None):
    async def get(*segments, params=None):
        assert segments[-1] == "ls"
        return list(rows if rows is not None else [{"path": "/tmp/a", "name": "a", "kind": "file", "ref": 3,
                                                    "deleted": False}]), dict(headers)

    async def next_calls(*args, **kwargs):
        return {}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_next_calls", next_calls)
    _features(monkeypatch, features)


@pytest.mark.parametrize("flag, note, features, expected", [
    ("1", None, [srv.UNREAD_FLAG], True),
    ("1", COUNT_NOTE.format(n=1, m=1), [srv.UNREAD_FLAG], True),
    ("1", f"/a; {SLACK_UNREAD}: b", [srv.UNREAD_FLAG], True),
    ("0", unread("/a"), [srv.UNREAD_FLAG], False),  # the flag alone tells: no note matching at all
    (None, unread("/a"), [srv.UNREAD_FLAG], False),
    ("true", unread("/a"), [srv.UNREAD_FLAG], False),
    (" 1", unread("/a"), [srv.UNREAD_FLAG], False),
    ("01", None, [srv.UNREAD_FLAG], False),
    ("1", None, [], True),  # only a cdexp with the flag sends it
    (None, unread("/a"), [], True),  # an older cdexp: the note's form
    ("0", unread("/a"), [], True),
])
async def test_not_read_comes_from_the_flag_where_cdexp_declares_it(call, monkeypatch, flag, note, features, expected):
    headers = {**({srv.UNREAD_HEADER: flag} if flag is not None else {}),
               **({"X-Cdexp-Note": quote(note, safe=" :;,()/$")} if note else {})}
    _ls(monkeypatch, headers, features)
    out = await call("cdexp_ls", disk="lin", volume="1", path="/a")
    assert out.get("not_read", False) is expected
    if note:
        assert out["note"] == note  # still passed through, scrubbed, as data


async def test_the_note_still_passes_through_scrubbed_with_the_flag(call, monkeypatch):
    _ls(monkeypatch, {srv.UNREAD_HEADER: "1", "X-Cdexp-Note": quote(unread("/a", why="x\x1b[2J"))}, [srv.UNREAD_FLAG])
    monkeypatch.setattr(srv, "_scrub", lambda text: text.replace("x", "[hidden]"))
    out = await call("cdexp_ls", disk="lin", volume="1", path="/a")
    assert "[hidden]" in out["note"] and "\x1b" not in out["note"] and out["not_read"] is True


async def test_features_are_not_asked_with_no_note_and_no_flag(call, monkeypatch):
    _ls(monkeypatch, {}, [])
    asked: list = []

    async def feats():
        asked.append(1)
        return []

    monkeypatch.setattr(srv, "_features", feats)
    srv._journal_looked.add(("lin", "1"))  # its journal asked about before, as once for every volume
    monkeypatch.setattr(srv, "_features_seen", [])  # known since an earlier call (_disk_changed asks where it is not)
    out = await call("cdexp_ls", disk="lin", volume="1", path="/a")
    assert asked == [] and "not_read" not in out


def _find_headers(monkeypatch, headers: dict, features: list[str], rows=()):
    _find(monkeypatch, list(rows))
    base = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] == "find":
            return list(rows), dict(headers)
        return await base(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, ["find-filters", "find-unread-note", *features])


@pytest.mark.parametrize("flag, note, features, expected", [
    ("1", None, [srv.UNREAD_FLAG], True),
    ("1", "something else", [srv.UNREAD_FLAG], True),
    ("0", unread("/usr/php"), [srv.UNREAD_FLAG], False),
    (None, unread("/usr/php"), [], True),
    (None, unread(f"/usr/php; {SLACK_UNREAD}: b"), [], True),
    (None, "/usr/php " + srv.UNREAD_NOTE_WORDS, [], False),  # not cdexp's form
])
async def test_find_reads_the_flag_too(call, monkeypatch, flag, note, features, expected):
    headers = {**({srv.UNREAD_HEADER: flag} if flag is not None else {}),
               **({"X-Cdexp-Note": quote(note, safe=" :;,()/$")} if note else {})}
    _find_headers(monkeypatch, headers, features)
    out = await call("cdexp_find", disk="web", volume="2", under="/usr/php")
    assert out.get("not_read", False) is expected
    assert ("under_note" in out) is not expected  # "nothing in it matches" only where the folder was read
    if note:
        assert out["note"] == note


async def test_select_keeps_the_flag_as_received(monkeypatch):
    _find_headers(monkeypatch, {srv.UNREAD_HEADER: "1"}, [])
    notes: dict = {}
    await srv._select("web", "2", "*", "include", "/usr/php", None, "", notes=notes)
    assert notes == {"unread": "1"}
    _find_headers(monkeypatch, {}, [])
    notes = {}
    await srv._select("web", "2", "*", "include", "/usr/php", None, "", notes=notes)
    assert notes == {"unread": None}


# -- the 404 under an unread folder ---------------------------------------------------------------------------------

@pytest.mark.parametrize("extra, said", [({"unread": True}, True), ({"unread": "true"}, False), ({"unread": 1}, False),
                                         ({}, False)])
async def test_a_404_under_an_unread_folder_says_the_absence_is_not_known(call, monkeypatch, extra, said):
    async def get(*segments, params=None):
        raise CdexpApiError(404, "not_found", "not found: /a/b", extra)

    monkeypatch.setattr(srv.client, "get", get)
    with pytest.raises(ToolFailed) as failed:
        await call("cdexp_ls", disk="lin", volume="1", path="/a/b")
    assert (srv.NOT_FOUND_UNREAD_NOTE in str(failed.value)) is said
    assert "not found: /a/b" in str(failed.value)


def test_only_not_found_carries_the_note():
    assert srv.NOT_FOUND_UNREAD_NOTE not in srv._describe(CdexpApiError(400, "bad_request", "x", {"unread": True}))


# -- ls-slack-counts --------------------------------------------------------------------------------------------------

def _counts(indexed="3", names="6", state="read", **more):
    return {"X-Cdexp-Indexed": indexed, "X-Cdexp-Slack-Names": names, "X-Cdexp-Slack-State": state,
            "X-Cdexp-Truncated": "1", **more}


@pytest.mark.parametrize("state, at_least, noted", [("read", False, False), ("capped", True, False),
                                                    ("not-read", False, True)])
async def test_the_counts_give_the_folders_total(call, monkeypatch, state, at_least, noted):
    _ls(monkeypatch, _counts(state=state), [srv.LS_SLACK_COUNTS, srv.LS_SLACK_PAGED])
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", limit=1, offset=3)
    assert out["total"] == 9 and out["next_offset"] == 4  # more follow, yet the total is known
    assert out.get("total_at_least", False) is at_least
    assert out["slack_state"] == state
    assert (out.get("slack_state_note") == srv.SLACK_NOT_READ_NOTE) is noted
    assert "not_read" not in out  # the slack not read is not the index's gap
    assert list(out).index("total") < list(out).index("next_offset")


async def test_slack_not_read_and_an_unread_folder_stay_apart(call, monkeypatch):
    _ls(monkeypatch, _counts(names="0", state="not-read", **{srv.UNREAD_HEADER: "1"}),
        [srv.LS_SLACK_COUNTS, srv.UNREAD_FLAG])
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp")
    assert out["not_read"] is True and out["slack_state"] == "not-read" and out["total"] == 3
    assert out["total_at_least"] is True  # review of the 2026-11-12 work: an unread folder's live entries are not listed
    assert "deleted names are not known" in srv.SLACK_NOT_READ_NOTE and "not_read" in srv.SLACK_NOT_READ_NOTE


async def test_without_the_feature_the_counts_are_ignored(call, monkeypatch):
    _ls(monkeypatch, _counts(), [srv.LS_SLACK_PAGED])
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", limit=1, offset=3)
    assert out["total"] is None and "slack_state" not in out and "total_at_least" not in out


@pytest.mark.parametrize("headers, total, state", [
    (_counts(indexed="-1"), None, "read"),
    (_counts(indexed="+3"), None, "read"),
    (_counts(names=" 6"), None, "read"),
    (_counts(names="6.0"), None, "read"),
    (_counts(names=""), None, "read"),
    (_counts(names="٦"), None, "read"),  # a digit, but not an ASCII one
    (_counts(state="READ"), None, None),
    (_counts(state="partial"), None, None),
    (_counts(state=""), None, None),
    (_counts(indexed="03", names="0"), 3, "read"),
    ({k: v for k, v in _counts().items() if k != "X-Cdexp-Indexed"}, None, "read"),
    ({"X-Cdexp-Slack-State": "capped", "X-Cdexp-Truncated": "1"}, None, "capped"),
])
async def test_the_headers_are_read_strictly(call, monkeypatch, headers, total, state):
    _ls(monkeypatch, headers, [srv.LS_SLACK_COUNTS])
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", limit=1, offset=3)
    assert out["total"] == total and out.get("slack_state") == state
    assert ("total_at_least" in out) is (total is not None and state == "capped")


async def test_deleted_only_keeps_its_own_total_and_passes_the_state(call, monkeypatch):
    rows = [{"path": "/tmp/d", "name": "d", "kind": "file", "ref": 9, "deleted": True}]
    _ls(monkeypatch, {**_counts(state="not-read"), "X-Cdexp-Truncated": "0"}, [srv.LS_SLACK_COUNTS], rows=rows)
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", deleted="only")
    # review of the 2026-11-12 backlog work: the deleted names are not known, so the deleted rows found are at least
    assert out["total"] == 1 and out["slack_state"] == "not-read" and out["total_at_least"] is True


async def test_a_files_path_and_a_plain_page_get_no_counts(call, monkeypatch):
    _ls(monkeypatch, {"X-Cdexp-Truncated": "0"}, [srv.LS_SLACK_COUNTS])
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp")
    assert "slack_state" not in out and out["total"] == 1


def test_cdexp_declares_both_features():
    from test_round28 import _real_features
    real = _real_features(burns=True)
    assert srv.UNREAD_FLAG in real and srv.LS_SLACK_COUNTS in real


async def test_the_ls_description_names_the_counts():
    tools = {t.name: t for t in await srv.mcp.list_tools()}
    text = tools["cdexp_ls"].description
    assert "total_at_least" in text and "slack_state" in text and "52aa865" in text


def test_the_readme_names_both_features():
    from pathlib import Path
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    assert "`unread-flag`" in readme and "`ls-slack-counts`" in readme
