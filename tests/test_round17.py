"""Fixes from eval round 17."""
from __future__ import annotations

import pytest
from conftest import ToolFailed

import clouddiskexplorer_mcp.server as srv


def test_mail_descriptions_name_every_mail_format_up_front():
    # Round 17: agents skipped mail for Thunderbird mbox and Outlook Express .dbx, read as PST/OST only.
    first = srv.ANALYSIS_HELP["mail"].split(", read by")[0]
    line = next(s for s in srv.TRIAGE_WINDOWS if s.startswith("mail"))
    kinds = srv.cdexp_run_analysis.__doc__.split("mail (")[1].split(")")[0]
    for text in (first, line, kinds):
        assert all(name in text for name in (".pst", ".ost", "Thunderbird mbox", "Outlook Express .dbx")), text


MAIL_ROWS = {"dbx": [{"path": "/Documents and Settings/x/Local Settings/Application Data/Identities/{1}/Microsoft/"
                              "Outlook Express/Inbox.DBX", "kind": "file", "name": "Inbox.DBX"}],
             "tb": [{"path": "/Users/x/AppData/Roaming/Thunderbird/Profiles/a.default/Mail/Local Folders",
                     "kind": "dir", "name": "Local Folders"}],
             "none": [{"path": "/Users/x/mail.txt", "kind": "file", "name": "mail.txt"},
                      {"path": "/Users/x/Thunderbird/notes", "kind": "file", "name": "notes"}]}


@pytest.mark.parametrize("which", list(MAIL_ROWS))
async def test_ls_and_find_point_dbx_and_thunderbird_rows_at_the_mail_analysis(call, monkeypatch, which):
    rows = MAIL_ROWS[which]
    real_get = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] in ("find", "ls"):
            return rows, {"X-Cdexp-Truncated": "0"}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    listed = await call("cdexp_ls", disk="meta", volume="0", path="/x")
    found = await call("cdexp_find", disk="meta", volume="0", pattern="*")
    for out in (listed, found):
        assert out.get("mail_note") == (None if which == "none" else srv.MAIL_NOTE)
    assert "kind mail" in srv.MAIL_NOTE


def _hash_jobs(monkeypatch, groups: int, runs_chars: int) -> dict[str, list[dict]]:
    """Two jobs, each holding one row of every group: the same file recovered from two media."""
    rows = {job: [{"path": f"/{job}/recovered/DOCUMENT-{i:04}.DOC", "size": 50_000 + i, "sha256": f"{i:064x}",
                   "data_offset": 4_915_200 + 65536 * i, "data_runs": ";".join(f"{i * 9_000 + k}+4096"
                                                                                for k in range(400))[:runs_chars],
                   "created": "2015-03-24T19:12:07.180000Z", "modified": "2015-03-24T19:13:44.000000Z"}
                  for i in range(groups)] for job in ("1", "2")}

    async def job_in(job_id):
        return job_id.split("-")[1]

    async def get(*segments, params=None):
        return {"rows": rows[segments[1]][params["offset"]:], "total": len(rows[segments[1]])}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    return rows


async def test_match_hashes_sheds_data_runs_before_it_drops_a_group(call, monkeypatch):
    # Round 17: 2 of 17 groups were dropped for their data_runs, and the agent read 15 as the count.
    _hash_jobs(monkeypatch, 17, 1000)
    out = await call("cdexp_match_hashes", job_ids=["1-1", "1-2"])
    assert (out["groups_total"], out["groups_shown"], out["groups_across_jobs"]) == (17, 17, 17)
    assert out["next_group_offset"] is None and "note" not in out
    assert out["trace_left_out"] == srv.MATCH_SHED_NOTES[srv.MATCH_SHED[1]]
    rows = [r for g in out["groups"] for r in g["rows"]]
    assert len(rows) == 34 and not any("data_runs" in r for r in rows) and all("modified" in r for r in rows)
    assert srv._size(out) <= srv.PAGE_BUDGET
    small = await call("cdexp_match_hashes", job_ids=["1-1", "1-2"], group_offset=15)  # fits whole
    assert small["groups_shown"] == 2 and "trace_left_out" not in small
    assert all("data_runs" in r for g in small["groups"] for r in g["rows"])
    assert small["note"] == "2 of 17 groups shown, from group_offset 15: the groups before it are on earlier pages"


