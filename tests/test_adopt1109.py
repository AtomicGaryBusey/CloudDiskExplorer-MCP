"""cdexp adoptions of 2026-11-09 (cdexp 1438bb0..6c9aca6): ext-deleted's and ext-journal's journal_volume,
recycle-bin's path, timeline's clock_corrected, diff's into_images (and no next_calls from rows inside an image), the
mail-diff kind, cdexp_read_bytes' decode fat, cdexp_registry's exact names, system's profiles, and the help of the
features that are output only."""
from __future__ import annotations

import base64
import json

import pytest
from conftest import ToolFailed
from test_parity import _cdexp_kinds, _run
from test_round26 import _features, _post
from test_round28 import _real_features

import clouddiskexplorer_mcp.server as srv

ADOPTED = ("ext-external-journal", "recycle-bin-paths", "clock-corrected", "diff-into-images", "mail-diff",
           "fat-entries", "registry-case-duplicates", "system-profiles", "accounts-backup", "pcap-local",
           "check-archive-folder", "check-times-fat", "doc-meta-text", "ext-likely-seen", "ext-earlier-files",
           "ext-names-now", "on-volume-words", "at-ref", "fat-carved-ref", "ref-sequence")


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_job_options", "_job_wanted", "_offers", "_job_offers"):
        monkeypatch.setattr(srv, name, {})


@pytest.fixture
def saved(monkeypatch):
    async def names():
        return {"pc", "old"}

    monkeypatch.setattr(srv, "_saved_names", names)


def test_cdexp_declares_every_feature_adopted():
    real = _real_features(burns=True)
    for feature in ADOPTED:
        assert feature in real, feature


def test_the_new_options_are_cdexps():
    kinds = _cdexp_kinds()
    assert "journal_volume" in kinds["ext-deleted"] and "journal_volume" in kinds["ext-journal"]
    assert {"journal_volume"} == srv.ANALYSIS_OPTIONS["ext-journal"]
    assert "path" in kinds["recycle-bin"] and "path" in srv.ANALYSIS_OPTIONS["recycle-bin"]  # contents_info: 2026-11-12
    assert "clock_corrected" in kinds["timeline"] and "clock_corrected" in srv.ANALYSIS_OPTIONS["timeline"]
    assert "into_images" in kinds["diff"] and "into_images" in srv.ANALYSIS_OPTIONS["diff"]
    assert set(kinds["mail-diff"]) - {"format", "output"} == {"path"}
    assert srv.ANALYSIS_OPTIONS["mail-diff"] == {"path", "other_disk", "other_volume"}


# -- options, each refused without its feature --------------------------------------------------------------------------

@pytest.mark.parametrize("kind, options, feature", [
    ("ext-deleted", {"journal_volume": "3"}, "ext-external-journal"),
    ("ext-journal", {"journal_volume": "3"}, "ext-external-journal"),
    ("recycle-bin", {"path": "/Users/a/Desktop/$IAB12CD.txt"}, "recycle-bin-paths"),
    ("recycle-bin", {"path": ["/evidence"]}, "recycle-bin-paths"),
    ("timeline", {"clock_corrected": True}, "clock-corrected"),
    ("diff", {"other_disk": "old", "other_volume": "2", "into_images": True}, "diff-into-images"),
])
async def test_each_option_is_sent_where_declared_and_refused_without(call, monkeypatch, saved, kind, options,
                                                                      feature):
    sent = _post(monkeypatch)
    base = [k for k in srv.NEWER_KINDS if k == kind]  # the kind's own feature, where it has one
    _features(monkeypatch, base)
    with pytest.raises(ToolFailed, match=f"no {feature} support"):
        await _run(call, kind, options)
    assert not sent
    _features(monkeypatch, [*base, feature])
    await _run(call, kind, options)
    assert sent[-1][1] == options


@pytest.mark.parametrize("path", [[], " ", [""], ["", " "]])
async def test_a_blank_recycle_bin_path_is_left_out_not_sent(call, monkeypatch, path):
    # Review of 240b6d8 (1): cdexp reads [" "] as a file named " " and lists nothing; an older cdexp reads the bin.
    sent = _post(monkeypatch)
    _features(monkeypatch, ["recycle-bin"])
    out = await _run(call, "recycle-bin", {"path": path})
    assert sent[-1][1] == {} and out["ignored"] == ["path"] and out["ignored_note"] == srv.BLANK_PATH_IGNORED_NOTE


