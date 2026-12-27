"""Why a journal job gave nothing, by a real cdexp: an NTFS volume with no change journal, and one whose journal's own file
record is damaged, which a cdexp before 060839f8 describes in the same words."""

from __future__ import annotations

import gzip
import subprocess

from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv


async def _why(call, disk: str) -> tuple[str | None, str]:
    """The why cdexp_flagged gives of a journal job on disk's volume 0, and cdexp's own message."""
    await call("cdexp_index_volume", disk=disk, volume="0", wait_seconds=60)
    job = (await call("cdexp_run_analysis", disk=disk, volume="0", kind="journal", wait_seconds=60))["job"]
    assert job["status"] == "error"
    listed = {j["job_id"]: j for j in (await call("cdexp_flagged"))["not_finished"]}
    return listed[job["id"]].get("why"), job["message"]


async def test_a_volume_with_no_journal(call):
    why, said = await _why(call, "ntfs")
    assert said.startswith(srv.NO_JOURNAL_SAID)
    assert why == ("no_change_journal" if srv.JOURNAL_ABSENCE_FEATURE in await srv._features()
                   else "journal_not_found_or_unreadable")


async def test_a_volume_whose_journal_is_damaged_is_never_said_to_have_none(call, cdexp_env, tmp_path):
    image = bytearray(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "timecheck.vhd.gz").read_bytes()))
    name = "$UsnJrnl".encode("utf-16-le")
    records = [at for at in range(0, len(image), 512) if image[at:at + 4] == b"FILE" and name in image[at:at + 1024]
               and int.from_bytes(image[at + 44:at + 48], "little") != 11]  # not $Extend's own, which lists it
    assert len(records) == 1
    image[records[0]:records[0] + 1024] = b"\xff" * 1024
    path = tmp_path / "damaged.vhd"
    path.write_bytes(image)
    subprocess.run([str(CDEXP), "add", "journaldamaged", str(path)], env=cdexp_env, check=True, capture_output=True)
    why, said = await _why(call, "journaldamaged")
    known = srv.JOURNAL_ABSENCE_FEATURE in await srv._features()
    assert said.startswith("whether this volume has a change journal is not known: " if known else srv.NO_JOURNAL_SAID)
    assert why == (None if known else "journal_not_found_or_unreadable")
