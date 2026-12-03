"""cdexp's grep analysis (cdexp 40d285db, feature grep), adopted 2026-12-03: a content search of the volume's files as a
job. Found missing by comparing cdexp's KINDS with ANALYSIS_OPTIONS; the parity test (test_parity) holds its option
names to cdexp's."""

from __future__ import annotations

import pytest
from conftest import ToolFailed
from test_parity import _fs, _run
from test_round26 import _features, _post
from test_round28 import _real_features

import clouddiskexplorer_mcp.server as srv


@pytest.mark.parametrize("options, words", [
    ({}, "grep needs 1 to 64 patterns"),
    ({"text": []}, "grep needs 1 to 64 patterns"),
    ({"text": ["x"] * 40, "hex": ["00"] * 25}, "grep needs 1 to 64 patterns"),
    ({"text": [""]}, "grep text: each 1 to 4096"),
    ({"text": ["x" * 4097]}, "grep text: each 1 to 4096"),
    ({"text": [3]}, "grep text: a list of strings"),
    ({"hex": ["0"]}, "grep hex"), ({"hex": ["zz"]}, "grep hex"), ({"hex": ["00" * 4097]}, "grep hex"),
    ({"regex": ["("]}, "grep regex: not a regular expression"),
    ({"regex": ["x" * 4097]}, "grep regex: each 1 to 4096"),
    ({"text": ["a"], "ignore_case": "yes"}, "grep ignore_case: true or false"),
    ({"text": ["a"], "deleted": True}, "grep deleted: one of include, exclude, only"),
    ({"text": ["a"], "max_size": 0}, "grep max_size"), ({"text": ["a"], "max_bytes": True}, "grep max_bytes"),
    ({"text": ["a"], "max_file_hits": 0}, "grep max_file_hits"), ({"text": ["a"], "max_hits": "9"}, "grep max_hits"),
    ({"text": ["a"], "name": ""}, "grep name"), ({"text": ["a"], "under": 3}, "grep under"),
    ({"text": ["a"], "exclude": [1]}, "grep exclude"),
    ({"text": ["a"], "path": "/x"}, "does not take path"),
])
async def test_grep_refuses_what_cdexp_refuses(call, monkeypatch, options, words):
    sent = _post(monkeypatch)
    _features(monkeypatch, _real_features())
    await _fs(monkeypatch, "ntfs")
    with pytest.raises(ToolFailed, match=words):
        await _run(call, "grep", options)
    assert not sent


async def test_grep_sends_what_it_was_given_one_text_read_as_a_list(call, monkeypatch):
    sent = _post(monkeypatch)
    _features(monkeypatch, _real_features())
    await _fs(monkeypatch, "ntfs")
    await _run(call, "grep", {"text": "secret", "hex": "4D 5A", "regex": "a.b", "ignore_case": True, "name": "*.txt",
                              "under": "/Users", "exclude": "/Windows/*", "deleted": "only", "max_hits": 5})
    options = sent[-1][1]
    assert options["text"] == ["secret"] and options["hex"] == ["4D 5A"] and options["regex"] == ["a.b"]
    assert options["exclude"] == ["/Windows/*"] and options["deleted"] == "only" and options["max_hits"] == 5


async def test_grep_needs_its_feature(call, monkeypatch):
    sent = _post(monkeypatch)
    _features(monkeypatch, [])
    with pytest.raises(ToolFailed, match="grep"):
        await _run(call, "grep", {"text": ["a"]})
    assert not sent


@pytest.mark.parametrize("options, wide", [({"text": ["a"]}, True), ({"text": ["a"], "name": "*.txt"}, False),
                                           ({"text": ["a"], "under": "/Users"}, False),
                                           ({"text": ["a"], "max_bytes": 1 << 30}, False)])
@pytest.mark.parametrize("place", ["remote", "local"])
async def test_grep_carries_a_cost_note(call, monkeypatch, options, wide, place):
    _post(monkeypatch)
    _features(monkeypatch, ["grep"])

    async def where(disk):
        return place

    async def done(job, *_):
        return job, 0.0

    monkeypatch.setattr(srv, "_disk_place", where)
    monkeypatch.setattr(srv, "_waited", done)
    out = await _run(call, "grep", options)
    note = out["cost_note"]
    assert note.startswith(srv.GREP_COST_NOTE) and (srv.GREP_WIDE in note) == wide
    assert (srv.HASHSET_REMOTE in note) == (place == "remote")


def test_grep_has_help_and_formats():
    assert "grep (any file system" in srv.ANALYSIS_HELP["grep"]
    assert srv.RESULT_FORMATS["grep"] == ["csv", "json"] and srv.NEWER_KINDS["grep"] == "40d285db"


async def test_grep_finds_a_files_bytes_on_a_real_volume(call, indexed_ntfs):
    listing = await call("cdexp_ls", disk=indexed_ntfs, volume="0", path="/")
    entry = next(e for e in listing["entries"] if e.get("kind") == "file" and not e.get("deleted") and e.get("size"))
    out = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="grep",
                     options={"regex": ["."], "name": entry["name"], "max_hits": 1}, wait_seconds=60)
    job = out["job"]
    assert job["status"] == "done", job
    rows = await call("cdexp_job_results", job_id=job["id"])
    assert rows["rows"] and rows["rows"][0]["path"] == entry["path"] and rows["rows"][0]["offset"] == 0
