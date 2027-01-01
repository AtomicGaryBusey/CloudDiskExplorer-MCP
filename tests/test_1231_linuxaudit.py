"""cdexp 01f5b480 (feature linuxaudit): the events of the Linux audit log, as an analysis."""

from __future__ import annotations

import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed
from test_round26 import _features, _post

import clouddiskexplorer_mcp.server as srv

KIND = "linuxaudit"
FEATURES = [KIND, "pattern-timeout"]


@pytest.mark.parametrize(("given", "sent"), [
    ({}, {}),
    ({"path": "/log/audit", "kind": "Command", "all": True}, {"path": "/log/audit", "kind": ["command"], "all": True}),
    ({"kind": ["login", "lost records"], "records": True, "grep": "sshd"}, {"kind": ["login", "lost records"], "records": True, "grep": "sshd"}),
    ({"since": "2026-09-21", "until": "2026-09-22T00:00:00Z"}, {"after": "2026-09-21", "before": "2026-09-22T00:00:00Z"})])
async def test_the_options_go_as_cdexp_reads_them(call, monkeypatch, given, sent):
    posted = _post(monkeypatch)
    _features(monkeypatch, FEATURES)
    await call("cdexp_run_analysis", disk="d", volume="0", kind=KIND, options=given)
    [(where, body)] = posted
    assert where[-1] == KIND and body == sent


@pytest.mark.parametrize(("bad", "words"), [
    ({"kind": "commands"}, "linuxaudit kind: one or a list of typed input"), ({"kind": [7]}, "linuxaudit kind"),
    ({"grep": ""}, "linuxaudit grep: .*the row"), ({"grep": "x" * 501}, "linuxaudit grep"), ({"grep": "("}, "not a regular expression"),
    ({"after": "yesterday"}, "linuxaudit after: an ISO 8601 time"), ({"all": "yes"}, "all"), ({"records": 1}, "records"),
    ({"unit": "ssh"}, "unit")])
async def test_what_cdexp_would_refuse_is_refused_here(call, monkeypatch, bad, words):
    posted = _post(monkeypatch)
    _features(monkeypatch, FEATURES)
    with pytest.raises(ToolFailed, match=words):
        await call("cdexp_run_analysis", disk="d", volume="0", kind=KIND, options=bad)
    assert posted == []


async def test_an_older_cdexp_gets_no_such_job(call, monkeypatch):
    posted = _post(monkeypatch)
    _features(monkeypatch, ["systemd-journal", "pattern-timeout"])
    with pytest.raises(ToolFailed, match="01f5b480"):
        await call("cdexp_run_analysis", disk="d", volume="0", kind=KIND)
    assert posted == []


def test_it_is_listed_wherever_a_kind_must_be():
    assert KIND in srv.PATH_KINDS and srv.RESULT_FORMATS[KIND] == ["csv", "json"]
    assert srv.PATTERN_OPTIONS[KIND] == "grep" and "records" in srv.NOT_NARROWING and KIND in srv.COVERING_EXTRAS["all"]
    assert {"type", "fields", "command_from"} <= set(srv.COLUMNS_DEFAULT[KIND])


@pytest.mark.parametrize("path", [7, ["/a", 7]])
async def test_a_path_is_text_or_a_list_of_it(call, monkeypatch, path):
    posted = _post(monkeypatch)
    _features(monkeypatch, FEATURES)
    with pytest.raises(ToolFailed, match="path"):
        await call("cdexp_run_analysis", disk="d", volume="0", kind=KIND, options={"path": path})
    assert posted == []


async def test_no_pattern_goes_to_a_cdexp_that_cannot_stop_it(call, monkeypatch):
    posted = _post(monkeypatch)
    _features(monkeypatch, [KIND])
    with pytest.raises(ToolFailed, match="linuxaudit grep: not started"):
        await call("cdexp_run_analysis", disk="d", volume="0", kind=KIND, options={"grep": "sshd"})
    assert posted == []


