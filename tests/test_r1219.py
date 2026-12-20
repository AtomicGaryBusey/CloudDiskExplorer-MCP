"""Round r1219's server items (section 4a of scores/r1219)."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv


# -- item 2: the FILE_DELETE note for reason with lifecycles too -----------------------------------------------------

@pytest.mark.parametrize("options, noted", [
    ({"lifecycles": True, "reason": "FILE_DELETE"}, True),
    ({"lifecycles": True, "reason": ["usn_reason_file_delete"]}, True),
    ({"reason": "FILE_DELETE"}, False),  # without lifecycles reason picks records, not whole lifecycles
    ({"lifecycles": True, "reason": "RENAME_NEW_NAME"}, False),
])
def test_reason_naming_file_delete_with_lifecycles_says_what_it_leaves_out(monkeypatch, options, noted):
    monkeypatch.setitem(srv._job_options, "1-7", options)
    assert (srv._journal_under("journal", "1-7").get("lifecycle_reason_note") == srv.LIFECYCLE_DELETE_NOTE) is noted


# -- item 3: a subkey's long value cut where other subkeys share the page ---------------------------------------------

async def test_a_subkeys_long_value_is_cut_with_a_call_reading_the_subkey_alone(call, monkeypatch):
    import json
    from test_adopt1109 import _features
    blob = "CD" * 3000

    async def get(*segments, params=None):
        key = "\\".join(json.loads(params["segments"])) if "segments" in params else params.get("key", "")
        if key == "Certs":
            return {"path": key, "written": None, "values": [],
                    "subkeys": [{"name": n, "written": None} for n in ("A", "B")]}, {}
        return {"path": key, "written": None, "subkeys": [],
                "values": [{"name": "Blob", "type": "REG_BINARY", "data": blob}]}, {}
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, ["registry", "registry-segments"])
    out = await call("cdexp_registry", disk="pc", volume="1", hive="/h", key="Certs", subkey_values=True)
    a, b = out["subkeys"]
    value = b["values"][0]
    assert value["data"] == blob[:srv.REG_VALUE_CHARS] + srv.CELL_CUT_MARK and value["data_cut"] == ["data"]
    assert value["read_call"]["arguments"] == {"disk": "pc", "volume": "1", "hive": "/h", "key": "Certs",
                                               "subkey_values": True, "subkey_offset": 1, "limit": 1}
    alone = await call("cdexp_registry", **value["read_call"]["arguments"])
    assert alone["subkeys"][0]["values"][0]["data"] == blob


# -- item 10: the whole-journal refusal says what does not narrow the read --------------------------------------------

def test_the_whole_journal_refusal_names_what_does_not_narrow_it():
    text = srv.COST_REFUSED["journal"]
    assert "reason, lifecycle_reason and exclude" in text and "do not narrow the read" in text


# -- item 8: a job finished after cdexp_flagged gives its own flags inline ---------------------------------------------

def test_a_late_job_gives_its_own_flags_inline(monkeypatch):
    done = {"kind": "analysis", "status": "done", "id": "1-5"}
    srv._flagged_seen[1] = {"1-1"}
    monkeypatch.setitem(srv._flag_checked, "1-5", [{"flag": "disc_burns", "count": 4, "drive_events": 6}])
    out = srv._flagged_since(done)
    assert out["flags_here"] == [{"flag": "disc_burns", "count": 4, "drive_events": 6}]
    assert out["flags_here_notes"] == {"disc_burns": srv.FLAG_NOTES["disc_burns"]}
    monkeypatch.setitem(srv._flag_checked, "1-5", [])
    assert "flags_here" not in srv._flagged_since(done)


# -- item 1: every google-drive job counts and flags its files with a checksum ---------------------------------------

def test_a_drive_job_counts_its_files_with_a_checksum():
    rows = [{"source": "snapshot.db", "event": "cloud entry", "name": "a", "doc_id": "d1", "checksum": "c1"},
            {"source": "snapshot.db", "event": "cloud entry", "name": "a", "doc_id": "d1", "checksum": "c1"},
            {"source": "snapshot.db", "event": "local entry", "name": "b", "checksum": "c2", "state": "deleted"},
            {"source": "sync_log.log", "event": "sync", "name": "c"}]
    assert srv.ROW_COUNTERS["google-drive"](rows) == {"drive_files_with_checksum": 2}
    assert srv.ROW_COUNT_NOTES["drive_files_with_checksum"] == srv.DRIVE_CHECKSUM_FILES_NOTE
    assert "drive_files_with_checksum" in srv.ROW_COUNTS_TOP
    flags = srv._flags_of({"analysis": "google-drive", "id": "1-1", "drive_files_with_checksum": 2}, {})
    assert {"flag": "drive_files_with_checksum", "count": 2} in flags
    assert srv.FLAG_NOTES["drive_files_with_checksum"] == srv.DRIVE_CHECKSUM_FILES_NOTE
    assert "checksum (MD5)" in srv.NEXT_WHY["google-drive-shadow"]


# -- item 5: a mail message is cut only where the cut saves most of it ---------------------------------------------

async def test_a_mail_message_a_little_long_is_kept_whole(monkeypatch):
    from test_round25 import _done
    from test_r1216 import _job
    _job(monkeypatch, [{"subject": "s"}], "mail", ["mail"])
    # Each store's note differs: round r1221 folds notes said of several stores first.
    medium = "; ".join(f"/x/{i}/Inbox.dbx: {i} message(s)" for i in range(60))  # about 1,600 characters
    assert srv.MAIL_MESSAGE_KEEP < len(medium) <= srv.MAIL_MESSAGE_CUT_FROM
    out = await srv._finished({**_done("mail"), "message": medium})
    assert out["message"] == medium and "message_cut" not in out
    long = "; ".join(f"folder {i}: {i} message(s)" for i in range(200))  # round r1223: no single store's notes
    assert len(long) > srv.MAIL_MESSAGE_CUT_FROM
    assert (await srv._finished({**_done("mail"), "message": long}))["message_cut"] == len(long)


# -- item 11: a page's repeated utc_offsets given once ----------------------------------------------------------------

def test_repeated_utc_offsets_are_given_once():
    same = {"btime": 240, "mtime": 240, "atime": 240}
    other = {"btime": 0, "mtime": 0, "atime": 0}
    shaped = [{"path": "/c", "utc_offsets": other}, {"path": "/a", "utc_offsets": same},
              {"path": "/b", "utc_offsets": dict(same)}, {"path": "/d"}]
    out = srv._fold_offsets(shaped)  # round r1220, item 2: the commonest value, not the first entry's
    assert out[0]["utc_offsets"] == other and out[1]["utc_offsets"] == same
    assert out[2]["utc_offsets"] == srv.OFFSETS_SAME and "utc_offsets" not in out[3]
    page = srv._entries_as_table({"entries": out}, False)
    assert page["utc_offsets_folded"] == 1 and page["utc_offsets_folded_note"] == srv.OFFSETS_FOLDED_NOTE


# -- item 6: per_store named from per_store_folder on a mail page ---------------------------------------------------

def test_per_store_is_named_from_its_folder():
    folder = "/Documents and Settings/Mr. Evil/Local Settings/Application Data/Identities/{X}/Microsoft/Outlook Express"
    summary = {"per_store_folder": folder,
               "per_store": [{"store": folder + "/Inbox.dbx", "index": 1}, {"store": "/other/x.dbx", "index": 2}]}
    named, count = srv._per_store_named(summary)
    assert count == 1 and named[0] == {"store": "Inbox.dbx", "index": 1} and named[1]["store"] == "/other/x.dbx"
    assert srv._per_store_named({"per_store": summary["per_store"]}) == (summary["per_store"], 0)
    beside = {"per_store_folder": "/a/Mail", "per_store": [{"store": "/a/Mail2/x.dbx", "index": 1}]}
    assert srv._per_store_named(beside) == (beside["per_store"], 0)  # a folder only sharing the name's start


async def test_a_mail_page_names_its_stores_but_matches_whole_paths(call, monkeypatch):
    from test_round26 import _job as job26
    from test_r1203 import FsVolume
    folder = "/a/very/long/identity/folder/Outlook Express"
    rows = [{"store": folder + "/Inbox.dbx", "subject": "a"}, {"store": folder + "/Sent Items.dbx", "subject": "b"}]
    summary = {"per_store_folder": folder, "per_store": [{"store": folder + "/Inbox.dbx", "index": 1},
                                                         {"store": folder + "/Sent Items.dbx", "index": 2}]}
    job26(monkeypatch, rows, "mail", ["mail"], FsVolume("ntfs"), summary=summary)
    out = await call("cdexp_job_results", job_id="1-1")
    assert [e["store"] for e in out["summary"]["per_store"]] == ["Inbox.dbx", "Sent Items.dbx"]
    assert out["per_store_named_note"] == srv.PER_STORE_NAMED_NOTE
    assert out["rows"][0]["store"] == folder + "/Inbox.dbx"  # the rows keep the whole path
    srv._notes_given.clear()
    matched = await call("cdexp_job_results", job_id="1-1", where={"store": {"in": ["2"]}})
    assert matched["matched"] == 1  # store numbers still read as the whole paths


# -- item 4: ext-deleted takes uid (cdexp 4d7a9c4c, ext-deleted-uid) -----------------------------------------------

@pytest.mark.parametrize("uid", [0, 1000, [1000, 113]])
def test_ext_deleted_takes_uid(uid):
    srv._check_r1203_options("ext-deleted", {"uid": uid})


@pytest.mark.parametrize("uid", [-1, 2 ** 32, True, "1000", [], list(range(1001)), [1.5]])
def test_ext_deleted_refuses_a_bad_uid(uid):
    with pytest.raises(srv.ToolError, match="ext-deleted uid"):
        srv._check_r1203_options("ext-deleted", {"uid": uid})


def test_ext_deleted_uid_is_gated_and_in_the_help():
    assert "uid" in srv.ANALYSIS_OPTIONS["ext-deleted"]
    assert srv.R1203_OPTIONS[("ext-deleted", "uid")] == ("ext-deleted-uid", "4d7a9c4c")
    assert "ext-deleted-uid" in srv.ANALYSIS_HELP["ext-deleted"]


# -- item 12 (part): names asked of lnk read as its columns ---------------------------------------------------------

def test_lnk_aliases_name_cdexps_columns():
    import conftest
    text = (conftest.CDEXP_SRC / "cdexp" / "ops.py").read_text(encoding="utf-8")
    for alias in ("target_mtime", "target_btime", "target_atime", "lnk_btime", "lnk_mtime", "lnk_atime", "size"):
        target = srv.COLUMN_ALIASES["lnk"][alias]
        assert f'"{target}"' in text, target
    assert srv.COLUMN_ALIASES["lnk"]["size"] == "target_size"


# -- item 12 (part): a capped where that matched nothing says so first ---------------------------------------------

async def test_a_capped_where_with_no_match_leads_with_the_cap(call, monkeypatch):
    from test_round20 import _job
    rows = [{"n": i, "reason": "DATA_EXTEND"} for i in range(150)] + [{"n": 150, "reason": "FILE_DELETE"}]
    _job(monkeypatch, rows, "journal")
    monkeypatch.setattr(srv, "JOB_ROWS_READ_MAX", 100)
    monkeypatch.setattr(srv, "RESULT_MAX", 50)
    out = await call("cdexp_job_results", job_id="1-1", where={"reason": "delete"})
    keys = [k for k in out if k != "_untrusted"]
    assert keys[:2] == ["capped", "matched"] and out["matched"] == 0 and "capped_note" in keys[:5]
    some = await call("cdexp_job_results", job_id="1-1", where={"reason": "extend"})
    assert [k for k in some if k != "_untrusted"][0] != "capped"  # a match: the order stays


# -- cdexp c1953f7a (prefetch-files-matching): prefetch takes files_matching -----------------------------------------

@pytest.mark.parametrize("value", ["*\\\\CHAT*", ["*.TXT", "*\\\\TEMP\\\\*"]])
def test_prefetch_takes_files_matching(value):
    srv._check_r1203_options("prefetch", {"files_matching": value})


@pytest.mark.parametrize("value", [3, [1], ["x"] * 65, [""]])
def test_prefetch_refuses_a_bad_files_matching(value):
    with pytest.raises(srv.ToolError, match="files_matching"):
        srv._check_r1203_options("prefetch", {"files_matching": value})


def test_files_matching_is_gated_and_in_the_help():
    assert srv.R1203_OPTIONS[("prefetch", "files_matching")] == ("prefetch-files-matching", "c1953f7a")
    text = srv.ANALYSIS_HELP["prefetch"]
    assert "files_matching" in text and "executable_candidates_here" in text