@pytest.mark.parametrize("kind, options", [
    ("recycle-bin", {}),
    ("timeline", {"clock_corrected": False}),
    ("diff", {"other_disk": "old", "other_volume": "2", "into_images": False}),
])
async def test_an_option_asking_for_nothing_needs_no_feature(call, monkeypatch, saved, kind, options):
    sent = _post(monkeypatch)
    _features(monkeypatch, [k for k in srv.NEWER_KINDS if k == kind])
    await _run(call, kind, options)
    assert sent[-1][1] == options


@pytest.mark.parametrize("kind, options, words", [
    ("ext-deleted", {"journal_volume": ""}, "ext-deleted journal_volume: the label"),
    ("ext-journal", {"journal_volume": 3}, "ext-journal journal_volume: the label"),
    ("ext-journal", {"journal_volume": "a\0b"}, "ext-journal journal_volume: the label"),
    ("timeline", {"clock_corrected": "yes"}, "timeline clock_corrected: true or false"),
    ("diff", {"other_disk": "old", "other_volume": "2", "into_images": 1}, "diff into_images: true or false"),
    ("recycle-bin", {"path": 5}, "recycle-bin path: a path or a list"),
    ("recycle-bin", {"path": [5]}, "recycle-bin path: a path or a list"),
])
async def test_bad_values_are_refused_before_anything_is_sent(call, monkeypatch, saved, kind, options, words):
    sent = _post(monkeypatch)
    _features(monkeypatch, _real_features(burns=True))
    with pytest.raises(ToolFailed, match=words):
        await _run(call, kind, options)
    assert not sent


# -- mail-diff --------------------------------------------------------------------------------------------------------

async def test_mail_diff_needs_its_feature_and_a_saved_other_disk(call, monkeypatch, saved):
    sent = _post(monkeypatch)
    _features(monkeypatch, [])
    with pytest.raises(ToolFailed, match="no mail-diff support.*5477eee"):
        await _run(call, "mail-diff", {"other_disk": "old", "other_volume": "2"})
    _features(monkeypatch, ["mail-diff"])
    for options, words in (({"other_volume": "2"}, "mail-diff needs other_disk and other_volume"),
                           ({"other_disk": "old"}, "mail-diff needs other_disk and other_volume"),
                           ({"other_disk": "https://x/y.vhd", "other_volume": "2"}, "other_disk must be a disk name"),
                           ({"other_disk": "old", "other_volume": "2", "hash": True}, "does not take hash")):
        with pytest.raises(ToolFailed, match=words):
            await _run(call, "mail-diff", options)
    assert not sent
    out = await _run(call, "mail-diff", {"other_disk": "old", "other_volume": "2", "path": "/Users/a/AppData"})
    assert sent[-1] == (("disks", "pc", "volumes", "2", "analysis", "mail-diff"),
                        {"other_disk": "old", "other_volume": "2", "path": "/Users/a/AppData"})
    assert out["sides"]["a"] == "pc / 2" and out["sides"]["b"] == "old / 2"
    assert "Message-ID" in out["sides"]["meaning"] and "live in pc / 2" in out["sides"]["meaning"]
    assert srv.RESULT_FORMATS["mail-diff"] == ["csv", "json"] and "mail-diff" in srv.ANALYSIS_HELP
    assert "mail-diff" in srv.AnalysisKind.__args__ and "mail-diff" not in srv.BASE_KINDS


def test_mail_diff_rows_offer_nothing():
    rows = [{"change": "added", "in_b": "/Users/a/AppData/Local/Microsoft/Outlook/a.ost :: Inbox",
             "subject": "x"}]
    assert srv._wanted_groups(rows, "mail-diff") == [([], set(), None, {})]


@pytest.mark.parametrize("path", ["/Users/a/AppData/Local/Microsoft/Windows/Burn/Burn/x.doc", "/x/cap.pcap",
                                  "/ProgramData/Microsoft/Search/Data/x"])
def test_diff_rows_inside_an_image_offer_nothing(path):
    # Each of these paths calls for an analysis wherever it lies; inside a changed image it lies in no volume here.
    outside = {"change": "added", "path": "/vm.vhd#" + path, "detail": "a file named with #"}
    inside = {**outside, "detail": srv.INSIDE_IMAGE + "; modified time"}
    assert srv._wanted_groups([outside], "diff")[1][0]  # "#" alone is part of a name: the row still calls
    assert [g[0] for g in srv._wanted_groups([inside], "diff")] == [[], []]


