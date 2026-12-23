"""cdexp's batch 1 adopted (ZGX, 2026-12-23): what is sent, what is refused, and what the help says."""

from __future__ import annotations

import pytest
from conftest import ToolFailed

import clouddiskexplorer_mcp.server as srv


# -- check-image's sample (cdexp a994f1fc) ----------------------------------------------------------------------------

@pytest.fixture
def sent(monkeypatch):
    """What cdexp is asked to start, with every feature declared except those in `lacking`."""
    posts, lacking = [], set()

    async def post(*segments, body=None, **_kw):
        posts.append((segments, body))
        return {"job": {"id": "7", "kind": "analysis", "status": "running", "analysis": segments[-1]}}

    class _All(list):
        def __contains__(self, feature):
            return feature not in lacking

    async def features():
        return _All()

    async def saved(*_a, **_kw):
        return None
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_features", features)
    monkeypatch.setattr(srv, "_disk_place", saved)
    monkeypatch.setattr(srv, "_parse_unsafe", saved)
    monkeypatch.setattr(srv, "_concurrent_refusal", saved)
    return posts, lacking


async def test_a_sample_is_sent_as_given(call, sent):
    posts, _ = sent
    await call("cdexp_run_analysis", disk="pc", kind="check-image",
               options={"sample": 5, "seed": 12345, "resume": True})
    assert posts == [(("disks", "pc", "analysis", "check-image"), {"sample": 5, "seed": 12345, "resume": True})]


async def test_a_sample_is_refused_without_its_feature(call, sent):
    posts, lacking = sent
    lacking.add("check-image-sample")
    with pytest.raises(ToolFailed, match="check-image-sample"):
        await call("cdexp_run_analysis", disk="pc", kind="check-image", options={"sample": "5%"})
    assert posts == []


@pytest.mark.parametrize("options, words", [
    ({"seed": 1}, "go with sample"), ({"resume": True}, "go with sample"), ({"sample": 0}, "above 0"),
    ({"sample": 101}, "above 0"), ({"sample": True}, "above 0"), ({"sample": "all"}, "above 0"),
    ({"sample": 5, "seed": -1}, "whole number"), ({"sample": 5, "resume": "yes"}, "true or false")])
async def test_a_bad_sample_is_refused_and_not_sent(call, sent, options, words):
    posts, _ = sent
    with pytest.raises(ToolFailed, match=words):
        await call("cdexp_run_analysis", disk="pc", kind="check-image", options=options)
    assert posts == []


def test_a_samples_verdict_is_never_a_verification():
    out = srv._image_verified("check-image", {"verified": False, "sample": "5% of the chunks"})
    assert out["image_verified"] is False and out["image_verified_note"].startswith("a sample, not a verification")
    assert "was damaged, a table" not in out["image_verified_note"]
    whole = srv._image_verified("check-image", {"verified": False})
    assert whole["image_verified_note"] == srv.IMAGE_VERIFIED_NOTE[False]


async def test_a_sample_of_a_large_remote_image_is_gated_by_its_share(monkeypatch):
    async def place(_disk):
        return "remote"

    async def get(*_segments, **_kw):
        return {"size": 100 << 30, "info": "EnCase image (E01)"}, {}
    monkeypatch.setattr(srv, "_disk_place", place)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_checked_image", lambda _info: True)
    whole = await srv._too_costly("pc", None, "check-image", {})
    assert "verifies the whole image" in whole
    assert await srv._too_costly("pc", None, "check-image", {"sample": "0.5"}) is None
    large = await srv._too_costly("pc", None, "check-image", {"sample": 50})
    assert "sample of 50%" in large and "verifies the whole image" not in large


def test_packages_help_says_states_are_per_architecture_and_reads_dpkgs_updates():
    text = srv.ANALYSIS_HELP["packages"]
    assert "packages-per-arch" in text and "installed_now is that of the package and architecture" in text
    assert "packages-dpkg-updates" in text and "/var/lib/dpkg/updates" in text


