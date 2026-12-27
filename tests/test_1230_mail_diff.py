"""Round r1230: a diff whose rows hold mail stores offers mail-diff of the same two sides."""

import pytest

import clouddiskexplorer_mcp.server as srv
from test_round18 import _job

BIRD = "/Users/x/AppData/Roaming/Thunderbird/Profiles/a.default/Mail/Local Folders/Inbox"
OTHER = {"other_disk": "b", "other_volume": "2"}


async def _page(call, monkeypatch, paths, options=OTHER, analysis="diff", declared=True, **asked):
    async def is_declared(feature):
        return declared and feature == "mail-diff"

    async def order(*_a, **_k):
        return {}
    monkeypatch.setattr(srv, "_declared", is_declared)
    monkeypatch.setattr(srv, "_sides_order", order)
    _job(monkeypatch, [{"path": p} for p in paths], analysis)
    if options is not None:
        monkeypatch.setitem(srv._runs, "1-1", ("a", "1", analysis, options))
    return await call("cdexp_job_results", job_id="1-1", **asked)


def _call(**other):
    return {"tool": "cdexp_run_analysis", "arguments": {"disk": "a", "volume": "1", "kind": "mail-diff", "options": other}}


@pytest.mark.parametrize("path", [BIRD, "/x/Outlook Express/Inbox.DBX", "/x/Outlook/me.pst", "/x/Outlook/me.OST"])
async def test_the_same_two_sides_are_offered(call, monkeypatch, path):
    out = await _page(call, monkeypatch, ["/a.txt", path], {**OTHER, "hash": True, "exclude": ["/secret-name"]})
    assert out["mail_diff_note"] == srv.MAIL_DIFF_NOTE and out["mail_diff_call"] == _call(**OTHER)


@pytest.mark.parametrize("given, other", [({"other_volume": "1@vss1"}, ("a", "1@vss1")), ({"other_disk": "b"}, ("b", "1"))])
async def test_a_side_not_named_is_the_diffs_own(call, monkeypatch, given, other):
    out = await _page(call, monkeypatch, [BIRD], given)
    assert out["mail_diff_call"] == _call(other_disk=other[0], other_volume=other[1])


async def test_a_store_inside_an_image_gets_words_only(call, monkeypatch):
    into = {**OTHER, "into_images": True}
    out = await _page(call, monkeypatch, ["/VM.vmdk#" + BIRD], into)
    assert out["mail_diff_note"] == srv.MAIL_DIFF_INSIDE_NOTE and "mail_diff_call" not in out
    out = await _page(call, monkeypatch, ["/VM.vmdk#" + BIRD, BIRD], into)  # and one on the volumes themselves
    assert out["mail_diff_call"] == _call(**OTHER)
    out = await _page(call, monkeypatch, ["/odd#" + BIRD])  # a folder's own name: this diff looked inside no image
    assert out["mail_diff_call"] == _call(**OTHER)


@pytest.mark.parametrize("asked", [
    {"paths": ["/a.txt", "/Users/x/AppData/Local/Thunderbird/Cache/9"]}, {"paths": [BIRD], "declared": False},
    {"paths": [BIRD], "analysis": "journal"}, {"paths": [BIRD], "options": None}])
async def test_nothing_is_offered_otherwise(call, monkeypatch, asked):
    out = await _page(call, monkeypatch, **asked)
    assert "rows" in out and not {"mail_diff_note", "mail_diff_call"} & set(out)


def test_the_notes_name_no_store_or_case():
    for note in (srv.MAIL_DIFF_NOTE, srv.MAIL_DIFF_INSIDE_NOTE):
        assert "Thunderbird" not in note and "message by message" in note
