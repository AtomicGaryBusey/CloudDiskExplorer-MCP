"""cdexp f5f5a81d (check-volume-xfs): check-volume on XFS version 5, its help and its offer."""

from __future__ import annotations

import json
import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv


def test_the_help_says_what_is_found_and_what_a_right_checksum_is_not():
    text = srv.ANALYSIS_HELP["check-volume"]
    for words in ("On XFS version 5 (feature check-volume-xfs, cdexp f5f5a81d+; no options", "misplaced", "magic", "pointer",
                  "twice", '"not checked"', "limit", "does not show that a block was never edited", "are not checked",
                  "Version 4 has no checksums", "LABEL@replayed"):
        assert words in text, words


def test_the_offer_stands_with_the_other_xfs_kinds():
    offered = dict(srv.TRIAGE_PARITY["xfs"])
    assert offered[srv.CHECK_VOLUME_XFS_FEATURE].startswith("check-volume (XFS version 5")


@pytest.mark.parametrize("damaged", [False, True])
async def test_a_volume_that_linux_wrote_and_one_with_a_changed_block(call, cdexp_env, tmp_path, damaged):
    if srv.CHECK_VOLUME_XFS_FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp has no check-volume-xfs")
    raw = bytearray(lzma.open(CDEXP_SRC / "tests" / "fixtures" / "xfs-deleted.img.xz").read())
    if damaged:
        raw[next(at for at in range(0, len(raw), 512) if raw[at:at + 4] == b"XAGF") + 300] ^= 1
    image = tmp_path / "xfs.img"
    image.write_bytes(raw)
    name = f"xfs-check-{damaged}"
    subprocess.run([str(CDEXP), "add", name, str(image)], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk=name, volume="0", wait_seconds=120)
    job = (await call("cdexp_run_analysis", kind="check-volume", disk=name, volume="0", wait_seconds=120))["job"]
    assert job["status"] == "done", job
    page = await call("cdexp_job_results", job_id=job["id"])
    assert [r["check"] for r in page["rows"]] == (["checksum", "not checked"] if damaged else [])  # what hangs below it
    lines = (await call("cdexp_triage", disk=name, volume="0"))["suggested_analyses"]
    assert dict(srv.TRIAGE_PARITY["xfs"])[srv.CHECK_VOLUME_XFS_FEATURE] in lines


@pytest.mark.parametrize("damaged", [False, True])
async def test_the_quota_records_are_counted_and_a_changed_one_is_found(call, cdexp_env, tmp_path, damaged):
    """cdexp b8ea249a."""
    fixture = CDEXP_SRC / "tests" / "fixtures" / "xfs-quota.img.xz"
    if not fixture.exists():
        pytest.skip("this cdexp does not check quota records")
    raw = bytearray(lzma.open(fixture).read())
    if damaged:
        raw[raw.index(b"DQ\x01\x01") + 20] ^= 1  # a user's
    name = f"xfs-quota-{damaged}"
    (tmp_path / "xfs.img").write_bytes(raw)
    subprocess.run([str(CDEXP), "add", name, str(tmp_path / "xfs.img")], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk=name, volume="0", wait_seconds=120)
    job = (await call("cdexp_run_analysis", kind="check-volume", disk=name, volume="0", wait_seconds=120))["job"]
    page = await call("cdexp_job_results", job_id=job["id"])
    assert "quota records checked" in json.dumps(page) and "quota records checked" in srv.ANALYSIS_HELP["check-volume"]
    assert [r["check"] for r in page["rows"]] == (["checksum"] if damaged else [])
    assert not damaged or "the quota record of user" in json.dumps(page["rows"])


def test_the_help_says_what_a_folder_finding_is():
    text = srv.ANALYSIS_HELP["check-volume"]
    assert "On FAT and exFAT also folder" in text and "sound folders can end so too" in text
