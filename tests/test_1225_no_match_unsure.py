"""cdexp_search_files: a file read damaged, or not as it was, says so without a match too (security review of 2026-12-25). And a
carve whose end this server did not see is not called wholly checked."""

from __future__ import annotations

from urllib.parse import quote

import pytest
from test_1225_damage_passed import HAS, HEADER, MENDED, UNCHECKED
from test_r1221 import _recovering

import clouddiskexplorer_mcp.server as srv

SAFE = " (),:'"
NOTES = {"never_read": srv.NEVER_READ_NOTE, "data_errors": srv.DATA_ERRORS_NOTE, "second_fat": srv.SECOND_FAT_NOTE,
         "damage_passed": srv.DAMAGE_PASSED_NOTE, "sectors_unchecked": srv.SECTORS_UNCHECKED_NOTE, "recovery": srv.RECOVERY_NOTE}


def _files(monkeypatch, n=1, deleted=False, name="/f{}"):
    async def found(*_a, **_k):
        return ([{"path": name.format(i), "ref": i, "size": 5, "deleted": deleted, "kind": "file"} for i in range(n)], False, True)
    monkeypatch.setattr(srv, "_select", found)


async def _search(call, pattern="zzz", **more):
    return await call("cdexp_search_files", disk="pc", volume="1", pattern=pattern, name="*", **more)


@pytest.mark.parametrize("header, mark, value, deleted", [
    (HEADER, "damage_passed", True, False), ({"X-Cdexp-Never-Read": "up to 512 of 5 bytes"}, "never_read", None, False),
    ({"X-Cdexp-Data-Errors": "512 of 5 bytes"}, "data_errors", None, False), ({"X-Cdexp-Second-Fat": "2 9"}, "second_fat", None, False),
    ({"X-Cdexp-Damage-Passed": quote(UNCHECKED, safe=SAFE)}, "sectors_unchecked", True, False),
    ({"X-Cdexp-Recovery": "3 1"}, "recovery", {"clusters": 3, "in_use_now": 1}, True),
    ({"X-Cdexp-Recovery": "other words"}, "recovery", {"clusters": None, "in_use_now": None}, True)])
async def test_a_file_without_a_match_says_what_was_not_read_right(call, monkeypatch, header, mark, value, deleted):
    _recovering(monkeypatch, header, features=HAS)
    _files(monkeypatch, 12, deleted)
    out = await _search(call)
    said = out["no_match_unsure"]
    assert out["matches"] == 0 and out["files"] == [] and out["files_scanned"] == 12
    assert said["files"] == 12 and said["with"] == {mark: 12} and len(said["first"]) == srv.NO_MATCH_UNSURE_SHOWN
    assert said["first"][0]["path"] == "/f0" and said["first"][0]["ref"] == 0 and mark in said["first"][0]
    assert value is None or said["first"][0][mark] == value
    assert srv.NO_MATCH_UNSURE_NOTE in out["notes"] and NOTES[mark] in out["notes"]
    out = await _search(call, "ell")
    assert "no_match_unsure" not in out and mark in out["files"][0]  # with a match it is said beside it


@pytest.mark.parametrize("header, deleted", [({}, False), ({"X-Cdexp-Recovery": "3 0"}, True),
                                             ({"X-Cdexp-Damage-Passed": quote(MENDED, safe=SAFE)}, False)])
async def test_a_file_read_right_is_not_listed(call, monkeypatch, header, deleted):
    _recovering(monkeypatch, header, features=HAS)
    _files(monkeypatch, 3, deleted)
    out = await _search(call)
    assert out["files_scanned"] == 3 and "no_match_unsure" not in out and srv.NO_MATCH_UNSURE_NOTE not in out.get("notes", [])


async def test_damage_known_only_after_the_headers_counts_too(call, monkeypatch):
    _recovering(monkeypatch, {}, features=HAS)
    _files(monkeypatch, 2)

    async def later(told, *_a):
        told["X-Cdexp-Damage-Passed"] = "x"
    monkeypatch.setattr(srv, "_damage_later", later)
    assert (await _search(call))["no_match_unsure"]["with"] == {"damage_passed": 2}


async def test_the_page_stays_within_its_budget_and_every_file_is_counted_once(call, monkeypatch):
    _recovering(monkeypatch, HEADER, features=HAS)
    _files(monkeypatch, 12, name="/" + "d" * 150 + "{}")
    sized, real = [], srv._size
    monkeypatch.setattr(srv, "_size", lambda value: sized.append(real(value)) or sized[-1])
    await _search(call)
    low, high = min(sized), max(sized)  # from too small for one file to all twelve, ten of them listed
    lists = set()
    for room in range(low - 1500, high + 60, 53):
        monkeypatch.setattr(srv, "PAGE_BUDGET", room)
        out = await _search(call)
        said = out.get("no_match_unsure", {"files": 0, "with": {}, "first": []})
        assert out["files_scanned"] == said["files"] == said["with"].get("damage_passed", 0)
        assert (out["next_offset"] is None) == (said["files"] == 12) and out["next_offset"] in (None, said["files"])
        assert out["next_offset"] is None or out["stopped"] == "page_budget"
        assert (srv.DAMAGE_PASSED_NOTE in out.get("notes", [])) is bool(said["files"])
        lists.add((said["files"], len(said["first"])))
    assert {(0, 0), (12, 10)} < lists and any(files == 12 and shown < 10 for files, shown in lists)  # the list gives way first


GOOD = {"files_checked": 2, "verified": 2}


@pytest.mark.parametrize("end, checked, bad, note", [
    ({"status": "done", "carved_files": 2}, GOOD, [], "CARVE_CHECK_NOTE"), ({"status": "cancelled", "carved_files": 2}, GOOD, [], "CARVE_CHECK_NOTE"),
    ({"status": "cancelled", "carved_files": 1}, GOOD, [], "CARVE_CHECK_NOTE"), ({"status": "done", "carved_files": 1}, GOOD, [], "CARVE_CHECK_BAD"),
    ({"status": "error", "carved_files": 3}, GOOD, [], "CARVE_CHECK_BAD"), ({"status": "done"}, GOOD, [], "CARVE_CHECK_BAD"),
    ({"status": "unknown", "reason": "cdexp_exited"}, GOOD, [], "CARVE_CHECK_UNKNOWN"),
    ({"status": "unknown", "reason": "job_not_answered"}, GOOD, [], "CARVE_CHECK_UNKNOWN"),
    ({"status": "error"}, GOOD, [], "CARVE_CHECK_UNKNOWN"), ({"status": "unknown"}, GOOD, ["a"], "CARVE_CHECK_BAD"),
    ({"status": "unknown"}, {**GOOD, "check_failed": "OSError"}, [], "CARVE_CHECK_BAD")])
def test_a_carve_is_called_checked_only_where_its_count_is_known_and_met(end, checked, bad, note):
    assert srv._carve_summary(end, checked, bad)["carve_check_note"] == getattr(srv, note)
