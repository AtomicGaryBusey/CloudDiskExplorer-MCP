"""Own backlog item 2 (2026-12-03): cdexp_system's macOS finding (macos-system) offers persistence, quarantine, installs,
tcc and recent as next_calls, each where cdexp declares it and no run has covered it; a Windows finding offers none."""

from __future__ import annotations

import pytest

from clouddiskexplorer_mcp import server as srv

KINDS = ["persistence", "quarantine", "installs", "tcc", "recent"]


def _cdexp(monkeypatch, found, features, runs=()):
    async def feats():
        return ["system", "macos-system", *features]

    async def get(*segments, params=None, **_kw):
        if segments[-1] == "system":
            return {"found": found}, {}
        if segments == ("jobs",):
            return list(runs), {}
        if segments == ("disks", "d"):
            return {"volumes": [{"label": "1", "fs_type": "apfs"}]}, {}
        if segments[-1] == "find":
            return [], {}
        raise srv.CdexpApiError(404, "not_found", "none")

    monkeypatch.setattr(srv, "_features", feats)
    monkeypatch.setattr(srv.client, "get", get)


def _offered(out):
    return [c["arguments"]["kind"] for c in out.get("next_calls", []) if c["tool"] == "cdexp_run_analysis"]


MAC = {"system": "macos", "product": "macOS", "version": "14.5"}


async def test_a_macos_finding_offers_the_macos_kinds(call, monkeypatch):
    _cdexp(monkeypatch, [MAC], KINDS)
    out = await call("cdexp_system", disk="d", volume="1")
    assert _offered(out) == KINDS
    call_ = next(c for c in out["next_calls"] if c["arguments"]["kind"] == "tcc")
    assert call_["arguments"] == {"disk": "d", "volume": "1", "kind": "tcc"} and "privacy grants" in call_["why"]


async def test_only_the_kinds_cdexp_declares(call, monkeypatch):
    _cdexp(monkeypatch, [MAC], ["tcc", "recent"])
    assert _offered(await call("cdexp_system", disk="d", volume="1")) == ["tcc", "recent"]


@pytest.mark.parametrize("finding", [{"product": "Windows 10 Pro", "programs": []},
                                     {"system": "macos", "error": "the local directory could not be read"}])
async def test_no_macos_offer_without_a_readable_macos_finding(call, monkeypatch, finding):
    _cdexp(monkeypatch, [finding], KINDS)
    assert not set(_offered(await call("cdexp_system", disk="d", volume="1"))) & set(KINDS)


async def test_an_errored_macos_finding_beside_a_windows_one_offers_none(call, monkeypatch):
    _cdexp(monkeypatch, [{"product": "Windows 10 Pro", "programs": []},
                         {"system": "macos", "error": "the local directory could not be read"}], KINDS)
    assert not set(_offered(await call("cdexp_system", disk="d", volume="1"))) & set(KINDS)


async def test_a_kind_already_run_is_not_offered_again(call, monkeypatch):
    run = {"id": 7, "kind": "analysis", "analysis": "tcc", "status": "done", "disk": "d", "volume": "1",
           "options": {}}
    _cdexp(monkeypatch, [MAC], KINDS, runs=[run])
    srv._runs[f"{srv.client.server.generation}-7"] = ("d", "1", "tcc", {})
    offered = _offered(await call("cdexp_system", disk="d", volume="1"))
    assert "tcc" not in offered and "persistence" in offered


def test_every_macos_why_is_wired():
    for why in srv.MACOS_SYSTEM_WHYS:
        assert why in srv.NEXT_WHY and why in srv.WHY_ORDER and srv.NEXT_KIND[why] in KINDS
        assert srv.NEXT_OPTIONS[srv.NEXT_KIND[why]] == {}
