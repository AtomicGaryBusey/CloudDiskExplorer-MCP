"""Extended attributes of Btrfs, F2FS and EROFS files (cdexp dc225829 and 3d2ee523): cdexp_stat's xattrs and variant ea, as on ext and XFS."""

from __future__ import annotations

import json
import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed

import clouddiskexplorer_mcp.server as srv

FIXTURES = CDEXP_SRC / "tests" / "fixtures"


@pytest.fixture(params=[("btrfs", "btrfs-xattrs"), ("f2fs", "f2fs-erofs-xattrs"), ("erofs", "f2fs-erofs-xattrs")], ids=lambda p: p[0])
async def disk(request, call, cdexp_env, tmp_path):
    kind, feature = request.param
    if feature not in (await srv._features() or []):
        pytest.skip("this cdexp does not read them")
    name, path = f"mx{kind}", tmp_path / f"{kind}.img"
    path.write_bytes(lzma.open(FIXTURES / f"xattrs-{kind}.img.xz").read())
    subprocess.run([str(CDEXP), "add", name, str(path)], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk=name))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk=name, volume=volume, wait_seconds=60)
    yield {"disk": name, "volume": volume}, json.loads(lzma.open(FIXTURES / "xattrs-more.json.xz").read())[kind]


async def test_real_files_show_them_and_give_a_value_whole(call, disk):
    place, want = disk
    tool = next(p for p, names in want.items() if "security.capability" in names)
    held = {a["name"]: a for a in (await call("cdexp_stat", path=tool, **place))["entry"]["xattrs"]["attributes"]}
    assert held["security.capability"]["value_hex"] == want[tool]["security.capability"]
    assert "cap_" in held["security.capability"]["meaning"]
    path, name, value = max(((p, n, v) for p, names in want.items() for n, v in names.items()), key=lambda t: len(t[2]))
    raw = bytes.fromhex(value)
    got, offset = b"", 0
    while offset < len(raw):  # each read takes what fits a page
        out = await call("cdexp_read_file", path=path, stream=name, variant="ea", encoding="hex", offset=offset, **place)
        part = bytes.fromhex("".join(out["data"].split()))
        assert part
        got, offset = got + part, offset + len(part)
    assert got == raw
    with pytest.raises(ToolFailed, match="no_stream"):
        await call("cdexp_read_file", path=path, stream="user.is-not-there", variant="ea", **place)
    with pytest.raises(ToolFailed, match="Btrfs, F2FS, EROFS"):
        await call("cdexp_read_file", path=path, variant="ea", **place)


async def test_a_search_finds_them_or_is_refused_never_answered_with_none(call, disk):
    place, want = disk
    searched = "find-xattrs-btrfs-f2fs-erofs" in (await srv._features() or [])
    acls = ("system.posix_acl_", "trusted.SGI_ACL_")
    for word, has in (("ea", lambda n: True), ("user-ea", lambda n: n.startswith("user.")), ("acl", lambda n: n.startswith(acls))):
        if not searched:
            with pytest.raises(ToolFailed, match=f"--with {word}"):
                await call("cdexp_find", with_=[word], **place)
            continue
        out = await call("cdexp_find", with_=[word], limit=5000, **place)
        have = {p for p, names in want.items() if any(has(n) for n in names)}
        assert have and have == {e["path"] for e in out["entries"] if e["path"] in want}, word
        assert all(e["xattr_names"] and all(has(n) for n in e["xattr_names"]) for e in out["entries"])
