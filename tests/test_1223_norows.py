"""2026-12-23: 0 rows that are not "nothing there" (cdexp's summary.no_rows), registry text decoded wrongly by a cdexp
without registry-text-utf16, logfile's paths, and Windows 11's Windows.db."""
from __future__ import annotations

import json
import subprocess
import tarfile

import pytest
from conftest import CDEXP, CDEXP_PYTHON, CDEXP_SRC
from test_round26 import Volume, _job
from test_round28 import _analysis, _generation, _jobs_listed

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_job_options", "_results_read", "_flag_checked", "_flag_failed", "_offers", "_job_offers",
                 "_no_rows_seen", "_flagged_seen", "_has_cache", "_has_facts", "_tool_flags"):
        monkeypatch.setattr(srv, name, {})


EVIDENCE = "Zq-evidence"
NOTES = [f"0 rows: not read ({EVIDENCE})"]


def _zero(monkeypatch, no_rows="not read", kind="sqlite", rows=(), status="done", **summary):
    _job(monkeypatch, list(rows), kind, [kind, "analysis-partial"], summary={
        "notes": NOTES, **({} if no_rows is None else {"no_rows": no_rows}), **summary})
    _generation(monkeypatch)
    srv._remember_run("1-1", "pc", "2", kind, {})
    _jobs_listed(monkeypatch, [{**_analysis(1, kind, status), "result": {"rows": len(rows)},
                                **({"partial_rows": len(rows)} if status == "cancelled" else {})}])


# -- 1: summary.no_rows ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("value, shown", [
    ("not read", "not read"), ("left out", "left out"), ("not found", None), ("empty", None), (None, None),
    ("Not read", "unknown"), ("a fifth", "unknown"), ("", "unknown"), (True, "unknown"), (0, "unknown"), (["empty"], "unknown"),
    ("unknown", "unknown"),
])
async def test_the_reason_leads_the_status_and_the_page(call, monkeypatch, value, shown):
    _zero(monkeypatch, value)
    asked = [("cdexp_job_status", {}), ("cdexp_job_results", {}), ("cdexp_job_results", {"count_only": True}),
             ("cdexp_job_results", {"columns_only": True}), ("cdexp_job_results", {"offset": 5})]
    for tool, args in asked:
        out = await call(tool, job_id="1-1", **args)
        if shown is None:
            assert not {"no_rows", "no_rows_note"} & set(out), (tool, args)
            continue
        assert [k for k in out if k != "_untrusted"][:2] == ["no_rows", "no_rows_note"], (tool, args)
        assert out["no_rows"] == shown and out["no_rows_note"] == srv.NO_ROWS_NOTES[shown], (tool, args)


async def test_a_result_with_rows_gives_no_reason(call, monkeypatch):
    _zero(monkeypatch, "not read", rows=[{"a": 1}])
    for tool in ("cdexp_job_status", "cdexp_job_results"):
        assert "no_rows" not in await call(tool, job_id="1-1")
    assert (await call("cdexp_flagged"))["flagged"] == []


@pytest.mark.parametrize("total", [None, False, "0", 3])
def test_only_a_total_of_none_has_a_reason(total):
    assert srv._no_rows({"no_rows": "not read"}, total) == {}


@pytest.mark.parametrize("value, flagged", [("not read", True), ("a fifth", True), ("left out", False),
                                            ("not found", False), ("empty", False), (None, False)])
async def test_a_job_that_read_nothing_is_flagged(call, monkeypatch, value, flagged):
    _zero(monkeypatch, value)
    out = await call("cdexp_flagged")
    assert out["flagged"] == ([{"job_id": "1-1", "kind": "sqlite", "disk": "pc", "volume": "2", "flag": "nothing_read"}]
                              if flagged else [])
    assert out["notes"] == ({"nothing_read": srv.FLAG_NOTES["nothing_read"]} if flagged else {})
    assert EVIDENCE not in json.dumps(out) and "a fifth" not in json.dumps(out)


