"""cdexp 53a88fd0 (feature mail-message): mail's `message` option reads only the messages named by identifier, each with
its whole body; and a mail page whose bodies were left out gives read_bodies, that call for the rows it shows (asked
after round r1203's DL PC r3 friction item 3: "return the body when that column is requested")."""
from __future__ import annotations

import pytest
from test_round26 import _job
from test_round27 import FsVolume

import clouddiskexplorer_mcp.server as srv

ROWS = [{"subject": "a", "identifier": 2097188, "body": None}, {"subject": "b", "identifier": "2097220", "body": None},
        {"subject": "c", "identifier": None, "body": None},  # recovered from unused space: no identifier
        {"subject": "d", "identifier": "Inbox/x", "body": None},  # not a number: never put in a call
        {"subject": "e", "identifier": True, "body": None},  # a boolean is no identifier
        {"subject": "f", "identifier": 2097188, "body": None}]  # the same one again: asked once


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(srv, "_runs", {})
    monkeypatch.setattr(srv, "_job_options", {})


async def _page(call, monkeypatch, features, options, columns=("subject", "body")):
    _job(monkeypatch, ROWS, "mail", features, FsVolume("ntfs"))
    srv._remember_run("1-1", "pc", "2", "mail", options)
    return await call("cdexp_job_results", job_id="1-1", columns=list(columns))


async def test_a_page_without_bodies_gives_the_call_for_its_rows(call, monkeypatch):
    out = await _page(call, monkeypatch, ["mail", "mail-message"], {"path": "/Users/u/Outlook.pst"})
    assert out["bodies_note"] == srv.MAIL_BODIES_NOTE
    assert out["read_bodies"] == {"tool": "cdexp_run_analysis", "arguments": {
        "disk": "pc", "volume": "2", "kind": "mail",
        "options": {"message": ["2097188", "2097220"], "path": "/Users/u/Outlook.pst"}}}
    assert out["read_bodies_note"] == srv.BODIES_CALL_NOTE


async def test_without_a_path_the_call_says_other_stores_may_match(call, monkeypatch):
    out = await _page(call, monkeypatch, ["mail", "mail-message"], {})
    assert out["read_bodies"]["arguments"]["options"] == {"message": ["2097188", "2097220"]}
    assert out["read_bodies_note"] == srv.BODIES_CALL_NOTE + srv.BODIES_CALL_NO_PATH


async def test_no_call_without_the_feature_or_where_bodies_were_read(call, monkeypatch):
    out = await _page(call, monkeypatch, ["mail"], {})
    assert "bodies_note" in out and "read_bodies" not in out
    out = await _page(call, monkeypatch, ["mail", "mail-message"], {"bodies": True}, columns=("subject",))
    assert "read_bodies" not in out


async def test_no_call_for_a_job_this_server_did_not_start(call, monkeypatch):
    _job(monkeypatch, ROWS, "mail", ["mail", "mail-message"], FsVolume("ntfs"))
    assert "read_bodies" not in await call("cdexp_job_results", job_id="1-1", columns=["body"])


async def test_where_no_row_shown_has_an_identifier_the_call_is_the_whole_run_with_bodies(call, monkeypatch):
    # Round r1212, item 4: every DL PC page shown was recovered messages (no identifier), and each run did this by hand
    _job(monkeypatch, [ROWS[2], ROWS[3]], "mail", ["mail", "mail-message"], FsVolume("ntfs"))
    srv._remember_run("1-1", "pc", "2", "mail", {"path": "/Users/u/x.ost"})
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject", "body"])
    assert "bodies_note" in out and out["read_bodies_note"] == srv.BODIES_CALL_WHOLE_NOTE
    assert out["read_bodies"] == {"tool": "cdexp_run_analysis", "arguments": {
        "disk": "pc", "volume": "2", "kind": "mail", "options": {"path": "/Users/u/x.ost", "bodies": True}}}


def test_only_numbers_become_identifiers():
    assert srv._mail_identifier(5) == "5" and srv._mail_identifier("0042") == "0042"
    for bad in (-1, True, None, "", "12a", "1" * 65, "١٢", 1.5):
        assert srv._mail_identifier(bad) is None, bad


@pytest.mark.parametrize("value", ["2097188", ["1", "2"], ["x" * 64]])
def test_the_message_option_takes_identifiers(value):
    srv._check_r1203_options("mail", {"message": value})


@pytest.mark.parametrize("value", [5, ["1", 2], [" "], ["x" * 4898], ["1"] * 1001, {"a": 1}])
def test_the_message_option_refuses_anything_else(value):
    with pytest.raises(srv.ToolError, match="mail message"):
        srv._check_r1203_options("mail", {"message": value})


async def test_the_message_option_needs_the_feature(call, monkeypatch):
    async def features():
        return ["mail"]

    monkeypatch.setattr(srv, "_features", features)
    with pytest.raises(Exception, match="mail-message"):
        await call("cdexp_run_analysis", disk="pc", volume="2", kind="mail", options={"message": "5"})


