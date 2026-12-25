"""cdexp 117b9a58 (floppy-data-errors): a file on sectors that a floppy image records as read with a wrong checksum says so
beside its bytes, hash, type and matches. Its bytes are the drive's own and may be right, so it is not never_read."""

from __future__ import annotations

import hashlib
import subprocess
from urllib.parse import quote

import pytest
from conftest import CDEXP, CDEXP_PYTHON, CDEXP_SRC
from test_r1221 import RECOVERY_READS, _recovering

import clouddiskexplorer_mcp.server as srv

HAS = ("deleted-clusters-in-use", srv.SECOND_FAT_FEATURE, srv.NEVER_READ_FEATURE, srv.DATA_ERRORS_FEATURE)
SAID = quote("21 of its 21 bytes lie on sectors recorded with a data error (their checksum was wrong), so may not be what was "
             "written: disk bytes 7168-7188", safe=" (),:'")
HEADER = {"X-Cdexp-Data-Errors": SAID}
COUNTED = {"bytes": 21}


@pytest.mark.parametrize("value, said", [
    (SAID, COUNTED), (quote("512 of the bytes it is stored in lie on"), {"bytes": 512}),
    (quote("this image has sectors recorded with a data error (their checksum was wrong): whether this file lies on one is not "
           "known"), {"bytes": None}), ("", {"bytes": None}), ("x 9 of its", {"bytes": None}), (None, None)])
def test_the_header_is_read_strictly_and_never_dropped(value, said):
    assert srv._data_errors({} if value is None else {"X-Cdexp-DATA-Errors": value}) == ({"data_errors": said} if said else {})


@pytest.mark.parametrize("tool, args", RECOVERY_READS)
async def test_the_bytes_the_hash_and_the_type_say_it(call, monkeypatch, tool, args):
    _recovering(monkeypatch, HEADER, features=HAS)
    out = await call(tool, disk="pc", volume="1", **args)
    assert out["data_errors_note"] == srv.DATA_ERRORS_NOTE and "never_read" not in str(out)
    assert [i["data_errors"] for i in out.get("items", [out])] == [COUNTED] * len(args.get("paths") or args.get("items") or [1])
    _recovering(monkeypatch, {}, features=HAS)
    assert "data_errors" not in str(await call(tool, disk="pc", volume="1", **args))


async def test_a_search_says_it(call, monkeypatch):
    ask = {"disk": "pc", "volume": "1", "path": "/a"}
    for pattern in ("ell", "zzz"):  # a bad sector can be why there is no match
        _recovering(monkeypatch, HEADER, features=HAS)
        out = await call("cdexp_search_file", **ask, pattern=pattern)
        assert out["data_errors"] == COUNTED and out["data_errors_note"] == srv.DATA_ERRORS_NOTE
    _recovering(monkeypatch, {}, features=HAS)
    assert "data_errors" not in str(await call("cdexp_search_file", **ask, pattern="ell"))


async def test_a_file_among_those_searched_says_it(call, monkeypatch):
    async def found(*_a, **_k):
        return ([{"path": "/live", "ref": 1, "size": 5, "deleted": False, "kind": "file"}], False, True)

    for headers in (HEADER, {}):
        _recovering(monkeypatch, headers, features=HAS)
        monkeypatch.setattr(srv, "_select", found)
        out = await call("cdexp_search_files", disk="pc", volume="1", pattern="ell", name="*")
        assert out["files"][0].get("data_errors") == (COUNTED if headers else None)
        assert (srv.DATA_ERRORS_NOTE in out.get("notes", [])) is bool(headers)


@pytest.mark.parametrize("has", [True, False])
async def test_the_room_kept_for_a_file_holds_its_mark_and_the_note(monkeypatch, has):
    _recovering(monkeypatch, {"X-Cdexp-Data-Errors": f"{'9' * 15} of its"}, features=HAS if has else HAS[:-1])
    kept = []
    real = srv._size
    monkeypatch.setattr(srv, "_size", lambda value: kept.append(value) or real(value))
    out = await srv.cdexp_hash_files("pc", "1", ["/a", "/b"])
    page = next(v for v in kept if isinstance(v, dict) and v.get("note") == "x" * 200)
    assert page["items"][-1].get("data_errors") == (out["items"][1]["data_errors"] if has else None)
    assert page.get("data_errors_note") == (srv.DATA_ERRORS_NOTE if has else None)


async def test_a_real_floppy_image_with_a_bad_sector(call, cdexp_env, tmp_path):
    """On a cdexp that has it: README.TXT's one sector recorded as read with an error, by cdexp's own test's maker."""
    if not await srv._declared(srv.DATA_ERRORS_FEATURE):
        pytest.skip("needs cdexp 117b9a58+ (floppy-data-errors)")
    make = ("import sys; from pathlib import Path; sys.path[:0] = [sys.argv[2]]; import test_floppy_containers as t; "
            "t.with_a_data_error(Path(sys.argv[1]))")
    image = tmp_path / "worn.imd"
    subprocess.run([str(CDEXP_PYTHON), "-I", "-c", make, str(image), str(CDEXP_SRC / "tests")], env=cdexp_env, check=True,
                   capture_output=True)
    subprocess.run([str(CDEXP), "add", "wornfloppy", str(image)], env=cdexp_env, check=True, capture_output=True)
    worn = {"disk": "wornfloppy", "volume": "0"}
    await call("cdexp_index_volume", **worn, wait_seconds=60)
    others = [e["path"] for e in (await call("cdexp_find", **worn, pattern="*", kind=["file"]))["entries"] if e["path"] != "/README.TXT"]
    hashed = await call("cdexp_hash_files", **worn, paths=["/README.TXT", others[0]])
    bad, good = hashed["items"]
    assert bad["data_errors"] == COUNTED and "data_errors" not in good and hashed["data_errors_note"] == srv.DATA_ERRORS_NOTE
    assert bad["sha256"] == hashlib.sha256(b"hello from a floppy\r\n").hexdigest() and "never_read" not in bad  # hashed, and right
    part = await call("cdexp_read_file", **worn, path="/README.TXT", offset=2, max_bytes=4)
    assert part["data_errors"] == COUNTED  # the whole file's count, in a range's answer too
    assert "recorded with a data error" in (await call("cdexp_stat", **worn, path="/README.TXT"))["entry"]["entry_note"]