def test_the_kinds_are_cdexps():
    source = CDEXP_SRC / "cdexp" / "linuxaudit.py"
    if not source.is_file():
        pytest.skip("this cdexp has no linuxaudit (before 01f5b480)")
    got = subprocess.run([str(CDEXP.parent / "python"), "-c", "from cdexp.linuxaudit import KIND_NAMES; print('|'.join(KIND_NAMES))"],
                         capture_output=True, text=True, check=True).stdout.strip()
    assert tuple(got.split("|")) == srv.AUDIT_KINDS


def test_the_help_says_what_a_row_does_not_prove():
    text = srv.ANALYSIS_HELP[KIND]
    for words in ("does not show that nobody signed in", "does not say why", "does not show that none ran", "is not given: the row",
                  "can write, change or remove", "systemd-journal, or text-logs", "untrusted"):
        assert words in text, words


@pytest.mark.parametrize(("features", "entry", "ran", "given"), [
    ([KIND], {"kind": "file", "deleted": False}, None, True), ([KIND], {"kind": "file", "deleted": False}, "1", True),
    ([], {"kind": "file", "deleted": False}, None, False), ([KIND], {"kind": "file", "deleted": True}, None, False),
    ([KIND], {"kind": "dir", "deleted": False}, None, False), ([KIND], None, None, False),
    ([KIND], {"kind": "file", "deleted": False}, "0", False)])  # run here already, on this volume
async def test_login_records_point_at_an_audit_log(monkeypatch, features, entry, ran, given):
    asked = []

    async def get(*segments, params=None):
        asked.append((segments, params))
        if entry is None:
            raise srv.CdexpApiError(404, "not_found", "no such entry")
        return entry, {}
    _features(monkeypatch, features)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_runs", {"1-1": ("d", ran, KIND, {})} if ran else {})
    out = await srv._audit_pointer("d", "0")
    assert out == ({"audit_note": srv.AUDIT_NOTE, "audit_call": {"tool": "cdexp_run_analysis", "arguments": {
        "disk": "d", "volume": "0", "kind": KIND}}} if given else {})
    assert all(a == (("disks", "d", "volumes", "0", "entry"), {"path": "/var/log/audit/audit.log"}) for a in asked)


@pytest.mark.parametrize(("kind", "summary", "flag"), [
    (KIND, {"lost_records": 3, "kinds": {"lost records": 2}, "deleted_not_read": 1}, {"missing_numbers": 3, "gaps": 2, "deleted_logs": 1}),
    (KIND, {"lost_records": 3, "kinds": None, "deleted_not_read": 0}, {"missing_numbers": 3}),
    (KIND, {"lost_records": 0, "kinds": {"login": 4}, "deleted_not_read": 2}, {"deleted_logs": 2}),
    (KIND, {"lost_records": 0, "kinds": {}, "deleted_not_read": 0}, None), (KIND, {"lost_records": True, "deleted_not_read": "2"}, None),
    (KIND, None, None), ("systemd-journal", {"lost_records": 3, "deleted_not_read": 1}, None)])
def test_what_is_missing_from_the_log_is_a_flag(kind, summary, flag):
    found = srv._summary_flags(kind, summary)
    assert found == ([{"flag": "audit_log_gaps", **flag}] if flag else [])
    assert srv._audit_gaps(kind, summary).get("audit_log_gaps") == flag


async def test_it_leads_the_job_and_its_results(call, monkeypatch):
    from test_r1104 import _generation, _job
    from test_round25 import _done
    summary = {"lost_records": 3, "kinds": {"lost records": 2}, "deleted_not_read": 1}
    _job(monkeypatch, [], KIND, [], summary=summary)
    _generation(monkeypatch)
    out = await srv._finished(_done(KIND))
    shown = {"missing_numbers": 3, "gaps": 2, "deleted_logs": 1}
    assert out["audit_log_gaps"] == shown and list(out).index("audit_log_gaps") < list(out).index("id")
    assert out["audit_log_gaps_note"] == srv.AUDIT_GAPS_NOTE == srv.FLAG_NOTES["audit_log_gaps"]
    assert {"audit_log_gaps", "audit_log_gaps_note"} <= set(srv.ROW_COUNTS_TOP)
    page = await call("cdexp_job_results", job_id="1-1")
    assert page["audit_log_gaps"] == shown and page["audit_log_gaps_note"] == srv.AUDIT_GAPS_NOTE


