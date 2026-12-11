"""cdexp dde9096a (feature zfs): a ZFS pool's datasets and snapshots are volumes of fs_type "zfs". Live entries only
(no deleted entries yet), no runs (blocks compressed and checksummed), blocks shared by clones and snapshots, and names
told apart by case by default."""
from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv


def _declares(monkeypatch, *features):
    async def declared(feature):
        return feature in features
    monkeypatch.setattr(srv, "_declared", declared)


def _fs(monkeypatch, fs_type):
    async def fs(_disk, _volume):
        return fs_type
    monkeypatch.setattr(srv, "_fs_type", fs)


def test_zfs_lists_live_entries_only_and_its_blocks_can_be_shared():
    assert "zfs" in srv.NO_DELETED_FS and "ZFS" in srv.NO_DELETED_NOTE
    assert "zfs" in srv.SHARED_EXTENT_FS


async def test_zfs_places_no_file_whatever_apfs_extents_says(monkeypatch):
    _declares(monkeypatch, srv.APFS_EXTENTS_FEATURE)
    assert await srv._no_file_places("zfs") is True
    assert await srv._no_file_places("apfs") is False
    assert await srv._no_file_places("ntfs") is False
    _declares(monkeypatch)
    assert await srv._no_file_places("zfs") is True and await srv._no_file_places("apfs") is True


async def test_a_zfs_maps_live_counts_say_nothing_but_get_no_apfs_note(monkeypatch):
    _declares(monkeypatch)
    _fs(monkeypatch, "zfs")
    summary = {"live_bytes": 0}
    assert await srv._live_unplaced("d", "0:zfs274", summary) is True
    assert await srv._live_unplaced_note("d", "0:zfs274", summary) == {}
    _fs(monkeypatch, "apfs")
    assert await srv._live_unplaced_note("d", "1", summary) == {"live_note": srv.NONZERO_LIVE_UNPLACED_NOTE}


@pytest.mark.parametrize(("fs_type", "sensitive"), [("zfs", True), ("ext4", True), ("ntfs", False), (None, False)])
async def test_zfs_names_are_compared_as_written(monkeypatch, fs_type, sensitive):
    _fs(monkeypatch, fs_type)
    assert await srv._case_sensitive("d", "0:zfs274") is sensitive


# -- cdexp 0f0cb642 (zfs-txg): an empty deleted "only" find on ZFS points at earlier pool states ------------------------

@pytest.mark.parametrize(("features", "zfs_note"), [(["zfs-txg", "find-filters"], True), (["find-filters"], False)])
async def test_find_deleted_only_on_zfs_points_at_earlier_pool_states(call, indexed_ntfs, monkeypatch, features,
                                                                      zfs_note):
    from test_items8586 import _features
    _fs(monkeypatch, "zfs")
    _features(monkeypatch, features)
    out = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="no-such-name*", deleted="only")
    assert out["deleted_note"] == (srv.NO_DELETED_ZFS_NOTE if zfs_note else srv.NO_DELETED_NOTE)
    assert "@txg" in srv.NO_DELETED_ZFS_NOTE and srv.NO_DELETED_ZFS_NOTE.startswith(srv.NO_DELETED_NOTE)


async def test_the_txg_pointer_is_zfs_only(call, indexed_ntfs, monkeypatch):
    from test_items8586 import _features
    _fs(monkeypatch, "apfs")
    _features(monkeypatch, ["zfs-txg", "find-filters"])
    out = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="no-such-name*", deleted="only")
    assert out["deleted_note"] == srv.NO_DELETED_NOTE
