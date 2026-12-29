"""cdexp baf7121e (check-volume-btrfs): check-volume on Btrfs, its integrity option, its cost, its help and its offer."""

from __future__ import annotations

import json
import lzma
import subprocess
from pathlib import Path

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed, cost_token
from test_nonzero1112 import GIB, LOCAL, REMOTE, _cdexp

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError

KIND, FEATURE = "check-volume", srv.CHECK_VOLUME_BTRFS_FEATURE
ALL = {"integrity": True}


def _volume(size=8 * GIB, fs_type="btrfs"):
    return [{"label": "1", "offset": 1 << 20, "size": size, "fs_type": fs_type}]


async def test_it_is_refused_without_its_feature_and_with_ram_slack(call, monkeypatch):
    _, posts = _cdexp(monkeypatch, LOCAL, volumes=_volume())
    with pytest.raises(ToolFailed, match=f"{FEATURE}.*baf7121e|baf7121e.*{FEATURE}"):
        await call("cdexp_run_analysis", disk="pc", volume="1", kind=KIND)
    _, posts = _cdexp(monkeypatch, LOCAL, volumes=_volume(), features=(FEATURE,))
    with pytest.raises(ToolFailed, match="on Btrfs takes integrity alone"):
        await call("cdexp_run_analysis", disk="pc", volume="1", kind=KIND, options={"ram_slack": True})
    assert not posts
    await call("cdexp_run_analysis", disk="pc", volume="1", kind=KIND, options={"ram_slack": False, **ALL})
    assert [body for _, body in posts] == [ALL]


async def test_all_data_of_a_large_volume_over_a_network_is_refused_until_confirmed(call, monkeypatch):
    _, posts = _cdexp(monkeypatch, REMOTE, volumes=_volume(), features=(FEATURE,))
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="pc", volume="1", kind=KIND, options=ALL)
    said = str(refused.value)
    assert srv.BTRFS_CHECK_REFUSED.format(left=8 * GIB, gib=8.0, when="57 minutes",
                                          pace="at 2.50 MB/s, a typical pace over a network") in said and not posts
    await call("cdexp_run_analysis", disk="pc", volume="1", kind=KIND, options=ALL, confirm_cost=cost_token(said))
    await call("cdexp_run_analysis", disk="pc", volume="1", kind=KIND)  # the tree blocks alone
    assert [body for _, body in posts] == [ALL, {}]


@pytest.mark.parametrize("description, volumes", [(LOCAL, _volume(64 * GIB)), (REMOTE, _volume(srv.COST_LARGE)),
                                                  (REMOTE, _volume(fs_type="ntfs"))])
async def test_what_is_not_refused(monkeypatch, description, volumes):
    _cdexp(monkeypatch, description, volumes=volumes, features=(FEATURE,))
    assert await srv._too_costly("pc", "1", KIND, ALL) is None


async def test_refs_is_refused_in_its_own_words(call, monkeypatch):
    """ReFS reads each file kept with checksums, clusters that files share once for each: the volume's size is no bound there."""
    _, posts = _cdexp(monkeypatch, REMOTE, volumes=_volume(fs_type="refs"))
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="pc", volume="1", kind=KIND, options=ALL)
    said = str(refused.value)
    assert srv.REFS_CHECK_REFUSED.format(left=8 * GIB, gib=8.0, when="57 minutes",
                                         pace="at 2.50 MB/s, a typical pace over a network") in said and not posts
    assert "at most" not in srv.REFS_CHECK_REFUSED and "or more where files share clusters" in said
    assert "its coverage says how many bytes have a checksum, where this cdexp counts them" in said  # not every one does, on ReFS
    await call("cdexp_run_analysis", disk="pc", volume="1", kind=KIND, options=ALL, confirm_cost=cost_token(said))
    await call("cdexp_run_analysis", disk="pc", volume="1", kind=KIND)  # the structures alone
    assert [body for _, body in posts] == [ALL, {}]
    for description, size in ((LOCAL, 64 * GIB), (REMOTE, srv.COST_LARGE)):
        _cdexp(monkeypatch, description, volumes=_volume(size, "refs"))
        assert await srv._too_costly("pc", "1", KIND, ALL) is None


@pytest.mark.parametrize("fs_type, slow_words", [("btrfs", srv.BTRFS_CHECK_SIZE_SLOW), ("refs", srv.REFS_CHECK_SIZE_SLOW)])
async def test_a_size_not_known_is_refused_in_its_own_words(monkeypatch, fs_type, slow_words):
    async def waits(_disk):
        return waiting

    async def slow(*_args):
        raise srv.PreStreamTimeout("slow")

    async def known(*_args):
        return fs_type

    _cdexp(monkeypatch, REMOTE, volumes=[], features=(FEATURE,), bytes_size=CdexpApiError(404, "no_volume", "none"))
    monkeypatch.setattr(srv, "_source_waits", waits)
    monkeypatch.setattr(srv, "_fs_type", known)
    waiting = True
    assert await srv._too_costly("pc", "at:4096", KIND, ALL) == srv.COST_WAITING[KIND]
    waiting = False
    monkeypatch.setattr(srv, "_range_size", slow)
    assert await srv._too_costly("pc", "at:4096", KIND, ALL) == slow_words.format(seconds=srv.RANGE_SIZE_ESTIMATE_SECONDS)


async def test_the_help_and_the_readme(call):
    told = await call("cdexp_analysis_help", kind=KIND)
    assert "a volume over 4 GiB is refused until confirmed; Btrfs: in more" in json.dumps({k: v for k, v in told.items() if k != "more"})
    more = told["more"]
    for words in ("cdexp baf7121e+", "refused until confirmed", "superblock", "tree-block", "pointer", "data (", "unread", "limit",
                  "not \"sound\"", "files without checksums", "does not show that nothing was edited"):
        assert words in more, words
    assert FEATURE in (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("damaged", [False, True])
async def test_a_volume_that_linux_wrote_and_one_with_changed_bytes(call, cdexp_env, tmp_path, damaged):
    if FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp has no check-volume-btrfs")
    raw = bytearray(lzma.open(CDEXP_SRC / "tests" / "fixtures" / "btrfs-check.img.xz").read())
    if damaged:
        raw[(1 << 26) + 300] ^= 1  # the superblock's second copy
        raw[raw.index(b"1\n2\n3\n4\n5\n6\n7\n8\n9\n10\n") + 5] ^= 1  # a file's first sector
    (tmp_path / "b.img").write_bytes(raw)
    on = {"disk": f"btrfs-check-{damaged}", "volume": "0"}
    subprocess.run([str(CDEXP), "add", on["disk"], str(tmp_path / "b.img")], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", **on, wait_seconds=120)
    for options, found in (({}, ["superblock"]), (ALL, ["superblock", "data"])):
        job = (await call("cdexp_run_analysis", kind=KIND, **on, options=options, wait_seconds=120))["job"]
        assert job["status"] == "done", job
        page = await call("cdexp_job_results", job_id=job["id"])
        assert [r["check"] for r in page["rows"]] == (found if damaged else [])
        assert (srv.CLI_WORDS["not checked (--integrity)"] in page.get("notes_here", [])) == (not options), page
        assert "files without checksums" in json.dumps(page)
    if damaged:
        row = page["rows"][1]
        assert (await call("cdexp_stat", **on, path=row["path"], ref=row["ref"]))["entry"]["path"] == row["path"]
    lines = (await call("cdexp_triage", **on))["suggested_analyses"]
    assert dict(srv.TRIAGE_PARITY["btrfs"])[FEATURE] in lines
