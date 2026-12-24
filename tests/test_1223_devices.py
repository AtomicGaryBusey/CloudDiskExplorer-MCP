"""cdexp's batch of 2026-12-23 (29c45212 to a0f3432f): USB devices tied to their mounts, what a user opened, browsers."""
from __future__ import annotations

import asyncio
import json
import subprocess
import tarfile

import pytest

import clouddiskexplorer_mcp.server as srv
from conftest import CDEXP, CDEXP_PYTHON, CDEXP_SRC, FIXTURES
from test_r1216 import NEW, _runs, _usb
from test_round26 import _job
from test_tools import ToolFailed

FILEZILLA = "Users/x/AppData/Roaming/FileZilla"
TOR = "Users/x/Desktop/Tor Browser/Browser/TorBrowser/Data/Browser/profile.default"
# Built by cdexp's own test helpers, with its Python: this project never imports cdexp.
MAKE = """
import pathlib, sqlite3, struct, sys
sys.path[:0] = [sys.argv[2], sys.argv[2] + "/.."]
import hivewriter as hw, test_browsers as tb, test_explorermru as te, test_filezilla as tf
top = pathlib.Path(sys.argv[1])
def put(path, data=b""):
    where = top / path
    where.parent.mkdir(parents=True, exist_ok=True)
    where.write_bytes(data)
    return where
put("Users/x/NTUSER.DAT", te._docs_hive(te.LISTS))
put("FILEZILLA/filezilla.xml", tf.SETTINGS)
put("FILEZILLA/queue.sqlite3", tf._queue(top, "plans.zip").read_bytes())
(top / "q.sqlite3").unlink()
put("TOR/prefs.js")
tb.make_firefox(put("TOR/places.sqlite"))
chrome = put("Users/x/AppData/Local/Google/Chrome/User Data/Default/History")
chrome.unlink()
tb.make_chrome(chrome)
con = sqlite3.connect(chrome)
con.execute("INSERT INTO urls VALUES (9,'https://ad.doubleclick.net/x','',1,0,?,0)", (tb.WEBKIT,))
con.execute("INSERT INTO visits (id,url,visit_time,from_visit,transition) VALUES (9,9,?,0,1)", (tb.WEBKIT,))
con.commit(); con.close()
system = hw.Key("SYSTEM")
system.key("Select").value("Current", hw.REG_DWORD, 1)
stor = system.key("ControlSet001").key("Enum").key("USBSTOR")
for model in ("A", "B"):
    stor.key(f"Disk&Ven_V&Prod_{model}&Rev_1").key("SAME123&0")
device = "_??_USBSTOR#Disk&Ven_V&Prod_%s&Rev_1#SAME123&0#{53f56307-b6bf-11d0-94f2-00a0c91efb8b}"
mounted = system.key("MountedDevices")
mounted.value("\\\\DosDevices\\\\E:", hw.REG_BINARY, (device % "B").encode("utf-16-le"))
mounted.value("\\\\DosDevices\\\\F:", hw.REG_BINARY, (device % "C").encode("utf-16-le"))
put("Windows/System32/config/SYSTEM", hw.hive(system))
""".replace("FILEZILLA", FILEZILLA).replace("TOR/", TOR + "/")


@pytest.fixture(scope="module")
def disk(cdexp_env, tmp_path_factory) -> str:
    if '"explorer-used-estimate"' not in (CDEXP_SRC / "cdexp" / "gui" / "server.py").read_text(encoding="utf-8"):
        pytest.skip("this cdexp is from before 3093ff64")  # its test helpers too
    work = tmp_path_factory.mktemp("devices")
    (work / "tree").mkdir()
    subprocess.run([str(CDEXP_PYTHON), "-I", "-c", MAKE, str(work / "tree"), str(FIXTURES.parent)], check=True,
                   capture_output=True)
    with tarfile.open(work / "devices.tar", "w") as tar:
        for top in sorted((work / "tree").iterdir()):
            tar.add(top, arcname=top.name)
    subprocess.run([str(CDEXP), "add", "devices", str(work / "devices.tar")], env=cdexp_env, check=True,
                   capture_output=True)
    yield "devices"
    subprocess.run([str(CDEXP), "remove", "devices"], env=cdexp_env, capture_output=True)


async def _ready(call, disk: str) -> str:
    """The disk's one volume, indexed."""
    volume = (await call("cdexp_disk_info", disk=disk))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk=disk, volume=volume, wait_seconds=60)
    return volume


async def _rows(call, disk: str, kind: str, options: dict | None = None, **page) -> dict:
    volume = await _ready(call, disk)
    job = await call("cdexp_run_analysis", disk=disk, volume=volume, kind=kind, options=options or {}, wait_seconds=60)
    return await call("cdexp_job_results", job_id=job["job"]["id"], **page)


# -- cdexp_usb ---------------------------------------------------------------------------------------------------------

