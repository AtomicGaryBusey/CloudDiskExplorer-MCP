"""cdexp's grep analysis (cdexp 40d285db, feature grep), adopted 2026-12-03: a content search of the volume's files as a
job. Found missing by comparing cdexp's KINDS with ANALYSIS_OPTIONS; the parity test (test_parity) holds its option
names to cdexp's."""

from __future__ import annotations

import pytest
from conftest import ToolFailed
from test_parity import _fs, _run
from test_round26 import _features, _post
from test_round28 import _real_features

import clouddiskexplorer_mcp.server as srv


@pytest.mark.parametrize("options, words", [
    ({}, "grep needs 1 to 64 patterns"),
    ({"text": []}, "grep needs 1 to 64 patterns"),
    ({"text": ["x"] * 40, "hex": ["00"] * 25}, "grep needs 1 to 64 patterns"),
    ({"text": [""]}, "grep text: each 1 to 4096"),
    ({"text": ["x" * 4097]}, "grep text: each 1 to 4096"),
    ({"text": [3]}, "grep text: a list of strings"),
    ({"hex": ["0"]}, "grep hex"), ({"hex": ["zz"]}, "grep hex"), ({"hex": ["00" * 4097]}, "grep hex"),
    ({"regex": ["("]}, "grep regex: not a regular expression"),
    ({"regex": ["x" * 4097]}, "grep regex: each 1 to 4096"),
    ({"text": ["a"], "ignore_case": "yes"}, "grep ignore_case: true or false"),
    ({"text": ["a"], "deleted": True}, "grep deleted: one of include, exclude, only"),
    ({"text": ["a"], "max_size": 0}, "grep max_size"), ({"text": ["a"], "max_bytes": True}, "grep max_bytes"),
    ({"text": ["a"], "max_file_hits": 0}, "grep max_file_hits"), ({"text": ["a"], "max_hits": "9"}, "grep max_hits"),
    ({"text": ["a"], "name": ""}, "grep name"), ({"text": ["a"], "under": 3}, "grep under"),
    ({"text": ["a"], "exclude": [1]}, "grep exclude"),
    ({"text": ["a"], "path": "/x"}, "does not take path"),
])
async def test_grep_refuses_what_cdexp_refuses(call, monkeypatch, options, words):
    sent = _post(monkeypatch)
    _features(monkeypatch, _real_features())
    await _fs(monkeypatch, "ntfs")
    with pytest.raises(ToolFailed, match=words):
        await _run(call, "grep", options)
    assert not sent


async def test_grep_sends_what_it_was_given_one_text_read_as_a_list(call, monkeypatch):
    sent = _post(monkeypatch)
    _features(monkeypatch, _real_features())
    await _fs(monkeypatch, "ntfs")
    await _run(call, "grep", {"text": "secret", "hex": "4D 5A", "regex": "a.b", "ignore_case": True, "name": "*.txt",
                              "under": "/Users", "exclude": "/Windows/*", "deleted": "only", "max_hits": 5})
    options = sent[-1][1]
    assert options["text"] == ["secret"] and options["hex"] == ["4D 5A"] and options["regex"] == ["a.b"]
    assert options["exclude"] == ["/Windows/*"] and options["deleted"] == "only" and options["max_hits"] == 5


async def test_grep_needs_its_feature(call, monkeypatch):
    sent = _post(monkeypatch)
    _features(monkeypatch, [])
    with pytest.raises(ToolFailed, match="grep"):
        await _run(call, "grep", {"text": ["a"]})
    assert not sent


@pytest.mark.parametrize("options, wide", [({"text": ["a"]}, True), ({"text": ["a"], "name": "*.txt"}, False),
                                           ({"text": ["a"], "under": "/Users"}, False),
                                           ({"text": ["a"], "max_bytes": 1 << 30}, False)])
