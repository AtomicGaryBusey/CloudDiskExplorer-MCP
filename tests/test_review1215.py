"""The engineering review's MCP findings, as the independent validation confirmed them (2026-12-15), one block each."""
from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import textutil

# -- D-908: a Windows source path's file name and stem are forms to hide ------------------------------------------------


@pytest.mark.parametrize("path, name, stem", [
    (r"C:\cases\Smith-Case\SCHARDT.E01", "SCHARDT.E01", "SCHARDT"),
    ("d:/cases/x/DISK.vhdx", "DISK.vhdx", "DISK"),
    (r"\\server\share\cases\IMG.dd", "IMG.dd", "IMG"),
    ("/Users/a/cases/SCHARDT.001", "SCHARDT.001", "SCHARDT"),
])
def test_a_sources_name_and_stem_are_forms_whatever_its_separators(path, name, stem):
    assert {path, name, stem} <= srv._path_forms(path)


def test_a_posix_name_with_a_backslash_is_one_name():
    forms = srv._path_forms("/home/u/a\\b.img")
    assert "a\\b.img" in forms and "b.img" not in forms and "b" not in forms


def test_a_parents_file_name_too():
    assert srv._parent_forms(r"D:\vm\base.vmdk") == {r"D:\vm\base.vmdk", "base.vmdk"}


def test_a_windows_description_is_scrubbed_where_cdexp_names_only_the_file():
    forms = srv._description_forms(r"C:\cases\Smith-Case\SCHARDT.E01")
    assert "SCHARDT.E01" in forms and "SCHARDT" in forms


# -- D-308: grep's and unified-log's regexes get the where filter's guard ----------------------------------------------

@pytest.mark.parametrize("regex", ["(a+)+b", "(a|aa)*c", "(?P<x>a)(?P=x)", "(?P<w>\\w+)(?P=w)"])
def test_a_grep_regex_that_can_backtrack_without_end_is_refused(regex):
    with pytest.raises(srv.ToolError, match="grep regex: nested repetition"):
        srv._check_grep_patterns({"regex": [regex]})


def test_a_plain_grep_regex_passes():
    srv._check_grep_patterns({"regex": ["a+b", "x\\d{1,3}"]})


def test_unified_log_grep_too():
    with pytest.raises(srv.ToolError, match="unified-log grep: nested repetition"):
        srv._check_parity("unified-log", {"grep": "(a+)+$"})
    srv._check_parity("unified-log", {"grep": "error .*denied"})


# -- D-1005: a case-insensitive UTF-16LE literal folds characters, never bytes ------------------------------------------

@pytest.mark.parametrize("asked, other", [("乡", "乁"), ("中", "渭"), ("A乡", "a乁")])
def test_a_cjk_character_never_matches_another(asked, other):
    needle = textutil.needles(asked, ["utf-16le"], False, False)[0]
    assert needle.pattern.search(asked.encode("utf-16-le"))
    assert not needle.pattern.search(other.encode("utf-16-le"))


def test_ascii_letters_still_fold_in_utf16le():
    needle = textutil.needles("Secret Ä", ["utf-16le"], False, False)[0]
    assert needle.pattern.search("xsECRET Äx".encode("utf-16-le"))
    assert not needle.pattern.search("xsECRET äx".encode("utf-16-le"))  # ASCII only, as before


def test_a_lists_literal_is_told_by_its_characters():
    needle = textutil.needles(["乡", "乁", "Ab"], ["utf-16le"], False, False)[0]
    for text, index in (("乁", 1), ("乡", 0), ("aB", 2)):
        assert needle.which(needle.pattern.search(text.encode("utf-16-le")).group()) == index


def test_utf8_and_latin1_and_case_sensitive_are_as_before():
    assert textutil.needles("abc", ["utf-8"], False, False)[0].pattern.flags & __import__("re").IGNORECASE
    sensitive = textutil.needles("乡", ["utf-16le"], True, False)[0]
    assert sensitive.pattern.pattern == __import__("re").escape("乡".encode("utf-16-le"))


def test_the_numeric_reference_refusal_no_longer_offers_a_named_one():
    assert "refer to it as (?P=name)" not in srv.GREP_NUMERIC_REF and "by name is refused too" in srv.GREP_NUMERIC_REF


def test_a_non_ascii_letter_is_never_folded_when_telling_the_literal():
    needle = textutil.needles(["Ä", "ä"], ["utf-16le"], False, False)[0]
    assert needle.which(needle.pattern.search("ä".encode("utf-16-le")).group()) == 1


