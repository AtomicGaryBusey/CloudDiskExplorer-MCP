"""An export says which paths it copied nothing from: cdexp takes regular files only, and ended as done with no word of the others."""

from __future__ import annotations

import gzip
import json
import subprocess

import pytest
from conftest import CDEXP, CDEXP_PYTHON, CDEXP_SRC
from test_1228_lost_inode import FIND
from test_export import export_root  # noqa: F401

import clouddiskexplorer_mcp.server as srv


@pytest.mark.parametrize("paths, rows, nothing", [
    (["/dev/sda"], [], ["/dev/sda"]),
    (["/a", "/dev/sda", "/dev/sda"], [("/a", "5")], ["/dev/sda"]),
    (["/a"], [("/a", "5")], []),
    (["/A/", "/none"], [("/a/b.txt", "5")], ["/none"]),  # a folder, however it was spelled
    (["/caf\u00e9", "/none"], [("/cafe\u0301", "5")], ["/none"]),
    (["/a", "/none"], [("/a:stream", "5")], ["/none"]),
    (["/", "/none"], [("/a", "5")], ["/none"]),
    (["/a", "/ab"], [("/ab", "5")], ["/a"]),
    (["@5", "@51"], [("/a", "51")], ["@5"]),
    (["@5", "/b"], [("/dir/a", "51"), ("/b", "6")], []),  # @5 can be the folder /dir
    (["/a", "/b"], [("/a", None)], ["/b"]),
])
def test_the_paths_that_nothing_came_from(paths, rows, nothing):
    assert srv._nothing_from(paths, rows) == nothing


def test_a_long_list_is_cut_with_its_count():
    paths = [f"/{n}/" + "x" * 1000 for n in range(100)]
    said = srv._export_summary("done", "", [], [], [], [], paths)
    assert said["nothing_from_count"] == 100 and 0 < len(said["nothing_from"]) < 100
    assert "nothing_from" not in srv._export_summary("done", "", [], [], [], [], [])


@pytest.mark.parametrize("status, message, nothing", [("done", "Exported 0 of 0 file(s)", ["/a"]), ("cancelled", "", None), ("error", "", None),
                                                      ("done", "Exported 1 of 1 file(s)", None)])  # a gap: a file with no row
async def test_only_an_export_that_ended_well_says_it(tmp_path, monkeypatch, status, message, nothing):
    async def job(_id):
        return {"status": status, "message": message}
    monkeypatch.setattr(srv, "_job", job)
    (tmp_path / "log.jsonl").touch()
    out = await srv._follow_export("d", "0", "1-1", tmp_path, [tmp_path / "log.jsonl"], {"record": "export", "requested": {"paths": ["/a"]}})
    assert out.get("nothing_from") == nothing and out["status"] == ("done_with_gaps" if "1 of 1" in message else status)


async def test_an_export_of_a_real_volume_says_it(call, cdexp_env, tmp_path, export_root):  # noqa: F811
    image = tmp_path / "x.img"
    data = bytearray(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "ext4-inline.img.gz").read_bytes()))
    image.write_bytes(data)
    found = subprocess.run([str(CDEXP_PYTHON), "-c", FIND, str(image), "/bytes-1"], env=cdexp_env, check=True, capture_output=True, text=True)
    at, size = map(int, found.stdout.split())
    data[at:at + size] = bytes(size)
    image.write_bytes(data)
    subprocess.run([str(CDEXP), "add", "nothingfrom", str(image)], env=cdexp_env, check=True, capture_output=True)
    on = {"disk": "nothingfrom", "volume": "0"}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    asked = ["/bytes-150", "/lost+found", "/bytes-1"]
    done = (await call("cdexp_export", **on, paths=asked, folder="some", purpose="a test", wait_seconds=30))["export"]
    assert done["files"] == 1 and done["exported"][0]["path"] == "/bytes-150"
    refused = [f["path"] for f in done.get("not_exported", [])]  # cdexp 4209abdd refuses /bytes-1; one before it says nothing
    assert refused in ([], ["/bytes-1"])
    assert done["nothing_from"] == [p for p in asked[1:] if p not in refused] and done["nothing_from_note"] == srv.NOTHING_FROM_NOTE
    end = json.loads((export_root / "some" / "cdexp-mcp-provenance.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert end["record"] == "end" and end["nothing_from"] == done["nothing_from"]
    whole = (await call("cdexp_export", **on, paths=["/bytes-150"], folder="whole", purpose="a test", wait_seconds=30))["export"]
    assert "nothing_from" not in whole
    end = json.loads((export_root / "whole" / "cdexp-mcp-provenance.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert "nothing_from" not in end
