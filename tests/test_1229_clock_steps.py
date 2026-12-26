"""Round r1229: a log's own records stepping back at a logged clock change are that change's trace, not another change; a step that no
log records as a change is counted apart, as inferred."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv
from conftest import CDEXP_SRC
from test_round36 import _flag_job
from test_round37 import _change

KERNEL, SECURITY = "System log, Kernel-General 1", srv.CLOCK_4616_SOURCE
TRACE = "the log's own records step back, as a logged change set back: "
UNLOGGED = "no change logged: the log's own records step back"
FIRST_BOOT = "not known: records stamped before the log's first boot"
OLD, NEW = "2021-04-28T16:58:22.9Z", "2021-04-28T14:58:24.7Z"


def _logged(source, record, old=OLD, new=NEW, jump=-7198.2):
    return {**_change(source, old, new, jump), "record": record, "process": "C:\\Windows\\System32\\svchost.exe"}


def _step(source, old, new=NEW, jump=-7100.0):
    return {**_change(source, old, new, jump), "logged": None, "record": None, "process": None}


LOGGED = [_logged(KERNEL, 502), _logged(SECURITY, 5874)]
TRACES = [_step(f"{TRACE}{KERNEL} (record 502)", "2021-04-28T16:58:22.8Z"),
          _step(f"{TRACE}{SECURITY} (record 5874)", "2021-04-28T16:57:10Z")]
STEPS = [_step(UNLOGGED, "2021-04-30T00:51:06Z"), _step(UNLOGGED, "2021-04-30T00:51:08Z"), _step(FIRST_BOOT, "2021-04-25T19:27:29Z")]


async def _status(call, monkeypatch, rows):
    _flag_job(monkeypatch, rows, "clock-changes")
    return await call("cdexp_job_status", job_id="1-1")


@pytest.mark.parametrize("rows", [LOGGED + TRACES, TRACES + LOGGED])
async def test_the_trace_of_a_logged_change_is_no_second_change(call, monkeypatch, rows):
    out = await _status(call, monkeypatch, rows)
    assert out["clock_jumps"] == {"forward": 0, "back": 1, "large_records": 2, "security_4616": 1}
    assert len(out["large_jumps"]) == 1 and "basis" not in out["large_jumps"][0]
    assert [r["record"] for r in out["large_jumps"][0]["records"]] == [5874, 502]
    assert out["jump_programs"] == {"svchost.exe": 1, "another program": 0, "none named": 0}


async def test_a_job_whose_changes_were_all_shown_is_read(call, monkeypatch):
    await _status(call, monkeypatch, LOGGED + TRACES + STEPS + [_change(KERNEL, OLD, NEW, 0.5)] * 9)
    assert "unread" not in await call("cdexp_flagged")


async def test_a_step_that_no_log_records_is_counted_apart_and_says_why(call, monkeypatch):
    out = await _status(call, monkeypatch, LOGGED + STEPS)
    assert out["clock_jumps"] == {"forward": 0, "back": 1, "large_records": 2, "security_4616": 1, "inferred": 3}
    assert {j["from"]: j.get("basis") for j in out["large_jumps"]} == {
        OLD: None, "2021-04-30T00:51:06Z": "no change logged", "2021-04-30T00:51:08Z": "no change logged",
        "2021-04-25T19:27:29Z": "records stamped before the log's first boot"}
    assert out["jump_programs"] == {"svchost.exe": 1, "another program": 0, "none named": 0}
    flag = (await call("cdexp_flagged"))["flagged"][0]
    assert flag["back"] == 1 and flag["inferred"] == 3


async def test_steps_alone_are_a_flag_still(call, monkeypatch):
    out = await _status(call, monkeypatch, STEPS[:1])
    assert out["clock_jumps"] == {"forward": 0, "back": 0, "large_records": 0, "security_4616": 0, "inferred": 1}
    assert len(out["large_jumps"]) == 1 and "jump_programs" not in out
    assert (await call("cdexp_flagged"))["flagged"][0]["inferred"] == 1


@pytest.mark.parametrize("source", [f"{TRACE}{KERNEL} (record 999)", f"{TRACE}{KERNEL} (record 5874)"])
async def test_a_trace_of_a_record_that_is_not_there_is_kept(call, monkeypatch, source):
    out = await _status(call, monkeypatch, [*LOGGED, _step(source, "2021-04-28T16:50:00Z")])
    assert out["clock_jumps"]["back"] == 1 and out["clock_jumps"]["inferred"] == 1
    assert [j.get("basis") for j in out["large_jumps"]].count(srv.CLOCK_TRACE_BASIS) == 1


async def test_a_trace_of_a_small_change_is_kept(call, monkeypatch):
    out = await _status(call, monkeypatch, [_logged(KERNEL, 502, jump=-59.0), TRACES[0]])
    assert out["clock_jumps"]["inferred"] == 1 and out["large_jumps"][0]["basis"] == srv.CLOCK_TRACE_BASIS


@pytest.mark.parametrize("order", [1, -1])
async def test_a_step_with_a_logged_changes_times_is_that_change(call, monkeypatch, order):
    out = await _status(call, monkeypatch, [*LOGGED, _step(UNLOGGED, OLD)][::order])
    assert out["clock_jumps"]["back"] == 1 and not out["clock_jumps"].get("inferred")
    assert len(out["large_jumps"]) == 1 and "basis" not in out["large_jumps"][0]


@pytest.mark.parametrize("source", [None, 7, "another source", UNLOGGED + " twice", "x" + UNLOGGED,
                                    f"x {TRACE}{KERNEL} (record 502)", f"{TRACE}{KERNEL} (record 502) x"])
async def test_other_words_are_a_change_as_before(call, monkeypatch, source):
    out = await _status(call, monkeypatch, [{**_step("", OLD), "source": source}])
    assert out["clock_jumps"]["back"] == 1 and "basis" not in out["large_jumps"][0]


def test_these_are_cdexps_own_words():
    held = "".join(p.read_text() for p in (CDEXP_SRC / "cdexp").rglob("*.py")) if (CDEXP_SRC / "cdexp").is_dir() else \
        "".join(p.read_text() for p in (CDEXP_SRC / "src" / "cdexp").rglob("*.py"))
    if TRACE not in held:
        pytest.skip("this cdexp gives no such rows")
    assert "(record {explained['record']})" in held
    assert set(srv.CLOCK_BASES) == {UNLOGGED, FIRST_BOOT} and all(words in held for words in srv.CLOCK_BASES)
