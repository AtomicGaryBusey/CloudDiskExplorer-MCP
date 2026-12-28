"""cdexp bdcf863f: a Btrfs file written without checksums says so in entry_note and in an export's notes. That is no damage."""

from __future__ import annotations

from urllib.parse import unquote

import pytest

import clouddiskexplorer_mcp.server as srv

SAID = ("Btrfs keeps no checksums of this file's contents (it was written with nodatacow or nodatasum, as journals and virtual machines' "
        "disks often are), so damage or a change in them does not show")
DAMAGED = "2 of the sectors read of this file fail their checksum (logical address 0x1000, 0x2000)"


@pytest.mark.parametrize("note, damage", [(SAID, None), (f"{DAMAGED}; {SAID}", DAMAGED)])
async def test_it_is_not_taken_for_damage(monkeypatch, note, damage):
    async def declared(_feature):
        return True

    async def get(*_segments, params=None):
        return {"entry_note": note}, {}

    monkeypatch.setattr(srv, "_declared", declared)
    monkeypatch.setattr(srv.client, "get", get)
    told: dict[str, str] = {}
    await srv._damage_later(told, srv.DAMAGE_READ_AHEAD + 1, "d", "0", {"path": "/j", "ref": 5})
    assert unquote(told.get("X-Cdexp-Damage-Passed", "")) == (damage or "")
    assert srv._damage_passed(told) == ({"damage_passed": True} if damage else {})
    assert srv._row_damage({"notes": note}) == ({"read_past_damage": damage} if damage else {})
