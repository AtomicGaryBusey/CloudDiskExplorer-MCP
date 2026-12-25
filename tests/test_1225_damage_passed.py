"""cdexp 9c84d85d (damage-passed): a file whose own record on the volume is damaged says so beside its bytes, hash, type and
matches, not in cdexp_stat alone."""

from __future__ import annotations

from urllib.parse import quote

import pytest
from test_r1221 import RECOVERY_READS, _recovering

import clouddiskexplorer_mcp.server as srv

HAS = ("deleted-clusters-in-use", srv.SECOND_FAT_FEATURE, srv.NEVER_READ_FEATURE, srv.DATA_ERRORS_FEATURE, srv.DAMAGE_PASSED_FEATURE)
HEADER = {"X-Cdexp-Damage-Passed": quote("its MFT record 41 is damaged from byte 512 on: what was read of it", safe=" (),:'")}


@pytest.mark.parametrize("told, said", [(HEADER, True), ({"x-cdexp-damage-passed": ""}, True), ({}, False)])
def test_the_header_is_never_dropped(told, said):
    assert srv._damage_passed(told) == ({"damage_passed": True} if said else {})


@pytest.mark.parametrize("tool, args", RECOVERY_READS)
async def test_the_bytes_the_hash_and_the_type_say_it(call, monkeypatch, tool, args):
    _recovering(monkeypatch, HEADER, features=HAS)
    out = await call(tool, disk="pc", volume="1", **args)
    assert out["damage_passed_note"] == srv.DAMAGE_PASSED_NOTE and "MFT record 41" not in str(out)
    assert [i["damage_passed"] for i in out.get("items", [out])] == [True] * len(args.get("paths") or args.get("items") or [1])
    _recovering(monkeypatch, {}, features=HAS)
    assert "damage_passed" not in str(await call(tool, disk="pc", volume="1", **args))


async def test_a_search_says_it(call, monkeypatch):
    ask = {"disk": "pc", "volume": "1", "path": "/a"}
    for pattern in ("ell", "zzz"):  # the damage can be why there is no match
        _recovering(monkeypatch, HEADER, features=HAS)
        out = await call("cdexp_search_file", **ask, pattern=pattern)
        assert out["damage_passed"] is True and out["damage_passed_note"] == srv.DAMAGE_PASSED_NOTE
    _recovering(monkeypatch, {}, features=HAS)
    assert "damage_passed" not in str(await call("cdexp_search_file", **ask, pattern="ell"))


async def test_a_file_among_those_searched_says_it(call, monkeypatch):
    async def found(*_a, **_k):
        return ([{"path": "/live", "ref": 1, "size": 5, "deleted": False, "kind": "file"}], False, True)

    for headers in (HEADER, {}):
        _recovering(monkeypatch, headers, features=HAS)
        monkeypatch.setattr(srv, "_select", found)
        out = await call("cdexp_search_files", disk="pc", volume="1", pattern="ell", name="*")
        assert out["files"][0].get("damage_passed") == (True if headers else None)
        assert (srv.DAMAGE_PASSED_NOTE in out.get("notes", [])) is bool(headers)


@pytest.mark.parametrize("has", [True, False])
async def test_the_room_kept_for_a_file_holds_its_mark_and_the_note(monkeypatch, has):
    _recovering(monkeypatch, HEADER, features=HAS if has else HAS[:-1])
    kept = []
    real = srv._size
    monkeypatch.setattr(srv, "_size", lambda value: kept.append(value) or real(value))
    await srv.cdexp_hash_files("pc", "1", ["/a", "/b"])
    page = next(v for v in kept if isinstance(v, dict) and v.get("note") == "x" * 200)
    assert page["items"][-1].get("damage_passed") == (True if has else None)
    assert page.get("damage_passed_note") == (srv.DAMAGE_PASSED_NOTE if has else None)
