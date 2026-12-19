"""Round r1220's server items (section 4a of scores/r1220), and a guard: no agent-visible text names a round."""

from __future__ import annotations

import asyncio
import json
import re

import pytest

import clouddiskexplorer_mcp.server as srv

ROUND_NAME = re.compile(r"\bround[s]? (r1[0-9]{3}|[0-9]{1,2}\b)|\br1[0-9]{3}\b|MCP server's round", re.I)


# -- the guard (cdexp's fe9d3b4c found its own: fat-orphans' summary named a round) ------------------------------------

def test_no_agent_visible_text_names_an_evaluation_round():
    texts = [srv.mcp.instructions or "", *srv.ANALYSIS_HELP.values(),
             *(v for k, v in vars(srv).items() if k.isupper() and isinstance(v, str))]
    for tool in asyncio.run(srv.mcp.list_tools()):
        texts += [tool.description or "", json.dumps(getattr(tool, "input_schema", None) or {})]
    named = [t[:120] for t in texts if ROUND_NAME.search(t)]
    assert not named, named


# -- item 6: never cut evtx's decoded or exif's gps_edit_signs ---------------------------------------------------------

def test_decoded_and_gps_edit_signs_are_never_cut():
    row = {"decoded": "x" * 500, "gps_edit_signs": "y" * 500, "other": "z" * 500}
    cut, _ = srv._cut_cells([row], 100)
    assert cut[0]["decoded"] == "x" * 500 and cut[0]["gps_edit_signs"] == "y" * 500
    assert cut[0]["other"].endswith(srv.CELL_CUT_MARK)


def _literals(source: str) -> list[str]:
    """Every string literal of a module, f-string parts included, docstrings left out (cdexp's own guard's walk)."""
    import ast
    tree = ast.parse(source)
    docs = {id(node.body[0].value) for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)
            and isinstance(node.body[0].value.value, str)}
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs]


def test_no_string_literal_in_the_package_names_an_evaluation_round():
    # cdexp's leak was a note built at run time from an f-string: every literal is walked, not only constants.
    import pathlib
    package = pathlib.Path(srv.__file__).parent
    named = [(path.name, text[:120]) for path in sorted(package.glob("*.py"))
             for text in _literals(path.read_text(encoding="utf-8")) if ROUND_NAME.search(text)]
    assert not named, named


def test_the_walk_finds_a_round_name_in_an_f_string_but_not_in_a_docstring():
    source = 'def f(x):\n    """round r1218 docstring"""\n    return f"seen in round r1218: {x}"\n'
    assert any(ROUND_NAME.search(t) for t in _literals(source))
    assert not any(ROUND_NAME.search(t) for t in _literals('def g():\n    """round r1218"""\n    return 1\n'))


# -- item 1: packages' typed installs as a list -----------------------------------------------------------------------

async def test_a_packages_job_lists_its_typed_installs(call, monkeypatch):
    from test_round26 import _job as job26
    from test_r1203 import FsVolume
    mark = srv.TYPED_INSTALLS_MARK
    rows = [{"time": "2019-10-05T10:00:00Z", "action": "install", "package": "irc-bot", "version": "1.0",
             "commandline": "apt-get install irc-bot", "note": f"installed {mark}"},
            {"time": "2016-01-01T00:00:00Z", "action": "install", "package": "base", "version": "2",
             "commandline": None, "note": "from the installer"}]
    job26(monkeypatch, rows, "packages", ["packages"], FsVolume("ext4"), summary={"installs_by_hand": 1})
    out = await srv._row_counts("1-1", "packages", rows, 2)
    assert out["typed_installs"] == [{"time": "2019-10-05T10:00:00Z", "action": "install", "package": "irc-bot",
                                      "version": "1.0", "commandline": "apt-get install irc-bot"}]
    assert out["typed_installs_note"] == srv.TYPED_INSTALLS_NOTE and "typed_installs" in srv.ROW_COUNTS_TOP


# -- item 3: ext-deleted names an owner or folder that holds most of its rows -----------------------------------------

