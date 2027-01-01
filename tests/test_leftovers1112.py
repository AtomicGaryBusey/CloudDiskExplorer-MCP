"""The eval scorers' leftover server fixes (backlog 2026-11-12; r1110b section 4 items 6, 7 and 9, r1110c section 4
items 6 and 8): execution's hives once a page, nearer column names, a long raw read cut with next_offset, find's offset
past its matches, lenient base64, an oversized analysis row, the registry's logs not applied, columns_only's ignored
first, and doc-meta by_content over a wide folder gated."""
from __future__ import annotations

import base64

import pytest
from conftest import ToolFailed, cost_token
from test_adopt1109 import _bytes_route
from test_round26 import _features, _job
from test_round28 import _generation
from test_round38 import _registry

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_cost_tokens", "_job_options", "_results_read",
                 "_row_counts_cache"):
        monkeypatch.setattr(srv, name, {})


# -- execution: time_is and artifact out of the defaults, the hives once a page --------------------------------------

def _exec(source: str, user: str | None, hive: str, n: int) -> dict:
    return {"source": source, "path": f"C:\\Program Files\\app{n}.exe", "time": "2020-01-01T00:00:00Z",
            "time_is": srv.EXECUTION_TIME_IS[source], "run_count": n, "focus_count": 1, "focus_time_ms": 5,
            "position": None, "sha1": None, "size": None, "link_date": None, "user": user, "artifact": hive,
            "key": "Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\UserAssist\\{GUID}\\Count", "note": None}


USER_A = "/Users/a/NTUSER.DAT"
USER_B = "/Users/b/NTUSER.DAT"
SYSTEM = "/Windows/System32/config/SYSTEM"


async def test_execution_pages_give_each_hive_once(call, monkeypatch):
    rows = [_exec("userassist", "a", USER_A, i) for i in range(3)] + [_exec("userassist", "b", USER_B, 9),
                                                                       _exec("shimcache", None, SYSTEM, 7)]
    _job(monkeypatch, rows, "execution", [])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1")
    assert "artifact" not in out["columns_default"] and "time_is" not in out["columns_default"]
    assert all("artifact" not in r and "time_is" not in r and "key" not in r for r in out["rows"])
    assert out["artifacts"] == [{"source": "userassist", "user": "a", "artifact": USER_A},
                                {"source": "userassist", "user": "b", "artifact": USER_B},
                                {"source": "shimcache", "user": None, "artifact": SYSTEM}]
    assert out["execution_note"] == srv.EXECUTION_DEFAULT_NOTE
    for source, meaning in srv.EXECUTION_TIME_IS.items():
        assert source in srv.EXECUTION_DEFAULT_NOTE and meaning.split()[-1] in srv.EXECUTION_DEFAULT_NOTE


async def test_the_hives_are_those_of_the_rows_shown(call, monkeypatch):
    rows = [_exec("userassist", "a", USER_A, 1), _exec("userassist", "b", USER_B, 2)]
    _job(monkeypatch, rows, "execution", [])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", limit=1)
    assert out["artifacts"] == [{"source": "userassist", "user": "a", "artifact": USER_A}]


async def test_one_source_and_user_from_two_hives_shows_artifact_on_each_row(call, monkeypatch):
    rows = [_exec("shimcache", None, SYSTEM, 1), _exec("shimcache", None, "/Windows.old" + SYSTEM, 2)]
    _job(monkeypatch, rows, "execution", [])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1")
    assert "artifacts" not in out and out["columns_default"][-1] == "artifact"
    assert [r["artifact"] for r in out["rows"]] == [SYSTEM, "/Windows.old" + SYSTEM]


async def test_execution_columns_asked_for_get_no_hives(call, monkeypatch):
    _job(monkeypatch, [_exec("userassist", "a", USER_A, 1)], "execution", [])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", columns=["path", "artifact"])
    assert "artifacts" not in out and "execution_note" not in out and out["rows"][0]["artifact"] == USER_A


async def test_the_hives_leave_room_on_a_full_page(call, monkeypatch):
    rows = [_exec("userassist", f"u{i}", f"/Users/u{i}/NTUSER.DAT" + "x" * 300, i) for i in range(200)]
    _job(monkeypatch, rows, "execution", [])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", limit=200)
    assert out.get("stopped") == "page_budget" and len(out["artifacts"]) == len(out["rows"])
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET + 3000