def test_inside_image_is_cdexps_detail():
    from conftest import CDEXP_SRC
    from conftest import cdexp_ops_text
    if not (CDEXP_SRC / "cdexp" / "ops.py").exists():
        pytest.skip("cdexp's source is not here")
    assert f'"detail": "{srv.INSIDE_IMAGE}"' in cdexp_ops_text()


# -- cdexp_read_bytes decode fat ----------------------------------------------------------------------------------------

def _bytes_route(monkeypatch, entries, data=b"\xe5" * 64):
    asked = []
    real = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] != "bytes":
            return await real(*segments, params=params)
        asked.append(dict(params or {}))
        out = {"volume": params.get("volume"), "offset": int(params["offset"]), "length": params["length"],
               "size": 1 << 20, "read": len(data), "base64": base64.b64encode(data).decode()}
        if params.get("decode") == "fat":
            out["fat_entries"] = entries
        return out, {}

    async def start(*_):
        return None

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_volume_start", start)
    return asked


async def test_decode_fat_needs_its_feature_and_gives_cdexps_entries(call, monkeypatch):
    entries = [{"offset": 4096, "state": "deleted", "short_name": "?ECRET  TXT", "long_name": "secret.txt"}]
    asked = _bytes_route(monkeypatch, entries)
    _features(monkeypatch, ["raw-read"])
    with pytest.raises(ToolFailed, match="no fat-entries support.*ce6b45b"):
        await call("cdexp_read_bytes", disk="pc", offset="4096", length=64, volume="1", decode="fat")
    assert not asked
    _features(monkeypatch, ["raw-read", "fat-entries"])
    out = await call("cdexp_read_bytes", disk="pc", offset="4096", length=64, volume="1", decode="fat")
    assert asked[-1]["decode"] == "fat" and asked[-1]["volume"] == "1"
    assert out["fat_entries"] == entries and out["fat_entries_total"] == 1 and "_untrusted" in out
    assert "hexdump" not in out and "next_offset" not in out and "ignored" not in out
    with pytest.raises(ToolFailed, match="decode reads one range"):
        await call("cdexp_read_bytes", disk="pc", runs="0+32;64+32", volume="1", decode="fat")
    given = await call("cdexp_read_bytes", disk="pc", offset="4096", length=64, volume="1", decode="fat",
                       encoding="base64")
    assert given["ignored"] == ["encoding"] and "base64" not in given


async def test_decode_fat_fits_a_page_and_resumes_at_an_entrys_first_slot(call, monkeypatch):
    entries = [{"offset": 4096 + 32 * i, "state": "live", "short_name": f"F{i:07d}TXT", "long_name": "n" * 200,
                "long_name_slots": 3} for i in range(600)]
    _bytes_route(monkeypatch, entries)
    _features(monkeypatch, ["raw-read", "fat-entries"])
    out = await call("cdexp_read_bytes", disk="pc", offset="4096", length=65536, volume="1", decode="fat")
    shown = len(out["fat_entries"])
    assert 0 < shown < 600 and srv._size(out) <= srv.PAGE_BUDGET and out["fat_entries_total"] == 600
    assert out["next_offset"] == entries[shown]["offset"] - 32 * 3
    assert "cut_to_fit" in out


async def test_decode_fat_resumes_before_the_long_name_slots(call, monkeypatch):
    # A page that ends right before an entry with long-name slots resumes at the first of them.
    entries = [{"offset": 8192, "state": "live", "short_name": "A" * 11, "pad": "x" * 39_000},
               {"offset": 8192 + 32 * 5, "state": "deleted", "short_name": "?B", "long_name_slots": 4}]
    _bytes_route(monkeypatch, entries)
    _features(monkeypatch, ["raw-read", "fat-entries"])
    out = await call("cdexp_read_bytes", disk="pc", offset="8192", length=4096, volume="1", decode="fat")
    assert len(out["fat_entries"]) == 1 and out["next_offset"] == 8192 + 32


async def test_decode_fat_without_entries_from_cdexp_is_an_error(call, monkeypatch):
    _bytes_route(monkeypatch, None)
    _features(monkeypatch, ["raw-read", "fat-entries"])
    with pytest.raises(ToolFailed, match="without fat_entries"):
        await call("cdexp_read_bytes", disk="pc", offset="0", length=32, decode="fat")


# -- cdexp_registry: exact names with registry-case-duplicates ----------------------------------------------------------