# -- D-205: a held output whose name starts with a formula character is read as cdexp wrote it -------------------------

UNCELL_CASES = ["'-dash.txt", "''quoted", "'plain", "-", "'-", "ok", "'=x", "'+y", "'@z", "'\tt", "'\rr", "", "a'-b"]


def test_uncell_undoes_cdexps_formula_quote():
    assert [srv._uncell(v) for v in UNCELL_CASES] == [
        "-dash.txt", "'quoted", "'plain", "-", "'-", "ok", "=x", "+y", "@z", "\tt", "\rr", "", "a'-b"]
    assert srv._uncell(None) is None


def test_uncell_is_cdexps_own_where_cdexp_has_it():
    import json
    import subprocess

    import conftest
    code = ("import json, sys; from cdexp import ops; "
            "print(json.dumps([ops.uncell(v) for v in json.loads(sys.stdin.read())]))")
    done = subprocess.run([str(conftest.CDEXP_PYTHON), "-c", code], input=json.dumps(UNCELL_CASES), text=True,
                          capture_output=True, timeout=60)
    if done.returncode:
        pytest.skip("this cdexp has no ops.uncell (it arrived in f1a1c650)")
    assert json.loads(done.stdout) == [srv._uncell(v) for v in UNCELL_CASES]


def test_a_held_dash_output_is_joined_as_its_real_name(tmp_path):
    row = srv._absolute_output({"output": "'-dash.txt", "path": "/-dash.txt"}, tmp_path)
    assert row["output"] == str(tmp_path / "-dash.txt")
    nested = srv._absolute_output({"output": "'-a/b.txt"}, tmp_path)
    assert nested["output"] == str(tmp_path / "-a" / "b.txt")
    absolute = str(tmp_path / "abs" / "'x")  # absolute on every platform (RTX: "/abs/'x" has no drive on Windows)
    assert srv._absolute_output({"output": absolute}, tmp_path)["output"] == absolute  # absolute: as it is


# -- security review of 32cb37e: the guard fails closed, and sees the pattern cdexp runs --------------------------------

@pytest.mark.parametrize("regexes", [["a)(b+)+("], ["a+b", "x)|(y"], [")("]])
def test_a_fragment_that_only_compiles_joined_is_refused(regexes):
    with pytest.raises(srv.ToolError, match="each must be a whole regular expression"):
        srv._check_grep_patterns({"regex": regexes})


def test_the_guard_fails_closed_and_checks_the_joined_pattern(monkeypatch):
    assert srv._regex_risky("(") is True  # a pattern the parser refuses is never called safe
    seen = []
    real = srv._regex_risky

    def spy(pattern):
        seen.append(pattern)
        return real(pattern)

    monkeypatch.setattr(srv, "_regex_risky", spy)
    srv._check_grep_patterns({"regex": ["a+b", "c"]})
    assert "(?P<r0>a+b)|(?P<r1>c)" in seen  # the joined pattern, as cdexp compiles it


def test_a_bad_where_regex_still_says_what_is_wrong():
    with pytest.raises(srv.ToolError) as refused:
        srv._where_tests({"a": {"regex": "("}})
    assert "nested repetition" not in str(refused.value)


# -- D-906: the dropped-null diagnostic counts not_regex, and not a regex test's own drops ------------------------------

def _matched(where):
    return srv._Matched(0, 10, float("inf"), srv._where_tests(where))


def test_not_regex_alone_counts_its_null_rows():
    assert _matched({"a": {"not_regex": "y"}}).null_dropped == {"a": 0}


def test_a_regex_beside_not_counts_none():
    assert _matched({"a": {"not": "y", "regex": "z"}}).null_dropped == {}
    assert _matched({"a": {"not": "y"}}).null_dropped == {"a": 0}  # not alone, as before


# -- D-913: triage gives exFAT's few-names hint; the Recycle Bin's samples shrink with the rest ---------------------------

async def test_triage_on_an_exfat_index_with_few_names_gives_its_hint(call, monkeypatch):
    await call("cdexp_index_volume", disk="exfat", volume="0", wait_seconds=60)
    monkeypatch.setattr(srv, "TRIAGE_FEW_NAMES", 10 ** 6)
    out = await call("cdexp_triage", disk="exfat", volume="0")
    assert out["hint"] == srv.TRIAGE_EXFAT_HINT


# -- D-914: the Recycle Bin contents count is summed over pages ----------------------------------------------------------