def test_the_hives_of_rows():
    assert srv._execution_artifacts([]) == []
    rows = [_exec("bam", "S-1", SYSTEM, 1), _exec("bam", "S-2", SYSTEM, 2), _exec("bam", "S-1", SYSTEM, 3)]
    assert len(srv._execution_artifacts(rows)) == 2
    assert srv._execution_artifacts([*rows, _exec("bam", "S-2", "/other", 4)]) is None


# -- unknown columns: nearer names -------------------------------------------------------------------------------------

async def test_browser_history_visit_time_is_read_as_time(call, monkeypatch):
    _job(monkeypatch, [{"browser": "x", "time": "2020-01-01T00:00:00Z", "url": "u", "database": "/h"}],
         "browser-history", [])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", columns=["visit_time", "url"])
    assert out["columns_read_as"] == {"visit_time": "time"} and out["rows"][0]["time"] == "2020-01-01T00:00:00Z"
    refused = None
    try:
        await call("cdexp_job_results", job_id="1-1", where={"source": "x"})
    except ToolFailed as exc:
        refused = str(exc)
    assert refused and "browser (which browser) or database" in refused


async def test_prefetch_previous_runs_is_read_as_run_times(call, monkeypatch):
    _job(monkeypatch, [{"executable": "A.EXE", "run_times": ["t1"], "last_run": "t0"}], "prefetch", [])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", columns=["executable", "previous_runs"])
    assert out["columns_read_as"] == {"previous_runs": "run_times"} and out["rows"][0]["run_times"] == ["t1"]


@pytest.mark.parametrize("analysis, own", [("lnk", "lnk"), ("jumplists", "jumplist")])
async def test_a_where_on_path_names_the_shortcut_and_its_target(call, monkeypatch, analysis, own):
    _job(monkeypatch, [{own: "/Users/a/x", "target_path": "C:\\y", "user": "a"}], analysis, [])
    _generation(monkeypatch)
    with pytest.raises(ToolFailed) as failed:
        await call("cdexp_job_results", job_id="1-1", where={"path": {"any": ["/Recent/"]}})
    assert f"'path': {own} (the" in str(failed.value) and "or target_path (what" in str(failed.value)


# -- read_bytes over 64 KiB --------------------------------------------------------------------------------------------

async def test_a_long_raw_read_is_cut_with_next_offset(call, monkeypatch):
    asked = _bytes_route(monkeypatch, None, data=b"A" * srv.RAW_MAX)
    _features(monkeypatch, ["raw-read"])
    out = await call("cdexp_read_bytes", disk="pc", offset="4096", length=200_000, encoding="base64")
    assert asked[-1]["length"] == srv.RAW_MAX and out["length"] == srv.RAW_MAX
    assert out["length_cut"] == {"asked": 200_000, "read_at_most": srv.RAW_MAX}
    assert list(out).index("length_cut") < list(out).index("read") and out["next_offset"] <= 4096 + srv.RAW_MAX
    assert out["length_cut_note"] == srv.LENGTH_CUT_NOTE.format(most=srv.RAW_MAX)


async def test_a_raw_read_cut_at_the_end_has_no_next_offset(call, monkeypatch):
    _bytes_route(monkeypatch, None, data=b"A" * 100)
    _features(monkeypatch, ["raw-read"])
    out = await call("cdexp_read_bytes", disk="pc", offset="4096", length=srv.RAW_MAX + 1, encoding="base64")
    assert "length_cut" in out and "next_offset" not in out


async def test_a_raw_read_within_the_limit_is_not_cut(call, monkeypatch):
    _bytes_route(monkeypatch, None, data=b"A" * srv.RAW_MAX)
    _features(monkeypatch, ["raw-read"])
    out = await call("cdexp_read_bytes", disk="pc", offset="0", length=srv.RAW_MAX, encoding="base64")
    assert "length_cut" not in out and out["length"] == srv.RAW_MAX


@pytest.mark.parametrize("extra, words", [({}, "a hexdump holds at most"),
                                          ({"decode": "fat"}, "decode one range of at most that")])
