"""cdexp_carve (round r1216; the owner's decision, 2026-12-15: carving offered under the export root): cdexp 521cb983's
carve with 021329f7's output_identity, required. A new private folder under the root, the request in both provenance
logs (the folder's through the held folder), a room check, refusals logged as an export's are."""
from __future__ import annotations

import csv
import io
import json
import os
import re
from pathlib import Path

import pytest
from conftest import ToolFailed
from test_export import export_root  # noqa: F401 - the fixture

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export
from clouddiskexplorer_mcp.client import CdexpApiError

FEATURES = ["carve", "carve-output-identity", srv.CARVE_STAGED_FEATURE]


def _records(log: Path) -> list[dict]:
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


@pytest.fixture(autouse=True)
def _carving_on(monkeypatch):
    monkeypatch.setenv(srv.CARVE_ENV, "1")


def _cdexp(monkeypatch, features=FEATURES, size=1 << 20, volumes=None, post_error=None, answer=None, plan=None,
           source="/images/pc.E01", asked=None):
    posted: list = []
    asked = [] if asked is None else asked

    async def feats():
        return list(features)

    async def get(*segments, params=None, **_kw):
        if segments == ("info",):
            return {"version": "test", "features": list(features)}, {}
        if segments == ("disks",):
            return [{"name": "pc", "description": source}], {}
        if segments == ("disks", "pc"):
            return {"name": "pc", "size": size, "volumes": volumes if volumes is not None else
                    [{"label": "1", "size": size, "fs_type": "ntfs"}]}, {}
        if segments == ("disks", "pc", "carve-plan"):
            asked.append(params)
            if isinstance(plan, Exception):
                raise plan
            return plan, {}
        if segments[0] == "jobs":
            return {"id": 9, "kind": "analysis", "analysis": "carve", "status": "running"}, {}
        raise AssertionError(segments)

    async def post(*segments, body=None):
        posted.append((segments, body))
        if post_error is not None:
            raise post_error
        return answer if answer is not None else {"job": {"id": 9, "kind": "analysis", "analysis": "carve",
                                                          "status": "running"}}

    monkeypatch.setattr(srv, "_features", feats)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    return posted


async def test_carve_makes_a_private_folder_logs_and_sends_the_identity(call, monkeypatch, export_root):  # noqa: F811
    posted = _cdexp(monkeypatch)
    out = await call("cdexp_carve", disk="pc", volume="1", types=["JPG", "pdf"], purpose="pictures in free space",
                     folder="carve-1", free_only=True)
    target = export_root / "carve-1"
    (segments, body), = posted
    assert segments == ("disks", "pc", "volumes", "1", "analysis", "carve")
    st = os.lstat(target)
    assert body == {"out": str(target), "types": "jpg,pdf", "free_only": True,
                    "output_identity": {"device": str(st.st_dev), "inode": str(st.st_ino)}}
    assert out["folder"] == str(target) and out["custody_note"] == srv.CARVE_CUSTODY_NOTE
    folder_log, root_log = target / export.LOG_NAME, export_root / export.PRIVATE / export.LOG_NAME
    request, started = _records(folder_log)
    assert _records(root_log) == [request, started]
    # The Codex review (item 3): the request first, before cdexp was asked; then the job.
    assert request["record"] == "carve_request" and request["purpose"] == "pictures in free space"
    assert request["requested"] == {"disk": "pc", "volume": "1", "types": ["jpg", "pdf"], "free_only": True}
    assert request["folder_held_by_cdexp"] is True and request["custody_note"] == srv.CARVE_CUSTODY_NOTE
    assert started["record"] == "carve" and started["job"] == out["job"]["id"] and started["folder"] == str(target)
    if os.name != "nt":
        assert (st.st_mode & 0o777) == 0o700


async def test_a_whole_disk_goes_to_the_disk_route(call, monkeypatch, export_root):  # noqa: F811
    posted = _cdexp(monkeypatch)
    await call("cdexp_carve", disk="pc", purpose="the whole disk", folder="carve-disk")
    (segments, body), = posted
    assert segments == ("disks", "pc", "analysis", "carve") and "types" not in body and "free_only" not in body


