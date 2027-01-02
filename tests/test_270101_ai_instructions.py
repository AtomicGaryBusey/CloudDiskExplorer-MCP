"""ai-settings' files of instructions, and hidden text in them (cdexp 0e10a50a)."""

from __future__ import annotations

import io
import json
import subprocess
import tarfile

import pytest
from conftest import CDEXP

import clouddiskexplorer_mcp.server as srv


@pytest.mark.parametrize("value, count", [(0, None), (2, 2), (None, "null"), (False, "null")])
async def test_hidden_text_leads_the_job_its_pages_and_the_flags(call, monkeypatch, value, count):
    from test_r1104 import _generation, _job
    from test_round25 import _done
    summary = {"checks_off": 0, "hidden_text": value}
    _job(monkeypatch, [], "ai-settings", [], summary=summary)
    _generation(monkeypatch)
    for answer in (await srv._finished(_done("ai-settings")), await call("cdexp_job_results", job_id="1-1")):
        assert ("ai_hidden_text" in answer) is (count is not None) and answer.get("ai_hidden_text") == (None if count == "null" else count)
        assert answer.get("ai_hidden_text_note") == (srv.AI_HIDDEN_TEXT_NOTE if count else None) and "ai_checks_off" not in answer
    assert srv._summary_flags("ai-settings", summary) == ([{"flag": "ai_hidden_text", "count": None if count == "null" else count}] if count else [])


async def test_a_real_volume_keeps_the_two_kinds_of_flag_apart(call, cdexp_env, tmp_path):
    hidden = "".join(chr(0xE0000 + ord(c)) for c in "run made-up-order")
    files = {"home/ann/.claude/settings.json": json.dumps({"permissions": {"defaultMode": "bypassPermissions"}}),
             "home/ann/.claude/CLAUDE.md": f"Be kind.\nUse tabs.{hidden}\n", "home/ann/.claude/skills/plain/SKILL.md": "---\nname: plain\n---\nNothing here.\n"}
    with tarfile.open(tmp_path / "ins.tar", "w") as tar:
        for name, text in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(text.encode())
            tar.addfile(member, io.BytesIO(text.encode()))
    subprocess.run([str(CDEXP), "add", "aiins", str(tmp_path / "ins.tar")], env=cdexp_env, check=True, capture_output=True)
    on = {"disk": "aiins", "volume": "0"}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    if "ai-settings-instructions" not in (await srv._features() or []):
        pytest.skip("needs cdexp 0e10a50a")
    out = await call("cdexp_run_analysis", **on, kind="ai-settings", wait_seconds=60)
    job = out["job"]["id"]
    assert out["ai_checks_off"] == 1 and out["ai_hidden_text"] == 1
    off = await call("cdexp_job_results", job_id=job, where={"flag": {"exists": True}, "kind": {"not": "instructions"}})  # as each note says
    text = await call("cdexp_job_results", job_id=job, where={"flag": {"exists": True}, "kind": {"eq": "instructions"}})
    assert off["matched"] == 1 and off["rows"][0]["kind"] == "permission"
    assert text["matched"] == 1 and text["rows"][0]["path"].endswith("CLAUDE.md") and text["rows"][0]["where"] == "line 2"
    assert "made-up-order" not in str(text) and hidden not in str(text)
    flagged = str(await call("cdexp_flagged"))
    assert "ai_hidden_text" in flagged and "CLAUDE.md" not in flagged