def test_the_help_names_it():
    assert "message (feature mail-message" in srv.ANALYSIS_HELP["mail"] and "read_bodies" in srv.ANALYSIS_HELP["mail"]
    assert "message" in srv.ANALYSIS_OPTIONS["mail"]


async def test_the_call_names_exactly_the_rows_shown_and_the_page_fits(call, monkeypatch):
    # A page holds fewer rows than cdexp's 1000 identifiers (its budget counts this call too: about 890 here).
    rows = [{"subject": str(i), "identifier": i, "body": None} for i in range(srv.MAIL_MESSAGES_MAX + 5)]
    _job(monkeypatch, rows, "mail", ["mail", "mail-message"], FsVolume("ntfs"))
    srv._remember_run("1-1", "pc", "2", "mail", {})
    out = await call("cdexp_job_results", job_id="1-1", columns=["body"], limit=srv.MAIL_MESSAGES_MAX + 5,
                     rows_as="table")
    asked = out["read_bodies"]["arguments"]["options"]["message"]
    assert asked == [str(i) for i in range(len(out["rows"]))] and len(asked) < srv.MAIL_MESSAGES_MAX
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET


async def test_a_features_failure_gives_no_call_and_no_error(call, monkeypatch):
    # The first full run: a mail job left in _runs by an earlier test and a fake client that answers no info route made
    # the page's feature lookup raise, and the whole page failed. A pointer never fails a call.
    _job(monkeypatch, ROWS, "mail", ["mail", "mail-message"], FsVolume("ntfs"))
    srv._remember_run("1-1", "pc", "2", "mail", {})

    async def broken():
        raise srv.CdexpApiError(500, "info", "no")

    monkeypatch.setattr(srv, "_features", broken)
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject", "body"])
    assert "bodies_note" in out and "read_bodies" not in out


# -- cdexp 22eb63a0 (feature browser-clock-corrected): browser-history's clock_corrected --------------------------------
def test_browser_history_takes_clock_corrected_as_a_boolean():
    srv._check_r1203_options("browser-history", {"clock_corrected": True})
    srv._check_r1203_options("browser-history", {"clock_corrected": False})
    with pytest.raises(srv.ToolError, match="clock_corrected: true or false"):
        srv._check_r1203_options("browser-history", {"clock_corrected": "yes"})
    assert "clock_corrected" in srv.ANALYSIS_OPTIONS["browser-history"]
    assert "clock_corrected" in srv.COVERING_EXTRAS and "clock_corrected" in srv.NOT_NARROWING
    assert "time_corrected" in srv.ANALYSIS_HELP["browser-history"]


async def test_clock_corrected_needs_the_feature(call, monkeypatch):
    async def features():
        return ["browser-history"]

    monkeypatch.setattr(srv, "_features", features)
    with pytest.raises(Exception, match="browser-clock-corrected"):
        await call("cdexp_run_analysis", disk="pc", volume="2", kind="browser-history",
                   options={"clock_corrected": True})


async def test_a_job_run_with_bodies_is_not_offered_again_for_rows_with_no_identifier(call, monkeypatch):
    # a body cdexp could not read even with bodies: the bodies note fires, but the same run again would read nothing new
    _job(monkeypatch, [{**ROWS[2], "body_length": 120}], "mail", ["mail", "mail-message"], FsVolume("ntfs"))
    srv._remember_run("1-1", "pc", "2", "mail", {"bodies": True})
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject", "body"])
    assert "bodies_note" in out and "read_bodies" not in out


# -- cdexp b9d5fa41 / f059dece (mail-message-unused): recovered messages' unused@OFFSET identifiers ---------------------

RECOVERED = [{"subject": "r", "folder": "(unused space)", "identifier": "unused@1234567", "body": None},
             {"subject": "s", "folder": "(unused space)", "identifier": "unused@x", "body": None}]  # not cdexp's form


async def test_recovered_messages_identifiers_are_used_where_declared(call, monkeypatch):
    _job(monkeypatch, RECOVERED, "mail", ["mail", "mail-message", "mail-message-unused"], FsVolume("ntfs"))
    srv._remember_run("1-1", "pc", "2", "mail", {"path": "/x.ost"})
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject", "body"])
    assert out["read_bodies"]["arguments"]["options"] == {"message": ["unused@1234567"], "path": "/x.ost"}
    assert out["read_bodies_note"] == srv.BODIES_CALL_NOTE


async def test_without_the_feature_they_are_not_identifiers(call, monkeypatch):
    _job(monkeypatch, RECOVERED, "mail", ["mail", "mail-message"], FsVolume("ntfs"))
    srv._remember_run("1-1", "pc", "2", "mail", {"path": "/x.ost"})
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject", "body"])
    assert out["read_bodies_note"] == srv.BODIES_CALL_WHOLE_NOTE  # the whole run, as before


