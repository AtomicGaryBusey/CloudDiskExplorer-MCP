"""cdexp 60b42151 (encrypted-said): a file that its file system encrypts is read as it is stored, and the bytes, the hash, the type and the matches
say so. Until then a hash of such a file, and no match in it, looked like any other (found here while adopting fscrypt-said)."""

from __future__ import annotations

import lzma
import shutil
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC
from test_r1221 import RECOVERY_READS, _recovering

import clouddiskexplorer_mcp.server as srv

HAS = ("deleted-clusters-in-use", srv.SECOND_FAT_FEATURE, srv.NEVER_READ_FEATURE, srv.DATA_ERRORS_FEATURE, srv.ENCRYPTED_FEATURE)
HEADER = {"X-Cdexp-Encrypted": "fscrypt"}


@pytest.mark.parametrize("value, said", [("efs", "efs"), ("fscrypt", "fscrypt"), ("", None), ("EFS <b>", None), (7, None)])
def test_another_word_is_not_known_and_never_dropped(value, said):
    assert srv._encrypted({"X-Cdexp-ENCRYPTED": value}) == {"encrypted": said} and srv._encrypted({}) == {}


@pytest.mark.parametrize("tool, args", RECOVERY_READS)
async def test_the_bytes_the_hash_and_the_type_say_it(call, monkeypatch, tool, args):
    _recovering(monkeypatch, HEADER, features=HAS)
    out = await call(tool, disk="pc", volume="1", **args)
    assert out["encrypted_note"] == srv.ENCRYPTED_NOTE
    assert [i["encrypted"] for i in out.get("items", [out])] == ["fscrypt"] * len(args.get("paths") or args.get("items") or [1])
    _recovering(monkeypatch, {}, features=HAS)
    assert "encrypted" not in str(await call(tool, disk="pc", volume="1", **args))


async def test_a_search_says_it(call, monkeypatch):
    for headers in (HEADER, {}):
        _recovering(monkeypatch, headers, features=HAS)
        out = await call("cdexp_search_file", disk="pc", volume="1", path="/a", pattern="zzz")
        assert (out.get("encrypted"), out.get("encrypted_note")) == (("fscrypt", srv.ENCRYPTED_NOTE) if headers else (None, None))


async def test_a_file_among_those_searched_says_it_without_a_match_too(call, monkeypatch):
    async def found(*_a, **_k):
        return ([{"path": "/live", "ref": 1, "size": 5, "deleted": False, "kind": "file"}], False, True)

    for headers in (HEADER, {}):
        for pattern in ("ell", "zzz"):
            _recovering(monkeypatch, headers, features=HAS)
            monkeypatch.setattr(srv, "_select", found)
            out = await call("cdexp_search_files", disk="pc", volume="1", pattern=pattern, name="*")
            assert (srv.ENCRYPTED_NOTE in out.get("notes", [])) is bool(headers)
            if pattern == "zzz":
                assert out.get("no_match_unsure", {}).get("with") == ({"encrypted": 1} if headers else None)
            else:
                assert out["files"][0].get("encrypted") == ("fscrypt" if headers else None)


@pytest.mark.parametrize("has", [True, False])
async def test_the_room_kept_for_a_file_holds_its_mark_and_the_note(monkeypatch, has):
    _recovering(monkeypatch, HEADER, features=HAS if has else HAS[:-1])
    kept = []
    real = srv._size
    monkeypatch.setattr(srv, "_size", lambda value: kept.append(value) or real(value))
    await srv.cdexp_hash_files("pc", "1", ["/a", "/b"])
    page = next(v for v in kept if isinstance(v, dict) and v.get("note") == "x" * 200)
    assert page["items"][-1].get("encrypted") == ("fscrypt" if has else None)
    assert page.get("encrypted_note") == (srv.ENCRYPTED_NOTE if has else None)


def test_the_note_claims_what_was_read_and_not_what_is_in_the_file():
    for said in ("not the hash of what its user saw", "says nothing of its contents", "could not be read"):
        assert said in srv.ENCRYPTED_NOTE


@pytest.mark.parametrize("image, how", [("fscrypt-ext4.img", "fscrypt"), ("refs-efs.vhd", "efs")])
async def test_real_images(call, cdexp_env, tmp_path, image, how):
    source = CDEXP_SRC / "tests" / "fixtures" / f"{image}.xz"
    if not await srv._declared(srv.ENCRYPTED_FEATURE) or not source.exists():
        pytest.skip("this cdexp has no encrypted-said (before 60b42151)")
    with lzma.open(source) as packed, open(tmp_path / image, "wb") as out:  # in parts: refs-efs.vhd is 2 GiB, and whole it took over 4 GiB of memory
        shutil.copyfileobj(packed, out, 1 << 20)
    subprocess.run([str(CDEXP), "add", f"sealed{how}", str(tmp_path / image)], env=cdexp_env, check=True, capture_output=True)
    volumes = (await call("cdexp_disk_info", disk=f"sealed{how}"))["volumes"]
    on = {"disk": f"sealed{how}", "volume": next(v["label"] for v in volumes if v["fs_type"] in ("ext", "refs"))}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    files = (await call("cdexp_find", **on, with_=["encrypted"], kind=["file"], deleted="exclude", fields=["path", "size"], limit=500))["entries"]
    path = next(f["path"] for f in files if f["size"])
    hashed = await call("cdexp_hash_files", **on, paths=[path])
    assert hashed["items"][0]["encrypted"] == how and hashed["encrypted_note"] == srv.ENCRYPTED_NOTE
    assert (await call("cdexp_read_file", **on, path=path, max_bytes=16))["encrypted"] == how
    assert (await call("cdexp_search_file", **on, path=path, pattern="no such text"))["encrypted"] == how