async def test_match_hashes_pages_groups_that_no_page_can_hold(call, monkeypatch):
    _hash_jobs(monkeypatch, 300, 1000)
    seen, at, pages = [], 0, 0
    while at is not None:
        out = await call("cdexp_match_hashes", job_ids=["1-1", "1-2"], group_offset=at)
        pages += 1
        assert out["groups_total"] == 300 and out["groups_across_jobs"] == 300 and out["group_offset"] == at
        assert out["groups_shown"] == len(out["groups"]) > 0 and srv._size(out) <= srv.PAGE_BUDGET
        if out["next_group_offset"] is not None:
            assert out["trace_left_out"] == srv.MATCH_SHED_NOTES[srv.MATCH_SHED[2]]
            assert not any(k in r for g in out["groups"] for r in g["rows"] for k in ("data_runs", "created", "modified"))
            assert out["note"] == (f"{out['groups_shown']} of 300 groups shown, from group_offset {at}: call again "
                                   f"with group_offset {out['next_group_offset']} for the rest")
            assert out["next_group_offset"] == at + out["groups_shown"]
        seen += [g["sha256"] for g in out["groups"]]
        at = out["next_group_offset"]
    assert seen == [f"{i:064x}" for i in range(300)] and pages > 1
    past = await call("cdexp_match_hashes", job_ids=["1-1", "1-2"], group_offset=300)
    assert past["groups"] == [] and past["groups_shown"] == 0 and past["next_group_offset"] is None


LOGS = ["/var/log/syslog", "/var/log/auth.log.1", "/var/log/messages-20200101", "/var/log/kern.log.2.gz",
        "/var/log/apache2/access.log", "var/log/httpd/error_log", "/var/log/nginx/access.log.1"]
NOT_LOGS = ["/var/log/wtmp", "/var/log/apache2", "/var/log/syslogd.conf", "/home/x/var/log/syslog", "/etc/syslog",
            "/var/log/messagesX", "@12", ""]


def test_text_log_paths():
    assert all(srv._is_text_log(p) for p in LOGS) and not any(srv._is_text_log(p) for p in NOT_LOGS)


def _features(monkeypatch, *extra: str) -> None:
    async def features():
        return ["timezone", *extra]

    monkeypatch.setattr(srv, "_features", features)


@pytest.mark.parametrize("has", [True, False])
async def test_reading_or_searching_a_linux_log_points_to_text_logs(call, monkeypatch, has):
    # Round 17: agents read /var/log by hand and worked out syslog years themselves.
    _features(monkeypatch, *(["text-logs"] if has else []))
    want = srv.TEXT_LOGS_NOTE if has else None

    async def post(*segments, body=None):
        return {"ticket": "t"}

    async def chunks(segments, ticket, params=None, headers=None):
        yield b"Mar  1 10:00:00 host sshd[1]: Accepted\n"

    async def stream(disk, volume, body, *args, **kwargs):
        return 40, True, None, [], {}

    async def select(disk, volume, pattern, *args, **kwargs):
        return [{"path": p, "kind": "file", "size": 40} for p in paths], False, True

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    monkeypatch.setattr(srv, "_search_stream", stream)
    monkeypatch.setattr(srv, "_select", select)
    for path in ("/var/log/syslog", "/var/log/apache2/access.log"):
        assert (await call("cdexp_read_file", disk="meta", volume="0", path=path)).get("text_logs_note") == want
        assert (await call("cdexp_search_file", disk="meta", volume="0", path=path,
                           pattern="Accepted")).get("text_logs_note") == want
    for path in ("/var/log/wtmp", "/home/x/notes.txt"):
        assert "text_logs_note" not in await call("cdexp_read_file", disk="meta", volume="0", path=path)
        assert "text_logs_note" not in await call("cdexp_search_file", disk="meta", volume="0", path=path,
                                                  pattern="Accepted")
    paths = ["/etc/hosts", "/var/log/auth.log"]
    assert (await call("cdexp_search_files", disk="meta", volume="0", pattern="x")).get("text_logs_note") == want
    paths = ["/etc/hosts", "/var/log/wtmp"]
    assert "text_logs_note" not in await call("cdexp_search_files", disk="meta", volume="0", pattern="x")


@pytest.mark.parametrize("source, has, noted", [("Unix zoneinfo", True, True), ("Unix zoneinfo", False, False),
                                                ("Windows registry", True, False), ("Android property", True, False)])
