"""x64's deploy check of 2026-12-11: an export cdexp refused had left its new folder with an empty provenance log, and
the root's log with nothing. Now a record of it goes to the root's log only (never by the folder's path, which may name
another folder after the request: the Codex review of cf11bca, F2): `refused` (no_export_bytes_written) only where no
export job ran, `unconfirmed` (write_state unknown, export_may_be_running) for every other outcome of a sent request
(F1: cdexp starts the job before it answers, so a lost or malformed answer proves nothing)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from test_export import export_root  # noqa: F401 - the fixture

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export
from clouddiskexplorer_mcp.client import CdexpApiError


def _records(log: Path) -> list[dict]:
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def _logs(root: Path, folder: str) -> tuple[Path, Path]:
    return root / folder / export.LOG_NAME, root / export.PRIVATE / export.LOG_NAME


def _post_failing(monkeypatch, exc: CdexpApiError, before=None):
    real_post = srv.client.post

    async def post(*segments, **kw):
        if segments[-1] == "export":
            if before:
                before()
            raise exc
        return await real_post(*segments, **kw)
    monkeypatch.setattr(srv.client, "post", post)


async def test_a_path_cdexp_refuses_is_logged_as_refused_in_the_root_log(call, indexed_ntfs, export_root):  # noqa: F811
    with pytest.raises(Exception, match="not_found|not found|no such"):
        await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/no/such/file.txt"],
                   purpose="a path the volume does not hold", folder="refused-1")
    folder_log, root_log = _logs(export_root, "refused-1")
    (asked, record) = _records(root_log)
    assert asked["record"] == "export_request"
    assert record["record"] == "refused" and record["no_export_bytes_written"] is True and "write_state" not in record
    assert record["requested"]["paths"] == ["/no/such/file.txt"] and record["purpose"].startswith("a path")
    assert record["folder"] == str(export_root / "refused-1") and record["reason"] == "not_found"
    assert _records(folder_log) == []  # never by the folder's path


@pytest.mark.parametrize(("code", "reason"), [("output_changed", "output_changed"), ("bad_request", "bad_request")])
async def test_a_structured_refusal_gives_cdexps_code_or_unknown_never_its_text(call, indexed_ntfs, export_root,
                                                                                monkeypatch, code, reason):  # noqa: F811
    _post_failing(monkeypatch, CdexpApiError(409 if code == "output_changed" else 400, code, "naming /secret/path"))
    with pytest.raises(Exception):
        await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                   purpose="refused by a stand-in", folder="refused-2")
    folder_log, root_log = _logs(export_root, "refused-2")
    (asked, record) = _records(root_log)
    assert asked["record"] == "export_request"
    assert record["record"] == "refused" and record["reason"] == reason and record["no_export_bytes_written"] is True
    assert "/secret/path" not in json.dumps(record) and _records(folder_log) == []


async def test_a_refusal_after_the_folder_was_replaced_writes_nothing_into_the_replacement(
        call, indexed_ntfs, export_root, monkeypatch):  # noqa: F811
    # The review's F2: a same-account replacement of the folder, then an ordinary error.
    def replace():
        os.rename(export_root / "held", export_root / "held.moved")
        (export_root / "held").mkdir(mode=0o700)
    _post_failing(monkeypatch, CdexpApiError(404, "not_found", "no such path"), before=replace)
    with pytest.raises(Exception):
        await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                   purpose="the folder is replaced", folder="held")
    assert list((export_root / "held").iterdir()) == []  # the replacement: nothing written into it
    (asked, record) = _records(_logs(export_root, "held")[1])
    assert asked["record"] == "export_request"
    assert record["record"] == "refused" and record["reason"] == "not_found"


@pytest.mark.parametrize(("exc", "reason"), [
    (CdexpApiError(0, "timeout", "cdexp gui did not answer"), "timeout"),
    (CdexpApiError(0, "server_exited", "the cdexp gui server exited"), "server_exited"),
    (CdexpApiError(0, "unreachable", "lost"), "unreachable"),
    (CdexpApiError(200, "bad_response", "not JSON"), "bad_response"),
    (CdexpApiError(500, "internal", "a failure after the job started"), "internal"),
    (CdexpApiError(404, "http_error", "cdexp gui answered HTTP 404"), "http_error"),  # no cdexp body: not its refusal
    (CdexpApiError(400, "", "an error with no code"), "unknown"),  # the review of 7254ac5: no code, no refusal
    (CdexpApiError(400, "Some Text!", "naming /secret/path"), "unknown"),  # not a code cdexp names
    (CdexpApiError(500, "output_changed", "a 5xx carrying the code"), "output_changed"),  # never "nothing was written"
])
async def test_a_request_whose_outcome_is_not_known_is_never_called_refused(call, indexed_ntfs, export_root,
                                                                           monkeypatch, exc, reason):  # noqa: F811
    # The review's F1: cdexp may have started the job (here, a marker the stand-in writes) and then lost its answer.
    marker = export_root / "unconfirmed" / "exported-evidence.bin"
    _post_failing(monkeypatch, exc, before=lambda: marker.write_bytes(b"bytes cdexp wrote"))
    with pytest.raises(Exception, match="not known: it may be running") as raised:
        await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                   purpose="an answer lost after the job started", folder="unconfirmed")
    (asked, record) = _records(_logs(export_root, "unconfirmed")[1])
    assert asked["record"] == "export_request"
    assert record["record"] == "unconfirmed" and record["reason"] == reason
    assert record["write_state"] == "unknown" and record["export_may_be_running"] is True
    assert "no_export_bytes_written" not in record and marker.exists()
    assert "/secret/path" not in json.dumps(record)
    assert "nothing was written" not in str(raised.value)  # the error tells the log's uncertain story


async def test_an_answer_with_no_job_is_unconfirmed(call, indexed_ntfs, export_root, monkeypatch):  # noqa: F811
    real_post = srv.client.post

    async def post(*segments, **kw):
        return {"not": "a job"} if segments[-1] == "export" else await real_post(*segments, **kw)
    monkeypatch.setattr(srv.client, "post", post)
    with pytest.raises(Exception, match="did not start an export job. Whether"):
        await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                   purpose="a malformed success", folder="nojob")
    (asked, record) = _records(_logs(export_root, "nojob")[1])
    assert asked["record"] == "export_request"
    assert record["record"] == "unconfirmed" and record["write_state"] == "unknown"


async def test_a_folder_changed_before_cdexp_is_asked_is_logged(call, indexed_ntfs, export_root, monkeypatch):  # noqa: F811
    monkeypatch.setattr(srv, "_folder_identity", lambda target: None)
    with pytest.raises(Exception, match="refused before anything was written"):
        await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                   purpose="the folder changed", folder="refused-3")
    folder_log, root_log = _logs(export_root, "refused-3")
    (record,) = _records(root_log)
    assert record["record"] == "refused" and record["reason"] == "folder_changed"
    assert _records(folder_log) == []


async def test_a_root_log_that_cannot_take_it_is_said(call, indexed_ntfs, export_root, monkeypatch):  # noqa: F811
    _post_failing(monkeypatch, CdexpApiError(400, "bad_request", "x"))

    def append(_logs, _records):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(export, "append", append)
    with pytest.raises(Exception, match="could not be logged in the root's provenance log"):
        await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                   purpose="no room", folder="noroom")
