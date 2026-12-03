"""Overnight item c0 (2026-12-03, cdexp c2212623): a file cdexp's export could not copy has a manifest row of its own,
notes "NOT EXPORTED: REASON", with no size, hashes or output. The provenance follower logs it as not_exported, counts it
apart, and compares cdexp's "Exported N of M" with the files copied only."""

from __future__ import annotations

import csv
import hashlib
import io
import json

from clouddiskexplorer_mcp import export, server as srv

COLUMNS = ["source", "volume", "path", "size", "md5", "sha1", "sha256", "deleted", "btime", "mtime", "ctime", "atime",
           "extracted_at", "output", "ref", "command", "notes"]


def _manifest(folder, rows):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(COLUMNS)
    for row in rows:
        w.writerow([row.get(c, "") for c in COLUMNS])
    (folder / export.MANIFEST_NAME).write_text(out.getvalue(), newline="")  # csv's own \r\n, untranslated


def _copied(folder, name, data):
    path = folder / name
    path.write_bytes(data)
    return {"path": f"/d/{name}", "size": str(len(data)), "md5": hashlib.md5(data).hexdigest(),
            "sha1": hashlib.sha1(data).hexdigest(), "sha256": hashlib.sha256(data).hexdigest(), "deleted": "0",
            "output": str(path), "ref": "40", "volume": "0", "extracted_at": "2026-12-03T00:00:00Z", "notes": ""}


async def _follow(monkeypatch, tmp_path, rows, message):
    folder = tmp_path / "case"
    folder.mkdir()
    _manifest(folder, [r(folder) if callable(r) else r for r in rows])

    async def job(job_id):
        return {"status": "done", "message": message, "errors": []}

    async def get(*segments, params=None, **_kw):
        return {"path": "/d/a.txt", "deleted": False}, {}

    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv.client, "get", get)
    log = folder / export.LOG_NAME
    out = await srv._follow_export("1-1", "d", "0", folder, [log], {"record": "export"})
    return out, [json.loads(line) for line in log.read_text().splitlines()]


FAILED = {"path": "/d/locked.bin", "deleted": "0", "ref": "41", "volume": "0", "extracted_at": "2026-12-03T00:00:01Z",
          "notes": "NOT EXPORTED: read error at offset 4096 (the partial copy was removed)"}


async def test_a_file_not_copied_is_logged_apart(monkeypatch, tmp_path):
    out, records = await _follow(monkeypatch, tmp_path, [lambda f: _copied(f, "a.txt", b"hello"), FAILED],
                                 "Exported 1 of 2 file(s) to /x")
    assert [r["record"] for r in records] == ["export", "file", "not_exported", "end"]
    gone = records[2]
    assert gone["source"]["path"] == "/d/locked.bin" and gone["reason"].startswith("NOT EXPORTED: read error")
    assert "check" not in gone and "destination" not in gone
    assert records[3]["files"] == 1 and records[3]["verified"] == 1 and records[3]["not_exported"] == 1
    assert out["status"] == "done" and out["files"] == 1 and out["verified"] == 1  # not done_with_gaps
    assert out["not_exported_count"] == 1 and out["not_exported"][0]["path"] == "/d/locked.bin"
    assert out["not_exported_note"] == srv.NOT_EXPORTED_NOTE


async def test_an_export_with_no_failure_says_nothing_of_them(monkeypatch, tmp_path):
    out, records = await _follow(monkeypatch, tmp_path, [lambda f: _copied(f, "a.txt", b"hello")],
                                 "Exported 1 of 1 file(s) to /x")
    assert "not_exported_count" not in out and records[-1]["not_exported"] == 0


async def test_a_row_with_an_output_is_a_copy_whatever_its_notes(monkeypatch, tmp_path):
    # Only cdexp's shape is a failure: the mark and no output (a copy's notes are the file's own renames).
    def odd(folder):
        return {**_copied(folder, "b.txt", b"x"), "notes": "NOT EXPORTED looking name kept"}
    out, records = await _follow(monkeypatch, tmp_path, [odd], "Exported 1 of 1 file(s) to /x")
    assert [r["record"] for r in records] == ["export", "file", "end"] and out["verified"] == 1


async def test_a_count_that_disagrees_still_says_so(monkeypatch, tmp_path):
    out, _ = await _follow(monkeypatch, tmp_path, [FAILED], "Exported 1 of 1 file(s) to /x")
    assert out["status"] == "done_with_gaps" and out["files"] == 0 and out["not_exported_count"] == 1


async def test_the_reason_shown_is_scrubbed_as_cdexps_errors(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(srv, "_scrub", lambda text: seen.append(text) or "SCRUBBED")
    out, records = await _follow(monkeypatch, tmp_path, [FAILED], "Exported 0 of 1 file(s) to /x")
    assert out["not_exported"][0]["reason"] == "SCRUBBED" and any("read error" in t for t in seen)
    assert records[1]["reason"].startswith("NOT EXPORTED: read error")  # the examiner's log keeps cdexp's words


async def test_a_row_with_no_output_and_no_mark_is_not_called_a_failure(monkeypatch, tmp_path):
    # Not cdexp's shape for a failed copy: it stays a file record, whose check says it was not verified.
    bare = {**FAILED, "notes": ""}
    out, records = await _follow(monkeypatch, tmp_path, [bare], "Exported 1 of 1 file(s) to /x")
    assert [r["record"] for r in records] == ["export", "file", "end"]
    assert out["verified"] == 0 and "not_exported_count" not in out


def test_a_blank_line_in_a_manifest_is_no_row(tmp_path):
    # Cloud Disk Explorer (Windows x86), 2026-12-03: a manifest written in text mode on Windows ends each row with
    # \r\r\n, which csv reads as a row and then an empty one; each empty row had become a blank file record.
    good = _copied(tmp_path, "a.txt", b"hello")
    text = io.StringIO()
    w = csv.writer(text)
    w.writerow(COLUMNS)
    w.writerow([good.get(c, "") for c in COLUMNS])
    (tmp_path / export.MANIFEST_NAME).write_bytes(text.getvalue().replace("\r\n", "\r\r\n").encode())
    rows = export.Manifest(tmp_path / export.MANIFEST_NAME).new_rows()
    assert [r["path"] for r in rows] == ["/d/a.txt"]
