"""Windows 11 keeps "Windows 10" as the registry's ProductName: an answer that gives it alone gets it into a report."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv


@pytest.mark.parametrize("name, build, said", [
    ("Windows 10 Enterprise", "26200", True), ("Windows 10 Pro", "22000", True), ("Windows 10 Pro", 22631, True), ("Windows 10 Pro", "19045", False),
    ("Windows 10 Pro", "21999", False), ("Windows Server 2025 Datacenter", "26100", False), ("Windows 11 Pro", "26200", False),
    ("Windows 10 Pro", None, False), ("Windows 10 Pro", "\u0662\u0662\u0660\u0660\u0660", False), ("Windows 10 Pro", "22000; x", False), (None, "26200", False)])
def test_only_windows_11_with_the_old_name_gets_the_note(name, build, said):
    data = {"found": [{"product_name": name, "build": build}, "no finding", {"error": "x"}]}
    srv._windows_11(data)
    assert (data["found"][0].get("product_name_note") == srv.WINDOWS_11_NOTE) is said and data["found"][0]["product_name"] == name


async def test_cdexp_system_gives_it(call, monkeypatch):
    async def findings(*_a, before_trim, **_k):
        data = {"found": [{"product_name": "Windows 10 Enterprise", "build": "26200"}]}
        before_trim(data)
        return data

    async def nothing(*_a, **_k):
        return {}

    monkeypatch.setattr(srv, "_windows_findings", findings)
    monkeypatch.setattr(srv, "_sticky_present", nothing)
    monkeypatch.setattr(srv, "_offer_on", nothing)
    out = await call("cdexp_system", disk="floppy", volume="0")
    assert out["found"][0]["product_name_note"] == srv.WINDOWS_11_NOTE
