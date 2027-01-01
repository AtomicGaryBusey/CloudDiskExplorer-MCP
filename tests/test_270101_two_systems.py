"""What cdexp 6c9ce059 says of more than one installation on a volume, of files that are not at the usual place, of a system that is in a folder
(systems-in-folders), and of programs that Windows leaves out of its list (program-system-component)."""

from __future__ import annotations

import subprocess
import zipfile

import pytest
from conftest import CDEXP

import clouddiskexplorer_mcp.server as srv


@pytest.mark.parametrize("kind", srv.ELSEWHERE_KINDS)
async def test_files_at_another_place_lead_the_job_and_its_pages(call, monkeypatch, kind):
    from test_r1104 import _generation, _job
    from test_round25 import _done
    _job(monkeypatch, [], kind, [], summary={"elsewhere": 3})
    _generation(monkeypatch)
    out = await srv._finished(_done(kind))
    assert (out["elsewhere_count"], out["elsewhere_count_note"]) == (3, srv.NOT_USUAL_PLACE_NOTE) and list(out).index("elsewhere_count") < list(out).index("id")
    page = await call("cdexp_job_results", job_id="1-1")
    assert page["elsewhere_count"] == 3 and {"flag": "elsewhere_count", "count": 3} in srv._summary_flags(kind, {"elsewhere": 3})
    assert set(srv.ROW_COUNTS_TOP) >= {"elsewhere_count", "elsewhere_count_note", "installations_count", "installations_count_note"}


def test_it_takes_no_other_notes_name():
    """Its first form had the name of the note on rows that name such a file, and replaced it (the whole suite found it)."""
    said = srv._said_counts("explorer", {"elsewhere": 3})
    assert set(said) == {"elsewhere_count", "elsewhere_count_note"} and srv.ELSEWHERE_NOTE not in said.values()
    assert said["elsewhere_count_note"] == srv.FLAG_NOTES["elsewhere_count"]


def test_a_shortcut_job_keeps_its_own_count():
    assert srv._said_counts("lnk", {"elsewhere": 3}) == {}


@pytest.mark.parametrize("kind", ["execution", "launched"])
async def test_rows_of_two_installations_are_said_to_be(call, monkeypatch, kind):
    from test_r1104 import _generation, _job
    from test_round25 import _done
    summary = {"installations": ["/", "/Windows.old"]}
    _job(monkeypatch, [], kind, [], summary=summary)
    _generation(monkeypatch)
    out = await srv._finished(_done(kind))
    assert (out["installations_count"], out["installations_count_note"]) == (2, srv.INSTALLATION_NOTES[kind])
    assert (await call("cdexp_job_results", job_id="1-1"))["installations_count"] == 2
    assert {"flag": "installations_count", "count": 2} in srv._summary_flags(kind, summary)  # a count: never a folder's name
    assert "installations_count" in srv.FLAG_NOTES


@pytest.mark.parametrize("value", [None, [], ["/"], "/Windows.old", 2])
def test_one_installation_is_no_news(value):
    assert srv._said_counts("launched", {"installations": value}) == {} and srv._said_counts("evtx", {"installations": ["/", "/a"]}) == {}


def test_programs_that_windows_does_not_list_are_counted():
    data = {"found": [{"programs": [{"system_component": True}, {"system_component": False}, {"system_component": 1}, {}, "x"]}, {"programs": None}, "x"]}
    srv._unlisted_programs(data)
    assert (data["programs_unlisted"], data["programs_unlisted_note"]) == (1, srv.PROGRAMS_UNLISTED_NOTE)
    assert "By itself it shows neither" in srv.PROGRAMS_UNLISTED_NOTE
    none: dict = {"found": [{"programs": [{"system_component": False}]}]}
    srv._unlisted_programs(none)
    assert set(none) == {"found"}


@pytest.mark.parametrize("section", [None, "programs"])
async def test_the_system_tool_gives_that_count(call, monkeypatch, section):
    from test_270101_one_account_programs import NEW, PROGRAM, _found
    _found(monkeypatch, {"product_name": "Windows 7", "programs": [{**PROGRAM, "system_component": True}, PROGRAM], **NEW})
    out = await call("cdexp_system", disk="pc", volume="0", **({"section": section} if section else {}))
    assert (out["programs_unlisted"], out["programs_unlisted_note"]) == (1, srv.PROGRAMS_UNLISTED_NOTE)


def test_what_is_found_has_no_word_of_a_folder():
    data = {"found": [{"system": "linux"}], "system_in_folder": "x"}
    assert srv._system_in_folder(data) is False and set(data) == {"found"}
    for odd in (None, "", 3, ["x"]):
        data = {"found": [], "system_in_folder": odd}
        assert srv._system_in_folder(data) is False and set(data) == {"found"}


async def test_a_linux_in_a_folder_of_a_zip_is_not_called_absent(call, cdexp_env, tmp_path):
    if "systems-in-folders" not in (await srv._features() or []):
        pytest.skip("this cdexp has no systems-in-folders (before 6c9ce059)")
    with zipfile.ZipFile(tmp_path / "c.zip", "w") as made:
        made.writestr("auto/etc/passwd", "root:x:0:0::/root:/bin/sh\n")
    subprocess.run([str(CDEXP), "add", "collected", str(tmp_path / "c.zip")], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk="collected", volume="0", wait_seconds=60)
    for tool in ("cdexp_accounts", "cdexp_network", "cdexp_system", "cdexp_timezone"):
        out = await call(tool, disk="collected", volume="0")
        assert out["found"] == [] and "Linux in /auto" in out["system_in_folder"], tool
        assert out["system_in_folder_note"] == srv.SYSTEM_IN_FOLDER_NOTE and not {"note", "none_found_note", "linux_note"} & set(out), tool