def test_merged_pages_sum_the_recycle_bin_count():
    a = [([], set(), None, {"recycle-bin-contents": 0})]
    b = [(["recycle-bin-contents"], set(), None, {"recycle-bin-contents": 5})]
    assert srv._merge_wanted(a, b)[0][3]["recycle-bin-contents"] == 5
    c = [([], set(), None, {"recycle-bin-contents": 2})]
    assert srv._merge_wanted(c, b)[0][3]["recycle-bin-contents"] == 7
    assert srv._merge_wanted(c, b, same_rows=True)[0][3]["recycle-bin-contents"] == 5
    assert "recycle-bin-contents" not in srv._merge_wanted([([], set(), None, {})], [([], set(), None, {})])[0][3]


# -- D-904: a fraction is cut to nanoseconds, never rounded a second up; a one-item JSON list stays JSON ---------------

@pytest.mark.parametrize("value, utc", [("0.9999999999", "1970-01-01T00:00:00.999999999Z"),
                                        ("1.9999999999", "1970-01-01T00:00:01.999999999Z"),
                                        ("0.5", "1970-01-01T00:00:00.5Z"),
                                        ("-0.0000000001", "1969-12-31T23:59:59.999999999Z")])
def test_a_fraction_never_loses_its_second(value, utc):
    from clouddiskexplorer_mcp import timeconv
    assert timeconv.convert(timeconv.parse(value, "number"), "unix")["utc"] == utc


def test_a_json_list_of_one_long_item_stays_json():
    import json
    rows, _cut = srv._cut_cells([{"entries_json": json.dumps(["x" * 300])}], 50, [], None, [])
    assert json.loads(rows[0]["entries_json"]) == ["x" * 300]



def test_triage_shrinks_the_recycle_bins_samples_with_the_rest(monkeypatch):
    monkeypatch.setattr(srv, "PAGE_BUDGET", 10)  # nothing fits: every sample list is cut to none
    result = {"deleted": {"paths": ["/d"] * 9}, "recycle_bin": {"index_files": 9, "paths": ["/r"] * 9},
              "anomalies": {"x": {"paths": ["/a"] * 9}}}
    srv._shrink_samples(result, [result["anomalies"]["x"], result["deleted"]])
    assert result["recycle_bin"]["paths"] == [] and result["deleted"]["paths"] == []
    assert result["recycle_bin"]["index_files"] == 9  # the count stays


# -- D-901: execution's bam and browser-history's host, as cdexp takes them ---------------------------------------------

def test_bam_and_host_are_taken():
    assert "bam" in srv.EXECUTION_SOURCES and "host" in srv.BROWSER_KINDS
    import conftest
    source = conftest.cdexp_ops_text()
    import ast
    tree = ast.parse(source)
    theirs = next(ast.literal_eval(n.value) for n in ast.walk(tree) if isinstance(n, ast.Assign)
                  and any(getattr(t, "id", "") == "EXECUTION_SOURCES" for t in n.targets))
    # every source cdexp takes is taken here; past it, only those newer than the tested cdexp (refused there, a 400)
    assert set(theirs) <= set(srv.EXECUTION_SOURCES) and set(srv.EXECUTION_SOURCES) - set(theirs) <= {"recentfilecache"}


# -- D-915: the booleans cdexp reads with bool(), and check-times only, are checked ------------------------------------

@pytest.mark.parametrize("kind, options", [("check-volume", {"ram_slack": "false"}), ("check-volume", {"integrity": 1}),
                                           ("check-times", {"history": "no"}), ("check-times", {"only": ["x"]}),
                                           ("check-times", {"only": 3})])
def test_a_wrong_type_is_refused(kind, options):
    with pytest.raises(srv.ToolError):
        srv._check_options(kind, dict(options), set())


def test_check_times_only_reads_one_text_as_a_list():
    options = {"only": "records"}
    srv._check_options("check-times", options, set())
    assert options["only"] == ["records"]
    srv._check_options("check-volume", {"ram_slack": True, "integrity": False}, set())
    import conftest
    source = (conftest.CDEXP_SRC / "cdexp" / "gui" / "analysis.py").read_text(encoding="utf-8")
    assert 'TIMES_CHECKS = {"mftmirr", "i30", "records", "usn", "logfile", "history"}' in source


# -- D-912: cdexp_owner keeps job_results' fields and fits an oversized row as a row ------------------------------------