@pytest.mark.parametrize("message", ["unused@5", ["3", "unused@5"]])
async def test_the_message_option_takes_unused_only_where_declared(call, monkeypatch, message):
    async def features():
        return ["mail", "mail-message"]

    monkeypatch.setattr(srv, "_features", features)
    with pytest.raises(Exception, match="mail-message-unused"):
        await call("cdexp_run_analysis", disk="pc", volume="2", kind="mail", options={"message": message})


def test_only_cdexps_unused_form_becomes_an_identifier():
    assert srv._mail_identifier("unused@42", True) == "unused@42"
    assert srv._mail_identifier("unused@42") is None and srv._mail_identifier("unused@4x2", True) is None
    assert srv._mail_identifier("xunused@42", True) is None


# -- round r1214, item 5: identifiers that repeat across stores are said, and the STORE#IDENTIFIER form named ---------

MBOX = [{"subject": "a", "identifier": 3, "store": "/home/u/Mail/Sent", "body": None},
        {"subject": "b", "identifier": 3, "store": "/home/u/Mail/Drafts", "body": None},
        {"subject": "c", "identifier": 4, "store": "/home/u/Mail/Sent", "body": None}]


@pytest.mark.parametrize("rows, features, note", [
    (MBOX, ["mail", "mail-message", "mail-message-store"],
     srv.BODIES_STORES_NOTE.format(stores=2, repeated=1) + srv.BODIES_STORES_FORM),
    (MBOX, ["mail", "mail-message"], srv.BODIES_STORES_NOTE.format(stores=2, repeated=1)),  # an older cdexp: no form
    (MBOX[:1] + MBOX[2:], ["mail", "mail-message", "mail-message-store"], None),  # one store
    ([{**MBOX[0]}, {**MBOX[1], "identifier": 5}], ["mail", "mail-message", "mail-message-store"], None),  # no repeat
])
async def test_identifiers_repeating_across_stores_are_said(call, monkeypatch, rows, features, note):
    _job(monkeypatch, rows, "mail", features, FsVolume("ext4"))
    srv._remember_run("1-1", "pc", "2", "mail", {})
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject", "body"])
    assert out.get("read_bodies_stores_note") == note
    assert "/home/u/Mail" not in str(out["read_bodies"])  # the stores, evidence, never in the call


# -- cdexp 5b6f7f49, d880f879 (mail-message-store-index): a store's number in place of its path ---------------------

PER_STORE = {"notes": ["a note"], "per_store": [{"index": 1, "store": "/home/u/Mail/Drafts", "messages": 1},
                                                {"index": 2, "store": "/home/u/Mail/Sent", "messages": 2}]}
INDEXED = ["mail", "mail-message", "mail-message-store", "mail-message-store-index"]


async def test_repeating_identifiers_are_named_by_store_number_where_declared(call, monkeypatch):
    _job(monkeypatch, MBOX, "mail", INDEXED, FsVolume("ext4"), summary=PER_STORE)
    srv._remember_run("1-1", "pc", "2", "mail", {})
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject", "body"])
    assert out["read_bodies"]["arguments"]["options"]["message"] == ["2#3", "1#3", "2#4"]
    assert out["read_bodies_stores_note"].endswith(srv.BODIES_INDEXED_NOTE)
    assert "/home/u/Mail" not in str(out["read_bodies"])


@pytest.mark.parametrize("features, summary", [
    (INDEXED[:-1], PER_STORE),  # not declared: the bare identifiers, as before
    (INDEXED, {"notes": ["a note"], "per_store": [{"index": 2, "store": "/home/u/Mail/Sent"}]}),  # a store unnumbered
    (INDEXED, {"notes": ["a note"], "per_store": [{"index": True, "store": "/home/u/Mail/Sent"},
                                                  {"index": 1, "store": "/home/u/Mail/Drafts"}]}),  # not a number
])
async def test_bare_identifiers_where_a_number_is_not_known(call, monkeypatch, features, summary):
    _job(monkeypatch, MBOX, "mail", features, FsVolume("ext4"), summary=summary)
    srv._remember_run("1-1", "pc", "2", "mail", {})
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject", "body"])
    assert out["read_bodies"]["arguments"]["options"]["message"] == ["3", "4"]


async def test_a_store_number_form_needs_the_feature(call, monkeypatch):
    async def features():
        return ["mail", "mail-message"]

    monkeypatch.setattr(srv, "_features", features)
    with pytest.raises(Exception, match="mail-message-store-index"):
        await call("cdexp_run_analysis", disk="pc", volume="2", kind="mail", options={"message": ["3#12345"]})


def test_the_help_names_the_store_number_form_and_the_counts():
    help_ = srv.ANALYSIS_HELP["mail"]
    assert "N#IDENTIFIER" in help_ and "mail-message-store-index" in help_ and "summary.kinds" in help_
