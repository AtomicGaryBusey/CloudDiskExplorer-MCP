"""An error that quotes a very long argument is cut in its middle (2026-12-25, found by a probe of long arguments)."""

from __future__ import annotations

import pytest

from clouddiskexplorer_mcp import server as srv
from conftest import ToolFailed

LONG = "x" * 50_000


@pytest.mark.parametrize("tool, arguments, start", [
    ("cdexp_read_file", {"path": f"/{LONG}"}, "not found: /xxx"),
    ("cdexp_search_file", {"path": f"/{LONG}", "pattern": "a"}, "not found: /xxx"),
    ("cdexp_run_analysis", {"kind": "grep", "options": {f"{LONG}{i}": 1 for i in range(3)}}, "grep does not take xxx"),
])
async def test_an_error_with_a_long_argument_keeps_its_start_and_its_end(call, indexed_ntfs, tool, arguments, start):
    with pytest.raises(ToolFailed) as failed:
        await call(tool, disk=indexed_ntfs, volume="0", **arguments)
    said = str(failed.value)
    assert start in said and " characters left out ...] " in said and len(said) < srv.ERROR_MAX + 200
    if tool == "cdexp_run_analysis":
        assert said.rstrip("'").endswith("cdexp_analysis_help kind=grep describes each")


def test_only_an_error_too_long_is_cut_and_the_count_is_right():
    at = "s" * (srv.ERROR_MAX - 1) + "e"
    assert srv._error_cut(at) == at
    cut = srv._error_cut("s" * 4000 + "m" * 77 + "e" * 4000)
    assert cut == "s" * 4000 + " [... 77 characters left out ...] " + "e" * 4000


async def test_what_is_hidden_is_hidden_before_the_cut(call, monkeypatch, indexed_ntfs):
    secret = "https://one.example/secret-path"
    monkeypatch.setattr(srv, "_scrub", lambda text: text.replace(secret, "[hidden]"))

    async def fails(*_a, **_k):
        raise srv.ToolError("s" * (srv.ERROR_MAX // 2 - 10) + secret + "e" * srv.ERROR_MAX)

    monkeypatch.setattr(srv, "_job_in", fails)
    with pytest.raises(ToolFailed) as failed:
        await call("cdexp_job_result_text", job_id="1-1", format="txt")
    assert "one.example" not in str(failed.value) and "https" not in str(failed.value)
