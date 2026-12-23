"""The Windows swap dry runs (2026-12-04): once the checked export folder was renamed, cdexp re-created it by path and
wrote into a tree the server never checked; the follower said only provenance_error. Now the folder's identity is
taken when it is made and checked, and a change while cdexp writes ends the export as custody_unproven."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from conftest import ToolFailed
from test_export import _finished, export_root  # noqa: F401  (the fixture)

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export

sys.path.insert(0, str(Path(__file__).parent / "manual"))
import swap_step0  # noqa: E402  (make_writable and the refusal's words, per platform)


def test_a_folder_identity_is_its_device_and_inode_and_none_for_a_file_or_nothing(tmp_path):
    (tmp_path / "d").mkdir()
    (tmp_path / "f").write_text("x")
    st = os.lstat(tmp_path / "d")
    assert srv._folder_identity(tmp_path / "d") == (st.st_dev, st.st_ino)
    assert srv._folder_identity(tmp_path / "f") is None and srv._folder_identity(tmp_path / "gone") is None
    if hasattr(os, "symlink"):
        try:
            os.symlink(tmp_path / "d", tmp_path / "link")
        except OSError:
            return
        assert srv._folder_identity(tmp_path / "link") is None  # a link is never followed


async def test_a_folder_gone_before_cdexp_is_asked_is_refused(call, indexed_ntfs, export_root, monkeypatch):
    real = srv._new_folder

    def made_then_removed(base, folder, *args, **kwargs):
        made = real(base, folder, *args, **kwargs)
        __import__("shutil").rmtree(made)
        return made

    monkeypatch.setattr(srv, "_new_folder", made_then_removed)
    with pytest.raises(ToolFailed, match="no longer the one this server made"):
        await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"], purpose="the swap identity test",
                   folder="gone")
    assert not (export_root / "gone").exists()


async def test_a_folder_swapped_while_cdexp_writes_ends_as_custody_unproven(call, indexed_ntfs, export_root,
                                                                              monkeypatch):
    _older_cdexp(monkeypatch)  # one that writes by path: the follower's check is what catches the swap
    real_post = srv.client.post

    async def post_then_swap(*parts, **kwargs):
        # The swap just before cdexp is asked to write, as in the dry runs: after the identity was taken. (After the
        # POST, Windows refuses to rename a folder cdexp already has files open in: RTX, 2026-12-04.)
        if parts[-1] == "export":
            folder = export_root / "swapped"
            os.rename(folder, export_root / "swapped.moved")  # the owner's own rights: the dry runs' stand-in
            folder.mkdir(mode=0o700)
        return await real_post(*parts, **kwargs)

    monkeypatch.setattr(srv.client, "post", post_then_swap)
    out = await _finished(call, await call("cdexp_export", disk=indexed_ntfs, volume="0",
                                           paths=["/big/renamed-201.txt"], purpose="the swap identity test", folder="swapped",
                                           wait_seconds=30))
    for _ in range(30):
        if out["export"].get("status") not in (None, "running"):
            break
        out = await call("cdexp_job_status", job_id=out["id"] if "id" in out else out["job"]["id"], wait_seconds=10)
    assert out["export"]["status"] == "custody_unproven", out["export"]
    assert "no longer the one this server made" in out["export"]["message"]
    root_log = [json.loads(line) for line in (export_root / export.PRIVATE / export.LOG_NAME).read_text().splitlines()]
    assert root_log[-1]["record"] == "end" and root_log[-1]["status"] == "custody_unproven"
    header = next(r for r in root_log if r["record"] == "export" and r["folder"].endswith("swapped"))
    assert header["folder_held_by_cdexp"] is False  # an older cdexp: written by path


async def test_a_swap_that_breaks_the_follower_is_custody_unproven_not_a_provenance_error(call, indexed_ntfs,
                                                                                         export_root, monkeypatch):
    _older_cdexp(monkeypatch)
    # As in the dry runs: the swap made the follower's append fail; the end must name the swap, not the append.
    real_post, real_append = srv.client.post, export.append
    swapped = []

    async def post_then_swap(*parts, **kwargs):
        if parts[-1] == "export":  # before the POST, as above
            os.rename(export_root / "broke", export_root / "broke.moved")
            (export_root / "broke").mkdir(mode=0o700)
            swapped.append(True)
        return await real_post(*parts, **kwargs)

    def append(logs, records):
        if swapped and records and records[0].get("record") != "end":
            raise export.AppendError("the folder's log is gone, as in the dry runs")
        return real_append(logs, records)

    monkeypatch.setattr(srv.client, "post", post_then_swap)
    monkeypatch.setattr(export, "append", append)
    out = await _finished(call, await call("cdexp_export", disk=indexed_ntfs, volume="0",
                                           paths=["/big/renamed-201.txt"], purpose="the swap identity test",
                                           folder="broke", wait_seconds=30))
    assert out["export"]["status"] == "custody_unproven", out["export"]


def _older_cdexp(monkeypatch):
    real = srv._features

    async def without():
        return [f for f in (await real() or []) if f != srv.OUTPUT_IDENTITY_FEATURE]

    monkeypatch.setattr(srv, "_features", without)


async def test_where_cdexp_holds_the_folder_a_swap_is_refused_before_any_byte(call, indexed_ntfs, export_root,
                                                                              monkeypatch):
    # cdexp 7464b4bc (export-output-identity): the identity is sent, and cdexp refuses a folder that is not it.
    if srv.OUTPUT_IDENTITY_FEATURE not in (await srv._features() or []):
        pytest.skip("cdexp here does not declare export-output-identity")
    real_post, sent = srv.client.post, []

    async def swap_then_post(*parts, **kwargs):
        if parts[-1] == "export":
            sent.append(kwargs["body"].get("output_identity"))
            os.rename(export_root / "held", export_root / "held.moved")
            (export_root / "held").mkdir(mode=0o700)
        return await real_post(*parts, **kwargs)

    monkeypatch.setattr(srv.client, "post", swap_then_post)
    with pytest.raises(ToolFailed, match="cdexp refused to write into it, and nothing was written"):
        await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                   purpose="the swap identity test", folder="held")
    st = os.lstat(export_root / "held.moved")
    assert sent == [{"device": str(st.st_dev), "inode": str(st.st_ino)}]
    assert list((export_root / "held").iterdir()) == []  # the decoy: nothing written


async def test_where_cdexp_holds_the_folder_the_header_says_so(call, indexed_ntfs, export_root):
    if srv.OUTPUT_IDENTITY_FEATURE not in (await srv._features() or []):
        pytest.skip("cdexp here does not declare export-output-identity")
    out = await _finished(call, await call("cdexp_export", disk=indexed_ntfs, volume="0",
                                           paths=["/big/renamed-201.txt"], purpose="the swap identity test",
                                           folder="plain", wait_seconds=30))
    assert out["export"]["status"] == "done", out["export"]
    header = json.loads((export_root / "plain" / export.LOG_NAME).read_text().splitlines()[0])
    assert header["record"] == "export" and header["folder_held_by_cdexp"] is True


def test_a_held_folders_relative_output_is_read_inside_the_export_folder(tmp_path):
    # cdexp 5c725349: with output_identity a manifest row's output is relative to the held folder.
    target = tmp_path / "case1"
    row = {"output": "big/renamed-201.txt", "path": "/big/renamed-201.txt"}
    assert srv._absolute_output(row, target)["output"] == str(target / "big" / "renamed-201.txt")
    absolute = {"output": str(tmp_path / "elsewhere.txt")}
    assert srv._absolute_output(absolute, target) is absolute  # an older cdexp's absolute output, kept
    assert srv._absolute_output({"output": ""}, target) == {"output": ""}
    escaping = srv._absolute_output({"output": "../outside.txt", "size": "1"}, target)
    assert srv.export.verify(escaping, target)["verified"] is False  # still read only inside the folder


@pytest.mark.parametrize("tool", ["cdexp_export", "cdexp_export_range"])
async def test_a_writable_parent_is_refused_before_anything_is_made(call, indexed_ntfs, export_root, tool):
    # ZGX's step 0 (2026-12-05): a private root holding a group- and other-writable child named as the export's parent
    # was refused only after the root's log folder, the export's folder and its log were made inside it.
    (export_root / "case").mkdir()
    swap_step0.make_writable(export_root / "case")  # POSIX 0777; Windows Everyone Modify
    before = sorted(str(p.relative_to(export_root)) for p in export_root.rglob("*"))
    args = {"disk": indexed_ntfs, "volume": "0", "purpose": "the step 0 test", "folder": "case/b"}
    args |= {"paths": ["/big/renamed-201.txt"]} if tool == "cdexp_export" else {"offset": "0", "length": 16}
    with pytest.raises(ToolFailed, match=swap_step0.REASON):
        await call(tool, **args)
    assert sorted(str(p.relative_to(export_root)) for p in export_root.rglob("*")) == before == ["case"]
