"""Overnight item c2 (2026-12-03, cdexp macos-system): macOS findings of cdexp_accounts, cdexp_network and cdexp_system.
Their times are ns since 1970 and get *_utc, only inside a finding whose system is "macos"."""

from __future__ import annotations

import pytest

from clouddiskexplorer_mcp import server as srv

NS = 1_700_000_000_000_000_000  # 2023-11-14T22:13:20Z
UTC = srv._ns_time(NS)

MAC = {
    "accounts": {"system": "macos", "users": [{"name": "ann", "created": NS, "password_set": NS,
                                               "last_failed_login": NS, "file_written": NS, "uid": 501}],
                 "groups": [], "deleted_records": []},
    "network": {"system": "macos", "computer_name": "box",
                "leases": [{"interface": "en0", "start": NS, "end": NS, "length": 86400}],
                "wifi": [{"name": "home", "added": NS, "last_connected": NS,
                          "bss": [{"bssid": "x", "last_associated": NS}]}]},
    "system": {"system": "macos", "product": "macOS", "setup_done": NS,
               "os_installs": [{"name": "macOS", "version": "14", "time": NS}]},
}
WINDOWS = {"accounts": {"users": [{"name": "bob", "created": NS, "last_logon": NS}]},
           "network": {"adapters": [{"start": NS, "addresses": ["10.0.0.1"]}]},
           "system": {"programs": [{"name": "app", "time": NS}]}}


def _cdexp(monkeypatch, route, found):
    async def feats():
        return ["accounts", "network", "system", "linux-accounts", "network-linux", "macos-system"]

    async def get(*segments, params=None, **_kw):
        if segments[-1] == route:
            return {"found": found}, {}
        if segments == ("disks", "d"):
            return {"volumes": [{"label": "1", "fs_type": "apfs"}]}, {}
        if segments[-1] == "find":
            return [], {}
        if segments == ("jobs",):
            return [], {}
        raise srv.CdexpApiError(404, "not_found", "none")

    monkeypatch.setattr(srv, "_features", feats)
    monkeypatch.setattr(srv.client, "get", get)


TOOLS = {"accounts": "cdexp_accounts", "network": "cdexp_network", "system": "cdexp_system"}


@pytest.mark.parametrize("route", list(TOOLS))
async def test_macos_times_are_given_as_utc(call, monkeypatch, route):
    import copy
    _cdexp(monkeypatch, route, [copy.deepcopy(MAC[route]), copy.deepcopy(WINDOWS[route])])
    out = await call(TOOLS[route], disk="d", volume="1")
    mac, win = out["found"]
    if route == "accounts":
        user = mac["users"][0]
        assert all(user[f"{k}_utc"] == UTC for k in ("created", "password_set", "last_failed_login", "file_written"))
        assert "uid_utc" not in user
        assert "created_utc" not in win["users"][0]  # a Windows field of that name is never read as a time
    elif route == "network":
        assert mac["leases"][0]["start_utc"] == UTC and mac["leases"][0]["end_utc"] == UTC
        assert "length_utc" not in mac["leases"][0]
        assert mac["wifi"][0]["added_utc"] == UTC and mac["wifi"][0]["last_connected_utc"] == UTC
        assert mac["wifi"][0]["bss"][0]["last_associated_utc"] == UTC
        assert "start_utc" not in win["adapters"][0]
    else:
        assert mac["setup_done_utc"] == UTC and mac["os_installs"][0]["time_utc"] == UTC
        assert "time_utc" not in win["programs"][0]


@pytest.mark.parametrize("route, key", [("accounts", "deleted_records"), ("network", "wifi"),
                                        ("network", "services"), ("network", "wifi_files"),
                                        ("system", "os_installs")])
async def test_macos_lists_are_trimmed_to_a_page(call, monkeypatch, route, key):
    big = {"system": "macos", key: [{"name": f"item {i:05d}", "detail": "x" * 200} for i in range(3000)]}
    _cdexp(monkeypatch, route, [big])
    out = await call(TOOLS[route], disk="d", volume="1")
    finding = out["found"][0]
    assert finding[f"{key}_total"] == 3000 and len(finding[key]) < 3000
    assert len(srv.pydantic_core.to_json(out, indent=2)) <= srv.PAGE_BUDGET


@pytest.mark.parametrize("tool", list(TOOLS.values()))
def test_descriptions_name_macos(tool):
    assert 'system "macos"' in getattr(srv, tool).__doc__
