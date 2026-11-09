"""Adversarial review of 9ea2e5c's features (2026-11-09): per-file offers remember only live files, with files only named
as captures optional (D1) and a place past OFFER_FILES_MAX not coverable by path (P2); jump_processes counts a program
once whatever path names it (D2); partial_result only for a cancelled job that kept rows (D4); the form posts' count
keeps its "at least" (P3); the Defender note claims nothing of what the store holds (P5)."""
from __future__ import annotations

import pytest
from test_r1104 import _fresh  # noqa: F401 - the same memories reset per test

import clouddiskexplorer_mcp.server as srv

REAL = "/home/u/real.pcap"
CAPLET = "/usr/share/bettercap/caplets/http-ui.cap"
OLD = "/home/u/old.pcap"
OFFER = {"disk": "pc", "volume": "2", "kind": "pcap"}


def _known(paths, status="done"):
    return [("1-5", "pc", "2", "pcap", {"path": p}, status) for p in paths]


def _note(rows):
    srv._note_offer_files("pc", "2", "pcap", *srv._per_file_paths(rows, "pcap"))


def test_a_caplet_or_a_deleted_capture_does_not_stop_the_real_captures_run_covering_the_offer():
    _note([{"path": REAL, "file_type": "pcap capture"}, {"path": CAPLET}, {"path": OLD, "deleted": True}])
    assert srv._offer_files[("pc", "2", "pcap")] == {REAL: True, CAPLET: False}
    assert srv._run_covers(OFFER, _known([REAL]))
    assert not srv._run_covers(OFFER, _known([OLD]))


def test_named_captures_of_unknown_type_need_one_of_them_named():
    _note([{"path": REAL}, {"path": CAPLET}])
    assert srv._run_covers(OFFER, _known([CAPLET]))
    assert not srv._run_covers(OFFER, _known(["/elsewhere.pcap"]))


def test_a_typed_capture_must_be_named_even_beside_an_optional_one():
    _note([{"path": REAL, "file_type": "pcap capture"}, {"path": CAPLET}])
    assert not srv._run_covers(OFFER, _known([CAPLET]))


def test_a_place_with_more_files_than_kept_is_not_coverable_by_path(monkeypatch):
    monkeypatch.setattr(srv, "OFFER_FILES_MAX", 2)
    srv._note_offer_files("pc", "2", "pcap", ["/a.pcap", "/b.pcap"])
    assert srv._run_covers(OFFER, _known(["/a.pcap", "/b.pcap"]))
    srv._note_offer_files("pc", "2", "pcap", ["/c.pcap"])
    assert srv._offer_files[("pc", "2", "pcap")] is None
    assert not srv._run_covers(OFFER, _known(["/"]))
    srv._note_offer_files("pc", "2", "pcap", ["/d.pcap"])  # stays not coverable
    assert srv._offer_files[("pc", "2", "pcap")] is None


def _jump(process, old="2020-01-01T00:00:00Z", new="2020-01-01T05:00:00Z"):
    return {"large": True, "jump_seconds": 18000, "old_time": old, "new_time": new, "process": process}


def test_one_program_named_by_two_paths_is_one_process():
    counts = srv._clock_counts([_jump("\\Device\\HarddiskVolume2\\Windows\\System32\\svchost.exe"),
                                _jump("C:\\Windows\\System32\\SVCHOST.EXE")])
    assert counts["jump_processes"] == {"svchost.exe"}
    counts = srv._clock_counts([_jump("C:/Windows/System32/svchost.exe"), _jump("VBoxService.exe", new="x")])
    assert counts["jump_processes"] == {"svchost.exe", "vboxservice.exe"}


@pytest.mark.parametrize("kept, flagged", [(0, False), (3, True)])
def test_partial_result_is_flagged_only_for_rows_kept(kept, flagged):
    flags = srv._flags_of({"partial_rows": kept}, {})
    assert any(f["flag"] == "partial_result" for f in flags) is flagged


@pytest.mark.parametrize("counted, key", [({"form_posts": 4}, "form_posts"),
                                          ({"form_posts_at_least": 4}, "form_posts_at_least")])
async def test_the_form_posts_read_with_keeps_at_least(monkeypatch, counted, key):
    async def row_counts(*args):
        return counted

    monkeypatch.setattr(srv, "_row_counts", row_counts)
    out = await srv._form_posts_read_with("1-1", [], 10, {"http"})
    assert out[key] == 4 and set(out) == {key, "read_with"}


def test_the_defender_note_claims_nothing_of_what_the_store_holds():
    assert "own records" not in srv.DEFENDER_KEPT_NOTE and "not established" in srv.DEFENDER_KEPT_NOTE


def test_a_file_once_known_as_a_capture_stays_required():
    _note([{"path": REAL, "file_type": "pcap capture"}, {"path": CAPLET}])
    _note([{"path": REAL}])  # a later page without its type
    assert srv._offer_files[("pc", "2", "pcap")][REAL] is True
    assert not srv._run_covers(OFFER, _known([CAPLET]))