async def test_the_examined_disks_own_volume_is_no_unpaired_usb_volume(call, monkeypatch):
    own = {"label": "SYS", "volume_serial": "1", "unpaired": "volume 0 of the disk examined has this serial"}
    _usb(monkeypatch, [{**own, "this_disk_volume": "0"}], [])
    out = await call("cdexp_usb", disk="ntfs", volume="0")
    assert not {"unpaired_volumes", "unpaired_note"} & set(out) and not srv._unpaired_seen
    _usb(monkeypatch, [{**own, "this_disk_volume": "0"}, {**own, "this_disk_volume": None}, own], [])
    assert (await call("cdexp_usb", disk="ntfs", volume="0"))["unpaired_volumes"] == 2  # null, or an older cdexp


async def test_two_devices_of_one_serial_are_told_apart(call, disk):
    volume = await _ready(call, disk)
    (found,) = (await call("cdexp_usb", disk=disk, volume=volume))["found"]
    by = {m["drive_letter"]: m for m in found["mounted"]}
    assert by["E:"]["device_key"].endswith("Prod_B&Rev_1\\SAME123&0") and by["E:"]["tied_by"].startswith("recorded")
    assert by["F:"]["device_key"] is None and len(by["F:"]["device_candidates"]) == 2
    for name in ("tied_by", "this_disk_volume", "device_key", "device_candidates"):
        assert name in srv.cdexp_usb.__doc__ and name in by["F:"]


# -- cdexp_network -----------------------------------------------------------------------------------------------------

async def test_filezillas_queue_comes_with_its_profile(call, disk):
    volume = await _ready(call, disk)
    found = (await call("cdexp_network", disk=disk, volume=volume))["found"]
    (profile,) = [f for f in found if f.get("system") == "file-transfer"]
    assert profile["queue"]["count"] == 1 and profile["queue"]["transfers"][0]["source_file"] == "plans.zip"
    assert "hunter2" not in json.dumps(profile)


def test_a_long_queue_is_cut_and_does_not_cost_the_profile():
    transfers = [{"source_file": f"file{n}", "local_path": "C:\\" + "x" * 200} for n in range(1000)]
    profile = {"system": "file-transfer", "servers": [{"host": "h"}], "queue": {"transfers": transfers, "count": 1000}}
    data = {"found": [profile, {"system": "file-transfer", "queue": None}, {"location": "system"}]}
    srv._trim_lists(data, srv.NETWORK_LISTS, 20_000)
    queue = data["found"][0]["queue"]
    assert srv._size(data) <= 20_000 and data["trimmed"] == srv.TRIM_NOTES["lists"] and "text_cut" not in data
    assert 1 < len(queue["transfers"]) < 1000 and queue["transfers_total"] == 1000
    assert data["found"][0]["servers"] == [{"host": "h"}] and data["found"][1] == {"system": "file-transfer", "queue": None}


# -- browser-history ---------------------------------------------------------------------------------------------------

async def test_no_ad_hosts_is_sent_where_declared_and_refused_without(call, monkeypatch):
    run = {"disk": "meta", "volume": "0", "kind": "browser-history"}
    started = _runs(monkeypatch, 1 << 30, [*NEW, "browser-history", "browser-no-ad-hosts"])
    await call("cdexp_run_analysis", **run, options={"no_ad_hosts": True})
    assert started == [{"no_ad_hosts": True}]
    _runs(monkeypatch, 1 << 30, [*NEW, "browser-history"])
    with pytest.raises(ToolFailed, match="browser-no-ad-hosts"):
        await call("cdexp_run_analysis", **run, options={"no_ad_hosts": True})
    with pytest.raises(ToolFailed, match="no_ad_hosts: true or false"):
        await call("cdexp_run_analysis", **run, options={"no_ad_hosts": "yes"})


async def test_search_urls_is_sent_where_declared_and_refused_without_or_with_search_once(call, monkeypatch):
    run = {"disk": "meta", "volume": "0", "kind": "browser-history"}
    declared = [*NEW, "browser-history", "browser-searches", srv.SEARCH_ONCE_FEATURE]
    started = _runs(monkeypatch, 1 << 30, declared)
    await call("cdexp_run_analysis", **run, options={"search_urls": True})
    assert started == [{"search_urls": True}]
    with pytest.raises(ToolFailed, match="give one"):
        await call("cdexp_run_analysis", **run, options={"search_urls": True, "search_once": True})
    with pytest.raises(ToolFailed, match="search_urls: true or false"):
        await call("cdexp_run_analysis", **run, options={"search_urls": "yes"})
    assert len(started) == 1
    _runs(monkeypatch, 1 << 30, [*NEW, "browser-history"])
    with pytest.raises(ToolFailed, match="browser-searches"):
        await call("cdexp_run_analysis", **run, options={"search_urls": True})


