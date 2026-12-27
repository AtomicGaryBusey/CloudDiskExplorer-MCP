"""doc-meta with deleted: true or preview: true (rounds r1226 to r1230): what it does anyway, so it runs, and says so."""

import pytest
from conftest import CDEXP_SRC, ToolFailed
from test_lists1 import _runs

import clouddiskexplorer_mcp.server as srv

HAS = ["doc-meta", "doc-meta-preview"]


async def _doc_meta(call, options):
    return await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="doc-meta", options=options)


@pytest.mark.parametrize("options, sent", [({"deleted": True}, {}), ({"deleted": "include"}, {}),
                                           ({"deleted": True, "path": "/a", "preview": 400}, {"path": "/a", "preview": 400})])
async def test_deleted_true_runs_without_it(call, monkeypatch, options, sent):
    started = _runs(monkeypatch, 1 << 20, HAS)
    out = await _doc_meta(call, options)
    assert started == [sent] and out["ignored"] == ["deleted"] and out["ignored_note"] == srv.DOC_META_DELETED_NOTE


@pytest.mark.parametrize("value", [False, "true", "only", 1, None])
async def test_any_other_deleted_is_refused_with_what_shows_the_live_ones(call, monkeypatch, value):
    started = _runs(monkeypatch, 1 << 20, HAS)
    with pytest.raises(ToolFailed) as refused:
        await _doc_meta(call, {"deleted": value})
    assert srv.DOC_META_DELETED in str(refused.value) and started == []


async def test_preview_true_runs_with_the_default_length(call, monkeypatch):
    started = _runs(monkeypatch, 1 << 20, HAS)
    out = await _doc_meta(call, {"preview": True, "path": "/a"})
    assert started == [{"path": "/a"}]
    assert out["ignored"] == ["preview"] and out["ignored_note"] == srv.DOC_META_PREVIEW_NOTE


async def test_both_are_named_each_with_its_note(call, monkeypatch):
    started = _runs(monkeypatch, 1 << 20, HAS)
    out = await _doc_meta(call, {"preview": True, "deleted": True})
    assert started == [{}] and out["ignored"] == ["deleted", "preview"]
    assert out["ignored_note"] == srv.DOC_META_DELETED_NOTE + ". " + srv.DOC_META_PREVIEW_NOTE


@pytest.mark.parametrize("value", [False, 0, "true"])
async def test_any_other_preview_that_is_no_length_is_refused(call, monkeypatch, value):
    started = _runs(monkeypatch, 1 << 20, HAS)
    with pytest.raises(ToolFailed, match="characters of text, 1 to 65536"):
        await _doc_meta(call, {"preview": value})
    assert started == []


async def test_another_kinds_preview_is_not_left_out(call):
    with pytest.raises(ToolFailed, match="recycle-bin does not take preview here"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="recycle-bin", options={"preview": True})


def test_the_default_length_is_cdexps():
    assert "\nPREVIEW = 300" in (CDEXP_SRC / "cdexp" / "mailstore.py").read_text()


async def test_another_kind_still_refuses_it(call):
    with pytest.raises(ToolFailed, match="recycle-bin does not take deleted here"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="recycle-bin", options={"deleted": True})


async def test_a_run_without_it_says_nothing(call, monkeypatch):
    assert _runs(monkeypatch, 1 << 20, HAS) == [] and "ignored" not in await _doc_meta(call, {})


async def test_a_real_run_answers(call, indexed_ntfs):
    out = await _doc_meta(call, {"deleted": True})
    assert out["ignored"] == ["deleted"] and "Document metadata" in str(out)


def test_cdexp_reads_live_and_deleted_and_a_live_one_first():
    text = (CDEXP_SRC / "cdexp" / "ops.py").read_text().split("def _artifact_files(")[1].split("\ndef ")[0]
    assert "live and deleted" in text and "a live entry before a deleted one at the same path" in text