@pytest.mark.parametrize("features, missing", [(["carve"], "carve-output-identity"),
                                               (["carve-output-identity"], "no carve support"), ([], "carve"),
                                               (["carve", "carve-output-identity"], "stable-20261218")])
async def test_refused_without_the_features_before_any_folder(call, monkeypatch, export_root, features,  # noqa: F811
                                                              missing):
    posted = _cdexp(monkeypatch, features=features)
    with pytest.raises(ToolFailed, match=missing):
        await call("cdexp_carve", disk="pc", volume="1", purpose="x carve", folder="nf")
    assert not posted and not (export_root / "nf").exists()


@pytest.mark.parametrize("args, words", [
    ({"types": ["jp g"]}, "types"), ({"types": ["a" * 13]}, "types"),
    ({"free_only": True, "volume": ""}, "free_only"), ({"volume": "7"}, "no volume")])
async def test_bad_requests_are_refused_before_any_folder(call, monkeypatch, export_root, args, words):  # noqa: F811
    posted = _cdexp(monkeypatch)
    with pytest.raises(ToolFailed, match=words):
        await call("cdexp_carve", disk="pc", purpose="refused carve", folder="bad", **{"volume": "1", **args})
    assert not posted and not (export_root / "bad").exists()


@pytest.mark.parametrize("free, starts", [((1 << 30) - 1, False), (1 << 30, True)])
async def test_only_a_full_export_root_is_refused_for_room(call, monkeypatch, export_root, free, starts):  # noqa: F811
    """cdexp's copy of the disk is in its own cache, so a disk larger than the root's free space can be carved."""
    posted = _cdexp(monkeypatch, size=1 << 40)
    monkeypatch.setattr(export, "free_space", lambda _where: free)
    if starts:
        await call("cdexp_carve", disk="pc", volume="1", purpose="large", folder="big")
    else:
        with pytest.raises(ToolFailed, match="do not fit"):
            await call("cdexp_carve", disk="pc", volume="1", purpose="full", folder="big")
    assert bool(posted) is starts and (export_root / "big").exists() is starts


async def test_a_size_not_known_is_refused(call, monkeypatch, export_root):  # noqa: F811
    posted = _cdexp(monkeypatch, volumes=[{"label": "1", "fs_type": "ntfs"}])
    with pytest.raises(ToolFailed, match="size of what would be carved is not known"):
        await call("cdexp_carve", disk="pc", volume="1", purpose="no size", folder="nosize")
    assert not posted


@pytest.mark.parametrize("error, record", [
    (CdexpApiError(409, "output_changed", "naming /secret/path"), "carve_refused"),
    (CdexpApiError(500, "", "server error"), "carve_unconfirmed"),
    (CdexpApiError(0, "timeout", "lost"), "carve_unconfirmed")])
async def test_a_refusal_or_an_unknown_outcome_is_logged(call, monkeypatch, export_root, error, record):  # noqa: F811
    _cdexp(monkeypatch, post_error=error)
    with pytest.raises(ToolFailed) as raised:
        await call("cdexp_carve", disk="pc", volume="1", purpose="refused", folder="r")
    request, entry = _records(export_root / export.PRIVATE / export.LOG_NAME)
    assert request["record"] == "carve_request"  # recorded before the POST
    assert entry["record"] == record and "/secret/path" not in json.dumps(entry)
    assert _records(export_root / "r" / export.LOG_NAME) == [request, entry]  # through the held folder
    if record == "carve_refused":
        assert entry["no_carve_bytes_written"] is True and entry["reason"] == "output_changed"
    else:
        assert entry["carve_may_be_running"] is True and "not known" in str(raised.value)