async def test_ext_deleted_names_a_dominant_owner_and_folder(monkeypatch):
    async def generation():
        return 1
    monkeypatch.setattr(srv.client, "generation", generation)
    rows = [{"uid": 113, "parent_dir": "/var/lib/db/stat"}] * 8 + [{"uid": 1000, "parent_dir": "/home/a"}] * 2
    out = await srv._row_counts("1-9", "ext-deleted", rows, 10)
    assert out["ext_rows_mostly"] == {"uid": {"value": "113", "rows": 8, "of": 10},
                                      "parent_dir": {"value": "/var/lib/db/stat", "rows": 8, "of": 10}}
    assert out["ext_rows_mostly_note"] == srv.EXT_DOMINANT_NOTE and "ext_rows_mostly" in srv.ROW_COUNTS_TOP
    even = [{"uid": i, "parent_dir": f"/d{i}"} for i in range(10)]
    assert "ext_rows_mostly" not in await srv._row_counts("1-10", "ext-deleted", even, 10)


# -- security review of fe170a6: the cached counts are scrubbed at each answer, not once ---------------------------

async def test_typed_installs_are_scrubbed_by_the_scrub_as_it_is_at_each_answer(monkeypatch):
    async def generation():
        return 1
    monkeypatch.setattr(srv.client, "generation", generation)
    mark = srv.TYPED_INSTALLS_MARK
    rows = [{"time": "t", "action": "install", "package": "p", "version": "1",
             "commandline": "wget https://secret.example/x", "note": f"x {mark}"}]
    monkeypatch.setattr(srv, "_cell_scrubber", lambda: None)
    first = await srv._row_counts("1-20", "packages", rows, 1)
    assert first["typed_installs"][0]["commandline"] == "wget https://secret.example/x"
    monkeypatch.setattr(srv, "_cell_scrubber", lambda: (lambda text: text.replace("secret.example", "[hidden]")))
    later = await srv._row_counts("1-20", "packages", rows, 1)  # the same job, from the cache
    assert "typed_installs" not in later  # the scrub now changes it: left out


# -- security review of a12edbe: a dominant folder the scrub would change is left out ----------------------------------

async def test_a_dominant_folder_the_scrub_changes_is_left_out(monkeypatch):
    async def generation():
        return 1
    monkeypatch.setattr(srv.client, "generation", generation)
    rows = [{"uid": 113, "parent_dir": "/srv/secret-host/stat"}] * 8 + [{"uid": 5, "parent_dir": "/a"}] * 2
    monkeypatch.setattr(srv, "_cell_scrubber", lambda: (lambda text: text.replace("secret-host", "[hidden]")))
    out = await srv._row_counts("1-30", "ext-deleted", rows, 10)
    assert "parent_dir" not in out["ext_rows_mostly"] and out["ext_rows_mostly"]["uid"]["value"] == "113"


# -- item 9: where not_any, and launched's path and jumplists' last_accessed ----------------------------------------

def test_not_any_is_any_inverse():
    test = srv._where_tests({"paths": {"not_any": ["system32", "winsxs"]}})["paths"]
    assert srv._passes("C:\\\\Program Files\\\\x.exe", test)
    assert not srv._passes("C:\\\\Windows\\\\System32\\\\x.exe", test)
    assert not srv._passes(["C:\\\\a", "C:\\\\Windows\\\\WinSxS\\\\b"], test)  # inside any one element
    assert srv._passes(["C:\\\\a", "D:\\\\b"], test)
    assert not srv._passes(None, test)  # a null cell passes no test but exists: false
    across = srv._where_tests({"x": {"not_any": 'b", "c'}})["x"]
    assert srv._passes(["ab", "cd"], across)  # never across elements, as any


def test_launched_and_jumplists_aliases():
    import conftest
    text = (conftest.CDEXP_SRC / "cdexp" / "ops.py").read_text(encoding="utf-8")
    assert srv.COLUMN_ALIASES["launched"]["path"] == "paths" and '"paths"' in text
    assert srv.COLUMN_ALIASES["jumplists"]["last_accessed"] == "last_access" and '"last_access"' in text


# -- item 12: cdexp_system's Linux boots list kept to its first and last ----------------------------------------------