async def test_a_cancelled_job_of_no_rows_is_in_not_finished_only(call, monkeypatch):
    _zero(monkeypatch, "not read", status="cancelled", cancelled=True)
    out = await call("cdexp_flagged")
    assert out["flagged"] == [] and [j["job_id"] for j in out["not_finished"]] == ["1-1"]
    status = await call("cdexp_job_status", job_id="1-1")
    assert list(status)[1:4] == ["partial_rows", "partial_note", "no_rows"]


async def test_a_job_finished_after_the_flags_says_it_read_nothing(call, monkeypatch):
    _zero(monkeypatch)
    srv._flagged_seen[1] = set()
    status = await call("cdexp_job_status", job_id="1-1")
    assert status["flagged_since"] is True and status["flags_here"] == [{"flag": "nothing_read"}]
    assert status["flags_here_notes"] == {"nothing_read": srv.FLAG_NOTES["nothing_read"]}


def _later(monkeypatch, second: dict, options=None, first=None, job=None):
    """Job 1-1 read nothing; job 1-2 (`second`: its page's rows and summary) ran after it."""
    pages = {"1": {"rows": [], "summary": {"no_rows": "not read"}}, "2": second}

    async def job_in(job_id):
        return str(job_id).rpartition("-")[2]

    async def get(*segments, params=None):
        if segments == ("jobs",):
            return [{**_analysis(n, "sqlite"), "result": {"rows": len(pages[str(n)]["rows"])},
                     **((job or {}) if n == 2 else {})} for n in (1, 2)], {}
        page = pages[segments[1]]
        if "error" in page:
            raise srv.CdexpApiError(500, "internal", "no")
        return {"analysis": "sqlite", "total": len(page["rows"]), "columns": [], **page}, {}

    async def features():
        return ["sqlite", "analysis-partial"]

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features", features)
    _generation(monkeypatch)
    srv._remember_run("1-1", "pc", "2", "sqlite", first or {"path": "/a.db"})
    srv._remember_run("1-2", "pc", "2", "sqlite", options or {"path": "/a.db"})


ROW = [{"a": 1}]


@pytest.mark.parametrize("second, options, job, dropped", [
    ({"rows": ROW, "summary": {}}, None, None, True),
    ({"rows": [], "summary": {"no_rows": "empty"}}, None, None, True),
    ({"rows": [], "summary": {"no_rows": "left out"}}, None, None, True),
    ({"rows": [], "summary": {"no_rows": "not read"}}, None, None, False),
    ({"rows": [], "summary": {"no_rows": "not found"}}, None, None, False),
    ({"rows": [], "summary": {}}, None, None, False),  # why it has none is not said
    ({"rows": ROW, "summary": {"read_failures": 2}}, None, None, False),  # not whole
    ({"rows": ROW, "summary": {}}, {"path": "/b.db"}, None, False),  # another file
    ({"rows": ROW, "summary": {}}, None, {"status": "cancelled", "partial_rows": 1}, False),
    ({"rows": ROW, "summary": {}}, None, {"kind": "index"}, False),
    ({"rows": ROW, "summary": {}, "error": 1}, None, None, False),  # it could not be checked
])
async def test_a_later_run_that_read_it_takes_the_flag_off(call, monkeypatch, second, options, job, dropped):
    _later(monkeypatch, second, options, job=job)
    flags = [f for f in (await call("cdexp_flagged"))["flagged"] if f["job_id"] == "1-1"]
    assert flags == ([] if dropped else [{"job_id": "1-1", "kind": "sqlite", "disk": "pc", "volume": "2",
                                          "flag": "nothing_read"}])


async def test_only_that_flag_is_taken_off(call, monkeypatch):
    _later(monkeypatch, {"rows": ROW, "summary": {}})
    srv._flag_checked["1-1"] = [{"flag": "nothing_read"}, {"flag": "concurrent_jobs", "count": 1}]
    assert [f["flag"] for f in (await call("cdexp_flagged"))["flagged"]] == ["concurrent_jobs"]


