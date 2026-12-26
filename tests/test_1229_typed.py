"""Round r1229: typed_installs held 24 commands where installs_by_hand said 19, and no note said why."""

import clouddiskexplorer_mcp.server as srv


def _row(time, action, package, commandline, by_hand=True):
    return {"time": time, "action": action, "package": package, "version": "1", "commandline": commandline,
            "by_hand": by_hand, "note": None}


ROWS = [_row("2024-01-01T00:00:00Z", "install", "zip", "apt-get install zip"),
        _row("2024-01-02T00:00:00Z", "remove", "zip", "apt-get remove zip"),
        _row("2024-01-03T00:00:00Z", "upgrade", "apt", "apt-get upgrade"),
        _row("2024-01-04T00:00:00Z", "install", "zip", "apt-get install zip"),
        _row("2023-01-01T00:00:00Z", "install", "base", "debconf", by_hand=False)]


def test_the_list_has_upgrades_removals_and_a_command_run_twice():
    listed = srv._typed_list({t for r in ROWS if (t := srv._typed_install(r)) is not None}, None)
    assert [e["action"] for e in listed] == ["install", "remove", "upgrade", "install"]
    assert len({e["commandline"] for e in listed if e["action"] == "install"}) == 1  # as installs_by_hand counts


def test_the_notes_say_what_the_list_holds_and_what_the_flag_counts():
    listed, flag = srv.TYPED_INSTALLS_NOTE, srv.FLAG_NOTES["installs_by_hand"]
    assert "package commands" in listed and "package installs run" not in listed
    for note in (listed, srv.SYSTEM_INSTALLS_NOTE):
        assert "action says" in note and "distinct install command lines only" in note
        assert "installs_by_hand" in note and "by hand or by a script" in note
    assert "with a cdexp that marks them upgrades and removals too" in listed  # an older one marks installs alone
    assert "read_with reads the installs' package rows" in listed
    assert "upgrades, removals, and a command line run twice" in flag and "typed by hand" not in flag


def test_read_with_reads_the_installs_alone():
    call = srv._typed_installs_read("1-1", {"installs_by_hand": 1})["read_with"]
    assert call["arguments"]["where"] == {"note": {"contains": srv.TYPED_INSTALLS_MARK}}
    assert call["why"].startswith("reads only the installs")


def test_the_unread_jobs_note_does_not_say_that_shown_removals_were_not_read():
    assert "upgrades and removals too, with a cdexp that marks them); its other rows were not read" in srv.TYPED_GIVEN_NOTE