async def test_timezone_with_a_unix_zone_points_to_text_logs(call, monkeypatch, source, has, noted):
    _features(monkeypatch, *(["text-logs"] if has else []))
    real_get = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] == "timezone":
            return {"volume": "0", "fs_type": "ext", "found": [{"source": source, "name": "America/Denver",
                                                                 "location": "system" if "Windows" in source else None,
                                                                 "standard_offset": -420}]}, {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_timezone", disk="meta", volume="0")
    assert out.get("text_logs_note") == (srv.TIMEZONE_TEXT_LOGS_NOTE if noted else None)
    assert "Denver" not in srv.TIMEZONE_TEXT_LOGS_NOTE


def test_burn_evidence_is_named_in_triage_and_the_journal_help():
    evtx = next(s for s in srv.TRIAGE_NTFS if s.startswith("evtx"))
    assert 'providers [\"cdrom\"]' in evtx.replace('"', '\\"') or 'providers ["cdrom"]' in evtx
    assert "for discs burned" in evtx  # no event ID: the provider is the filter (round 21: no case's ID or name)
    journal = srv.ANALYSIS_HELP["journal"]
    burn = journal[journal.index("Burn/Burn"):]
    assert all(name in burn for name in ("DAT#####.tmp", "FIL#####.tmp", "POST#####.tmp"))


def _job(monkeypatch, rows: list[dict], analysis: str = "evtx", total: int | None = None) -> None:
    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        at, limit = int(params["offset"]), int(params["limit"])
        return {"analysis": analysis, "total": len(rows) if total is None else total, "offset": at,
                "columns": [{"key": k, "label": k} for k in rows[0]], "rows": rows[at:at + limit],
                "summary": {"notes": []}}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)


@pytest.mark.parametrize("where, message", [
    ({"n": {"in": []}}, "where n: `in` needs 1 to 100 values (given 0 values)"),
    ({"n": {"in": list(range(101))}}, "where n: `in` needs 1 to 100 values (given 101 values)"),
    ({"n": {"in": "SECRET"}}, "where n: `in` needs 1 to 100 values (given a string)"),
    ({"n": {"in": [1, {"x": "SECRET"}]}}, "where n: `in` takes numbers, text (at most 1024 characters), true or "
                                          "false (given a list whose item 1 is an object)"),
    ({"n": {}}, "where n: a where object needs eq, in, gte, gt, lte, lt, not, prefix, not_prefix, not_in, "
                "contains, not_contains, any, not_any, regex, not_regex or exists (case_sensitive goes "
                "with them)"),
    ({"n": {"eq": 1, "SECRET": "x"}}, "where n: the tests are eq, in, not_in, gte, gt, lte, lt, not, prefix, "
                                      "not_prefix, contains, not_contains, any, not_any, regex, not_regex, exists, case_sensitive (1 other key given)"),
    ({"n": {"gte": True}}, "where n: `gte` takes a number, or text of 1 to 1024 characters (given a boolean)"),
    ({"n": {"lt": ""}}, "where n: `lt` takes a number, or text of 1 to 1024 characters (given a string)"),
    ({"n": {"not": 5}}, "where n: `not` takes text of 1 to 1024 characters, or a list of 1 to 100 of them (given an "
                         "integer)"),
    ({"n": {"exists": 1}}, "where n: `exists` takes true or false (given an integer)"),
    ({"n": {"eq": [1]}}, "where n: `eq` takes a number, text (at most 1024 characters), true or false (given a list)"),
    ({"n": {"exists": False, "eq": 1}}, "where n: exists: false matches null cells only, which pass no other test: "
                                        "give it alone"),
    ({"n": [5]}, "where n: text to look for, a number or true/false (equal to it), or an object of tests (eq, in, "
                 "not_in, gte, gt, lte, lt, not, prefix, not_prefix, contains, not_contains, any, not_any, regex, not_regex, exists, case_sensitive) (given a list)"),
    ({"n": ""}, "where n: text to look for has 1 to 1024 characters"),
    ({f"c{i}": "x" for i in range(17)}, "where: at most 16 columns (given 17)"),
    ({"": "x"}, "where: each column name has 1 to 64 characters"),
])
async def test_where_errors_name_the_column_and_the_test(call, monkeypatch, where, message):
    # Round 17: {"in": []} gave pydantic's two-branch union error, quoting the value.
    _job(monkeypatch, [{"n": 1, "SECRET": 2}])
    with pytest.raises(ToolFailed) as failed:
        await call("cdexp_job_results", job_id="1-1", where=where)
    text = str(failed.value)
    assert text.endswith(message), text
    assert "validation error" not in text and "SECRET" not in text and "input_value" not in text


