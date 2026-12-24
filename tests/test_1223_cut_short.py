"""Copies that are not whole files: a member whose archive ends inside it (cdexp 3dcd0d00, 2026-12-23)."""

import io
import json
import subprocess
import tarfile

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv


def _row(notes):
    return {"notes": notes}


@pytest.mark.parametrize("notes, cut", [
    ("CUT SHORT, not the whole file: the size and the hashes are of the 5 bytes that are there (x)", True),
    ("saved as a_1.txt; CUT SHORT, not the whole file: the size", True), ("", False), (None, False),
    ("Interix symlink (to 'a CUT SHORT, not the whole file'): its stored bytes", False)])
def test_a_row_says_whether_its_copy_is_whole(notes, cut):
    assert srv._row_cut_short(_row(notes)) == ({"cut_short": True} if cut else {})


def test_the_column_decides_over_notes_that_can_quote_the_evidence():
    notes = "saved as a; CUT SHORT, not the whole file"
    assert srv._row_cut_short({"notes": notes, "not_whole": " "}) == {} == srv._row_not_whole({"notes": notes})
    assert srv._row_cut_short({"notes": notes, "not_whole": "the archive ends"}) == {"cut_short": True}
    assert srv._row_not_whole({"not_whole": " "}) == {}
    reused = "deleted: 2 of its 3 cluster(s) are in use again"
    assert srv._row_not_whole({"not_whole": reused}) == {"not_whole": reused}
    assert srv._row_not_whole({"not_whole": "'=odd"}) == {"not_whole": "=odd"}  # as cdexp's CSV writer quotes a formula
    assert srv._part_copies([{"path": "/a"}]) == {}


def test_whole_copies_give_no_count():
    assert srv._cut_copies([{"path": "/a"}]) == {}
    assert srv._cut_copies([{"path": "/a"}, {"path": "/b", "cut_short": True}]) == {
        "cut_short": 1, "cut_short_note": srv.EXPORT_CUT_NOTE}


async def test_an_export_says_which_copies_are_not_whole(call, cdexp_env, tmp_path, monkeypatch):
    if "export-cut-short" not in (await srv._features() or []):
        pytest.skip("this cdexp reads no member that its archive ends inside")
    root = tmp_path / "root"
    root.mkdir(mode=0o700)
    monkeypatch.setenv("CDEXP_MCP_EXPORT_ROOT", str(root))
    made = io.BytesIO()
    with tarfile.open(fileobj=made, mode="w") as tar:
        for name, size in (("whole.txt", 100), ("last.txt", 5000)):
            member = tarfile.TarInfo(name)
            member.size = size
            tar.addfile(member, io.BytesIO(b"x" * size))
    archive = tmp_path / "cut.tar"
    archive.write_bytes(made.getvalue()[:512 + 512 + 512 + 1000])  # last.txt: 1,000 of its 5,000 bytes
    subprocess.run([str(CDEXP), "add", "cutshort", str(archive)], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk="cutshort"))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk="cutshort", volume=volume, wait_seconds=60)
    out = await call("cdexp_export", disk="cutshort", volume=volume, paths=["/whole.txt", "/last.txt"], purpose="test",
                     wait_seconds=60)
    result = (out if "export" in out else await call("cdexp_job_status", job_id=out["job"]["id"], wait_seconds=60))["export"]
    assert result["files"] == 2 and result["verified"] == 2, result
    assert result["cut_short"] == 1 and result["cut_short_note"] == srv.EXPORT_CUT_NOTE
    assert {f["path"]: f.get("cut_short") for f in result["exported"]} == {"/whole.txt": None, "/last.txt": True}
    log = [json.loads(line) for line in open(result["provenance_logs"][0], encoding="utf-8")]
    files = {r["source"]["path"]: r for r in log if r["record"] == "file"}
    assert files["/last.txt"]["cut_short"] is True and files["/last.txt"]["bytes"] == 1000
    assert "cut_short" not in files["/whole.txt"] and log[-1]["cut_short"] == 1
    if '"clusters_in_use", "not_whole"' not in (CDEXP_SRC / "cdexp" / "files.py").read_text():
        assert "not_whole" not in result  # an older cdexp's manifest has no such column
        return
    assert result["not_whole"] == log[-1]["not_whole"] == 1 and result["not_whole_note"] == srv.NOT_WHOLE_NOTE
    assert list(result).index("not_whole") < list(result).index("files")
    why = {f["path"]: f.get("not_whole") for f in result["exported"]}
    assert why["/whole.txt"] is None and why["/last.txt"] == files["/last.txt"]["not_whole"] != ""
    assert "not_whole" not in files["/whole.txt"]


async def test_the_reason_is_exact_in_the_log_and_scrubbed_for_the_agent(tmp_path, monkeypatch):
    why = "ends at sig=SECRET \x1b[2J"
    manifest = tmp_path / srv.export.MANIFEST_NAME
    manifest.write_text("path,output,size,md5,sha1,sha256,not_whole,notes,volume,source,ref,deleted,extracted_at,btime,mtime,"
                        f"ctime,atime\n/a,{tmp_path}/a,1,,,,{why},,,,,,,,,,\n")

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
    assert out["exported"][0]["not_whole"] == "ends at sig=... \\x1b[2J" and out["not_whole"] == 1, out
    assert [json.loads(line).get("not_whole") for line in log.read_text().splitlines()] == [None, why, 1]
