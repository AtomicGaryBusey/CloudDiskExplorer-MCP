"""HFS+ hard links (cdexp e33f32c0): each name of a file gives its data, and another name of a folder leads to where its files are."""

from __future__ import annotations

import gzip
import hashlib
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC

FIXTURE = CDEXP_SRC / "tests" / "fixtures" / "hfs-links-mac.img.gz"


@pytest.fixture
async def place(call, cdexp_env, tmp_path):
    if not FIXTURE.exists():
        pytest.skip("this cdexp gives them as empty files")
    path = tmp_path / "links.img"
    path.write_bytes(gzip.decompress(FIXTURE.read_bytes()))
    subprocess.run([str(CDEXP), "add", "hfslinks", str(path)], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk="hfslinks"))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk="hfslinks", volume=volume, wait_seconds=60)
    return {"disk": "hfslinks", "volume": volume}


async def test_each_name_of_a_file_gives_its_data(call, place):
    items = (await call("cdexp_hash_files", paths=["/a.txt", "/b.txt"], **place))["items"]
    assert [i["sha256"] for i in items] == [hashlib.sha256(b"two names\n").hexdigest()] * 2


async def test_another_name_of_a_folder_leads_to_its_files(call, place):
    for path in ("/first/shared", "/second/deep/again"):
        entry = (await call("cdexp_ls", path=path, **place))["entries"][0]
        assert entry["kind"] == "symlink" and entry["entry_note"].startswith("another name (a hard link")
        out = await call("cdexp_find", under=path, **place)  # empty, and said to be no absence
        assert out["matched"] == 0 and out["under_link"]["target"] == entry["link"] and "no absence" in out["under_note"]
        assert [e["name"] if "name" in e else e["path"].rsplit("/", 1)[1]
                for e in (await call("cdexp_ls", path=entry["link"], **place))["entries"]] == ["inside.txt"]