async def test_a_long_hexdump_or_decode_is_refused_in_words(call, monkeypatch, extra, words):
    asked = _bytes_route(monkeypatch, [])
    _features(monkeypatch, ["raw-read", "fat-entries"])
    with pytest.raises(ToolFailed, match=words):
        await call("cdexp_read_bytes", disk="pc", offset="0", length=srv.RAW_MAX + 1, **extra)
    assert not asked


# -- find: an offset past the matches ------------------------------------------------------------------------------------

def _found(monkeypatch, rows):
    async def select(*_args, **_kw):
        return rows, False, True

    monkeypatch.setattr(srv, "_select", select)
    _features(monkeypatch, [])


@pytest.mark.parametrize("offset, noted", [(3, True), (9, True), (2, False), (0, False)])
async def test_find_says_when_its_offset_is_past_the_matches(call, monkeypatch, offset, noted):
    _found(monkeypatch, [{"path": f"/f{i}", "kind": "file", "size": 1} for i in range(3)])
    out = await call("cdexp_find", disk="ntfs", volume="0", offset=offset)
    assert ("past_end_note" in out) is noted
    if noted:
        assert out["past_end_note"] == srv.FIND_PAST_END_NOTE.format(offset=offset, n=3) and out["entries"] == []


async def test_find_with_nothing_matched_gives_no_past_end_note(call, monkeypatch):
    _found(monkeypatch, [])
    assert "past_end_note" not in await call("cdexp_find", disk="ntfs", volume="0", offset=5)


# -- decode_text: base64 with characters outside its alphabet --------------------------------------------------------

PART_A, PART_B = base64.b64encode(b"first part:!").decode(), base64.b64encode(b" second").decode()


async def test_a_dot_inside_base64_is_named_and_lenient_skips_it(call):
    text = PART_A + "." + PART_B
    with pytest.raises(ToolFailed) as failed:
        await call("cdexp_decode_text", text=text, as_="base64")
    message = str(failed.value)
    assert f"1 character(s) outside it, the first at character {len(PART_A) + 1}" in message
    assert "lenient: true" in message and PART_B not in message  # fixed words, never the text
    out = await call("cdexp_decode_text", text=text, as_="base64", lenient=True)
    assert out["data"] == "first part:! second" and out["skipped"] == 1 and out["skipped_note"] == srv.SKIPPED_NOTE
    plain = await call("cdexp_decode_text", text=PART_A, as_="base64", lenient=True)
    assert "skipped" not in plain


async def test_base64url_lenient_keeps_its_own_alphabet(call):
    out = await call("cdexp_decode_text", text="aGk_-.aGk", as_="base64url", lenient=True)
    assert out["skipped"] == 1 and out["decoded_bytes"] == 6


async def test_an_inner_padding_says_to_decode_each_part(call):
    with pytest.raises(ToolFailed, match="an = before the end, or more than two at it"):
        await call("cdexp_decode_text", text="aGk=aGk=", as_="base64")


async def test_lenient_is_for_base64_only(call):
    with pytest.raises(ToolFailed, match="lenient is for base64"):
        await call("cdexp_decode_text", text="4142", as_="hex", lenient=True)
    assert (await call("cdexp_decode_text", text="4142", as_="hex"))["data"] == "AB"


# -- an analysis row too large for a page -------------------------------------------------------------------------------

async def test_an_oversized_row_keeps_its_short_cells_and_says_how_to_read_it(call, monkeypatch):
    row = {"executable": "A.EXE", "run_count": 3, "deleted": False, "missing": None, "files": "F" * 60_000,
           "volumes": ["x"] * 5}
    _job(monkeypatch, [row], "prefetch", [])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", columns=["executable", "run_count", "files", "deleted",
                                                                 "missing", "volumes"])
    assert out["rows"] == [{"executable": "A.EXE", "run_count": 3, "deleted": False, "missing": None,
                            "oversized": srv.JOB_ROW_OVERSIZED}]
    assert "cdexp_stat" not in srv.JOB_ROW_OVERSIZED


def test_an_oversized_row_of_many_short_cells_is_the_note_alone():
    row = {f"c{i}": "v" * srv.JOB_ROW_SHORT for i in range(400)}
    assert srv._fit([row], 20_000, rows=True) == [{"oversized": srv.JOB_ROW_OVERSIZED}]
    keep = {"c": "v" * srv.JOB_ROW_SHORT, "d": "v" * (srv.JOB_ROW_SHORT + 1), "e": 1.5}
    assert srv._fit([{**keep, "pad": "p" * 50_000}], 20_000, rows=True)[0] == {
        "c": keep["c"], "e": 1.5, "oversized": srv.JOB_ROW_OVERSIZED}