def test_a_job_list_that_is_no_list_of_jobs_takes_nothing_off():
    flags = [{"job_id": "1-1", "flag": "nothing_read"}]
    srv._remember_run("1-1", "pc", "2", "sqlite", {})
    for jobs in (None, [None, "x"]):
        assert srv._read_since(flags, jobs, 1) == flags


async def test_the_text_of_a_job_that_read_nothing_says_so(call, monkeypatch):
    _zero(monkeypatch)

    async def post(*segments, body=None):
        return {"ticket": "t"}

    async def download(*a, **k):
        return b"path,row\n", False

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "download", download)
    out = await call("cdexp_job_result_text", job_id="1-1", format="csv")
    assert out["no_rows"] == "not read" and list(out).index("no_rows") < list(out).index("format")
    asked = []
    inner = srv.client.get

    async def broken(*segments, params=None):
        asked.append(segments)
        if segments[-1] == "result":
            raise srv.CdexpApiError(500, "internal", "no")
        return await inner(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", broken)
    out = await call("cdexp_job_result_text", job_id="1-1", format="csv")
    assert "no_rows" not in out and out["bytes"] == 9 and ("jobs", "1", "result") in asked
    _zero(monkeypatch, "not read", rows=ROW)
    monkeypatch.setattr(srv.client, "get", (lambda get: lambda *s, params=None: asked.append(("again", *s)) or get(
        *s, params=params))(srv.client.get))
    assert "no_rows" not in await call("cdexp_job_result_text", job_id="1-1", format="csv")
    assert ("again", "jobs", "1", "result") not in asked  # a job with rows costs no request


async def test_cdexp_systems_packages_job_that_read_nothing_is_not_none_marked(monkeypatch):
    async def ran(**k):
        return {"no_rows": "not read", "no_rows_note": "x", "job": {"id": "1-1", "status": "done"}}

    async def yes(*a, **k):
        return True

    async def features():
        return ["packages"]

    async def none():
        return []

    for name, fake in {"cdexp_run_analysis": ran, "_volume_check": yes, "_features": features, "_runs_known": none}.items():
        monkeypatch.setattr(srv, name, fake)
    out = await srv._system_installs("pc", "2")
    assert out["no_rows"] == "not read" and out["installs_note"] == srv.SYSTEM_INSTALLS_UNREAD


async def test_the_reason_leads_a_started_result(call, monkeypatch):
    _zero(monkeypatch)

    async def post(*segments, body=None):
        return {"job": {**_analysis(1, "sqlite"), "result": {"rows": 0}}}

    monkeypatch.setattr(srv.client, "post", post)
    out = await call("cdexp_run_analysis", disk="pc", volume="2", kind="sqlite", options={"path": "/a.db"})
    assert list(out)[1:3] == ["no_rows", "no_rows_note"] and "no_rows" not in out["job"]


def test_what_is_kept_of_reasons_is_bounded_and_forgotten(monkeypatch):
    monkeypatch.setattr(srv, "FLAGGED_MAX", 2)
    for n in range(4):
        srv._no_rows_kept(f"1-{n}", {"no_rows": "empty"}, 0)
    assert srv._no_rows_seen == {"1-2": "empty", "1-3": "empty"}
    srv._forget_jobs({"1-3"})
    assert srv._no_rows_seen == {"1-2": "empty"}


# -- 2: registry text read one byte at a time --------------------------------------------------------------------------

def _regf(text: str, tail: bytes = b"\0\0") -> str:
    """The text as dissect.regf's try_decode_sz gives its UTF-16LE bytes: the branch at fault, and the right one."""
    data = text.encode("utf-16-le") + tail
    if (data.isascii() or data.endswith(b"\0")) and data[1:2] != b"\0":
        return data.split(b"\0")[0].decode("latin-1")
    return text


@pytest.mark.parametrize("text, start", [
    ("Привет", "Привет"), ("Иван Петров", "Иван "), ("Ελληνικά", "Ελληνικά"), ("שלום", "שלום"), ("مرحبا", "مرحبا"),
    ("Łódź", "Łó"), ("Šárka", "Šá"), ("Я", "Я"), ("ไทย", "ไทย"), ("Документы — №5", "Документы "),
    ("Я" * 100, "Я" * 32),
])
def test_a_garbled_text_is_read_again(text, start):
    assert _regf(text) != text and srv._utf16_misread(_regf(text)) == start


@pytest.mark.parametrize("text", [
    "", "A", "Müller", "Hello", "Привет", "a\tb", "a\r\nb", "a\nb", "\x04\x04\x04", "\x01\x03", "A\x00B", "é", "C:\\Users\\Łódź", "A\x01Ł",
    "\x07\x20", "\x2e\x20\x01",  # U+2007, U+202E: no letter; hides text
    _regf("Я\u202eabc"), _regf("日本語"), _regf("한국어"), _regf("नमस्ते"),  # not seen, as the note says
])
def test_other_text_is_not_taken_for_one(text):
    assert srv._utf16_misread(text) is None


def _declares(monkeypatch, *features):
    async def declared():
        return list(features)

    monkeypatch.setattr(srv, "_features", declared)


GARBLED = _regf("Иван Петров")


async def _registry(call, monkeypatch, values, *features):
    async def get(*segments, params=None):
        return {"written": None, "subkeys": [], "values": [
            {"name": f"v{i}", "type": "REG_SZ", "data": v} for i, v in enumerate(values)], "replay": {}}, {}

    monkeypatch.setattr(srv.client, "get", get)
    _declares(monkeypatch, "registry", *features)
    return await call("cdexp_registry", disk="pc", volume="2", hive="/SOFTWARE", key="K")


async def test_a_garbled_registry_value_leads_the_answer(call, monkeypatch):
    out = await _registry(call, monkeypatch, [GARBLED, "plain", "Müller"])
    assert list(out)[:4] == ["_untrusted", "registry_text_garbled", "registry_text_utf16", "registry_text_note"]
    assert out["registry_text_garbled"] == 1 and out["registry_text_note"] == srv.REGISTRY_TEXT_NOTE
    assert out["registry_text_utf16"] == [{"shown": GARBLED, "utf16": "Иван "}]
    assert out["values"][0]["data"] == GARBLED  # shown as cdexp gave it


async def test_the_list_is_short_and_counts_all(call, monkeypatch):
    values = [_regf("Я")] + [_regf("Я" * n) for n in range(1, 9)]
    out = await _registry(call, monkeypatch, values)
    assert out["registry_text_garbled"] == 9
    assert [e["utf16"] for e in out["registry_text_utf16"]] == ["Я" * n for n in range(1, 6)]
    out = await _registry(call, monkeypatch, [_regf("Я" * 500), _regf("Я")])
    assert [len(e["shown"]) for e in out["registry_text_utf16"]] == [64, 2]


async def test_no_note_for_ordinary_text_or_with_the_feature(call, monkeypatch):
    for values, features in ((["plain", "Привет"], ()), ([GARBLED], (srv.REGISTRY_TEXT_FEATURE,))):
        assert not [k for k in await _registry(call, monkeypatch, values, *features) if k.startswith("registry_text")]


async def test_the_text_read_again_is_scrubbed_too(call, monkeypatch):
    monkeypatch.setattr(srv, "_scrub", lambda text: text.replace("Иван", "(hidden)"))
    out = await _registry(call, monkeypatch, [GARBLED])
    assert out["registry_text_utf16"][0]["utf16"] == "(hidden) "


@pytest.mark.parametrize("kind, noted", [("execution", True), ("tasks", True), ("launched", True), ("explorer", True),
                                         ("sqlite", False), ("mail", False)])
async def test_only_jobs_that_read_the_registry_are_looked_at(call, monkeypatch, kind, noted):
    _zero(monkeypatch, None, kind=kind, rows=[{"publisher": GARBLED}])
    out = await call("cdexp_job_results", job_id="1-1", columns=["publisher"])
    assert ("registry_text_garbled" in out) is noted


async def test_a_started_jobs_kind_decides(call, monkeypatch):
    _declares(monkeypatch)  # a cdexp with registry-text-utf16 reads such text right
    for kind, noted in (("execution", True), ("sqlite", False)):
        out = await srv._registry_text_checked({"job": {"analysis": kind, "x": [GARBLED]}})
        assert ("registry_text_garbled" in out) is noted
    assert await srv._registry_text_checked("text") == "text"


async def test_other_tools_are_not_looked_at(call, monkeypatch):
    async def get(*segments, params=None):
        return [], {}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_unread_jobs", lambda jobs: _value({"x": GARBLED}))
    _generation(monkeypatch)
    _declares(monkeypatch)
    out = await call("cdexp_list_jobs")
    assert out["x"] == GARBLED and "registry_text_garbled" not in out


async def _value(value):
    return value


HIVE = """
import sys
sys.path.insert(0, sys.argv[2])
import hivewriter as hw
root = hw.Key("R")
root.key("K").value("Owner", hw.REG_SZ, "Иван Петров").value("Plain", hw.REG_SZ, "Alpha")
open(sys.argv[1], "wb").write(hw.hive(root))
"""


async def test_a_real_hives_text_is_found_as_the_note_says(call, cdexp_env, tmp_path):
    """On a real cdexp: the value is garbled and noted (or, with the feature, right and not noted), and the ways the
    note names give the whole text."""
    if not (CDEXP_SRC / "tests" / "hivewriter.py").is_file():
        pytest.skip("cdexp's tests/hivewriter.py is not available")
    script, hive = HIVE.replace("Иван Петров", ascii("Иван Петров")[1:-1]), tmp_path / "SOFTWARE"
    subprocess.run([str(CDEXP_PYTHON), "-I", "-c", script, str(hive), str(CDEXP_SRC / "tests")], check=True,
                   capture_output=True)
    with tarfile.open(tmp_path / "ruhive.tar", "w") as tar:
        tar.add(hive, arcname="SOFTWARE")
    subprocess.run([str(CDEXP), "add", "ruhive", str(tmp_path / "ruhive.tar")], env=cdexp_env, check=True)
    try:
        await call("cdexp_index_volume", disk="ruhive", volume="0", wait_seconds=60)
        out = await call("cdexp_registry", disk="ruhive", volume="0", hive="/SOFTWARE", key="K")
        owner = next(v["data"] for v in out["values"] if v["name"] == "Owner")
        if srv.REGISTRY_TEXT_FEATURE in (await srv._features() or []):
            assert owner == "Иван Петров" and "registry_text_garbled" not in out
            return
        assert owner == GARBLED and out["registry_text_garbled"] == 1
        start = out["registry_text_utf16"][0]["utf16"]
        found = await call("cdexp_search_file", disk="ruhive", volume="0", path="/SOFTWARE", pattern=start)
        match, = found["matches"]
        read = await call("cdexp_read_file", disk="ruhive", volume="0", path="/SOFTWARE", offset=match["offset"],
                          max_bytes=22, encoding="utf-16le")
        assert read["data"] == "Иван Петров"
    finally:
        subprocess.run([str(CDEXP), "remove", "ruhive"], env=cdexp_env, check=True)


# -- 3: logfile's paths ------------------------------------------------------------------------------------------------

async def test_logfiles_help_says_whose_name_a_folder_has(call):
    text = json.dumps(await call("cdexp_analysis_help", kind="logfile"))
    assert "named from the file system as it is now" in text and "used again later" in text


# -- 4: Windows 11's search index, Windows.db ----------------------------------------------------------------------------

EDB, SQLITE = srv.SEARCH_DB_DEFAULT, srv.SEARCH_DB_SQLITE
WITH_DB = ("system", "search-index", srv.SEARCH_DB_SQLITE_FEATURE)


def test_the_databases_are_cdexps_defaults():
    text = (CDEXP_SRC / "cdexp" / "winsearch.py").read_text()
    assert f'DEFAULT = "{EDB}"' in text and f'DEFAULT_SQLITE = "{SQLITE}"' in text


@pytest.mark.parametrize("files, features, offered", [
    ((SQLITE,), WITH_DB, True), ((SQLITE.upper(),), WITH_DB, True), ((EDB,), WITH_DB, True), ((EDB, SQLITE), WITH_DB, True),
    ((SQLITE,), WITH_DB[:2], False),  # an older cdexp reads Windows.edb only
    (("/Users/a/Windows.db",), WITH_DB, False), ((), WITH_DB, False),
])
async def test_the_index_is_offered_where_cdexp_reads_one(call, monkeypatch, files, features, offered):
    from test_1223_network import _offers, _system
    _system(monkeypatch, files=files, features=features)
    out = _offers(await call("cdexp_system", disk="pc", volume="2"))
    assert bool(out) is offered
    if offered:
        assert out[0]["arguments"] == {"disk": "pc", "volume": "2", "kind": "search-index"}
        assert "Windows.db on Windows 11" in out[0]["why"]


def _finds(monkeypatch, answers, features=WITH_DB):
    """find by pattern: (rows, headers), or an error."""
    async def get(*segments, params=None):
        rows, headers = answers.get(params["pattern"], ([], {}))
        return json.loads(json.dumps(rows)), headers

    monkeypatch.setattr(srv.client, "get", get)
    _generation(monkeypatch)
    _declares(monkeypatch, *features)


def _file(path, size=10, deleted=False, mtime="2025-01-01T00:00:00Z"):
    return {"path": path, "kind": "file", "size": size, "deleted": deleted, "mtime": mtime}


CUT = {srv.UNREAD_HEADER: "1"}


@pytest.mark.parametrize("edb, db, has", [
    (([], CUT), ([], {}), None), (([], {}), ([], CUT), None), (([], CUT), ([_file(SQLITE)], {}), True),
    (([_file(EDB)], {}), ([], CUT), True), (([], {}), ([], {}), False),
    (([], {}), ([{**_file(SQLITE), "stream": "x"}], {}), False), (([], {}), ([{**_file(SQLITE), "kind": "dir"}], {}), False),
])
async def test_an_unread_folder_leaves_it_unknown(monkeypatch, edb, db, has):
    _finds(monkeypatch, {"Windows.edb": edb, "Windows.db": db})
    assert await srv._volume_check("pc", "2", "search-db") is has


async def test_features_not_read_leave_it_unknown(monkeypatch):
    _finds(monkeypatch, {})

    async def failed():
        raise srv.CdexpApiError(500, "internal", "no")

    monkeypatch.setattr(srv, "_features", failed)
    assert await srv._volume_check("pc", "2", "search-db") is None


@pytest.mark.parametrize("edb, db, size", [([_file(EDB, 25)], [_file(SQLITE, 75), _file(SQLITE, 900, True)], 100),
                                           ([], [_file(SQLITE, 75)], 75), ([_file(EDB, None)], [_file(SQLITE, 75)], None),
                                           ([_file(EDB, 0)], [_file(SQLITE, 75)], None)])
async def test_the_cost_is_of_every_database_read(monkeypatch, edb, db, size):
    _finds(monkeypatch, {"Windows.edb": (edb, {}), "Windows.db": (db, {})})
    words = await srv._cost_words("search-index", "pc", "2")
    assert (f"The index here is {size} bytes" in words) if size else words == ""


async def test_only_a_database_found_gives_a_size(monkeypatch):
    _finds(monkeypatch, {"Logs": ([{**_file(srv.VISTA_LOGS, 4096), "kind": "dir"}], {})})
    assert await srv._volume_check("pc", "2", "vista") is True
    assert await srv._volume_check("pc", "2", "search-db") is False
    assert srv._has_facts == {}


@pytest.mark.parametrize("live, copy, ran, held", [
    # The live index was read, and the copy's is the same: held back. Another Windows.db, or -wal, or none known: offered.
    ({"db": _file(SQLITE)}, {"db": _file(SQLITE)}, True, True),
    ({"db": _file(SQLITE)}, {"db": _file(SQLITE, 99)}, True, False),
    ({"db": _file(SQLITE), "wal": _file(SQLITE + "-wal", 5)}, {"db": _file(SQLITE), "wal": _file(SQLITE + "-wal", 6)}, True,
     False),
    ({"db": _file(SQLITE)}, {"db": _file(SQLITE)}, False, False),
    # Windows left the database out of the copy as it made it: nothing to read there, whatever ran, a -wal left or not.
    ({"db": _file(SQLITE)}, {"db": _file(SQLITE, deleted=True)}, False, True),
    ({"db": _file(SQLITE)}, {"db": _file(SQLITE, deleted=True), "wal": _file(SQLITE + "-wal")}, False, True),
    ({"wal": _file(SQLITE + "-wal")}, {"db": _file(SQLITE, deleted=True)}, False, False),  # none live to read instead
    ({"db": _file(SQLITE)}, {"edb": _file(EDB), "db": _file(SQLITE, deleted=True)}, False, False),  # the copy has one
])
async def test_a_shadow_copys_index_is_compared_with_the_live_one(monkeypatch, live, copy, ran, held):
    names = {"Windows.edb": "edb", "Windows.db": "db", "Windows.db-wal": "wal"}

    async def get(*segments, params=None):
        if segments == ("jobs",):
            return [{**_analysis(1, "search-index", volume="1"), "result": {"rows": 1}}] if ran else [], {}
        side = copy if segments[3] == "1@vss1" else live
        return [side[names[params["pattern"]]]] if names[params["pattern"]] in side else [], {}

    monkeypatch.setattr(srv.client, "get", get)
    _generation(monkeypatch)
    _declares(monkeypatch, *WITH_DB)
    if ran:
        srv._remember_run("1-1", "pc", "1", "search-index", {})
    call = {"disk": "pc", "volume": "1@vss1", "kind": "search-index"}
    assert await srv._not_worth_offering(call) is held


async def test_an_older_cdexp_compares_windows_edb_only(monkeypatch):
    _finds(monkeypatch, {"Windows.edb": ([_file(EDB)], {}), "Windows.db": ([_file(SQLITE)], CUT)}, WITH_DB[:2])
    assert [s[0] for s in await srv._held_state("pc", "2", "search-index")] == [EDB.casefold()]
    _declares(monkeypatch, *WITH_DB)
    assert await srv._held_state("pc", "2", "search-index") is None  # one of them not known


async def test_only_search_index_is_compared_on_the_databases(monkeypatch):
    log = srv.VISTA_LOGS + "/System.evtx"
    _finds(monkeypatch, {"System.evtx": ([_file(log)], {}), "Windows.db": ([_file(SQLITE)], {})})
    assert [s[0] for s in await srv._held_state("pc", "2", "evtx")] == [log.casefold()]


async def test_search_indexs_help_names_windows_11s_database(call):
    text = json.dumps(await call("cdexp_analysis_help", kind="search-index"))
    assert "Windows.db" in text and srv.SEARCH_DB_SQLITE_FEATURE in text


def test_left_out_does_not_say_that_everything_was_read():
    """A grep's files over its size limit are left out unsearched (cdexp 4f1bdbe2), as are sources outside what was asked."""
    note = srv._no_rows({"no_rows": "left out"}, 0)["no_rows_note"]
    assert "did not read at all" in note and "size limit" in note and "records were read, and every one" not in note
