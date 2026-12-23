"""cdexp's batch of 2026-12-23 (899ea5f1 to 29c45212) as this server offers it."""

import copy
import json
import subprocess
import tarfile

import pytest

import clouddiskexplorer_mcp.server as srv
from conftest import CDEXP, CDEXP_PYTHON, FIXTURES
from test_round26 import _features, _post

# -- kind systemd-journal (cdexp 01190ed1, feature systemd-journal from 663d85e5) --------------------------------------

JOURNAL = "/var/log/journal/" + "22" * 16 + "/system.journal"
MAKE_JOURNALS = """
import sys
sys.path.insert(0, sys.argv[2])
import journalmaker
T0 = 1_700_000_000_000_000
maker = journalmaker.Maker()
maker.add([("MESSAGE", "Accepted password for root"), ("_SYSTEMD_UNIT", "ssh.service"), ("_PID", "7"),
           ("SYSLOG_IDENTIFIER", "sshd"), ("PRIORITY", "6"), ("_HOSTNAME", "alpha")], T0)
maker.add([("MESSAGE", "Started web."), ("UNIT", "web.service"), ("_SYSTEMD_UNIT", "init.scope")], T0 + 1000)
maker.add([("MESSAGE", "never linked"), ("_SYSTEMD_UNIT", "ssh.service")], T0 + 2000, link=False)
open(sys.argv[1], "wb").write(maker.bytes())
"""


@pytest.fixture(scope="module")
def journal_disk(cdexp_env, tmp_path_factory) -> str:
    work = tmp_path_factory.mktemp("journal")
    subprocess.run([str(CDEXP_PYTHON), "-I", "-c", MAKE_JOURNALS, str(work / "a.journal"), str(FIXTURES.parent)],
                   check=True, capture_output=True)
    with tarfile.open(work / "journal.tar", "w") as tar:
        tar.add(work / "a.journal", arcname=JOURNAL[1:])
    subprocess.run([str(CDEXP), "add", "journal", str(work / "journal.tar")], env=cdexp_env, check=True,
                   capture_output=True)
    return "journal"


async def test_systemd_journal_is_refused_without_its_feature_and_sent_as_cdexp_takes_it(call, monkeypatch):
    posted = _post(monkeypatch)
    _features(monkeypatch, [])
    with pytest.raises(Exception, match="systemd-journal"):
        await call("cdexp_run_analysis", disk="linux", volume="0", kind="systemd-journal")
    assert posted == []
    _features(monkeypatch, ["systemd-journal"])
    options = {"path": JOURNAL, "grep": "root|web", "after": "2023-11-14T22:00:00Z", "before": "2023-11-15",
               "limit": 5, "fields": True}
    await call("cdexp_run_analysis", disk="linux", volume="0", kind="systemd-journal", options={**options, "unit": "ssh"})
    assert posted[-1] == (("disks", "linux", "volumes", "0", "analysis", "systemd-journal"), {**options, "unit": ["ssh"]})
    out = await call("cdexp_run_analysis", disk="linux", volume="0", kind="systemd-journal",
                     options={"under": "/var/log/journal", "since": "2023-11-14", "until": "2023-11-15"})
    assert posted[-1][1] == {"path": "/var/log/journal", "after": "2023-11-14", "before": "2023-11-15"}
    assert len(out["options_read_as"]) == 3


@pytest.mark.parametrize("options, words", [
    ({"unit": 5}, "unit"), ({"unit": []}, None), ({"unit": [""]}, "unit"), ({"grep": ""}, "grep"),
    ({"grep": "x" * 501}, "1 to 500"), ({"grep": "("}, "not a regular expression"), ({"grep": "(a+)+$"}, "nested"),
    ({"after": "yesterday"}, "ISO 8601"), ({"before": 5}, "ISO 8601"), ({"limit": 0}, "limit"), ({"limit": True}, "limit"),
    ({"limit": "3"}, "limit"), ({"fields": "yes"}, "fields"), ({"path": 5}, "path"), ({"priority": 3}, "does not take")])
async def test_systemd_journals_options_are_checked(call, monkeypatch, options, words):
    posted = _post(monkeypatch)
    _features(monkeypatch, ["systemd-journal"])
    if words is None:
        await call("cdexp_run_analysis", disk="linux", volume="0", kind="systemd-journal", options=options)
        return
    with pytest.raises(Exception, match=words):
        await call("cdexp_run_analysis", disk="linux", volume="0", kind="systemd-journal", options=options)
    assert posted == []


