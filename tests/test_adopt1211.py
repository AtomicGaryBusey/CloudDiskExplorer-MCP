"""cdexp main's work of 2026-12-11 that changes what this server says: hashset's whole-row verdicts (hashset-rows)."""
from __future__ import annotations

import json

import pytest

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
    # The header has the column, so every copied row has a sha384: a blank one is an edited row (cdexp 2eb00603).
    assert export.verify(_row(out, data, sha384=""), tmp_path)["verified"] is False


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
    blank = await srv._file_record("d", "0", "1-1", {**row, "sha384": ""}, tmp_path)
    assert blank["hashes"]["sha384"] == "" and blank["check"]["verified"] is False


def test_a_manifest_row_cut_short_keeps_its_sha384_column_blank(tmp_path):
    manifest = tmp_path / "cdexp-manifest.csv"
    header = list(export.MANIFEST_NEEDS) + ["sha384"]
    manifest.write_text(",".join(header) + "\n" + ",".join(["x"] * (len(header) - 1)) + "\n")
    (row,) = export.Manifest(manifest).new_rows()
    assert row["sha384"] == ""  # present and blank, so verify compares it and fails, never skips it


async def test_a_range_exports_read_back_sha384_mismatch_is_not_verified(call, monkeypatch, tmp_path):
    # The Codex review of 2aec959..ea914d2, item 1: every other digest equal, only SHA-384 differs on reading back.
    from test_export import export_root as _  # noqa: F401
    from test_tools import FLOPPY, FLOPPY_SIZE
    root = tmp_path / "exports"
    root.mkdir(mode=0o700)
    monkeypatch.setenv(export.ROOT_ENV, str(root))
    real = export.rehash_at

    def rehash_at(*args, **kwargs):
        found = real(*args, **kwargs)
        return {**found, "sha384": "0" * 96}
    monkeypatch.setattr(export, "rehash_at", rehash_at)
    out = await call("cdexp_export_range", disk="hidden", volume=FLOPPY, offset=str(FLOPPY_SIZE - 64), length=64,
                     purpose="a read-back that differs in SHA-384 only", folder="sha384")
    assert out["check"]["verified"] is False and out["check"]["found"]["sha384"] == "0" * 96
    assert len(out["sha384"]) == 96 and out["sha384"] != "0" * 96  # the digest computed while writing, kept


def test_a_sha384_cell_is_never_cut():
    assert srv._keep_cell("sha384", "not hex at all") and srv._keep_cell("contents_sha384", "not hex at all")


async def test_hash_range_gives_sha384_and_hash_ranges_keeps_its_page(call):
    from test_tools import FLOPPY, FLOPPY_SIZE
    one = await call("cdexp_hash_range", disk="hidden", volume=FLOPPY, offset=str(FLOPPY_SIZE - 10), length=10)
    assert len(one["sha384"]) == 96
    many = await call("cdexp_hash_ranges", disk="hidden", volume=FLOPPY,
                      items=[{"offset": str(FLOPPY_SIZE - 10), "length": 10}])
    assert "sha384" not in many["items"][0] and many["items"][0]["sha256"] == one["sha256"]


async def test_against_a_cdexp_with_manifest_sha384_the_record_carries_the_manifests_value(call, indexed_ntfs,
                                                                                           tmp_path, monkeypatch):
    # The Codex review of 2aec959..ea914d2, item 2: against an exact cdexp with manifest-sha384 (2eb00603 or later).
    if "manifest-sha384" not in (await srv._features() or []):
        pytest.skip("this cdexp does not declare manifest-sha384 (run against a pin of 2eb00603 or later)")
    root = tmp_path / "exports"
    root.mkdir(mode=0o700)
    monkeypatch.setenv(export.ROOT_ENV, str(root))
    out = await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                     purpose="the sha384 pairing check", folder="sha384", wait_seconds=30)
    if "export" not in out:
        out = await call("cdexp_job_status", job_id=out["job"]["id"], wait_seconds=30)
    assert out["export"]["status"] == "done" and out["export"]["verified"] == 1, out["export"]
    import csv
    (row,) = list(csv.DictReader((root / "sha384" / export.MANIFEST_NAME).open(newline="")))
    assert row["sha384"] == hashlib.sha384(b"file 201").hexdigest()
    records = [json.loads(line) for line in (root / "sha384" / export.LOG_NAME).read_text().splitlines()]
    (record,) = [r for r in records if r["record"] == "file"]
    assert record["hashes"]["sha384"] == row["sha384"] and record["check"] == {"verified": True}