async def test_an_answer_with_no_job_is_unconfirmed(call, monkeypatch, export_root):  # noqa: F811
    _cdexp(monkeypatch, answer={"nothing": 1})
    with pytest.raises(ToolFailed, match="did not start a carve job"):
        await call("cdexp_carve", disk="pc", volume="1", purpose="no job", folder="nojob")
    request, entry = _records(export_root / export.PRIVATE / export.LOG_NAME)
    assert request["record"] == "carve_request"
    assert entry["record"] == "carve_unconfirmed" and entry["reason"] == "bad_response"


async def test_off_without_an_export_root(call, monkeypatch):
    posted = _cdexp(monkeypatch)
    monkeypatch.delenv("CDEXP_MCP_EXPORT_ROOT", raising=False)
    with pytest.raises(ToolFailed):
        await call("cdexp_carve", disk="pc", volume="1", purpose="no root")
    assert not posted


async def test_a_live_carve_writes_carved_files_and_the_manifest(call, indexed_ntfs, export_root):  # noqa: F811
    # Against a cdexp that declares both features and has PhotoRec (CDEXP_PHOTOREC or the PATH): a real run.
    features = await srv._features() or []
    if not all(f in features for f in FEATURES):
        pytest.skip("this cdexp has no carve with output_identity (521cb983, 021329f7)")
    out = await call("cdexp_carve", disk=indexed_ntfs, volume="0", purpose="a live carve", folder="live",
                     wait_seconds=120)
    job = out["job"]
    if job.get("status") == "error" and "photorec" in str(job.get("message", "")).lower():
        pytest.skip("PhotoRec is not installed where cdexp looks for it")
    assert job["status"] == "done", job
    target = export_root / "live"
    assert (target / "cdexp-manifest.csv").exists()
    # custody_note: PhotoRec never writes here, so nothing of its own is left, and no file without a row in the manifest
    listed = {row["output"] for row in csv.DictReader(io.StringIO((target / "cdexp-manifest.csv").read_text()))}
    kept = {p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file()}
    assert kept == listed | {"cdexp-manifest.csv", export.LOG_NAME}
    request, record, end = _records(target / export.LOG_NAME)
    assert request["record"] == "carve_request" and record["record"] == "carve" and record["job"] == job["id"]
    assert (end["record"], end["job"], end["status"], end["carved_files"]) == ("end", job["id"], "done", job["result"]["rows"])
    assert _records(export_root / export.PRIVATE / export.LOG_NAME)[-1] == end


@pytest.mark.parametrize("value", [None, "", "0", "true", "yes"])
async def test_off_unless_the_examiner_sets_it(call, monkeypatch, export_root, value):  # noqa: F811
    posted = _cdexp(monkeypatch)
    if value is None:
        monkeypatch.delenv(srv.CARVE_ENV, raising=False)
    else:
        monkeypatch.setenv(srv.CARVE_ENV, value)
    with pytest.raises(ToolFailed, match="carving is off"):
        await call("cdexp_carve", disk="pc", volume="1", purpose="off", folder="off")
    assert not posted and not (export_root / "off").exists()


async def test_a_request_that_cannot_be_recorded_is_not_sent(call, monkeypatch, export_root):  # noqa: F811
    posted = _cdexp(monkeypatch)

    def failing(_logs, _records):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(export, "append", failing)
    with pytest.raises(ToolFailed, match="the carve request was not sent"):
        await call("cdexp_carve", disk="pc", volume="1", purpose="log full", folder="full")
    assert not posted


# -- 2026-12-31: cdexp's carve-plan, asked before any folder is made ------------------------------------------------------

GIB = 1 << 30
PLAN = {"photorec": "7.2", "problem": None, "size": 9 * GIB, "copied": 9 * GIB, "needed": 10 * GIB, "free": 50 * GIB, "types": ["jpg"]}
PLANNED = [*FEATURES, srv.CARVE_PLAN_FEATURE]
REMOTE = "https://acct.blob.core.windows.net/c/pc.vhd"
ASK = {"disk": "pc", "volume": "1", "purpose": "pictures", "folder": "planned"}


