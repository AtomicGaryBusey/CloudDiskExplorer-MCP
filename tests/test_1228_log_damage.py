"""summary.log_damage (cdexp's logfile-damage-fields): a $LogFile not read whole leads the job's status, its results and cdexp_flagged."""

from __future__ import annotations

import json
import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv

FEATURE = "logfile-damage-fields"
DAMAGE = {"unread_bytes": 0, "broken_pages": 4, "loose_pages": 0, "skipped_bytes": 0, "newest_missing": False, "not_read": False}
NOTHING = {"unread_bytes": None, "broken_pages": None, "loose_pages": None, "skipped_bytes": None, "newest_missing": True, "not_read": True}


@pytest.mark.parametrize("kind", ["logfile", "check-times", "recycle-bin"])
@pytest.mark.parametrize("given, shown", [
    (DAMAGE, {"broken_pages": 4}), (NOTHING, {"newest_missing": True, "not_read": True}),
    ({**DAMAGE, "unread_bytes": 512, "loose_pages": 2, "skipped_bytes": 9, "newest_missing": True},
     {"unread_bytes": 512, "broken_pages": 4, "loose_pages": 2, "skipped_bytes": 9, "newest_missing": True}),
    ({**DAMAGE, "broken_pages": True, "not_read": 1, "said": "evidence"}, {})])
async def test_it_leads_a_job_of_no_rows_and_is_flagged(call, monkeypatch, kind, given, shown):
    from test_r1104 import _generation, _job
    from test_round25 import _done
    _job(monkeypatch, [], kind, [], summary={"notes": ["n"], "log_damage": given})
    _generation(monkeypatch)
    out = await srv._finished(_done(kind))
    assert out["log_damage"] == shown and list(out).index("log_damage") < list(out).index("id")
    assert out["log_damage_note"] == srv.LOG_DAMAGE_NOTE == srv.FLAG_NOTES["log_damaged"]
    assert {"flag": "log_damaged", **shown} in srv._flags_of(out, {"log_damage": given})
    assert {"log_damage", "log_damage_note"} <= set(srv.ROW_COUNTS_TOP)
    page = await call("cdexp_job_results", job_id="1-1")
    assert page["log_damage"] == shown and page["log_damage_note"] == srv.LOG_DAMAGE_NOTE


@pytest.mark.parametrize("kind, summary", [
    ("journal", {"log_damage": DAMAGE}), ("logfile", {"log_damage": None}), ("logfile", {}), ("logfile", None), ("check-times", {"log_damage": "4"})])
def test_nothing_is_said_where_the_log_was_read_whole(kind, summary):
    assert srv._log_damage(kind, summary) == {}
    assert all(f["flag"] != "log_damaged" for f in srv._summary_flags(kind, summary))


async def test_it_is_said_of_a_real_log_with_damaged_pages(call, cdexp_env, tmp_path):
    if FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp gives no such fields")
    raw = bytearray(lzma.open(CDEXP_SRC / "tests" / "fixtures" / "ntfs-logfile.vhd.xz").read())
    pages = [at for at in range(0, len(raw), 512) if raw[at:at + 4] == b"RCRD"]
    for name, broken in (("wholelog", 0), ("badlog", 4)):
        for at in pages[20:20 + broken]:
            raw[at + 510] ^= 1  # a sector's own mark: the page is one that was written in part
        path = tmp_path / f"{name}.vhd"
        path.write_bytes(raw)
        subprocess.run([str(CDEXP), "add", name, str(path)], env=cdexp_env, check=True, capture_output=True)
        volume = next(v["label"] for v in (await call("cdexp_disk_info", disk=name))["volumes"] if v["fs_type"] == "ntfs")
        await call("cdexp_index_volume", disk=name, volume=volume, wait_seconds=60)
        ids = set()
        for kind, options in (("logfile", {"record": 77777}), ("check-times", {"only": ["logfile"]})):
            out = await call("cdexp_run_analysis", disk=name, volume=volume, kind=kind, options=options, wait_seconds=60)
            ids.add(out["job"]["id"])
            assert out["job"]["result"]["rows"] == 0 and ("log_damage" in json.dumps(out)) is bool(broken)
            page = await call("cdexp_job_results", job_id=out["job"]["id"])
            assert page.get("log_damage", {}).get("broken_pages") == (4 if broken else None)
        flagged = (await call("cdexp_flagged"))["flagged"]
        said = {f["job_id"] for f in flagged if f["flag"] == "log_damaged"}
        assert ids & said == (ids if broken else set())