async def test_registry_reads_case_twins_exactly_where_cdexp_opens_names_exactly(call, monkeypatch):
    real = srv.client.get
    asked: list[str] = []

    async def get(*segments, params=None):
        if segments[-1] != "registry":
            return await real(*segments, params=params)
        key = "\\".join(json.loads(params["segments"])) if "segments" in params else params.get("key", "")
        asked.append(key)
        if key == "Uninstall":
            return {"path": key, "written": None, "values": [],
                    "subkeys": [{"name": n, "written": None, **({"case_duplicate": True} if n.upper() == "RUN" else {})}
                                for n in ("Run", "RUN", "Same", "Same")]}, {}
        return {"path": key, "written": None, "subkeys": [], "values": [{"name": "v", "type": "REG_SZ", "data": key}]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, ["registry", "registry-segments", srv.REG_CASE_FEATURE])
    out = await call("cdexp_registry", disk="ntfs", volume="0", hive="/x", key="Uninstall", subkey_values=True)
    run, upper, same, again = out["subkeys"]
    assert [v["data"] for v in run["values"]] == ["Uninstall\\Run"] and run["case_duplicate"] is True
    assert [v["data"] for v in upper["values"]] == ["Uninstall\\RUN"]
    assert same["values_error"] == again["values_error"] == srv.REG_SUBKEY_NOTES["same"]
    assert asked == ["Uninstall", "Uninstall\\Run", "Uninstall\\RUN"]


# -- system's profiles, accounts' backup, and the help ------------------------------------------------------------------

async def test_system_profiles_get_utc_times_and_are_trimmed_as_a_list(call, monkeypatch):
    real = srv.client.get
    ns = 1_262_304_000_000_000_000  # 2010-01-01T00:00:00Z

    async def get(*segments, params=None):
        if segments[-1] != "system":
            return await real(*segments, params=params)
        return {"found": [{"location": "system", "product": "Windows 7", "programs": [],
                           "profiles": [{"sid": "S-1-5-21-1-1000", "path": "C:\\Users\\a", "written": ns,
                                         "loaded": ns, "unloaded": None, "service": None, "backup": False,
                                         "user": "a"}] * 400}]}, {}

    async def none(*_):
        return {}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_sticky_present", none)
    _features(monkeypatch, ["system"])
    out = await call("cdexp_system", disk="pc", volume="2")
    profile = out["found"][0]["profiles"][0]
    assert profile["loaded_utc"] == profile["written_utc"] == "2010-01-01T00:00:00Z"
    assert profile["unloaded_utc"] is None
    assert out["found"][0]["profiles_total"] == 400 and srv._size(out) <= srv.PAGE_BUDGET


async def test_the_descriptions_name_the_new_fields():
    tools = {t.name: t for t in await srv.mcp.list_tools()}
    assert "since_backup" in tools["cdexp_accounts"].description
    assert "profiles" in tools["cdexp_system"].description and "loaded" in tools["cdexp_system"].description
    assert "case_duplicate" in tools["cdexp_registry"].description
    stat_path = json.dumps(tools["cdexp_stat"].input_schema["properties"]["path"])
    for words in ("@SEGMENT-SEQUENCE", "ref-sequence", "fat-carved-ref", "@at:OFFSET", "at-ref"):
        assert words in stat_path
    assert "fat-entries" in json.dumps(tools["cdexp_read_bytes"].input_schema)
    for tool in tools.values():
        assert len(tool.description or "") < 1848, tool.name


@pytest.mark.parametrize("kind, words", [
    ("recycle-bin", ("recycle-bin-paths", "928ad14", "refused without it")),
    ("check-times", ("check-times-fat", "8ce3442", "a day on FAT, 2 s on exFAT")),
    ("ext-deleted", ("journal_volume", "ext-external-journal", "likely_seen", "earlier_file",
                     "earlier_files_omitted", "names_now", "never set likely_name")),
    ("ext-journal", ("journal_volume", "ext-external-journal")),
    ("timeline", ("clock_corrected", "clock-corrected", "inference")),
    ("clock-changes", ("wrong_since", "logged_again")),
    ("check-archive", ("check-archive-folder", "10,000 files and 200 archives", "archive names its own")),
    ("diff", ("into_images", "diff-into-images", "IMAGE#PATH", "No next_calls")),
    ("pcap", ("pcap-local", "local_side", "local_from", "flows_local", "Never guessed")),
    ("doc-meta", ("doc-meta-text", "text_preview")),
    ("search-index", ("live", "missing", "on-volume-words")),
    ("installs", ("missing", "on-volume-words")),
    ("spotlight", ("live, missing or renamed",)),
])
def test_the_help_names_each_adoption(kind, words):
    for word in words:
        assert word in srv.ANALYSIS_HELP[kind], (kind, word)
    if kind in ("recycle-bin", "ext-journal"):
        assert "No options." not in srv.ANALYSIS_HELP[kind]


