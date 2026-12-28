"""Extended attributes of ext and XFS files (cdexp 9ec4f956 and 1433f7ab): shown by cdexp_stat within a page, whatever their number, and
read whole by cdexp_read_file with variant ea."""

from __future__ import annotations

import json
import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed

import clouddiskexplorer_mcp.server as srv

FIXTURES = CDEXP_SRC / "tests" / "fixtures"


@pytest.fixture(params=["ext4", "xfs5"])
async def linux(request, call, cdexp_env, tmp_path):
    if "linux-xattr-download" not in (await srv._features() or []):
        pytest.skip("this cdexp does not read them")
    name = f"xa{request.param}"
    path = tmp_path / f"{name}.img"
    path.write_bytes(lzma.open(FIXTURES / f"xattrs-{request.param}.img.xz").read())
    subprocess.run([str(CDEXP), "add", name, str(path)], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk=name))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk=name, volume=volume, wait_seconds=60)
    yield {"disk": name, "volume": volume}, json.loads(lzma.open(FIXTURES / "xattrs-linux.json.xz").read())[request.param]


async def test_a_real_file_shows_them_and_gives_a_value_whole(call, linux):
    place, want = linux
    stat = await call("cdexp_stat", path="/bin/tool", **place)
    held = {a["name"]: a for a in stat["entry"]["xattrs"]["attributes"]}
    assert held["security.capability"]["value_hex"] == want["/bin/tool"]["security.capability"]
    assert "cap_" in held["security.capability"]["meaning"] and "xattrs_left_out" not in stat
    path, name, value = max(((p, n, v) for p, names in want.items() for n, v in names.items() if n.startswith("user.")), key=lambda t: len(t[2]))
    shown = {a["name"]: a for a in (await call("cdexp_stat", path=path, **place))["entry"]["xattrs"]["attributes"]}
    assert shown[name]["size"] == len(value) // 2 > srv.PAGE_BUDGET // 100
    out = await call("cdexp_read_file", path=path, stream=name, variant="ea", encoding="hex", **place)
    first = bytes.fromhex(value)[:16].hex()
    assert first in json.dumps(out).replace(" ", "")
    with pytest.raises(ToolFailed, match="no_stream"):
        await call("cdexp_read_file", path=path, stream="user.is-not-there", variant="ea", **place)


def _attribute(name, value=8):
    return {"name": name, "size": value, "where": "block", "meaning": None, "preview": "x" * 48, "sha256": "ab" * 32, "value_hex": "41" * value}


def _entry(monkeypatch, attributes, problems=(), **more):
    async def get(*segments, params=None):
        return {"path": "/a", "xattrs": {"attributes": json.loads(json.dumps(attributes)), "problems": list(problems)}, **more}, {}

    monkeypatch.setattr(srv.client, "get", get)


async def test_long_values_go_before_any_attribute(call, monkeypatch):
    many = [_attribute(f"user.{i}", 4096 - i) for i in range(12)]
    _entry(monkeypatch, many, ntfs={"eas": [_attribute("EA", 4096)]})
    out = await call("cdexp_stat", disk="ntfs", volume="0", path="/a")
    held = out["entry"]["xattrs"]["attributes"]
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET and [a["name"] for a in held] == [a["name"] for a in many]
    gone = [a["name"] for a in held if "value_hex" not in a]
    assert 0 < len(gone) < 12 and gone == [f"user.{i}" for i in range(len(gone))]
    assert out["ea_values_left_out"] == len(gone) + 1 and "xattrs_left_out" not in out  # with the other list's


async def test_thousands_do_not_hide_a_capability(call, monkeypatch):
    many = [_attribute(f"user.{i}") for i in range(2000)] + [_attribute("security.capability", 20)] + [_attribute(f"user.z{i}") for i in range(2000)]
    _entry(monkeypatch, many)
    out = await call("cdexp_stat", disk="ntfs", volume="0", path="/a")
    names = [a["name"] for a in out["entry"]["xattrs"]["attributes"]]
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET < srv._sent_bytes(out) * 1.4  # and not cut to far less than a page
    assert names == [*(f"user.{i}" for i in range(len(names) - 1)), "security.capability"] and len(names) > 20
    assert out["xattrs_left_out"] == 4001 - len(names) and out["xattrs_note"] == srv.XATTRS_NOTE


async def test_too_many_of_another_namespace_are_cut_from_the_end(call, monkeypatch):
    _entry(monkeypatch, [_attribute(f"security.{i}") for i in range(1000)] + [_attribute("user.a")])
    names = [a["name"] for a in (await call("cdexp_stat", disk="ntfs", volume="0", path="/a"))["entry"]["xattrs"]["attributes"]]
    assert names == [f"security.{i}" for i in range(len(names))] and len(names) > 20


async def test_a_long_list_of_problems_is_cut_with_its_count(call, monkeypatch):
    problems = [f"block {i} is damaged " + "x" * 2000 for i in range(srv.XATTR_PROBLEMS_SHOWN + 5)]
    _entry(monkeypatch, [], problems)
    held = (await call("cdexp_stat", disk="ntfs", volume="0", path="/a"))["entry"]["xattrs"]
    assert held["problems"] == problems[:srv.XATTR_PROBLEMS_SHOWN] and held["problems_total"] == len(problems)
    _entry(monkeypatch, [_attribute("user.a")], problems[:2], note="x" * srv.PAGE_BUDGET)
    held = (await call("cdexp_stat", disk="ntfs", volume="0", path="/a"))["entry"]["xattrs"]
    assert len(held["problems"]) == 2 and "problems_total" not in held


async def test_an_entry_of_another_shape_is_given_as_it_is(call, monkeypatch):
    for held in (None, "x", {"attributes": None, "problems": "x" * 30}):
        async def get(*segments, params=None, held=held):
            return {"path": "/a", "xattrs": json.loads(json.dumps(held)), "ntfs": {"eas": []}, "note": "x" * 2 * srv.PAGE_BUDGET}, {}

        monkeypatch.setattr(srv.client, "get", get)
        assert (await call("cdexp_stat", disk="ntfs", volume="0", path="/a"))["entry"]["xattrs"] == held
