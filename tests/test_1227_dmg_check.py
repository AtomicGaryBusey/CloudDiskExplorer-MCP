"""check-image on a DMG (cdexp 3d2d9295, feature check-image-dmg). A DMG keeps CRC-32s, no hash of an acquisition: what an agent
reads must not say that an MD5 or SHA-1 matched, nor that nobody changed the image."""

from __future__ import annotations

import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv

KEPT = [{"key": "stored checksums", "value": "of 8 of its 8 partitions; check-image compares them"}]
E01 = [{"key": "stored MD5", "value": "0" * 32}]
SUMMARY = {"partition checksums": "8 of 8 match", "master checksum": "matches"}


@pytest.fixture
async def dmg(call, cdexp_env, tmp_path):
    async def add(name, change=lambda data: None):
        data = bytearray((CDEXP_SRC / "tests" / "fixtures" / "dmg-hfs-zlib.dmg").read_bytes())
        change(data)
        (tmp_path / f"{name}.dmg").write_bytes(data)
        subprocess.run([str(CDEXP), "add", name, str(tmp_path / f"{name}.dmg")], env=cdexp_env, check=True, capture_output=True)

    if "check-image-dmg" not in (await srv._features() or []):
        pytest.skip("this cdexp does not check a DMG")
    return add


async def _checked(call, disk):
    done = await call("cdexp_run_analysis", disk=disk, kind="check-image", wait_seconds=60)
    page = await call("cdexp_job_results", job_id=done["job"]["id"])
    assert (done["image_verified"], done["image_verified_note"]) == (page["image_verified"], page["image_verified_note"])
    return page


async def test_a_whole_dmg_is_offered_checked_and_not_overstated(call, dmg):
    await dmg("dmgcheck")
    info = await call("cdexp_disk_info", disk="dmgcheck")
    assert info["check_image_call"] == {"tool": "cdexp_run_analysis", "arguments": {"disk": "dmgcheck", "kind": "check-image"}}
    assert info["check_image_note"] == srv.CHECK_DMG_POINTER
    page = await _checked(call, "dmgcheck")
    assert page["image_verified"] is True and page["image_verified_note"] == srv.DMG_VERIFIED_NOTE[True] and page["rows"] == []
    assert any("CRC-32 shows damage" in note for note in page["summary"]["notes"])  # cdexp's own words reach the agent too


async def test_a_damaged_dmg_is_not_verified(call, dmg):
    def hurt(data):
        data[30000:30064] = bytes(b ^ 0xFF for b in data[30000:30064])

    await dmg("dmghurt", hurt)
    page = await _checked(call, "dmghurt")
    assert page["image_verified"] is False and page["image_verified_note"] == srv.DMG_VERIFIED_NOTE[False] and page["rows"]


def test_the_notes_claim_no_more_than_a_crc_shows():
    for note in (srv.DMG_VERIFIED_NOTE[True], srv.CHECK_DMG_POINTER):
        assert "anybody can compute a CRC-32 again" in note
    assert "no MD5 or SHA-1 of an acquisition was compared" in srv.DMG_VERIFIED_NOTE[True]
    assert "check-image-dmg" in srv.ANALYSIS_HELP["check-image"] and "not whether somebody changed" in srv.ANALYSIS_HELP["check-image"]


@pytest.mark.parametrize("verified", [True, False])
def test_the_summarys_own_field_tells_a_dmg(verified):
    told = srv._image_verified("check-image", {"verified": verified, **SUMMARY})
    assert told == {"image_verified": verified, "image_verified_note": srv.DMG_VERIFIED_NOTE[verified]}
    told = srv._image_verified("check-image", {"verified": verified, "md5 check": "matches"})
    assert told["image_verified_note"] == srv.IMAGE_VERIFIED_NOTE[verified]


@pytest.mark.parametrize("info, dmg", [
    ({"evidence": KEPT}, True), ({"evidence": E01}, False), ({"evidence": []}, False), ({"evidence": None}, False), ({}, False),
    ({"evidence": ["stored checksums", {"key": 5}]}, False), ({"evidence": "stored checksums"}, False), (None, False)])
def test_what_is_a_dmg_with_checksums(info, dmg):
    assert srv._checked_dmg(info) is dmg


@pytest.mark.parametrize("evidence, sample, said", [
    (KEPT, None, "its partitions' CRC-32s"), (E01, None, "the media's MD5 and SHA-1"), (KEPT, 50, None), (E01, 50, "a check-image sample")])
async def test_the_cost_of_a_large_one_over_a_network(monkeypatch, evidence, sample, said):
    async def place(disk):
        return "remote"

    async def get(*segments, params=None):
        return {"name": "d", "size": 64 << 30, "image": "x", "evidence": evidence}, {}

    monkeypatch.setattr(srv, "_disk_place", place)
    monkeypatch.setattr(srv.client, "get", get)
    refused = await srv._check_image_refusal("d", sample)
    assert refused is None if said is None else said in refused


@pytest.mark.parametrize("refused, more", [("not started: x. To verify it anyway", "CHECK_IMAGE_CONFIRMED"), (srv.CHECK_IMAGE_WAITING, "CHECK_IMAGE_COSTLY")])
async def test_a_costly_one_keeps_the_dmgs_words(call, monkeypatch, refused, more):
    real = srv.client.get

    async def get(*segments, params=None):
        if segments == ("disks", "d"):
            return {"name": "d", "size": 64 << 30, "image": "x", "volumes": [], "evidence": KEPT}, {}
        return await real(*segments, **({"params": params} if params else {}))

    async def refusal(disk, sample=None):
        return refused

    await call("cdexp_server_info")
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_check_image_refusal", refusal)
    assert (await call("cdexp_disk_info", disk="d"))["check_image_note"] == srv.CHECK_DMG_POINTER + getattr(srv, more)
