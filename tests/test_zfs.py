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


# -- kind zfs-history (cdexp 5ea7638e, feature zfs-history) ---------------------------------------------------------------

async def test_zfs_history_runs_where_declared_and_takes_no_options(call, monkeypatch):
    from test_round26 import _features, _post
    posted = _post(monkeypatch)
    _features(monkeypatch, ["zfs-history"])
    await call("cdexp_run_analysis", disk="pool", volume="0:zfs274", kind="zfs-history")
    assert posted[-1][0][-1] == "zfs-history"
    with pytest.raises(Exception, match="does not take"):
        await call("cdexp_run_analysis", disk="pool", volume="0:zfs274", kind="zfs-history", options={"path": "/"})
    _features(monkeypatch, [])
    with pytest.raises(Exception, match="zfs-history"):
        await call("cdexp_run_analysis", disk="pool", volume="0:zfs274", kind="zfs-history")


def test_zfs_history_has_help_and_formats():
    assert srv.ANALYSIS_HELP["zfs-history"].startswith("zfs-history (a ZFS dataset's volume, cdexp 5ea7638e+")
    assert srv.RESULT_FORMATS["zfs-history"] == ["csv", "json"] and srv.ANALYSIS_OPTIONS["zfs-history"] == frozenset()
    assert srv.NEWER_KINDS["zfs-history"] == "5ea7638e"


@pytest.mark.parametrize("declared", [True, False])
async def test_zfs_triage_suggests_zfs_history_where_declared(call, monkeypatch, declared):
    from test_round33 import _features

    async def get(*segments, params=None):
        if segments == ("disks", "pool"):
            return {"volumes": [{"label": "0:zfs274", "size": 1 << 20, "fs_type": "zfs"}]}, {}
        if segments[-1] == "find":
            return [{"path": "/a", "kind": "file", "name": "a"}] * 3, {}
        return [], {}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_server_filters", {})
    _features(monkeypatch, ["find-filters", *(["zfs-history"] if declared else [])])
    out = await call("cdexp_triage", disk="pool", volume="0:zfs274")
    assert (srv.TRIAGE_ZFS_HISTORY in out["suggested_analyses"]) == declared


# -- the owner's backlog pick (2026-12-11): a Linux root on ZFS gets the Linux checks, by what the volume holds -----------

async def test_an_etc_doubt_is_given_on_zfs_as_on_ext(monkeypatch):
    for fs_type, expected in (("zfs", True), ("ext4", True), ("fat", False)):
        _fs(monkeypatch, fs_type)
        monkeypatch.setattr(srv, "_prefetch_stopped", {("d", "0"): None})
        assert bool(await srv._etc_doubt("d", "0")) is expected, fs_type


async def test_the_packages_check_reads_a_zfs_root(monkeypatch):
    _fs(monkeypatch, "zfs")
    monkeypatch.setattr(srv, "_has_cache", {})

    async def get(*segments, params=None):
        if segments[-1] == "entry" and params == {"path": "/var/lib/dpkg/status"}:
            return {"path": "/var/lib/dpkg/status", "kind": "file", "deleted": False}, {}
        from clouddiskexplorer_mcp.client import CdexpApiError
        raise CdexpApiError(404, "not_found", "no such path")
    monkeypatch.setattr(srv.client, "get", get)
    async def generation():
        return 1
    monkeypatch.setattr(srv.client, "generation", generation)
    assert await srv._volume_check("d", "0:zfs274", "linux-packages") is True


@pytest.mark.parametrize(("packages", "noted"), [(True, True), (False, False), (None, False)])
async def test_system_names_the_linux_tools_on_zfs_only_with_a_package_database(call, monkeypatch, packages, noted):
    _fs(monkeypatch, "zfs")

    async def check(disk, volume, need):
        assert need == "linux-packages"
        return packages
    monkeypatch.setattr(srv, "_volume_check", check)

    async def findings(*args, **kwargs):
        return {"_untrusted": srv.UNTRUSTED, "found": []}
    monkeypatch.setattr(srv, "_windows_findings", findings)
    out = await call("cdexp_system", disk="pool", volume="0:zfs274")
    assert ("linux_note" in out) is noted


def test_the_help_names_the_dataset_id_and_the_json_detail():
    help_text = srv.ANALYSIS_HELP["zfs-history"]
    assert "dataset_id" in help_text and "detail.KEY" in help_text and "dda88887" in help_text
    assert srv._cell({"detail": '{"name": "tank/a"}'}, "detail.name") == "tank/a"