async def test_a_run_of_every_visit_covers_one_of_searches_not_the_other_way(monkeypatch):
    plain = {"disk": "pc", "volume": "2", "kind": "browser-history"}
    assert srv._covered(plain, [("pc", "2", "browser-history", {"search_urls": True})])
    assert not srv._covered({**plain, "options": {"search_urls": True}}, [("pc", "2", "browser-history", {})])
    assert "search_urls" not in srv._capped_note("browser-history")  # it leaves nothing out
    monkeypatch.setattr(srv, "_declared", lambda feature: asyncio.sleep(0, True))
    srv._remember_run("1-1", "pc", "2", "browser-history", {"search_urls": True, "path": "/Users"})
    rows = [{"search_terms": "qzxv"}, {"search_terms": "QZXV"}]
    out = await srv._search_once_call("1-1", rows, {"search_terms"})
    assert out["search_once_call"]["arguments"]["options"] == {"path": "/Users", "search_once": True}  # cdexp takes not both


def test_a_run_without_ad_hosts_says_what_it_left_out():
    offer = {"disk": "pc", "volume": "2", "kind": "browser-history"}
    ran = ("pc", "2", "browser-history", {"no_ad_hosts": True})
    assert not srv._covered(offer, [ran])
    assert "by leaving visits to advertising and measuring hosts out" in srv._narrower_note(offer, [ran], "")
    assert "no_ad_hosts" in srv._capped_note("browser-history")
    assert srv.NARROWED_BY["address"] == "to one address's events"  # text-logs', on the line this one shared


async def test_ad_hosts_left_out_are_counted_and_tor_is_named(call, disk):
    whole = await _rows(call, disk, "browser-history")
    out = await _rows(call, disk, "browser-history", {"no_ad_hosts": True})
    assert whole["total"] == out["total"] + 1 and "doubleclick" in json.dumps(whole["rows"])
    assert "doubleclick" not in json.dumps(out["rows"]) and out["summary"]["ad_hosts_left_out"] == {"doubleclick.net": 1}
    assert {r["browser"] for r in out["rows"]} == {"Chrome", "Tor Browser"}
    assert [t["started"] for t in out["summary"]["tor_browsers"]] == [True]


# -- columns that are read with others ---------------------------------------------------------------------------------

@pytest.mark.parametrize("kind, asked, added", [
    ("explorer", "used_estimate", ["used_basis"]), ("explorer", "used_not_before", ["used_basis"]),
    ("explorer", "used_not_after", ["used_basis"]),
    ("explorer", "key_written", ["position", "used_estimate", "used_basis"]),
    ("browser-history", "search_terms", ["times_seen", "last_time"]),
    ("exif", "copied", ["copied_basis"]), ("launched", "prefetch_first", ["note"]),
])
async def test_a_derived_column_brings_what_it_rests_on(call, monkeypatch, kind, asked, added):
    _job(monkeypatch, [dict.fromkeys([asked, *added], "v")], kind, [kind])
    out = await call("cdexp_job_results", job_id="1-1", columns=[asked])
    assert out["columns_added"] == added and out["columns_added_note"] == srv.COLUMNS_ADDED_NOTES[kind]
    _job(monkeypatch, [{asked: "v", "x": 1}], kind, [kind])  # an older cdexp, without them
    out = await call("cdexp_job_results", job_id="1-1", columns=[asked])
    assert not {"columns_added", "columns_added_note"} & set(out)


def test_the_notes_say_what_is_worked_out():
    assert "worked out, never recorded" in srv.COLUMNS_ADDED_NOTES["explorer"]
    assert "inferred from its times" in srv.COLUMNS_ADDED_NOTES["exif"]
    assert "prefetch_first is when that file was created" in srv.COLUMNS_ADDED_NOTES["launched"]
    long = "its shortcut in Recent was last modified then, within the bounds"
    for name in ("used_basis", "copied_basis"):
        assert srv._cut_cells([{name: long}], 20)[0] == [{name: long}]


async def test_recent_docs_estimates_come_with_their_basis(call, disk):
    out = await _rows(call, disk, "explorer", columns=["text", "used_estimate"],
                      where={"list": "RecentDocs", "text": {"eq": "b.jpg"}})
    assert "used_basis" in out["columns_added"]
    assert any(r["used_estimate"] and r["used_basis"].startswith("the .jpg list's last write") for r in out["rows"])


# -- help --------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind, words", [
    ("explorer", ("explorer-used-estimate", "never recorded", "used_basis", "PROJEC~1")),
    ("exif", ("exif-copied", "copied_basis", "Empty does not mean")),
    ("browser-history", ("browser-no-ad-hosts", "ad_hosts_left_out", "browser-tor", "no visits is not no use")),
    ("launched", ("launched-first-why", "prefetch_first")),
    ("lnk", ("environment variable block", "a92788db", "b87b4f3f", "PROJEC~1")),
    ("jumplists", ("DestList version 6", "f9daca96", "PROJEC~1")), ("shellbags", ("380ed421", "PROJEC~1")),
])
def test_help_says_what_changed(kind, words):
    assert [w for w in words if w not in srv.ANALYSIS_HELP[kind]] == []


async def test_the_features_are_cdexps(call):
    features = await srv._features() or []
    if "usb-tied-by" not in features:
        pytest.skip("this cdexp is from before 3093ff64")
    assert {"usb-tied-by", "usb-shared-serial", "explorer-used-estimate", "exif-copied", "browser-tor",
            "browser-no-ad-hosts", "launched-first-why", "filezilla-queue"} <= set(features)
