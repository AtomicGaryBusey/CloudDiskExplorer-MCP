"""cdexp main's work of 2026-12-11 that changes what this server says: hashset's whole-row verdicts (hashset-rows)."""
from __future__ import annotations

import clouddiskexplorer_mcp.server as srv


def test_the_hashset_help_names_the_whole_row_verdicts():
    # cdexp cb005297 (feature hashset-rows): verdicts conflict and md5-only, and known-good's stricter rule
    text = srv.ANALYSIS_HELP["hashset"]
    for words in ("hashset-rows", "conflict", "md5-only", "a lead, never set aside", "every hash agrees",
                  "sha384", "hashset-sha384"):
        assert words in text, words


# -- cdexp 222e7290..0a147220 (manifest-sha384): our own re-hash checks a manifest's sha384 too ---------------------------

import hashlib  # noqa: E402
from pathlib import Path  # noqa: E402

from clouddiskexplorer_mcp import export  # noqa: E402


def _row(path: Path, data: bytes, **override) -> dict:
    row = {"output": str(path), "size": str(len(data)), "md5": hashlib.md5(data).hexdigest(),
           "sha1": hashlib.sha1(data).hexdigest(), "sha256": hashlib.sha256(data).hexdigest()}
    row.update(override)
    return row


def test_verify_compares_a_manifests_sha384_where_it_has_one(tmp_path):
    data = b"evidence bytes"
    out = tmp_path / "f.bin"
    out.write_bytes(data)
    good = hashlib.sha384(data).hexdigest()
    assert export.verify(_row(out, data, sha384=good), tmp_path) == {"verified": True}
    bad = export.verify(_row(out, data, sha384="0" * 96), tmp_path)
    assert bad["verified"] is False and bad["found"]["sha384"] == good
    assert export.verify(_row(out, data), tmp_path) == {"verified": True}  # a manifest an older build began
    assert export.verify(_row(out, data, sha384=""), tmp_path) == {"verified": True}


async def test_a_file_record_carries_the_manifests_sha384(tmp_path, monkeypatch):
    data = b"x"
    out = tmp_path / "f.bin"
    out.write_bytes(data)
    sha384 = hashlib.sha384(data).hexdigest()

    async def entry_for(disk, volume, row):
        return {}
    monkeypatch.setattr(srv, "_entry_for", entry_for)
    row = {**_row(out, data, sha384=sha384), "source": "d", "volume": "0", "path": "/f", "deleted": "0", "ref": "5"}
    record = await srv._file_record("d", "0", "1-1", row, tmp_path)
    assert record["hashes"]["sha384"] == sha384 and record["check"] == {"verified": True}
    older = await srv._file_record("d", "0", "1-1", _row(out, data), tmp_path)
    assert "sha384" not in older["hashes"]


def test_a_sha384_cell_is_never_cut():
    assert srv._keep_cell("sha384", "not hex at all") and srv._keep_cell("contents_sha384", "not hex at all")


async def test_hash_range_gives_sha384_and_hash_ranges_keeps_its_page(call):
    from test_tools import FLOPPY, FLOPPY_SIZE
    one = await call("cdexp_hash_range", disk="hidden", volume=FLOPPY, offset=str(FLOPPY_SIZE - 10), length=10)
    assert len(one["sha384"]) == 96
    many = await call("cdexp_hash_ranges", disk="hidden", volume=FLOPPY,
                      items=[{"offset": str(FLOPPY_SIZE - 10), "length": 10}])
    assert "sha384" not in many["items"][0] and many["items"][0]["sha256"] == one["sha256"]