async def test_a_linux_finding_keeps_its_first_and_last_boots(call, monkeypatch):
    boots = [{"logged": f"Jan  {i} 00:00:00", "kernel": "5.4"} for i in range(76)]

    async def findings(*_a, **_k):
        return {"_untrusted": srv.UNTRUSTED, "found": [{"system": "linux", "release": "x", "boots": list(boots)}]}

    async def nothing(*_a, **_k):
        return {}

    monkeypatch.setattr(srv, "_windows_findings", findings)
    monkeypatch.setattr(srv, "_sticky_present", nothing)
    monkeypatch.setattr(srv, "_offer_on", nothing)
    monkeypatch.setattr(srv, "_system_shadows", nothing)
    out = await call("cdexp_system", disk="pc", volume="2")
    found = out["found"][0]
    assert found["boots_total"] == 76 and len(found["boots"]) == srv.BOOTS_SHOWN
    assert found["boots"][0] == boots[0] and found["boots"][-1] == boots[-1]
    assert found["boots"][srv.BOOTS_EDGE] == boots[76 - (srv.BOOTS_SHOWN - srv.BOOTS_EDGE)]
    assert "76" in found["boots_note"]


# -- item 11: a hashed into_images diff with hash_max_size says the cap is not taken off the images ------------------

async def test_the_cap_is_said_not_to_apply_inside_images(monkeypatch):
    from test_r1212 import _into_gate, OPTS_INTO, SIZED, NONE
    _into_gate(monkeypatch, {"a": SIZED, "b": NONE})
    capped = await srv._diff_hash_refusal("a", "1", {**OPTS_INTO, "hash_max_size": 100_000_000})
    assert capped and srv.DIFF_IMAGES_CAP_WORDS in capped
    plain = await srv._diff_hash_refusal("a", "1", OPTS_INTO)
    assert srv.DIFF_IMAGES_CAP_WORDS not in plain


# -- item 10: a flagged time whose writer offset differs from another's says so -------------------------------------

def test_a_flag_between_times_from_different_writers_says_so():
    entry = {"path": "/a.pdf", "atime": "x", "btime": "y",
             "times": {"atime": {"utc": "x", "flag": "accessed before it was created: ..."}, "btime": {"utc": "y"}},
             "writer_offsets": {"atime": {"offset": 0, "basis": "as recorded"},
                                "btime": {"offset": -240, "basis": "macOS wrote this entry and inverts the sign"}}}
    assert srv._brief(entry)["time_writers_note"] == srv.TIME_WRITERS_NOTE
    assert srv._shape(entry, False, ["atime"])["time_writers_note"] == srv.TIME_WRITERS_NOTE
    same = {**entry, "writer_offsets": {"atime": {"offset": 0}, "btime": {"offset": 0}}}
    assert "time_writers_note" not in srv._brief(same)
    others = {**entry, "writer_offsets": {"btime": {"offset": 0}, "mtime": {"offset": -240}}}  # atime's not known
    assert "time_writers_note" not in srv._brief(others)
    unflagged = {**entry, "times": {"atime": {"utc": "x"}, "btime": {"utc": "y"}}}
    assert "time_writers_note" not in srv._shape(unflagged, False, ["atime"])


# -- cdexp 0feb6a51..0c50d77d: help names the new output ----------------------------------------------------------

@pytest.mark.parametrize("kind, words", [("diff", "summary.categories"), ("udf-history", "last_named"),
                                          ("burns", "earlier_copy_binned"), ("execution", "stored_count")])
def test_help_names_cdexps_new_output(kind, words):
    assert words in srv.ANALYSIS_HELP[kind]


@pytest.mark.parametrize("kind", ["prefetch", "browser-history"])
def test_help_names_the_estimated_session_note(kind):
    assert "7cc1d731" in srv.ANALYSIS_HELP[kind] and "never applied" in srv.ANALYSIS_HELP[kind]


# -- r1219 section 4b item 6 (cdexp 0feb6a51): not_recovered's runs say what a map run begins with ------------------

async def test_a_listed_run_carries_its_map_runs_first_bytes_type(monkeypatch):
    from test_r1112 import _cdexp_jobs, MAP_JOB
    rows = [{"offset": 0, "length": 100, "first_bytes_type": "PNG image (at +512)"},
            {"offset": 200, "length": 100, "first_bytes_type": "text"},
            {"offset": 400, "length": 50, "first_bytes_type": "bad‮type"},
            {"offset": 600, "length": 50, "first_bytes_type": ""},
            {"offset": 800, "length": 50, "first_bytes_type": "x" * 97}]
    _cdexp_jobs(monkeypatch, {"1-1": {"kind": "nonzero-map", "rows": rows},
                              "1-2": {"kind": "fat-orphans", "rows": [{"data_offset": 200, "size": 40}]}})
    runs = {r["offset"]: r for r in (await srv._not_recovered(MAP_JOB, {}))["not_recovered"]["runs"]}
    assert runs[0]["first_bytes_type"] == "PNG image (at +512)"
    assert runs[240] == {"offset": 240, "length": 60}  # begins after the recovered file: not the map run's start
    assert all("first_bytes_type" not in runs[o] for o in (400, 600, 800))  # not cdexp's fixed form
    assert "first_bytes_type" in srv.NOT_RECOVERED_NOTE