def test_the_flag_says_what_a_gap_does_not_show():
    words = srv.FLAG_NOTES["audit_log_gaps"]
    assert "no sign by itself that someone removed them" in words and "not read" in words and "lost records" in words


@pytest.mark.parametrize("kind", ["lnk", "jumplists"])
def test_the_help_says_whose_command_a_shortcut_shows(kind):
    assert "lnk-as-windows (cdexp 2f374992+)" in srv.ANALYSIS_HELP[kind] and "that Windows itself uses" in srv.ANALYSIS_HELP[kind]


async def test_a_real_log_is_read_with_its_gap_and_its_typed_text_kept_back(call, cdexp_env, tmp_path):
    source = CDEXP_SRC / "tests" / "fixtures" / "linuxaudit.img.xz"
    if KIND not in (await srv._features() or []) or not source.is_file():
        pytest.skip("this cdexp has no linuxaudit (before 01f5b480)")
    (tmp_path / "a.img").write_bytes(lzma.decompress(source.read_bytes()))
    subprocess.run([str(CDEXP), "add", "audited", str(tmp_path / "a.img")], env=cdexp_env, check=True, capture_output=True)
    on = {"disk": "audited", "volume": "0"}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    triage = await call("cdexp_triage", **on)
    assert any(isinstance(line, str) and line.startswith("linuxaudit (") for line in triage["suggested_analyses"])

    logins = await call("cdexp_run_analysis", **on, kind="logins", wait_seconds=60)
    assert logins["job"]["audit_note"] == srv.AUDIT_NOTE and logins["job"]["audit_call"]["arguments"] == {**on, "kind": KIND}

    async def rows(options, **more):
        job = await call("cdexp_run_analysis", **on, kind=KIND, wait_seconds=60, options=options)
        return await call("cdexp_job_results", job_id=job["job"]["id"], **more)
    page = await rows({})
    ran = next(r for r in page["rows"] if r["serial"] == 8)
    assert (ran["kind"], ran["command"], ran["command_from"], ran["auid_name"], ran["uid_name"]) == (
        "command", "cat /etc/shadow", "EXECVE", "kim", "root")
    typed = next(r for r in page["rows"] if r["kind"] == "typed input")
    assert typed["serial"] == 9 and "typed text" in typed["note"]
    assert "not-a-real" not in str(page) and "6E6F742D61" not in str(page)  # what the fixture's user typed, and its hex
    [lost] = [r for r in page["rows"] if r["kind"] == "lost records"]
    assert lost["serial"] == 10 and page["summary"]["lost_records"] == 3
    [flag] = [f for f in (await call("cdexp_flagged"))["flagged"] if f["flag"] == "audit_log_gaps"]
    assert (flag["kind"], flag["missing_numbers"], flag["gaps"]) == (KIND, 3, 1)
    assert page["summary"]["left_out"] == {"file": 1} and not any(r["serial"] == 14 for r in page["rows"])
    assert any(r["serial"] == 14 for r in (await rows({"all": True}))["rows"])
    none = await call("cdexp_run_analysis", **on, kind=KIND, wait_seconds=60, options={"grep": "no such text"})
    assert none["job"]["result"]["rows"] == 0 and none["audit_log_gaps"]["missing_numbers"] == 3  # 0 rows of a log with a gap
    asked = await rows({"kind": "command"}, columns=["time", "command"])
    assert asked["columns_added"] == ["command_from", "note"] and asked["columns_added_note"] == srv.COLUMNS_ADDED_NOTES[KIND]
    assert {r["command_from"] for r in asked["rows"]} == {"USER_CMD", "EXECVE"}
    each = await rows({"records": True, "kind": "typed input"})
    assert [r["type"] for r in each["rows"]] == ["TTY"] and "comm" in each["rows"][0]["fields"] and "6E6F742D61" not in str(each)