async def test_owner_keeps_job_results_fields(call, monkeypatch):
    async def run(**kwargs):
        return {"job": {"id": "1-1", "status": "done"}}

    async def results(**kwargs):
        return {"rows": [{"offset": 1}], "total": 1, "next_offset": None, "summary": {},
                "read_failures": 2, "read_failures_note": "n", "next_page": {"x": 1}}

    monkeypatch.setattr(srv, "cdexp_run_analysis", run)
    monkeypatch.setattr(srv, "cdexp_job_results", results)
    out = await call("cdexp_owner", disk="d", volume="0", offsets=[1])
    assert out["read_failures"] == 2 and out["read_failures_note"] == "n" and "next_page" not in out
    assert list(out).index("read_failures") < list(out).index("rows")


def test_owner_refits_rows_as_rows(monkeypatch):
    import inspect
    assert "rows=True)  # D-912" in inspect.getsource(srv.cdexp_owner)


# -- D-302: a password keeps its spaces; an encoded copy is redacted; no denial before the first ----------------------

def test_redact_covers_the_percent_encoded_form():
    from clouddiskexplorer_mcp import vault
    secret = "p@ss word/with:odd"
    from urllib.parse import quote
    text = f"https://h/x?k={quote(secret, safe='')} and {secret}"
    assert secret not in vault.redact(text, secret) and quote(secret, safe="") not in vault.redact(text, secret)


def test_no_denial_is_remembered_at_start(monkeypatch):
    from clouddiskexplorer_mcp import vault
    monkeypatch.setattr(vault.time, "monotonic", lambda: 5.0)  # a clock just past its zero
    monkeypatch.setattr(vault, "_denied_at", None)

    class Done:
        returncode, stdout = 0, "Approve\n"

    monkeypatch.setattr(vault, "_ask_platform", "darwin")  # the other systems' prompts: test_approve.py
    monkeypatch.setattr(vault.subprocess, "run", lambda *a, **k: Done())
    assert vault.approve("unlock", "op://Vault/x/password", "test") is True  # never refused for a denial not made


async def test_a_secret_keeps_its_spaces(monkeypatch):
    from clouddiskexplorer_mcp import vault
    monkeypatch.setenv("CDEXP_MCP_SECRET_PREFIX", "op://Vault/")
    monkeypatch.setattr(vault, "approve", lambda *a, **k: True)
    monkeypatch.setattr(vault, "read", lambda ref: b"  two spaces both ends  \n")
    got = await srv._approved_secrets("unlock", ["op://Vault/x/password"], "test")
    assert got == ["  two spaces both ends  "]


# -- D-916: every hoisted group leads a started result, before options_read_as -----------------------------------------

async def test_clients_not_read_leads_before_options_read_as(call, monkeypatch):
    from test_round22 import _runs
    _runs(monkeypatch, 1 << 30, ["evtx"])

    async def waited(job, *_a):
        return {**job, "status": "done"}, 0.0

    async def finished(job, shown=True):
        return {**job, "clients_not_read": 2, "clients_not_read_note": "c", "videos_not_read": 1, "scan_on": {"x": 1}}

    async def nothing(*_a, **_k):
        return {}

    monkeypatch.setattr(srv, "_waited", waited)
    monkeypatch.setattr(srv, "_finished", finished)
    monkeypatch.setattr(srv, "_unread_jobs", nothing)
    out = await call("cdexp_run_analysis", disk="meta", volume="0", kind="evtx", options={"event_id": [4624]})
    keys = list(out)
    for key in ("clients_not_read", "videos_not_read", "scan_on"):
        assert keys.index(key) < keys.index("options_read_as"), key


# -- D-902: an SVG with no XML declaration is XML; %PDF- after text is not a PDF --------------------------------------