@pytest.mark.parametrize("place", ["remote", "local"])
async def test_grep_carries_a_cost_note(call, monkeypatch, options, wide, place):
    _post(monkeypatch)
    _features(monkeypatch, ["grep"])

    async def where(disk):
        return place

    async def done(job, *_):
        return job, 0.0

    monkeypatch.setattr(srv, "_disk_place", where)
    monkeypatch.setattr(srv, "_waited", done)
    out = await _run(call, "grep", options)
    note = out["cost_note"]
    assert note.startswith(srv.GREP_COST_NOTE) and (srv.GREP_WIDE in note) == wide
    assert (srv.HASHSET_REMOTE in note) == (place == "remote")


def test_grep_has_help_and_formats():
    assert "grep (any file system" in srv.ANALYSIS_HELP["grep"]
    assert srv.RESULT_FORMATS["grep"] == ["csv", "json"] and srv.NEWER_KINDS["grep"] == "40d285db"


async def test_grep_finds_a_files_bytes_on_a_real_volume(call, indexed_ntfs):
    listing = await call("cdexp_ls", disk=indexed_ntfs, volume="0", path="/")
    entry = next(e for e in listing["entries"] if e.get("kind") == "file" and not e.get("deleted") and e.get("size"))
    out = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="grep",
                     options={"regex": ["."], "name": entry["name"], "max_hits": 1}, wait_seconds=60)
    job = out["job"]
    assert job["status"] == "done", job
    rows = await call("cdexp_job_results", job_id=job["id"])
    assert rows["rows"] and rows["rows"][0]["path"] == entry["path"] and rows["rows"][0]["offset"] == 0


# -- the pointer from a cdexp_search_files refusal ------------------------------------------------------------------------

import json  # noqa: E402
import re  # noqa: E402


def _capped(monkeypatch, features):
    async def select(*args, **kwargs):
        return [], True, True

    monkeypatch.setattr(srv, "_select", select)
    _features(monkeypatch, features)


def _pointer(text: str) -> dict:
    after = text.split(srv.GREP_POINTER, 1)[1]
    after = after.removeprefix(srv.GREP_POINTER_COST)  # round r1215, item 5: after a cost refusal
    return json.loads(after.split(srv.GREP_POINTER_NOISE)[0])


async def test_a_capped_selection_points_at_grep_with_the_callers_own_arguments(call, monkeypatch):
    _capped(monkeypatch, ["find-filters", "grep"])
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_search_files", disk="meta", volume="0", pattern=["secret", "key"], name="*.txt",
                   under="/Users", exclude=["*/Cache/*", "/tmp/*"], deleted="only", case_sensitive=True)
    text = str(refused.value)
    assert srv.SEARCH_FILES_CAPPED in text
    assert _pointer(text) == {"tool": "cdexp_run_analysis", "arguments": {
        "disk": "meta", "volume": "0", "kind": "grep",
        "options": {"text": ["secret", "key"], "ignore_case": False, "name": "*.txt", "under": "/Users",
                    "max_size": srv.SEARCH_FILES_SCAN_DEFAULT, "exclude": ["*/Cache/*", "/tmp/*"], "deleted": "only"}}}
    assert srv.GREP_POINTER_NOISE not in text


async def test_the_pointer_is_a_call_grep_takes(call, monkeypatch):
    _capped(monkeypatch, ["find-filters", "grep", "pattern-timeout"])
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_search_files", disk="meta", volume="0", pattern="a.b", regex=True, multiline=True,
                   dotall=False)
    pointed = _pointer(str(refused.value))
    assert pointed["arguments"]["options"] == {"regex": ["(?m-s:a.b)"], "ignore_case": True,
                                               "max_size": srv.SEARCH_FILES_SCAN_DEFAULT}
    sent = _post(monkeypatch)
    _features(monkeypatch, _real_features())
    await _fs(monkeypatch, "ntfs")
    await call(pointed["tool"], **pointed["arguments"])  # accepted as it is
    assert sent[-1][1]["regex"] == ["(?m-s:a.b)"]


@pytest.mark.parametrize("multiline, dotall, body", [(True, False, "(?m-s:^x.y$)"), (False, False, "(?-s:^x.y$)"),
                                                     (True, True, "(?m:^x.y$)"), (False, True, "^x.y$")])