async def test_where_schema_still_shows_the_tests():
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_job_results")
    where = tool.input_schema["properties"]["where"]
    columns = where["anyOf"][0]
    assert columns["maxProperties"] == 16 and columns["propertyNames"] == {"maxLength": 64, "minLength": 1}
    test = next(t for t in columns["additionalProperties"]["anyOf"] if "properties" in t)
    assert set(test["properties"]) == set(srv.WHERE_TESTS) and test["additionalProperties"] is False
    assert test["properties"]["in"]["anyOf"][0]["minItems"] == 1 and "$ref" not in str(where)
    assert "Only rows where" in where["description"]


@pytest.mark.parametrize("kind, says, never", [
    ("journal", ["A journal is narrowed before it is listed", "under", "name", "since and until", "ref",
                 "closes_only: true", "run the journal job again"], ["summary", "keep_unresolved", "rules"]),
    ("evtx", ["Run the evtx job again narrowed by its own options (after, before, events, ids, path, providers:"], ["sort"]),
    ("mail", ["Run the mail job again narrowed by its own options (message, path:"], ["bodies"]),  # message: 53a88fd0
    ("packages", ["Narrow the analysis's own options"], ["Run the"]),  # a kind with no options
    ("recycle-bin", ["Run the recycle-bin job again narrowed by its own options (path:"], []),
    ("<script>", ["Narrow the analysis's own options"], ["<script>"]),  # an unknown kind is never echoed
])
async def test_capped_where_names_the_kinds_own_narrowing_options(call, monkeypatch, kind, says, never):
    # Round 17: a 317k-row journal hit the 50,000-row cap; the note did not say how to narrow a journal.
    rows = [{"n": i, "name": "a" if i % 2 else "b"} for i in range(300)]
    _job(monkeypatch, rows, analysis=kind, total=317_000)
    monkeypatch.setattr(srv, "JOB_ROWS_READ_MAX", 100)
    out = await call("cdexp_job_results", job_id="1-1", where={"name": "a"})
    note = out["capped_note"]
    assert out["capped"] is True and note.startswith("only 100 rows were read")
    assert all(s in note for s in says) and not any(s in note for s in never), note
    assert srv.ANALYSIS_OPTIONS["journal"] - srv.NOT_NARROWING == {"reason", "since", "until", "name", "ref", "under",
                                                                    "exclude", "closes_only", "lifecycle_reason"}


@pytest.mark.parametrize("undetermined", [True, False])
async def test_file_types_agree_is_null_when_our_subtype_is_undetermined(call, monkeypatch, undetermined):
    # Round 17: an OLE read stopped at 1 MiB (subtype undetermined, family ole fits .xls) read as agree: false
    # beside cdexp's "named .xls, content doc", which follows the FAT chains.
    _features(monkeypatch, "file-types")
    real_get = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] == "entry":
            return {"file_type": "doc", "type_mismatch": "named .xls, content doc"}, {}
        return await real_get(*segments, params=params)

    async def post(*segments, body=None):
        return {"ticket": "t"}

    async def chunks(segments, ticket, **_):
        yield b""

    async def sniff(stream):
        found = {"type": "xls", "description": "Excel 97-2003 workbook"}
        if undetermined:
            found = {"type": "ole", "description": "OLE2 compound file", "undetermined": "directory past 1 MiB"}
        return found, 1 << 20

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    monkeypatch.setattr(srv, "_sniff", sniff)
    item, = (await call("cdexp_file_types", disk="meta", volume="0", items=[{"path": "/budget.xls"}]))["items"]
    assert item["file_type"] == "doc"
    if undetermined:  # round r1216, item 8, and r1217, item 4: no second verdict beside cdexp's, not even trimmed
        assert "signature" not in item
        assert item["agree"] is None and item["agree_note"] == srv.UNDETERMINED_AGREE_NOTE
        assert "prefer cdexp's file_type" in srv.UNDETERMINED_AGREE_NOTE
    else:  # a decided subtype is a verdict: the two disagree
        assert item["signature"]["mismatch"] is False and item["agree"] is False and "agree_note" not in item


def test_lnk_help_says_the_default_reads_recent_folders_only():
    help_ = srv.ANALYSIS_HELP["lnk"]
    assert "Recent folders only" in help_ and all(w in help_ for w in ("Desktop", "Start Menu", "path names them"))