def test_a_file_entry_keeps_its_stat_pointer():
    entry = {"path": "/a", "ref": 5, "kind": "file", "pad": "p" * 50_000}
    assert srv._fit([entry], 20_000)[0]["oversized"].endswith("cdexp_stat shows all of it")


# -- registry: logs not applied ----------------------------------------------------------------------------------------

NOT_APPLIED = ("the logs hold entries 12 to 14, which do not follow the hive's secondary sequence number (9), so none "
               "was applied; Windows may have rewritten the hive since")
ARGS = {"disk": "ntfs", "volume": "0", "hive": "/NTUSER.DAT", "key": "Software/X"}


@pytest.mark.parametrize("notes, noted", [([NOT_APPLIED], True), (["log entries 3 to 4 were not applied: entry 2 "
                                                                    "is missing or damaged"], False), ([], False)])
async def test_the_plain_reading_says_what_out_of_sequence_would_change(call, monkeypatch, notes, noted):
    _features(monkeypatch, ["registry", srv.REG_UNORDERED_FEATURE])
    _registry(monkeypatch, [], None, {"format": "new", "applied": 0, "out_of_sequence": False, "notes": notes})
    out = await call("cdexp_registry", **ARGS)
    # Round r1204, item 4: where the key was read again and compared, the note is the short one; round r1222, item
    # 11: where the comparison found no difference, none.
    if out.get("out_of_sequence_differs") is False:
        assert "not_applied_note" not in out
    else:
        expected = srv.REG_NOT_APPLIED_SHORT if "out_of_sequence_differs" in out else srv.REG_NOT_APPLIED_NOTE
        assert (out.get("not_applied_note") == expected) is noted
    assert "out_of_sequence: true" in srv.REG_NOT_APPLIED_NOTE


NEWER = ("the hive's last write did not finish, and its logs' entries 12 to 14 do not follow the hive's secondary sequence "
         "number (9). They are applied, because they are newer than the hive: a key written 2026-12-31 10:00, the hive's last 09:00")


@pytest.mark.parametrize("asked", [False, True])
@pytest.mark.parametrize("notes, said", [([NEWER], "REG_NEWER_NOTE"), (["other", NEWER], "REG_NEWER_NOTE"), ([], None), (None, None),
                                         ([5], None)])
async def test_entries_applied_as_newer_are_not_called_unverified(call, monkeypatch, asked, notes, said):
    _features(monkeypatch, ["registry", srv.REG_UNORDERED_FEATURE])
    _registry(monkeypatch, [], None, {"format": "new", "applied": 3, "dirty": True, "out_of_sequence": True, "notes": notes})
    out = await call("cdexp_registry", **ARGS, **({"out_of_sequence": True} if asked else {}))
    assert out["out_of_sequence_note"] == getattr(srv, said or ("REG_UNORDERED_NOTE" if asked else "REG_NEWER_NOTE"))
    assert "not_applied_note" not in out and "out_of_sequence_differs" not in out


async def test_no_not_applied_note_when_out_of_sequence_was_asked(call, monkeypatch):
    _features(monkeypatch, ["registry", srv.REG_UNORDERED_FEATURE])
    _registry(monkeypatch, [], None, {"format": "new", "applied": 0, "out_of_sequence": False, "notes": [NOT_APPLIED]})
    assert "not_applied_note" not in await call("cdexp_registry", **ARGS, out_of_sequence=True)


# -- columns_only: ignored first ----------------------------------------------------------------------------------------

async def test_columns_only_says_first_what_it_left_aside(call, monkeypatch):
    _job(monkeypatch, [{"a": 1}], "evtx", [])
    out = await call("cdexp_job_results", job_id="1-1", columns_only=True, where={"a": 1})
    # Round r1222, item 11: the where is counted beside the columns, so its pointer to count_only is not needed.
    assert list(out)[0] == "ignored" and out["ignored_note"] == srv.COLUMNS_IGNORED_NOTE
    assert out["where_count"]["matched"] == 1 and out["where_count_note"] == srv.WHERE_COUNT_NOTE
    out = await call("cdexp_job_results", job_id="1-1", columns_only=True, columns=["a"])
    assert list(out)[0] == "ignored" and out["ignored_note"] == srv.COLUMNS_IGNORED_NOTE
    assert "ignored" not in await call("cdexp_job_results", job_id="1-1", columns_only=True)