@pytest.mark.parametrize("change, words", [
    ({"problem": "PhotoRec is not installed"}, "PhotoRec is not installed"), ({"free": None}, "could not be read"),
    ({"free": 10 * GIB - 1}, f"needs {10 * GIB} bytes, and {10 * GIB - 1} are free"), ({"free": str(5 * GIB)}, f"{5 * GIB} are free")])
async def test_a_carve_that_cannot_run_is_refused_before_any_folder(call, monkeypatch, export_root, change, words):  # noqa: F811
    posted = _cdexp(monkeypatch, features=PLANNED, plan={**PLAN, **change})
    with pytest.raises(ToolFailed, match=words):
        await call("cdexp_carve", **ASK)
    assert not posted and not (export_root / "planned").exists()


@pytest.mark.parametrize("volume, sent", [("1", {"volume": "1"}), ("", None)])
async def test_a_local_disks_copy_is_told_and_asks_nothing(call, monkeypatch, export_root, volume, sent):  # noqa: F811
    asked: list = []
    posted = _cdexp(monkeypatch, features=PLANNED, plan={**PLAN, "free": 10 * GIB}, asked=asked)
    out = await call("cdexp_carve", **{**ASK, "volume": volume})
    assert posted and asked == [sent]
    assert out["copied_first_bytes"] == 9 * GIB and out["copied_first_note"] == srv.CARVE_COPY_NOTE


@pytest.mark.parametrize("plan", [{**PLAN, "copied": 0, "needed": GIB}, None, [], {}, {"copied": 5}, {"copied": True, "needed": GIB},
                                  CdexpApiError(500, "x", "y")])
async def test_nothing_is_told_where_nothing_is_copied_or_said(call, monkeypatch, export_root, plan):  # noqa: F811
    posted = _cdexp(monkeypatch, features=PLANNED, plan=plan, source=REMOTE)
    out = await call("cdexp_carve", **ASK)
    assert posted and "copied_first_bytes" not in out and "copied_first_note" not in out


async def test_an_older_cdexp_is_not_asked(call, monkeypatch, export_root):  # noqa: F811
    asked: list = []
    posted = _cdexp(monkeypatch, plan=PLAN, source=REMOTE, asked=asked)
    await call("cdexp_carve", **ASK)
    assert posted and not asked


@pytest.mark.parametrize("copied, refused", [(srv.SEARCH_COST_LARGE, False), (srv.SEARCH_COST_LARGE + 1, True)])
async def test_a_large_copy_of_a_remote_disk_is_confirmed_first(call, monkeypatch, export_root, copied, refused):  # noqa: F811
    posted = _cdexp(monkeypatch, features=PLANNED, plan={**PLAN, "copied": copied}, source=REMOTE)
    if not refused:
        assert (await call("cdexp_carve", **ASK))["copied_first_bytes"] == copied
        return
    with pytest.raises(ToolFailed, match=f"{copied} bytes .4.0 GiB.*about 29 minutes") as first:
        await call("cdexp_carve", **ASK)
    assert not posted and not (export_root / "planned").exists()
    token = re.search(r"cost-[0-9a-f]{12}", str(first.value))[0]
    for other in ({"confirm_cost": True}, {"confirm_cost": token, "volume": ""}, {"confirm_cost": token, "types": ["pdf"]},
                  {"confirm_cost": token, "free_only": True}):
        with pytest.raises(ToolFailed, match="confirm_cost"):
            await call("cdexp_carve", **{**ASK, **other})
    assert not posted
    assert (await call("cdexp_carve", **ASK, confirm_cost=token))["copied_first_bytes"] == copied and posted


async def test_the_pace_measured_on_the_disk_is_used(call, monkeypatch, export_root):  # noqa: F811
    _cdexp(monkeypatch, features=PLANNED, plan=PLAN, source=REMOTE)
    monkeypatch.setattr(srv, "_pace", lambda disk, volume: 50e6 if (disk, volume) == ("pc", "1") else None)
    with pytest.raises(ToolFailed, match="50.00 MB/s, the pace measured.*about 3 minutes.*") as told:
        await call("cdexp_carve", **ASK, free_only=True)
    assert "a copy of up to " in str(told.value)