async def test_decode_fat_names_an_oversized_entrys_offset_and_how_to_read_it(call, monkeypatch):
    # Review of 240b6d8 (2): one "long name only" row of 26,624 characters; _fit's placeholder pointed at cdexp_stat.
    entries = [{"offset": 12288, "state": "long name only", "slots": 2048, "long_name": "\u4e00" * 26_624},
               {"offset": 12288 + 65536, "state": "empty", "slots": 4}]
    _bytes_route(monkeypatch, entries)
    _features(monkeypatch, ["raw-read", "fat-entries"])
    out = await call("cdexp_read_bytes", disk="pc", offset="12288", length=65536, volume="1", decode="fat")
    assert out["fat_entries"] == [{"offset": 12288, "state": "long name only", "slots": 2048,
                                   "oversized": srv.FAT_ENTRY_OVERSIZED}]
    assert "cdexp_stat" not in json.dumps(out) and out["next_offset"] == 12288 + 65536
    _bytes_route(monkeypatch, entries[:1])
    alone = await call("cdexp_read_bytes", disk="pc", offset="12288", length=65536, volume="1", decode="fat")
    assert alone["fat_entries"][0]["offset"] == 12288 and "next_offset" not in alone


@pytest.mark.parametrize("kind, never", [("timeline", "clock_corrected"), ("ext-journal", "journal_volume"),
                                         ("ext-deleted", "journal_volume"), ("diff", "into_images")])
def test_the_capped_note_never_names_an_option_that_reads_more(kind, never):
    # Review of 240b6d8 (3): none of them gives fewer rows.
    assert never not in srv._capped_note(kind)


async def test_mail_diff_names_each_sides_index_gaps_and_what_moved_covers(call, monkeypatch, saved):
    # Review of 240b6d8 (5): stores in a folder an index could not read go missing, and read as added or removed.
    _post(monkeypatch)
    _features(monkeypatch, ["mail-diff"])
    monkeypatch.setattr(srv, "_incomplete", {("old", "2"): {"index_job": "1-4", "unreadable_dirs": 2, "paths": ["/x"]}})
    out = await _run(call, "mail-diff", {"other_disk": "old", "other_volume": "2"})
    assert set(out["index_warning"]) == {"b"} and out["index_warning"]["b"]["unreadable_dirs"] == 2
    monkeypatch.setattr(srv, "_incomplete", {})
    assert "index_warning" not in await _run(call, "mail-diff", {"other_disk": "old", "other_volume": "2"})
    # Review of 240b6d8 (4): cdexp's moved also covers a copy deleted on one side only, in the same folder.
    assert "deleted copy on one side only" in out["sides"]["meaning"]
    assert "also reads as moved" in srv.ANALYSIS_HELP["mail-diff"]


async def test_blind_mode_learns_an_other_disk_given_as_an_option(call, monkeypatch, saved):
    # Review of 240b6d8 (7): diff's and mail-diff's other_disk is inside options, where the learning never looked.
    forced: list[bool] = []

    async def learn(force=False):
        forced.append(force)

    _post(monkeypatch)
    _features(monkeypatch, ["mail-diff"])
    monkeypatch.setattr(srv, "_hide_sources", lambda: True)
    monkeypatch.setattr(srv, "_saved_sources", {"pc": "a"})
    monkeypatch.setattr(srv, "_learn_sources", learn)
    await _run(call, "mail-diff", {"other_disk": "old", "other_volume": "2"})
    assert forced[0] is True
    monkeypatch.setattr(srv, "_saved_sources", {"pc": "a", "old": "b"})
    await _run(call, "mail-diff", {"other_disk": "old", "other_volume": "2"})
    assert forced[-1] is False


def test_rows_inside_an_image_reach_no_sides_files():
    # Review of 240b6d8 (6): the per-file offer memory (pcap, sticky-notes) reads each side's rows from _diff_groups,
    # so a capture inside a changed image is no file of either side (it lies in no volume here).
    srv._job_options["9-2"] = {"other_disk": "old", "other_volume": "2"}
    row = {"change": "added", "path": "/vm.vhd#/x/cap.pcap", "file_type": "pcap capture"}
    inside = {**row, "detail": srv.INSIDE_IMAGE + "; modified time"}
    groups = srv._diff_groups([row, inside, {**inside, "change": "removed"}], "9-2", {})
    assert [rows for rows, _ in groups] == [[], [row]]