# -- doc-meta by_content over a wide folder ----------------------------------------------------------------------------

@pytest.mark.parametrize("options, size, refused", [
    ({"path": ["/$Recycle.Bin", "/Users/informant"], "by_content": True}, 64 << 30, True),
    ({"path": "/", "by_content": True}, 64 << 30, True),
    ({"path": "/Users", "by_content": True}, 64 << 30, True),
    ({"path": ["/$Recycle.Bin/S-1-5-21"], "by_content": True}, 64 << 30, False),
    ({"path": "/Users/x/Desktop", "by_content": True}, 64 << 30, False),
    ({"path": "/Users/x", "by_content": True}, 1 << 30, False),
    ({"path": "/Users/x"}, 64 << 30, False),
    ({"path": "/Users/x", "by_content": False}, 64 << 30, False),
])
async def test_doc_meta_by_content_over_a_wide_folder_needs_confirm_cost(call, monkeypatch, options, size, refused):
    started = []

    async def post(*segments, body=None):
        started.append(body)
        return {"job": {"id": "996", "kind": "analysis", "status": "running", "analysis": "doc-meta"}}

    real_get = srv.client.get

    async def get(*segments, params=None):
        if segments == ("disks", "meta"):
            return {"volumes": [{"label": "0", "size": size}]}, {}
        return await real_get(*segments, params=params)

    async def require(feature, since="ff8be84"):
        return None

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_require", require)
    if refused:
        with pytest.raises(ToolFailed) as failed:
            await call("cdexp_run_analysis", disk="meta", volume="0", kind="doc-meta", options=options)
        assert srv.COST_REFUSED["doc-meta"].rsplit(" To run it anyway", 1)[0] in str(failed.value) and not started
        confirmed = await call("cdexp_run_analysis", disk="meta", volume="0", kind="doc-meta", options=options,
                               confirm_cost=cost_token(str(failed.value)))
        assert confirmed["cost_note"] == srv.DOC_META_BY_CONTENT_COST_NOTE and len(started) == 1
    else:
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="doc-meta", options=options)
        assert len(started) == 1


async def test_doc_meta_by_content_waits_for_a_source_out(monkeypatch):
    async def size(disk, volume):
        return None

    async def waits(disk):
        return True

    monkeypatch.setattr(srv, "_volume_size", size)
    monkeypatch.setattr(srv, "_source_waits", waits)
    assert await srv._too_costly("pc", "1", "doc-meta", {"path": "/Users/x", "by_content": True}) \
        == srv.COST_WAITING["doc-meta"]
    assert await srv._too_costly("pc", "1", "doc-meta", {"path": "/Users/x/Desktop", "by_content": True}) is None


# -- mutation survivors --------------------------------------------------------------------------------------------------

async def test_an_execution_job_without_artifact_gets_no_hives(call, monkeypatch):
    row = {k: v for k, v in _exec("userassist", "a", USER_A, 1).items() if k != "artifact"}
    _job(monkeypatch, [row], "execution", [])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1")
    assert "artifacts" not in out and "execution_note" not in out


@pytest.mark.parametrize("note", ["entries 3 to 4, which do not follow the hive's numbering, were applied",
                                  "the log was empty, so none was applied"])
async def test_one_of_the_two_marks_is_not_the_not_applied_note(call, monkeypatch, note):
    _features(monkeypatch, ["registry", srv.REG_UNORDERED_FEATURE])
    _registry(monkeypatch, [], None, {"format": "new", "applied": 0, "out_of_sequence": False, "notes": [note]})
    assert "not_applied_note" not in await call("cdexp_registry", **ARGS)


def test_the_notes_on_log_entries_speak_only_of_those_that_were_compared():
    """cdexp compares one unbroken run of a log's entries with the hive, not each of them."""
    assert "the entries that were compared with the hive" in srv.REG_OLDER_NOTE and "not each of them" in srv.REG_OLDER_NOTE
    assert "other entries were left out" in srv.REG_NEWER_NOTE