@pytest.mark.parametrize("name, data, kind, mismatch", [
    ("a.svg", b'<svg xmlns="http://www.w3.org/2000/svg"></svg>', "xml", False),
    ("a.txt", b"# notes: the file mentions %PDF-1.4 here\n", "text", False),
    ("e.pdf", b"junk\n%PDF-1.4\n", "pdf", False),  # a header on its own line after junk: readers take it
    ("f.pdf", b"   %PDF-1.4\n", "pdf", False),  # spaces only before it: no text
    # Security review of da2767a: a PDF object after the header makes it a PDF whatever text is before it on its line.
    ("g.txt", b"hello there %PDF-1.7\n1 0 obj\n<< >>\nendobj\n", "pdf", True),
    ("h.txt", b"see %PDF-1.4 and the word obj alone\n", "text", False),
    # Security review of 2e0d8f5: a whole header line is a PDF wherever its first object lies (none in the 4 KB here).
    ("i.txt", b"words first %PDF-1.7\r\n" + b"%" + b"\xe2\xe3\xcf\xd3" * 2000 + b"\n", "pdf", True),
    ("j.txt", b"words first %PDF-2.0 \t\x0c\n", "pdf", True),  # PDF whitespace before the line end
    ("k.pdf", b"%PDF-1.4", "pdf", False),  # at offset 0, as before, whatever follows
    ("l.txt", b"\x89\x01\x02\xff%PDF-1.4 more on this line\n", "pdf", True),  # a binary lead-in: readers take it
    # Security review of ca39de9: every occurrence, not the first only; a header ending the data; a % after the version;
    # PDF structure anywhere.
    ("m.txt", b"a %PDF- note, then\n%PDF-1.7\n", "pdf", True),
    ("n.txt", b"x %PDF-1.4", "pdf", True),
    ("o.txt", b"words %PDF-1.4%\xe2\xe3 more", "pdf", True),
    ("p.txt", b"words %PDF-1.4 and then trailer << >> startxref 9\n", "pdf", True),
    ("q.txt", b"words about %PDF-1.4 files and xrefs in general\n", "text", False),
    ("r.txt", b"some words first\n\x00\x00\x00\x00%PDF-1.4 x", "pdf", True),  # a zero lead-in, judged on its own line
    ("s.txt", b"   %PDF-1.4 x", "pdf", True),  # a blank lead-in is no text
    ("t.txt", b"%PDF-x", "pdf", True),  # at offset 0, whatever follows
    ("a.pdf", b"%PDF-1.4\n", "pdf", False),
    ("b.pdf", b"\x00" * 20 + b"%PDF-1.4\n", "pdf", False),  # a zero lead-in: readers take it
    ("c.pdf", b"\x89\x01\x02\xff" + b"%PDF-1.4\n", "pdf", False),  # a binary lead-in too
    ("d.pdf", b"\r\n  \n" + b"%PDF-1.4\n", "pdf", False),  # blank lines first: no text, so still a PDF
])
def test_svg_and_pdf_are_told_by_what_comes_first(name, data, kind, mismatch):
    from clouddiskexplorer_mcp import filetypes
    found = filetypes.identify(data)
    assert found["type"] == kind and filetypes.compare(found, name)["mismatch"] is mismatch


# -- D-905: a table's _display cell that is not the server's is kept apart ---------------------------------------------

def test_a_tables_foreign_display_cell_is_kept_apart():
    out = srv._with_display({"entry_columns": ["name", srv.DISPLAY_KEY],
                             "entries": [["ab", "evidence"], ["x\u202e", None]]})
    assert out["entry_columns"] == ["name", srv.DISPLAY_KEY, srv.DISPLAY_COLLIDED]
    assert out["entries"] == [["ab", None, "evidence"], ["x\u202e", {"name": "x\\u202e"}, None]]
    again = srv._with_display({"entry_columns": ["name"], "entries": [["x\u202e"]]})
    assert srv._with_display(again) == again  # the server's own column, written again, changes nothing


# -- D-911: cdexp_system is measured again after its offers and copies -------------------------------------------------

async def test_system_stays_within_its_page_after_the_offers(call, monkeypatch):
    from test_round34 import _system
    big = {"location": "system", "programs": [{"name": f"program {i}", "x": "y" * 400} for i in range(200)]}
    _system(monkeypatch, found=(big,))
    out = await call("cdexp_system", disk="pc", volume="2")
    assert srv._size(out) <= srv.PAGE_BUDGET and out["next_calls"]
    assert out["found"][0].get("programs_total") == 200


# -- Cloud Disk Explorer's port of the guard (cdexp 80d020f2): an atomic group is walked, and the walk fails closed -------

@pytest.mark.parametrize("pattern, risky", [("(?>a+)+b", True), ("(?>ab)c", False), ("(?>x(?:ab|cd)+)+", True)])
def test_an_atomic_group_is_walked_not_raised_on(pattern, risky):
    assert srv._regex_risky(pattern) is risky


def test_a_shape_the_walk_does_not_know_is_refused(monkeypatch):
    real = srv.re._parser.parse

    def odd(pattern, *args, **kwargs):
        return [("SUBPATTERN", 7)]  # an argument the walk cannot read

    monkeypatch.setattr(srv.re._parser, "parse", odd)
    assert srv._regex_risky("abc") is True
    monkeypatch.setattr(srv.re._parser, "parse", real)
    assert srv._regex_risky("abc") is False