def test_usbs_description_names_windows_xps_log_and_its_limits():
    text = " ".join(srv.cdexp_usb.__doc__.split())
    assert "on Windows XP, setupapi.log" in text and "setupapi_unfinished_local" in text and "notes give its limits" in text
    assert len(srv.cdexp_usb.__doc__) < 1848


def test_logins_help_names_the_64_bit_arm_records():
    text = srv.ANALYSIS_HELP["logins"]
    assert "logins-arm64" in text and "64-bit ARM" in text and "read them again" in text


# -- evtx ranges -------------------------------------------------------------------------------------------------------

async def test_evtx_ranges_is_sent(call, sent, monkeypatch):
    posts, _ = sent

    async def cheap(*_a):
        return None
    monkeypatch.setattr(srv, "_too_costly", cheap)
    monkeypatch.setattr(srv, "_cost_note", cheap)
    await call("cdexp_run_analysis", disk="pc", volume="0", kind="evtx", options={"ranges": True})
    assert posts == [(("disks", "pc", "volumes", "0", "analysis", "evtx"), {"ranges": True})]
    assert "ranges: true" in srv.HELP_MORE["evtx"]
    assert (await call("cdexp_analysis_help", kind="evtx"))["more"] == srv.HELP_MORE["evtx"]


async def test_evtx_ranges_is_refused_without_its_feature(call, sent):
    posts, lacking = sent
    lacking.add("evtx-ranges")
    with pytest.raises(ToolFailed, match="evtx-ranges"):
        await call("cdexp_run_analysis", disk="pc", volume="0", kind="evtx", options={"ranges": True})
    assert posts == []


@pytest.mark.parametrize("more", [{"ids": [1]}, {"free": True}, {"sort": "time"}, {"after": "2020-01-01"},
                                  {"clock_corrected": True}, {"ranges": "yes"}])
async def test_evtx_ranges_takes_no_filter(call, sent, more):
    posts, _ = sent
    with pytest.raises(ToolFailed, match="evtx ranges"):
        await call("cdexp_run_analysis", disk="pc", volume="0", kind="evtx", options={"ranges": True, **more})
    assert posts == []


def test_evtxs_events_and_clock_corrected_are_named_outside_its_help():
    assert len(srv.ANALYSIS_HELP["evtx"]) < 1300
    more = srv.HELP_MORE["evtx"]
    assert "events: PROVIDER:ID" in more and "clock_corrected: true" in more


def test_text_logs_help_says_what_group_does():
    text = srv.ANALYSIS_HELP["text-logs"]
    assert "group: true" in text and "wherever they are in one file" in text


def test_every_accepted_source_and_kind_of_these_two_is_named():
    for kind, values in (("execution", srv.EXECUTION_SOURCES), ("browser-history", srv.BROWSER_KINDS)):
        assert [v for v in values if v not in srv.ANALYSIS_HELP[kind].replace('":Host:"', "").split("kind are")[0]] == []
    assert "sources also takes bam and recentfilecache" in srv.ANALYSIS_HELP["execution"]
    assert "kinds also takes host" in srv.ANALYSIS_HELP["browser-history"]


@pytest.mark.parametrize("kind, column", [
    ("ext-deleted", "inode_in_use"), ("ext-deleted", "extents_zeroed"), ("hashset", "clusters_in_use"),
    ("mail", "filled_from_index"), ("nonzero-map", "not_live_first_bytes"), ("recycle-bin", "record_file_deleted"),
    ("prefetch", "executable_on_this_volume")])
def test_a_column_that_changes_how_a_row_reads_is_explained(kind, column):
    assert f"{column}:" in srv.ANALYSIS_HELP[kind]


def test_ranges_is_not_offered_as_a_way_to_narrow_a_capped_evtx_where():
    assert "ranges" not in srv._capped_note("evtx") and "providers" in srv._capped_note("evtx")
