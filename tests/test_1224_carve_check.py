"""Each carved file is hashed again and compared with cdexp's manifest: in both logs, and in what the agent is told."""

from __future__ import annotations

import csv
import hashlib
import json

import pytest
from test_1224_carve_end import RUNNING, carve  # noqa: F401 - the fixture
from test_export import export_root  # noqa: F401

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export

COLUMNS = ["source", "volume", "path", "size", "md5", "sha1", "sha256", "deleted", "ref", "extracted_at", "output", "notes", "sha384"]


def _carved(target, files, wrong=()):
    """The files in target's carved.1, and their rows added to the manifest; those of `wrong` changed afterwards."""
    manifest = target / export.MANIFEST_NAME
    new = not manifest.exists()
    (target / "carved.1").mkdir(exist_ok=True)
    with open(manifest, "a", newline="") as f:
        out = csv.writer(f)
        if new:
            out.writerow(COLUMNS)
        for name, data in files.items():
            (target / "carved.1" / name).write_bytes(b"x" + data if name in wrong else data)
            out.writerow(["/secret/path", "0", f"carved:{name}", len(data), *(hashlib.new(h, data).hexdigest() for h in ("md5", "sha1", "sha256")),
                          "", "", "", f"carved.1/{name}", "/secret/path", hashlib.sha384(data).hexdigest()])


def _done(rows):
    return {"status": "done", "result": {"rows": rows}}


async def test_each_file_is_in_both_logs_with_its_check(carve, monkeypatch):  # noqa: F811
    monkeypatch.setattr(srv, "CARVE_CHECKED_AT_ONCE", 2)
    looks = {1: {"a.jpg": b"aa"}, 2: {"b.jpg": b"bb", "z.bin": bytes(9), "c.jpg": b"cc"}}
    said = await carve.start([RUNNING, _done(4)], on_look=lambda n: _carved(carve.target, looks[n], wrong=["c.jpg"]))
    own, root = carve.records()
    assert own == root and [r["record"] for r in own] == ["carved_file"] * 4 + ["end"] and "/secret/path" not in json.dumps(own)
    assert [(r["name"], r["bytes"], r["check"]["verified"]) for r in own[:4]] == [
        ("carved:a.jpg", 2, True), ("carved:b.jpg", 2, True), ("carved:z.bin", 9, True), ("carved:c.jpg", 2, False)]
    assert own[0]["hashes"]["sha256"] == hashlib.sha256(b"aa").hexdigest() and own[0]["destination"] == str(carve.target / "carved.1" / "a.jpg")
    assert [r.get("data_is") for r in own[:4]] == [None, None, "only_zeros", None]
    assert own[3]["check"]["found"]["sha256"] == hashlib.sha256(b"xcc").hexdigest()
    assert (own[4]["files_checked"], own[4]["verified"], own[4]["carved_files"]) == (4, 3, 4)
    assert said == {"carve_check": {"status": "done", "carved_files": 4, "files_checked": 4, "verified": 3, "not_verified": 1,
                                    "not_verified_names": ["carved:c.jpg"]}, "carve_check_note": srv.CARVE_CHECK_BAD}


@pytest.mark.parametrize("rows, note", [(1, srv.CARVE_CHECK_NOTE), (2, srv.CARVE_CHECK_BAD)])
async def test_a_file_with_no_row_is_not_taken_for_checked(carve, rows, note):  # noqa: F811
    _carved(carve.target, {"a.jpg": b"aa"})
    said = await carve.start([_done(rows)])
    assert said["carve_check_note"] == note and said["carve_check"]["files_checked"] == 1


@pytest.mark.parametrize("last", [_done(1), {"status": "cancelled"}])
async def test_a_manifest_that_is_not_cdexps_ends_the_check_and_not_the_record(carve, monkeypatch, last):  # noqa: F811
    (carve.target / export.MANIFEST_NAME).write_text("a,b\n1,2\n")
    reads, read = [], export.Manifest.new_rows
    monkeypatch.setattr(export.Manifest, "new_rows", lambda self: reads.append(1) or read(self))
    said = await carve.start([RUNNING, last])
    end, = carve.records()[0]
    assert (end["status"], end["check_failed"], end["files_checked"]) == (last["status"], "ValueError", 0)
    assert said["carve_check_note"] == srv.CARVE_CHECK_BAD and len(reads) == 1  # never gone on with after a gap


async def test_nothing_is_read_in_a_folder_put_in_its_place(carve):  # noqa: F811
    def swap(_n):
        carve.target.rename(carve.target.with_name("moved"))
        carve.target.mkdir()
        _carved(carve.target, {"a.jpg": b"aa"})
    said = await carve.start([_done(1)], on_look=swap)
    own, root = carve.records()
    assert own == [] and [r["record"] for r in root] == ["end"] and root[0]["folder_changed"] is True
    assert said["carve_check"]["check_failed"] == "ExportError"


async def test_a_carve_still_being_checked_is_said(carve, monkeypatch):  # noqa: F811
    import asyncio
    task = asyncio.ensure_future(carve.start([RUNNING]))
    monkeypatch.setitem(srv._carves, "7-3", task)
    assert await srv._carve_result("7-3", 0.01) == {"carve_check_note": srv.CARVE_CHECKING}
    assert await srv._carve_result("7-4", 0.01) == {}
    task.cancel()
    await asyncio.wait({task})
    assert await srv._carve_result("7-3", 0.01) == {}


async def test_a_real_carve_is_checked(call, cdexp_env, tmp_path, export_root, monkeypatch):  # noqa: F811
    """PhotoRec over a raw image holding two small PNG files."""
    import struct
    import subprocess
    import zlib

    from conftest import CDEXP

    monkeypatch.setenv(srv.CARVE_ENV, "1")
    features = await srv._features() or []
    if not all(f in features for f in ("carve", "carve-output-identity")):
        pytest.skip("this cdexp has no carve with output_identity")

    def png(seed):
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        pixels = b"".join(b"\0" + bytes((x * y * seed) % 251 for x in range(96)) for y in range(32))
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 32, 32, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))
    image = bytearray(4 << 20)
    for at, seed in ((1 << 20, 3), (2 << 20, 7)):
        image[at:at + len(png(seed))] = png(seed)
    path = tmp_path / "carved.img"
    path.write_bytes(image)
    subprocess.run([str(CDEXP), "add", "carveme", str(path)], env=cdexp_env, check=True, capture_output=True)
    out = await call("cdexp_carve", disk="carveme", purpose="a real carve", folder="real", types=["png"], wait_seconds=120)
    if out["job"]["status"] == "error" and "photorec" in str(out["job"].get("message", "")).lower():
        pytest.skip("PhotoRec is not installed where cdexp looks for it")
    check = out["carve_check"]
    assert (check["status"], check["carved_files"], check["files_checked"], check["verified"]) == ("done", 2, 2, 2)
    assert out["carve_check_note"] == srv.CARVE_CHECK_NOTE and (await call("cdexp_job_status", job_id=out["job"]["id"]))["carve_check"] == check
    records = [json.loads(line) for line in (export_root / "real" / export.LOG_NAME).read_text().splitlines()]
    assert {r["hashes"]["sha256"] for r in records if r["record"] == "carved_file"} == {hashlib.sha256(png(s)).hexdigest() for s in (3, 7)}
