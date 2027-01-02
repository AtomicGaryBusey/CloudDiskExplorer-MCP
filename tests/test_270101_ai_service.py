"""browser-history's ai_service (cdexp 0a016fca): the AI service that an address is of."""

from __future__ import annotations

import io
import sqlite3
import subprocess
import tarfile

import pytest
from conftest import CDEXP, _indexed
from test_parity import _features

import clouddiskexplorer_mcp.server as srv


@pytest.mark.parametrize(("features", "fs", "named"), [
    (["browser-ai-service"], "apfs", True), (["browser-ai-service"], "ext", True), (["browser-ai-service"], "fat", False), (["ai-agents"], "ext", False)])
async def test_triage_names_it_where_accounts_are(call, monkeypatch, features, fs, named):
    await _indexed(call, "linux")
    real_get = srv.client.get

    async def get(*segments, params=None):
        data, headers = await real_get(*segments, params=params)
        if segments == ("disks", "linux"):
            data = {**data, "volumes": [{**v, "fs_type": fs} for v in data["volumes"]]}
        return data, headers
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_server_filters", {})
    _features(monkeypatch, features)
    lines = (await call("cdexp_triage", disk="linux", volume="0"))["suggested_analyses"]
    assert lines.count(srv.TRIAGE_AI_SERVICES) == named


def test_the_help_says_what_it_does_not_show():
    text = srv.ANALYSIS_HELP["browser-history"]
    assert all(said in text for said in ("browser-ai-service", "summary.ai_services", "null is not \"no AI service\"", "does not show what was written there"))
    assert "browser-history's ai_service" in srv.ANALYSIS_HELP["ai-agents"]


async def test_a_real_history(call, cdexp_env, tmp_path):
    db = tmp_path / "History"
    with sqlite3.connect(db) as con:
        con.executescript("""CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT, visit_count INTEGER, typed_count INTEGER, last_visit_time INTEGER, hidden INTEGER);
CREATE TABLE visits (id INTEGER PRIMARY KEY, url INTEGER, visit_time INTEGER, from_visit INTEGER, transition INTEGER, segment_id INTEGER, visit_duration INTEGER);""")
        for n, url in enumerate(("https://claude.ai/new", "https://notclaude.ai/new", "https://chatgpt.com/", "https://chatgpt.com/c/1"), 1):
            con.execute("INSERT INTO urls VALUES (?, ?, 't', 1, 0, ?, 0)", (n, url, 13400000000000000 + n))
            con.execute("INSERT INTO visits VALUES (?, ?, ?, 0, 0, 0, 0)", (n, n, 13400000000000000 + n))
    con.close()
    with tarfile.open(tmp_path / "web.tar", "w") as tar:
        member = tarfile.TarInfo("home/ann/.config/google-chrome/Default/History")
        member.size = db.stat().st_size
        tar.addfile(member, io.BytesIO(db.read_bytes()))
    subprocess.run([str(CDEXP), "add", "aiweb", str(tmp_path / "web.tar")], env=cdexp_env, check=True, capture_output=True)
    on = {"disk": "aiweb", "volume": "0"}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    if "browser-ai-service" not in (await srv._features() or []):
        pytest.skip("needs cdexp 0a016fca")
    out = await call("cdexp_run_analysis", **on, kind="browser-history", wait_seconds=60)
    page = await call("cdexp_job_results", job_id=out["job"]["id"], where={"ai_service": {"exists": True}})  # as the triage line says
    assert sorted(r["ai_service"] for r in page["rows"]) == ["ChatGPT", "ChatGPT", "Claude"]
    assert page["summary"]["ai_services"] == {"ChatGPT": 2, "Claude": 1}
