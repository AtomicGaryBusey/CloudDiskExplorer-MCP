"""x64's deploy check of 2026-12-11: an export cdexp refused had left its new folder with an empty provenance log, and
the root's log with nothing. Now a `refused` record goes to both logs (what was asked, the folder, a fixed reason code)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_export import export_root  # noqa: F401 - the fixture

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export
from clouddiskexplorer_mcp.client import CdexpApiError


def _records(log: Path) -> list[dict]:
    return [json.loads(line) for line in log.read_text().splitlines()]


def _logs(root: Path, folder: str) -> list[Path]:
    return [root / folder / export.LOG_NAME, root / export.PRIVATE / export.LOG_NAME]


async def test_a_path_cdexp_refuses_is_logged_as_refused(call, indexed_ntfs, export_root):  # noqa: F811
    with pytest.raises(Exception, match="not_found|not found|no such"):
        await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/no/such/file.txt"],
                   purpose="a path the volume does not hold", folder="refused-1")
    for log in _logs(export_root, "refused-1"):
        (record,) = _records(log)
        assert record["record"] == "refused" and record["nothing_written"] is True
        assert record["requested"]["paths"] == ["/no/such/file.txt"] and record["purpose"].startswith("a path")
        assert record["folder"] == str(export_root / "refused-1") and record["reason"] == "not_found"


@pytest.mark.parametrize(("code", "reason"), [("output_changed", "output_changed"), ("Some Text!", "unknown"),
                                               ("bad_request", "bad_request")])
async def test_the_reason_is_cdexps_code_or_unknown_never_its_text(call, indexed_ntfs, export_root, monkeypatch,
                                                                   code, reason):  # noqa: F811
    real_post = srv.client.post

    async def post(*segments, **kw):
        if segments[-1] == "export":
            raise CdexpApiError(409, code, "a message naming /secret/path")
        return await real_post(*segments, **kw)
    monkeypatch.setattr(srv.client, "post", post)
    with pytest.raises(Exception):
        await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                   purpose="refused by a stand-in", folder="refused-2")
    folder_log, root_log = _logs(export_root, "refused-2")
    (record,) = _records(root_log)
    assert record["reason"] == reason and "/secret/path" not in json.dumps(record)
    # output_changed: the folder at that path is not the one made and checked, so nothing is written there
    assert _records(folder_log) == ([] if code == "output_changed" else [record])


async def test_a_folder_changed_before_cdexp_is_asked_is_logged(call, indexed_ntfs, export_root, monkeypatch):  # noqa: F811
    monkeypatch.setattr(srv, "_folder_identity", lambda target: None)
    with pytest.raises(Exception, match="refused before anything was written"):
        await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                   purpose="the folder changed", folder="refused-3")
    folder_log, root_log = _logs(export_root, "refused-3")
    (record,) = _records(root_log)
    assert record["record"] == "refused" and record["reason"] == "folder_changed"
    assert _records(folder_log) == []  # not the folder made and checked: nothing written there