async def test_a_regex_keeps_its_lines_and_dots_as_search_files_reads_them(call, monkeypatch, multiline, dotall, body):
    _capped(monkeypatch, ["find-filters", "grep", "pattern-timeout"])
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_search_files", disk="meta", volume="0", pattern="^x.y$", regex=True, multiline=multiline,
                   dotall=dotall)
    assert _pointer(str(refused.value))["arguments"]["options"]["regex"] == [body]
    # as cdexp compiles it: inside a group of its own, with DOTALL (and IGNORECASE here)
    compiled = re.compile(b"(?P<r0>" + body.encode() + b")", re.DOTALL | re.IGNORECASE)
    expected = re.compile(rb"^x.y$", (re.MULTILINE if multiline else 0) | (re.DOTALL if dotall else 0) | re.IGNORECASE)
    for sample in (b"x\ny", b"q\nxzy\nr", b"xzy", b"XZY\n", b"a xzy"):
        assert bool(compiled.search(sample)) == bool(expected.search(sample)), (sample, body)


@pytest.mark.parametrize("kwargs", [{"encodings": ["latin-1"]}, {"encodings": ["utf-8", "latin-1"]}])
async def test_no_pointer_where_grep_would_search_something_else(call, monkeypatch, kwargs):
    _capped(monkeypatch, ["find-filters", "grep"])
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_search_files", disk="meta", volume="0", **{"pattern": "a", **kwargs})
    assert srv.GREP_POINTER not in str(refused.value)


async def test_no_pointer_without_the_feature_and_noise_is_named(call, monkeypatch):
    _capped(monkeypatch, ["find-filters"])
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_search_files", disk="meta", volume="0", pattern="a")
    assert srv.GREP_POINTER not in str(refused.value)
    _capped(monkeypatch, ["find-filters", "grep"])
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_search_files", disk="meta", volume="0", pattern="a", noise="exclude")
    assert str(refused.value).endswith(srv.GREP_POINTER_NOISE)


async def test_a_cost_refusal_points_at_grep_too(call, monkeypatch):
    async def select(*args, **kwargs):
        return [{"path": "/a", "kind": "file", "size": 1}], False, True

    async def costly(*args, **kwargs):
        return "refused for its cost."

    monkeypatch.setattr(srv, "_select", select)
    monkeypatch.setattr(srv, "_search_files_too_costly", costly)
    _features(monkeypatch, ["find-filters", "grep"])
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_search_files", disk="meta", volume="0", pattern="a")
    text = str(refused.value)
    assert "refused for its cost." in text and _pointer(text)["arguments"]["options"] == {
        "text": ["a"], "ignore_case": True, "max_size": srv.SEARCH_FILES_SCAN_DEFAULT}


@pytest.mark.parametrize("kwargs", [{"pattern": "x" * 4092, "regex": True},  # 4,092 + "(?m-s:" + ")" is past 4,096
                                    {"pattern": ["a", "x" * 4097]}])
async def test_no_pointer_for_a_pattern_longer_than_grep_takes(call, monkeypatch, kwargs):
    _capped(monkeypatch, ["find-filters", "grep"])
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_search_files", disk="meta", volume="0", **kwargs)
    assert srv.GREP_POINTER not in str(refused.value)



# -- review of 15efdfe..d2445e5 ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kwargs", [{"name": "[Content_Types].xml"}, {"exclude": ["/a[1]/*"]}, {"exclude": "x]"}])
async def test_no_pointer_where_name_or_exclude_holds_a_bracket(call, monkeypatch, kwargs):
    # finding 1: cdexp's find reads [ and ] literally, grep (fnmatch) as a class: not the same files
    _capped(monkeypatch, ["find-filters", "grep"])
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_search_files", disk="meta", volume="0", pattern="a", **kwargs)
    assert srv.GREP_POINTER not in str(refused.value)


@pytest.mark.parametrize("under, sent", [("Users/bob", "/Users/bob"), ("/Users/bob/", "/Users/bob"), ("/", None),
                                         ("", None)])
