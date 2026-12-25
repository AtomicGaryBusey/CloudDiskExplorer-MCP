"""An exported copy of a file that was read past damage says so beside `verified` (cdexp says it in the manifest's notes alone)."""

from __future__ import annotations

import gzip
import json
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv

MFT = "its MFT record 41 is damaged from byte 512 on: what was read of it is what the record's sound part holds or tells the place of"
SOUND = ("3 of the sectors read of this file are damaged in the first copy and were read from another, which is sound "
         "(logical address 0x1000)")


# The beginnings of cdexp e9a1adac's sentences (files.py: place_damage_said, data_errors_said; btrfs.py: damage_said)
@pytest.mark.parametrize("words", [
    MFT, SOUND, "at least 9 of the sectors read of this file have no checksum that could be read, so they were not checked (x)",
    "1 of the sectors read of this file fails its checksum in every copy there is: the bytes there are damaged",
    "sectors of more than 9 files fail their checksum: whether this file has any is no longer known",
    "2 of the tree blocks that say what this file holds and where are damaged in every copy (x): its size and contents can be wrong",
    "the first FAT is damaged at 1 of the 3 links of this file's cluster chain: they were read from the second FAT",
    "this image has sectors recorded with a data error (their checksum was wrong): whether this file lies on one is not known",
    "512 of its 700 bytes lie on sectors recorded with a data error (their checksum was wrong), so may not be what was written: x",
    "512 of the bytes it is stored in lie on sectors recorded with a data error (their checksum was wrong)"])
def test_each_of_cdexps_sentences_is_known(words):
    assert srv._row_damage({"notes": words}) == {"read_past_damage": words}
    assert srv._row_damage({"notes": f"saved as a_1.txt; {words}; output is relative"}) == {"read_past_damage": words}
    assert srv._row_damage({"notes": f"Interix symlink (to 'a {words}')"}) == {}


@pytest.mark.parametrize("notes", ["", None, "saved as a_1.txt; WOF-compressed: decompressed"])
def test_other_notes_are_no_damage(notes):
    assert srv._row_damage({"notes": notes}) == {} == srv._damaged_copies([{"path": "/a"}])


async def test_the_words_are_exact_in_the_log_and_scrubbed_for_the_agent(tmp_path, monkeypatch):
    why = MFT + " sig=SECRET \x1b[2J"
    manifest = tmp_path / srv.export.MANIFEST_NAME
    manifest.write_text("path,output,size,md5,sha1,sha256,not_whole,notes,volume,source,ref,deleted,extracted_at,btime,mtime,"
                        f"ctime,atime\n/a,{tmp_path}/a,1,,,,,{why}; x,,,,,,,,,\n")

    async def job(_id):
        return {"status": "done", "message": "Exported 1 of 1"}

    async def entry(*_a):
        return {}
    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv, "_entry_for", entry)
    monkeypatch.setattr(srv, "_scrub", lambda s: s.replace("sig=SECRET", "sig=..."))
    log = tmp_path / "log.jsonl"
    log.touch()
    out = await srv._follow_export("d", "0", "1-1", tmp_path, [log], {"record": "export"})
    assert out["exported"][0]["read_past_damage"] == MFT + " sig=... \\x1b[2J" and "not_whole" not in out
    assert out["read_past_damage"] == 1 and out["read_past_damage_note"] == srv.EXPORT_DAMAGE_NOTE
    assert [json.loads(line).get("read_past_damage") for line in log.read_text().splitlines()] == [None, why, 1]


@pytest.mark.parametrize("harmed", [True, False])
async def test_an_export_of_a_damaged_file_says_so(call, cdexp_env, tmp_path, monkeypatch, harmed):
    if not await srv._declared(srv.BTRFS_CONTENTS_FEATURE):
        pytest.skip("this cdexp does not check Btrfs files' contents")
    raw = bytearray(gzip.open(CDEXP_SRC / "tests" / "fixtures" / "btrfs-plain.img.gz").read())
    at = raw.find(bytes(range(256)) * 32)
    assert at > 0
    raw[at + 3 * 4096 + 7] ^= harmed
    (tmp_path / "b.img").write_bytes(raw)
    root = tmp_path / "out"
    root.mkdir(mode=0o700)
    monkeypatch.setenv("CDEXP_MCP_EXPORT_ROOT", str(root))
    name = f"btrfs-export-{harmed}"
    subprocess.run([str(CDEXP), "add", name, str(tmp_path / "b.img")], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk=name, volume="0", wait_seconds=120)
    out = await call("cdexp_export", disk=name, volume="0", paths=["/big.bin", "/hello.txt"], folder="x", purpose="test",
                     wait_seconds=60)
    result = out["export"]
    said = {f["path"]: f.get("read_past_damage") for f in result["exported"]}
    assert result["verified"] == 2 and said["/hello.txt"] is None
    if not harmed:
        assert said["/big.bin"] is None and "read_past_damage" not in str(out)
        return
    assert said["/big.bin"].startswith("1 of the sectors read of this file fail") and result["read_past_damage"] == 1
    assert result["read_past_damage_note"] == srv.EXPORT_DAMAGE_NOTE
    assert list(result).index("read_past_damage") < list(result).index("files")