def test_the_logon_sentence_names_the_logon_columns():
    for words in ("columns account (", "logon_type", "logon_address", "filter on account with where"):
        assert words in srv.EVTX_LOGONS_SENTENCE and words in srv.EVTX_IDS_NOTE


# -- r1219 section 4b item 6 (DL r3 item 1): search_bytes' recovered counts matches per recovered file -----------------

def test_every_match_is_counted_by_file_even_past_the_pages_room():
    rows = [{"path": "/lost/A", "kind": "file", "size": 1000, "data_offset": 0},
            {"path": "/lost/B", "kind": "file", "size": 100, "data_offset": 500},
            {"path": "/lost/C", "kind": "file", "size": 10, "data_offset": 5000}]
    matches = [{"offset": o} for o in (10, 20, 510, 520, 900)]
    place = {"analysis": "fat-orphans", "base": None, "by_row": {}}
    counts = srv._place_recovered(place, rows, matches, room=200)  # room for one match's rows only
    assert counts["left"] > 0 and "recovered" not in matches[-1]
    assert place["by_row"] == {0: 5, 1: 2}  # A holds all five, B two; C none


async def test_the_summary_lists_the_files_with_most_matches(monkeypatch):
    rows = [{"path": "/lost/" + "x" * 300, "kind": "file", "size": 100, "data_offset": 0},
            {"path": "/lost/B", "kind": "file", "size": 1000, "data_offset": 0}]

    async def get(*segments, params=None):
        return {"total": len(rows), "rows": rows[params["offset"]:params["offset"] + params["limit"]]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    place = {"id": "1-2", "number": "2", "analysis": "fat-orphans", "volume": "1", "base": None}
    out = await srv._recovered_in(place, [{"offset": 5}, {"offset": 50}, {"offset": 500}], 30000)
    assert out["files_with_matches"] == 2 and out["matches_by_file_note"] == srv.RECOVERED_FILES_NOTE
    assert [(f["row"], f["matches"]) for f in out["matches_by_file"]] == [(1, 3), (0, 2)]
    assert len(out["matches_by_file"][1]["path"]) == srv.RECOVERED_FILE_PATH
    monkeypatch.setattr(srv, "RECOVERED_FILES_SHOWN", 1)
    out = await srv._recovered_in(place, [{"offset": 5}, {"offset": 500}], 30000)
    assert [f["row"] for f in out["matches_by_file"]] == [1] and out["files_with_matches"] == 2


def test_a_match_in_two_pieces_of_one_file_counts_once_and_a_disk_offset_is_moved():
    rows = [{"path": "/lost/M", "kind": "file", "data_map": "0@100+100;100@150+100"}]  # pieces overlap at 150..200
    place = {"analysis": "f2fs-deleted", "base": 1000, "by_row": {}}
    srv._place_recovered(place, rows, [{"offset": 1160}, {"offset": 1240}, {"offset": 1600}], room=30000)
    assert place["by_row"] == {0: 2}  # 160 (in both pieces) once, 240 once; 600 in none


async def test_room_is_kept_for_the_files_list(monkeypatch):
    seen = []

    def placed(place, rows, matches, room):
        seen.append(room)
        return {"unplaced": 0, "directories": 0, "too_many_runs": 0, "unknown_offset": 0, "partial": 0, "left": 0,
                "unread": 0}

    async def get(*segments, params=None):
        return {"total": 0, "rows": []}, {}

    monkeypatch.setattr(srv, "_place_recovered", placed)
    monkeypatch.setattr(srv.client, "get", get)
    await srv._recovered_in({"id": "1-2", "number": "2", "analysis": "fat-orphans", "volume": "1", "base": None},
                            [], 10000)
    assert seen == [10000 - srv.RECOVERED_FILES_ROOM]