async def test_a_real_journal_is_listed_with_its_unlisted_entry_said(call, journal_disk):
    await call("cdexp_index_volume", disk=journal_disk, volume="0", wait_seconds=60)
    done = await call("cdexp_run_analysis", disk=journal_disk, volume="0", kind="systemd-journal", wait_seconds=60,
                      options={"fields": True})
    job = done["job"]
    assert job["status"] == "done" and done["formats"] == ["csv", "json"]
    page = await call("cdexp_job_results", job_id=job["id"])
    assert page["columns_default"] == list(srv.COLUMNS_DEFAULT["systemd-journal"])
    assert [(r["time"][:19], r["unit"], r["about_unit"], r["identifier"], r["pid"], r["level"], r["message"], r["listed"])
            for r in page["rows"]] == [
        ("2023-11-14T22:13:20", "ssh.service", None, "sshd", 7, "info", "Accepted password for root", True),
        ("2023-11-14T22:13:20", "init.scope", "web.service", None, None, None, "Started web.", True),
        ("2023-11-14T22:13:20", "ssh.service", None, None, None, None, "never linked", False)]
    assert page["substance_left_out"] == {"fields": 3}
    summary = page["summary"]
    assert (summary["files"], summary["entries"], summary["shown"], summary["unlisted"]) == (1, 3, 3, 1)
    assert summary["journal_files"][0]["file"] == JOURNAL and "journal_files_total" not in page
    later = await call("cdexp_job_results", job_id=job["id"], offset=1)
    assert "journal_files" not in later["summary"] and later["summary"]["unlisted"] == 1
    asked = await call("cdexp_job_results", job_id=job["id"], columns=["time", "message"],
                       where={"fields._HOSTNAME": {"eq": "alpha"}})
    assert asked["columns_added"] == ["listed", "note"] and asked["matched"] == 1
    assert asked["columns_added_note"] == srv.COLUMNS_ADDED_NOTES["systemd-journal"]
    only = await call("cdexp_run_analysis", disk=journal_disk, volume="0", kind="systemd-journal", wait_seconds=60,
                      options={"unit": "ssh", "limit": 1})
    assert (await call("cdexp_job_results", job_id=only["job"]["id"]))["total"] == 1


def test_systemd_journals_files_are_cut_to_a_page_with_their_count():
    files = [{"file": f"/var/log/journal/x/{n}.journal", "notes": []} for n in range(srv.JOURNAL_FILES_SHOWN + 3)]
    summary = {"files": len(files), "journal_files": files}
    before = copy.deepcopy(summary)
    cut, extra = srv._journal_files_cut("systemd-journal", summary, 0)
    assert cut == {"files": len(files), "journal_files": files[:srv.JOURNAL_FILES_SHOWN]} and summary == before
    assert extra["journal_files_total"] == len(files) and f"first {srv.JOURNAL_FILES_SHOWN} of the" in extra["journal_files_note"]
    assert srv._journal_files_cut("systemd-journal", summary, 50) == ({"files": len(files)}, {})
    few = {"journal_files": files[:srv.JOURNAL_FILES_SHOWN]}
    assert srv._journal_files_cut("systemd-journal", few, 0) == (few, {})
    assert srv._journal_files_cut("text-logs", summary, 0) == (summary, {})
    assert srv._journal_files_cut("systemd-journal", None, 0) == (None, {})


def test_a_run_with_fields_covers_one_without_and_a_narrowed_one_does_not():
    call = {"disk": "d", "volume": "0", "kind": "systemd-journal"}
    assert srv._covered(call, [("d", "0", "systemd-journal", {"fields": True})])
    for narrow in ({"limit": 5}, {"unit": ["ssh"]}):
        assert not srv._covered(call, [("d", "0", "systemd-journal", narrow)])
    assert "fields" not in srv._capped_note("systemd-journal") and "limit" in srv._capped_note("systemd-journal")


@pytest.mark.parametrize("place, options, noted", [("remote", {}, True), ("remote", {"unit": ["ssh"]}, True),
                                                   ("remote", {"limit": 9}, False), ("local", {}, False)])
async def test_a_journal_read_over_a_network_says_what_it_costs(monkeypatch, place, options, noted):
    async def _place(disk):
        return place
    monkeypatch.setattr(srv, "_disk_place", _place)
    assert await srv._cost_note("d", "0", "systemd-journal", options) == (srv.SYSTEMD_JOURNAL_COST_NOTE if noted else None)


def test_systemd_journals_help_claims_no_more_than_cdexp():
    help_ = srv.ANALYSIS_HELP["systemd-journal"]
    for words in ("not one list in time order", "any program can write them", "cdexp cannot say why",
                  "Not checked: the entries' hashes", "deleted journal files are not read", "still reads each file to its end",
                  "not the newest", "untrusted"):
        assert words in help_, words
    assert "systemd-journal" in srv.cdexp_run_analysis.__doc__ and "systemd-journal" not in srv.BASE_KINDS