async def test_the_pointers_under_is_read_as_find_reads_it(call, monkeypatch, under, sent):
    # finding 1: grep takes under as given, and "Users/bob" selected nothing there
    _capped(monkeypatch, ["find-filters", "grep"])
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_search_files", disk="meta", volume="0", pattern="a", under=under)
    assert _pointer(str(refused.value))["arguments"]["options"].get("under") == sent


async def test_the_pointer_carries_scan_max_bytes_as_max_size(call, monkeypatch):
    # finding 4: grep's default max_size (256 MiB) is not search_files' scan_max_bytes
    _capped(monkeypatch, ["find-filters", "grep"])
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_search_files", disk="meta", volume="0", pattern="a", scan_max_bytes=1 << 30)
    assert _pointer(str(refused.value))["arguments"]["options"]["max_size"] == 1 << 30


@pytest.mark.parametrize("options, words", [
    ({"regex": ["(a)\\1"]}, "numeric group references"),
    ({"regex": ["(a)(?(1)b|c)"]}, "numeric group references"),
    ({"text": ["t"], "regex": ["(a)(b)\\2"]}, "numeric group references"),
    ({"regex": ["(?i)abc"]}, "not a regular expression cdexp can compile"),
    ({"regex": ["ok", "("]}, "not a regular expression cdexp can compile"),
])
async def test_a_regex_cdexp_cannot_compile_joined_is_refused_here(call, monkeypatch, options, words):
    # finding 2: each compiled alone, these passed here and failed in cdexp's joined compile (a 500)
    sent = _post(monkeypatch)
    _features(monkeypatch, _real_features())
    await _fs(monkeypatch, "ntfs")
    with pytest.raises(ToolFailed, match=re.escape(words)):
        await _run(call, "grep", options)
    assert not sent


# Engineering review D-308 (2026-12-15): a back-reference, named too, is refused as the where filter refuses it.
@pytest.mark.parametrize("regex", ["a\\\\1", "a(?=b)", "x\\d+"])
async def test_named_references_and_escaped_backslashes_pass(call, monkeypatch, regex):
    sent = _post(monkeypatch)
    _features(monkeypatch, _real_features())
    await _fs(monkeypatch, "ntfs")
    await _run(call, "grep", {"regex": [regex]})
    assert sent[-1][1]["regex"] == [regex]


async def test_what_is_refused_here_is_what_cdexps_own_compile_refuses():
    # cdexp's grep.compile_search where its checkout is here: each refused regex fails there too, each passed one passes
    import subprocess

    from conftest import CDEXP_PYTHON, CDEXP_SRC
    # Windows x64's tier-1 run of 937d8ed: a fixed .venv/bin/python skipped this test on Windows (Scripts\python.exe).
    # conftest's CDEXP_PYTHON is cdexp's own (beside CDEXP_MCP_CDEXP, or the pin's); on Windows it may lack ".exe".
    python = next((p for p in (CDEXP_PYTHON, CDEXP_PYTHON.with_suffix(".exe")) if p.is_file()), None)
    if python is None:
        pytest.skip("cdexp's Python is not here")
    # (Engineering review D-308: the backtracking guard refuses more than cdexp's compile does; not compared here.)
    for regex, refused in (("(?i)abc", True), ("ok", False), ("(?P<x>a)b", False), ("(", True)):
        options = {"regex": [regex]}
        try:
            srv._check_grep_patterns(options)
            ours = False
        except srv.ToolError:
            ours = True
        run = subprocess.run([str(python), "-c", "import sys; from cdexp import grep; grep.compile_search([], [], "
                              "[sys.argv[1]], False)", regex], capture_output=True, cwd=str(CDEXP_SRC))
        assert ours == refused == (run.returncode != 0), regex


async def test_no_pointer_for_a_regex_grep_would_refuse(call, monkeypatch):
    _capped(monkeypatch, ["find-filters", "grep"])
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_search_files", disk="meta", volume="0", pattern="(a)\\1", regex=True)
    assert srv.GREP_POINTER not in str(refused.value)
