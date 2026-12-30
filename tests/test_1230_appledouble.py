"""What macOS keeps in ._NAME files on a volume or in an archive that has no place for it (cdexp e7405f72, appledouble): a zip made on a Mac
tells where its files were downloaded from. The bytes are laid out as cdexp's own test lays them out, which it checks against macOS."""

from __future__ import annotations

import hashlib
import plistlib
import struct
import subprocess
import zipfile

import pytest
from conftest import CDEXP

import clouddiskexplorer_mcp.server as srv

HELD = {"com.apple.quarantine": b"q/0083;6ad80cdc;Safari;11111111-2222-3333-4444-555555555555",
        "com.apple.metadata:kMDItemWhereFroms": plistlib.dumps(["https://files.example/a.pdf"], fmt=plistlib.FMT_BINARY)}


def _double(attributes):
    names, values, at = b"", b"", 0x78 + sum((11 + len(n) + 1 + 3) & ~3 for n in attributes)
    for name, value in attributes.items():
        entry = struct.pack(">IIHB", at + len(values), len(value), 0, len(name) + 1) + name.encode() + b"\0"
        names += entry.ljust(len(entry) + 3 & ~3, b"\0")
        values += value
    body = bytes(34) + b"ATTR" + struct.pack(">IIII12xHH", 0, at + len(values), at, len(values), 0, len(attributes)) + names + values
    return (struct.pack(">II", 0x00051607, 0x20000) + b"Mac OS X        " + struct.pack(">H", 2)
            + struct.pack(">IIIIII", 9, 0x32, len(body), 2, 0x32 + len(body), 0) + body)


@pytest.fixture
async def archive(call, cdexp_env, tmp_path, request):
    name = f"mac-{request.node.name[5:30]}"  # its own: a disk whose quarantine has run gets no offer of it
    if "appledouble" not in (await srv._features() or []):
        pytest.skip("this cdexp does not read them")
    with zipfile.ZipFile(tmp_path / "mac.zip", "w") as z:
        for member, data in (("docs/a.pdf", b"%PDF-"), ("docs/plain.txt", b"1"), ("__MACOSX/docs/._a.pdf", _double(HELD)),
                             ("__MACOSX/docs/._gone.pdf", _double(HELD))):
            z.writestr(member, data)
    subprocess.run([str(CDEXP), "add", name, str(tmp_path / "mac.zip")], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk=name))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk=name, volume=volume, wait_seconds=60)
    return {"disk": name, "volume": volume}


def _offered(out):
    return [c for c in out.get("next_calls", []) if c["arguments"].get("kind") == "quarantine"]


async def test_the_downloads_are_offered_and_listed(call, archive):
    assert not _offered(await call("cdexp_ls", path="/docs", **archive))
    for out in (await call("cdexp_ls", path="/__MACOSX/docs", **archive), await call("cdexp_find", pattern="._*", **archive)):
        offer, = _offered(out)
        assert offer["why"].startswith(srv.NEXT_WHY["appledouble"])
    job = await call(offer["tool"], **offer["arguments"], wait_seconds=60)
    page = await call("cdexp_job_results", job_id=job["job"]["id"])
    rows = {r["path"]: r for r in page["rows"]}
    assert set(rows) == {"/docs/a.pdf", "/docs/gone.pdf"} and page["summary"]["appledouble"] == 2
    assert rows["/docs/a.pdf"]["where_froms"] == "https://files.example/a.pdf" and rows["/docs/a.pdf"]["agent"] == "Safari"
    assert "not there" in rows["/docs/gone.pdf"]["note"]


async def test_the_first_look_offers_them(call, archive, monkeypatch):
    out = await call("cdexp_triage", **archive)
    assert len(_offered(out)) == 1 and srv.TRIAGE_APPLEDOUBLE in out["suggested_analyses"]
    get = srv.client.get

    async def none_to_read(*segments, **more):
        body, headers = await get(*segments, **more)
        if (more.get("params") or {}).get("pattern") == "._*":
            body = [{**row, **other} for row in body for other in ({"deleted": True}, {"kind": "dir"})]
        return body, headers

    monkeypatch.setattr(srv.client, "get", none_to_read)  # quarantine reads live files alone
    out = await call("cdexp_triage", **archive)
    assert not _offered(out) and srv.TRIAGE_APPLEDOUBLE not in out["suggested_analyses"]


async def test_the_first_look_with_an_older_cdexp_or_no_such_file(call, archive, indexed_ntfs, monkeypatch):
    assert srv.TRIAGE_APPLEDOUBLE not in (await call("cdexp_triage", disk=indexed_ntfs, volume="0"))["suggested_analyses"]
    features = [f for f in await srv._features() if f != "appledouble"]

    async def older():
        return features

    monkeypatch.setattr(srv, "_features", older)
    out = await call("cdexp_triage", **archive)
    assert not _offered(out) and srv.TRIAGE_APPLEDOUBLE not in out["suggested_analyses"]


async def test_stat_gives_what_the_other_file_holds(call, archive):
    held = (await call("cdexp_stat", path="/docs/a.pdf", **archive))["entry"]["xattrs"]["attributes"]
    assert {a["name"] for a in held} == set(HELD) and all("._a.pdf" in a["where"] for a in held)
    paged = await call("cdexp_stat", path="/docs/a.pdf", xattrs_from=0, **archive)
    assert "com.apple.quarantine" in str(paged)
    assert "xattrs" not in (await call("cdexp_stat", path="/docs/plain.txt", **archive))["entry"]


def test_the_names_that_call_for_it():
    def wanted(path, analysis=None):
        return "appledouble" in srv._wanted_kinds([{"path": path}], analysis)[0]

    assert wanted("/a/._b.pdf") and not wanted("/a/.b") and not wanted("/._a/b") and not wanted("/a/b._c")
    assert not wanted("/a/._b.pdf", "exif")  # an analysis's paths are its own subject
    assert not srv._why_declared("appledouble", ["quarantine"]) and srv._why_declared("appledouble", ["quarantine", "appledouble"])


async def test_a_macs_name_and_a_link_kept_as_a_file(call, cdexp_env, tmp_path):
    """macOS writes U+F022 for a colon, and a small XSym file for a symbolic link. Where a name would mislead, its escaped form comes too."""
    if "appledouble" not in (await srv._features() or []):
        pytest.skip("this cdexp does not read them")
    link = "gpj.\u202eb".encode()
    with zipfile.ZipFile(tmp_path / "names.zip", "w") as z:
        z.writestr("a\uf022b", (b"XSym\n%04d\n" % len(link) + hashlib.md5(link).hexdigest().encode() + b"\n" + link + b"\n").ljust(1067))
        z.writestr("c\uf022\u202ed", b"1")
    subprocess.run([str(CDEXP), "add", "macnames", str(tmp_path / "names.zip")], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk="macnames"))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk="macnames", volume=volume, wait_seconds=60)
    entry = (await call("cdexp_stat", disk="macnames", volume=volume, path="/a\uf022b"))["entry"]
    assert (entry["mac_name"], entry["mac_link"]) == ("a:b", link.decode())
    assert "\\u202e" in entry["_display"]["mac_link"] and "mac_name" not in entry["_display"]
    entry = (await call("cdexp_stat", disk="macnames", volume=volume, path="/c\uf022\u202ed"))["entry"]
    assert "\\u202e" in entry["_display"]["mac_name"] and "mac_link" not in entry
