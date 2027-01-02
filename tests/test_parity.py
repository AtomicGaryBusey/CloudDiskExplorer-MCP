"""Parity with cdexp REST (2026-11-03): cdexp's fifteen newer analyses (srum, tasks, tcc, biome, quarantine, fsevents,
persistence, installs, recent, ds-store, spotlight, unified-log, xfs-deleted, xfs-log, yara), each gated on its own
feature, with cdexp's options checked as cdexp checks them; collect's targets (GET /api/collect-targets) and max_size;
cdexp_clear_jobs (DELETE /api/jobs, and this server's memories of the jobs cleared); cdexp_export's streams; diff's
root_a and root_b; check-archive's all."""
from __future__ import annotations

import ast
import asyncio
import json
import re
from pathlib import Path

import pytest
from conftest import CDEXP_SRC, ToolFailed, _indexed
from test_round26 import _features, _post
from test_round28 import _real_features

import clouddiskexplorer_mcp.server as srv

CDEXP_ANALYSIS = CDEXP_SRC / "cdexp" / "gui" / "analysis.py"
PARITY = ("srum", "tasks", "tcc", "biome", "quarantine", "fsevents", "persistence", "installs", "recent", "ds-store",
          "spotlight", "unified-log", "xfs-deleted", "xfs-log", "yara")
COMMITS = {"srum": "266f902", "tasks": "f309005", "tcc": "092b70e", "biome": "4a1d6bd", "quarantine": "3af6fff",
           "fsevents": "e2139f7", "persistence": "2f486ad", "installs": "8c37a46", "recent": "10c912a",
           "ds-store": "d6aaa7d", "spotlight": "7c8dbb3", "unified-log": "28f1cba", "xfs-deleted": "c8cb279",
           "xfs-log": "4b65132", "yara": "39ebedc"}
RULES = 'rule r { strings: $a = "x" condition: $a }'


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_job_options", "_flag_checked", "_results_read", "_rows_here_given",
                 "_flag_failed", "_burn_noted", "_job_wanted", "_burn_files_cache", "_row_counts_cache", "_job_offers",
                 "_index_jobs", "_tool_flags", "_exports", "_carves", "_index_followers", "_offers", "_incomplete",
                 "_probed_pace"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_recovered_started", [])


def _cdexp_kinds() -> dict[str, set[str]]:
    """cdexp's KINDS: each kind's option names, read from its source without running it."""
    if not CDEXP_ANALYSIS.exists():
        pytest.skip("cdexp's source is not here")
    tree = ast.parse(CDEXP_ANALYSIS.read_text(encoding="utf-8"))
    table = next(node.value for node in tree.body if isinstance(node, ast.Assign)
                 and any(isinstance(t, ast.Name) and t.id == "KINDS" for t in node.targets))
    return {key.value: {k.value for k in value.elts[1].keys} for key, value in zip(table.keys, table.values)}


async def _run(call, kind, options=None, disk="pc", volume="2"):
    return await call("cdexp_run_analysis", disk=disk, volume=volume, kind=kind,
                      **({"options": options} if options is not None else {}))


# -- B: the fifteen kinds ---------------------------------------------------------------------------------------------

def test_each_kind_is_listed_everywhere_with_cdexps_options():
    kinds, declared = _cdexp_kinds(), _real_features()
    for kind in PARITY:
        assert kind in srv.AnalysisKind.__args__ and kind not in srv.BASE_KINDS, kind
        assert srv.NEWER_KINDS[kind] == COMMITS[kind] and kind in declared, kind
        assert srv.RESULT_FORMATS[kind] == ["csv", "json"], kind
        help_ = srv.ANALYSIS_HELP[kind]
        assert help_.startswith(kind + " (") and COMMITS[kind] in help_ and "feature " + kind in help_, kind
        # cdexp's option names less the ones that write files, and yara's rule files (the API's rules is the text)
        theirs = kinds[kind] - {"format", "output"} - ({"rules_text"} if kind == "yara" else set())
        assert srv.ANALYSIS_OPTIONS[kind] == theirs, kind
    assert "srum" in srv.PATH_KINDS and srv.FOLDER_PATH_KINDS == {"fsevents", "unified-log"}
    assert srv.INSTALLS_FILES_FEATURE in declared
    assert set(srv.FSEVENTS_FLAGS) == {"cloned", "created", "finder-info", "inode-metadata", "mode-or-owner",
                                       "modified", "mount-or-unmount", "removed", "renamed", "xattr-modified",
                                       "xattr-removed"}


@pytest.mark.parametrize("kind", PARITY)
async def test_each_kind_is_refused_where_cdexp_does_not_declare_it(call, monkeypatch, kind):
    sent = _post(monkeypatch)
    _features(monkeypatch, [f for f in _real_features() if f != kind])
    with pytest.raises(ToolFailed, match=f"no {kind} support.*{COMMITS[kind]}"):
        await _run(call, kind, {"rules": RULES} if kind == "yara" else None)
    assert not sent


async def _fs(monkeypatch, fs_type):
    async def fs(disk, volume):
        return fs_type

    monkeypatch.setattr(srv, "_fs_type", fs)


@pytest.mark.parametrize("kind, options, body", [
    ("srum", {"path": "/Windows/System32/sru", "tables": "app"}, {"path": "/Windows/System32/sru", "tables": ["app"]}),
    ("srum", {"under": "/x"}, {"path": "/x"}),
    ("tasks", None, {}), ("tcc", None, {}), ("recent", None, {}),
    ("biome", {"streams": "App.InFocus"}, {"streams": ["App.InFocus"]}),
    ("quarantine", {"all": True}, {"all": True}), ("persistence", {"all": False}, {"all": False}),
    ("fsevents", {"under": "/.fseventsd", "flags": ["removed", "renamed"], "grep": "Users"},
     {"path": "/.fseventsd", "flags": ["removed", "renamed"], "grep": "Users"}),
    ("installs", {"files": "*", "check": True}, {"files": ["*"], "check": True}),
    ("ds-store", {"under": "/Users", "records": True}, {"under": "/Users", "records": True}),
    ("spotlight", {"deleted_only": True, "attributes": False, "grep": "Downloads"},
     {"deleted_only": True, "attributes": False, "grep": "Downloads"}),
    ("unified-log", {"path": "/x.logarchive", "since": "2026-01-01T00:00:00Z", "levels": ["error", "FAULT"],
                     "kinds": "log", "fast": True, "grep": "ssh.*accepted", "process": "sshd", "subsystem": "com.x"},
     {"path": "/x.logarchive", "after": "2026-01-01T00:00:00Z", "levels": ["Error", "Fault"], "kinds": ["log"],
      "fast": True, "grep": "ssh.*accepted", "process": "sshd", "subsystem": "com.x"}),
    ("xfs-deleted", {"no_hash": True}, {"no_hash": True}), ("xfs-log", None, {}),
    ("yara", {"rules_text": RULES, "name": "*.exe", "exclude": ["/proc/*"], "deleted": "only", "max_size": 1 << 20,
              "max_bytes": 10, "timeout": 3600},
     {"rules": RULES, "name": "*.exe", "exclude": ["/proc/*"], "deleted": "only", "max_size": 1 << 20,
      "max_bytes": 10, "timeout": 3600}),
])
async def test_each_kind_sends_cdexps_options(call, monkeypatch, kind, options, body):
    sent = _post(monkeypatch)
    _features(monkeypatch, _real_features())
    await _fs(monkeypatch, "xfs")
    await _run(call, kind, options)
    assert sent[-1] == (("disks", "pc", "volumes", "2", "analysis", kind), body)


@pytest.mark.parametrize("kind, options, words", [
    ("tasks", {"path": "/x"}, "does not take path"),
    ("srum", {"tables": ["network", "disk"]}, "srum tables: a list of network, app, connectivity"),
    ("srum", {"path": 3}, "srum path"),
    ("biome", {"streams": [3]}, "biome streams"), ("biome", {"streams": [" "]}, "biome streams"),
    ("quarantine", {"all": "yes"}, "quarantine all: true or false"),
    ("persistence", {"all": 1}, "persistence all: true or false"),
    ("fsevents", {"path": ["/a"]}, "fsevents path"), ("fsevents", {"flags": ["deleted"]}, "fsevents flags"),
    ("fsevents", {"grep": "x" * 4097}, "fsevents grep"),
    ("installs", {"check": True}, "installs check compares"), ("installs", {"files": [""]}, "installs files"),
    ("installs", {"check": "y", "files": ["*"]}, "installs check: true or false"),
    ("ds-store", {"records": "true"}, "ds-store records"), ("ds-store", {"under": ""}, "ds-store under"),
    ("spotlight", {"deleted_only": 1}, "spotlight deleted_only"), ("spotlight", {"attributes": None}, "spotlight attr"),
    ("unified-log", {"after": "yesterday"}, "unified-log after: an ISO 8601 time"),
    ("unified-log", {"grep": "("}, "unified-log grep: not a regular expression"),
    ("unified-log", {"levels": ["Warning"]}, "unified-log levels"), ("unified-log", {"kinds": ["x"]}, "kinds"),
    ("unified-log", {"fast": "1"}, "unified-log fast"), ("unified-log", {"path": ["/a"]}, "unified-log path"),
    ("unified-log", {"process": 3}, "unified-log process"),
    ("xfs-log", {"no_hash": "true"}, "xfs-log no_hash: true or false"), ("xfs-deleted", {"hash": False}, "not take"),
    ("yara", {}, "yara needs rules"), ("yara", {"rules": "  "}, "yara needs rules"),
    ("yara", {"rules": 'include "other.yar"\n' + RULES}, "include is refused"),
    ("yara", {"rules": "x" * (1 << 20)}, "at most 1 MiB"),
    ("yara", {"rules": "é" * ((1 << 19) + 1)}, "at most 1 MiB"),  # bytes as sent, not characters
    ("yara", {"rules": RULES, "include": ["a"]}, "does not take include"),
    ("yara", {"rules": RULES, "deleted": True}, "yara deleted: one of include, exclude, only"),
    ("yara", {"rules": RULES, "max_size": (4 << 30) + 1}, "yara max_size"),
    ("yara", {"rules": RULES, "max_size": 0}, "yara max_size"), ("yara", {"rules": RULES, "max_bytes": True}, "max_by"),
    ("yara", {"rules": RULES, "timeout": 3601}, "yara timeout"), ("yara", {"rules": RULES, "timeout": 0}, "timeout"),
    ("yara", {"rules": RULES, "exclude": "/x"}, None), ("yara", {"rules": RULES, "exclude": [1]}, "yara exclude"),
    ("yara", {"rules": RULES, "name": ""}, "yara name"),
])
async def test_each_kind_refuses_what_cdexp_refuses(call, monkeypatch, kind, options, words):
    sent = _post(monkeypatch)
    _features(monkeypatch, _real_features())
    await _fs(monkeypatch, "xfs")
    if words is None:  # one text read as a list of it
        await _run(call, kind, options)
        assert sent[-1][1]["exclude"] == ["/x"]
        return
    with pytest.raises(ToolFailed, match=words) as failed:
        await _run(call, kind, options)
    assert not sent
    if "given" in str(failed.value):
        assert "x" * 50 not in str(failed.value) and "é" * 50 not in str(failed.value)  # never the value


async def test_yara_include_inside_a_string_is_not_an_include(call, monkeypatch):
    sent = _post(monkeypatch)
    _features(monkeypatch, ["yara"])
    rules = 'rule r { strings: $a = "include \\"x\\"" condition: $a }'
    await _run(call, "yara", {"rules": rules})
    assert sent[-1][1] == {"rules": rules}
    assert srv._YARA_INCLUDE.search('  include "a.yar"') and srv._YARA_INCLUDE.search('r\n\tinclude "a"')


async def test_installs_files_need_their_own_feature(call, monkeypatch):
    sent = _post(monkeypatch)
    _features(monkeypatch, ["installs"])
    await _run(call, "installs")
    assert sent[-1][1] == {}
    for options in ({"files": ["*"]}, {"files": ["*"], "check": True}, {"check": False}):
        with pytest.raises(ToolFailed, match="no installs-files support.*1245cf3"):
            await _run(call, "installs", options)
    assert len(sent) == 1


@pytest.mark.parametrize("kind", ["xfs-deleted", "xfs-log"])
@pytest.mark.parametrize("fs_type, refused", [("xfs", False), ("ntfs", True), ("ext", True), (None, False),
                                              ("Not A Name!", True)])
async def test_xfs_kinds_run_on_xfs_only(call, monkeypatch, kind, fs_type, refused):
    sent = _post(monkeypatch)
    _features(monkeypatch, _real_features())
    await _fs(monkeypatch, fs_type)
    if not refused:  # None: not known here, so cdexp decides
        await _run(call, kind)
        assert sent
        return
    with pytest.raises(ToolFailed, match=f"{kind} reads XFS volumes only") as failed:
        await _run(call, kind)
    assert not sent
    assert ("is another" in str(failed.value)) == (fs_type == "Not A Name!")


@pytest.mark.parametrize("options, wide", [({"rules": RULES}, True), ({"rules": RULES, "name": "*.dll"}, False),
                                           ({"rules": RULES, "under": "/Users"}, False),
                                           ({"rules": RULES, "max_bytes": 1 << 30}, False)])
@pytest.mark.parametrize("place", ["remote", "local"])
async def test_yara_carries_a_cost_note(call, monkeypatch, options, wide, place):
    _post(monkeypatch)
    _features(monkeypatch, ["yara"])

    async def where(disk):
        return place

    async def done(job, *_):
        return job, 0.0

    monkeypatch.setattr(srv, "_disk_place", where)
    monkeypatch.setattr(srv, "_waited", done)
    out = await _run(call, "yara", options)
    note = out["cost_note"]
    assert note.startswith(srv.YARA_COST_NOTE) and (srv.YARA_WIDE in note) == wide
    assert (srv.HASHSET_REMOTE in note) == (place == "remote") and RULES not in note


def test_parity_help_says_what_is_evidence_and_where_it_reads():
    for kind in PARITY:
        assert "untrusted" in srv.ANALYSIS_HELP[kind].lower(), kind
    for words in ("/Windows/System32/sru/SRUDB.dat", "network, app, connectivity"):
        assert words in srv.ANALYSIS_HELP["srum"]
    assert ".logarchive" in srv.ANALYSIS_HELP["unified-log"] and "/private/var/db/diagnostics" in \
        srv.ANALYSIS_HELP["unified-log"]
    for words in ("include", "1 MiB", "rules_text", "4 GiB", "3600", "not what the file is"):
        assert words in srv.ANALYSIS_HELP["yara"], words
    for kind in ("xfs-deleted", "xfs-log"):
        assert "XFS only" in srv.ANALYSIS_HELP[kind]


async def test_windows_triage_lines_follow_cdexps_features(monkeypatch):
    _features(monkeypatch, ["srum", "tasks", "persistence"])
    lines = await srv._triage_newer()
    assert srv.TRIAGE_PARITY["windows"][0][1] in lines and srv.TRIAGE_PARITY["windows"][1][1] in lines
    assert not any(line.startswith(("persistence", "installs", "recent")) for line in lines)  # macOS's
    _features(monkeypatch, ["srum"])
    lines = await srv._triage_newer()
    assert srv.TRIAGE_PARITY["windows"][0][1] in lines and srv.TRIAGE_PARITY["windows"][1][1] not in lines


@pytest.mark.parametrize("fs_type, family", [("apfs", "macos"), ("hfs", "macos"), ("xfs", "xfs"), ("ext", None)])
@pytest.mark.parametrize("declared", [True, False])
async def test_macos_and_xfs_triage_name_their_kinds_where_declared(call, monkeypatch, fs_type, family, declared):
    await _indexed(call, "linux")
    real_get = srv.client.get

    async def get(*segments, params=None):
        data, headers = await real_get(*segments, params=params)
        if segments == ("disks", "linux"):
            data = {**data, "volumes": [{**v, "fs_type": fs_type} for v in data["volumes"]]}
        return data, headers

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_server_filters", {})
    features = [f for f in _real_features() if declared or f not in PARITY]
    _features(monkeypatch, features)
    out = await call("cdexp_triage", disk="linux", volume="0")
    every = [line for lines in srv.TRIAGE_PARITY.values() for _, line in lines]
    shown = [line for line in out["suggested_analyses"] if line in every]
    # by what this cdexp declares: check-volume-xfs came after PARITY's kinds, and an older cdexp has none
    assert shown == ([line for kind, line in srv.TRIAGE_PARITY[family] if kind in features] if family else [])
    assert not family or not declared or len(shown) >= 2


# -- A1 and A6: collect's targets and max_size --------------------------------------------------------------------

async def test_collect_help_lists_cdexps_targets(call):
    out = await call("cdexp_analysis_help", kind="collect")
    names = [t["name"] for t in out["collect_targets"]]
    assert "windows" in names and {"windows", "macos", "linux"} <= {t["name"] for t in out["collect_targets"] if t.get("patterns")}
    cut = [t for t in out["collect_targets"] if "patterns" not in t]  # only long lists go (cdexp e3f9e477: ai-agents has 1,023, ai-agents-keys 524)
    assert all(t["patterns_count"] > 100 for t in cut) and out.get("collect_targets_cut") == ("patterns" if cut else None)
    assert all(("patterns" in t) is not ("patterns_count" in t) for t in out["collect_targets"])
    assert out["collect_targets_note"] == srv.COLLECT_TARGETS_NOTE and "max_size" in out["options"]
    assert "collect_targets" not in await call("cdexp_analysis_help", kind="journal")


async def test_collect_targets_unread_or_too_long(call, monkeypatch):
    async def fails(*segments, params=None):
        raise srv.CdexpApiError(404, "no_route", "no")

    monkeypatch.setattr(srv.client, "get", fails)
    out = await call("cdexp_analysis_help", kind="collect")
    assert out["collect_targets_note"] == srv.COLLECT_TARGETS_UNREAD and "collect_targets" not in out
    long = [{"name": f"t{i}", "description": "d" * 300, "patterns": ["p" * 200] * 20, "default_for": ["ntfs"],
             "extra": "dropped"} for i in range(40)]

    async def many(*segments, params=None):
        assert segments == ("collect-targets",)
        return long, {}

    monkeypatch.setattr(srv.client, "get", many)
    out = await call("cdexp_analysis_help", kind="collect")
    assert [t["name"] for t in out["collect_targets"]] == [t["name"] for t in long]
    assert srv._size(out) <= srv.PAGE_BUDGET and "patterns" not in out["collect_targets"][0]
    assert out["collect_targets_cut"] in ("patterns", "patterns, descriptions and default_for")
    long = [{**t, "description": "d" * 1200} for t in long]
    out = await call("cdexp_analysis_help", kind="collect")
    assert out["collect_targets"] == [{"name": t["name"]} for t in long] and out["collect_targets_cut"] == "patterns, descriptions and default_for"
    short = [{"name": "a", "description": "x", "patterns": ["/p"], "default_for": [], "extra": 1}]

    async def few(*segments, params=None):
        return short, {}

    monkeypatch.setattr(srv.client, "get", few)
    out = await call("cdexp_analysis_help", kind="collect")
    assert out["collect_targets"] == [{"name": "a", "description": "x", "patterns": ["/p"], "default_for": []}]
    assert "collect_targets_cut" not in out


@pytest.mark.parametrize("counts, kept", [([2, 400, 3], [True, False, True]), ([300, 400, 3], [True, False, True]), ([500, 600, 3], [False, False, True])])
async def test_the_longest_patterns_are_left_out_first_with_their_count(call, monkeypatch, counts, kept):
    async def given(*segments, params=None):
        return [{"name": f"t{i}", "description": "d", "patterns": ["/Users/*/p" * 6] * n, "default_for": []} for i, n in enumerate(counts)] + [
            {"name": "none", "description": "d", "patterns": None, "default_for": []}], {}
    monkeypatch.setattr(srv.client, "get", given)
    out = await call("cdexp_analysis_help", kind="collect")
    assert [len(t["patterns"]) if "patterns" in t else None for t in out["collect_targets"][:3]] == [n if k else None for n, k in zip(counts, kept)]
    assert [t.get("patterns_count") for t in out["collect_targets"][:3]] == [None if k else n for n, k in zip(counts, kept)]
    assert out["collect_targets_cut"] == "patterns" and "patterns_count" in out["collect_targets_note"] and srv._size(out) <= srv.PAGE_BUDGET


@pytest.mark.parametrize("size, kept", [(40_000, False), (100, True)])
async def test_the_places_of_a_name_go_when_no_pattern_is_left(call, monkeypatch, size, kept):
    """The outside review of 0511603e: a long table of them was never cut."""
    async def table(*segments, params=None):
        return [{"name": "one", "description": "d", "patterns": ["/{a}/x"], "default_for": [], "groups": {"{a}": ["y" * size]}}], {}
    monkeypatch.setattr(srv.client, "get", table)
    out = await call("cdexp_analysis_help", kind="collect")
    assert ("collect_groups" in out) == ("collect_groups_note" in out) == ("patterns" in out["collect_targets"][0]) == kept
    assert out["collect_targets"][0]["description"] == "d" and srv._size(out["collect_targets"]) < srv.COLLECT_ROOM


async def test_few_long_patterns_go_before_many_short_ones(call, monkeypatch):
    """The outside review of 267705be."""
    async def table(*segments, params=None):
        return [{"name": "short", "description": "d", "patterns": ["/a"] * 100, "default_for": []},
                {"name": "long", "description": "d", "patterns": ["/Users/*/p" * 100] * 30, "default_for": []}], {}
    monkeypatch.setattr(srv.client, "get", table)
    short, long = (await call("cdexp_analysis_help", kind="collect"))["collect_targets"]
    assert len(short["patterns"]) == 100 and "patterns" not in long and long["patterns_count"] == 30


@pytest.mark.parametrize("groups, given", [
    ([{}, {"{a}": ["x", ""]}], {"{a}": ["x", ""]}), ([{"{a}": ["x"]}, {"{b}": ["y"]}], {"{a}": ["x"], "{b}": ["y"]}), ([{}, {}], None), ([None, "x"], None)])
async def test_what_a_name_in_a_pattern_stands_for_is_given_once(call, monkeypatch, groups, given):
    async def table(*segments, params=None):
        return [{"name": f"t{i}", "description": "d", "patterns": ["/{a}/p"], "default_for": [], "groups": g} for i, g in enumerate(groups)], {}
    monkeypatch.setattr(srv.client, "get", table)
    out = await call("cdexp_analysis_help", kind="collect")
    assert out.get("collect_groups") == given and out.get("collect_groups_note") == (srv.COLLECT_GROUPS_NOTE if given else None)
    assert all("groups" not in t for t in out["collect_targets"])


async def test_each_name_in_cdexps_own_patterns_is_explained(call):
    out = await call("cdexp_analysis_help", kind="collect")
    used = {name for t in out["collect_targets"] for p in t.get("patterns", []) for name in re.findall(r"{[a-z]+}", p)}
    assert used <= set(out.get("collect_groups", {})) or "collect-groups" not in (await srv._features() or [])


async def test_collect_takes_max_size(call, monkeypatch):
    sent = _post(monkeypatch)
    await _run(call, "collect", {"dry_run": True, "max_size": 0})
    assert sent[-1][1] == {"dry_run": True, "max_size": 0}
    for bad in (-1, True, "1", 1.5):
        with pytest.raises(ToolFailed, match="collect max_size: a whole number of bytes"):
            await _run(call, "collect", {"dry_run": True, "max_size": bad})
    with pytest.raises(ToolFailed, match="only dry_run: true"):
        await _run(call, "collect", {"max_size": 5})
    assert "max_size" in srv.ANALYSIS_HELP["collect"] and "16 GiB" in srv.ANALYSIS_HELP["collect"]


# -- A2: cdexp_clear_jobs ------------------------------------------------------------------------------------------

def _jobs(monkeypatch, before, after, generation=3):
    calls: list = []

    async def get(*segments, params=None):
        calls.append(("GET", segments))
        return before, {}

    async def request(method, *segments, params=None, body=None):
        calls.append((method, segments))
        return after, {}

    async def gen():
        return generation

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "request", request)
    monkeypatch.setattr(srv.client, "generation", gen)
    return calls


def _analysis(n, status="done", rows=4):
    return {"id": n, "kind": "analysis", "analysis": "evtx", "status": status, "disk": "pc", "volume": "2",
            "result": {"rows": rows}}


def _remember(job_id):
    """What this server keeps of a job, in each of its per-job memories."""
    srv._runs[job_id] = ("pc", "2", "evtx", {})
    srv._job_options[job_id] = {}
    srv._flag_checked[job_id] = [{"flag": "x"}]
    srv._results_read[job_id] = True
    srv._rows_here_given[job_id] = 2
    srv._flag_failed[job_id] = None
    srv._index_jobs[job_id] = {}
    srv._burn_noted[(job_id, "again")] = None
    for memory in (srv._job_wanted, srv._burn_files_cache, srv._row_counts_cache, srv._job_offers):
        memory[(3, job_id)] = None
    srv._recovered_started.append(job_id)


async def test_clear_jobs_clears_finished_jobs_and_forgets_them(call, monkeypatch):
    calls = _jobs(monkeypatch, [_analysis(1), _analysis(2, "error"), _analysis(3, "running"), _analysis(4)],
                  [_analysis(3, "running")])
    for job_id in ("3-1", "3-2", "3-3", "3-4", "2-1"):
        _remember(job_id)
    srv._tool_flags[("match_hashes", "3-1", "3-3")] = {}
    srv._tool_flags[("match_hashes", "3-3", "2-1")] = {}
    srv._tool_flags[("accounts", "3-1", "x")] = {}
    with pytest.raises(ToolFailed, match=r"1 job\(s\) are still running"):  # review of bb93d39 (D1)
        await call("cdexp_clear_jobs")
    assert ("DELETE", ("jobs",)) not in calls
    out = await call("cdexp_clear_jobs", even_unread=True)
    assert "cleared_while_checking" not in out  # 3-3 runs, and is kept
    assert ("DELETE", ("jobs",)) in calls
    assert out["cleared"] == ["3-1", "3-2", "3-4"] and [j["id"] for j in out["kept"]] == ["3-3"]
    assert out["cleared_note"] == srv.CLEARED_NOTE and out["_untrusted"] == srv.UNTRUSTED
    for job_id, kept in (("3-1", False), ("3-2", False), ("3-4", False), ("3-3", True), ("2-1", True)):
        for memory in (srv._runs, srv._job_options, srv._flag_checked, srv._results_read, srv._rows_here_given,
                       srv._flag_failed, srv._index_jobs):
            assert (job_id in memory) == kept, (job_id, memory)
        assert ((job_id, "again") in srv._burn_noted) == kept
        for memory in (srv._job_wanted, srv._burn_files_cache, srv._row_counts_cache, srv._job_offers):
            assert ((3, job_id) in memory) == kept, (job_id, memory)
        assert (job_id in srv._recovered_started) == kept
    assert set(srv._tool_flags) == {("match_hashes", "3-3", "2-1"), ("accounts", "3-1", "x")}


async def test_clear_jobs_refuses_unread_results_unless_asked(call, monkeypatch):
    calls = _jobs(monkeypatch, [_analysis(1), _analysis(2, rows=0)], [])
    srv._runs.update({"3-1": ("pc", "2", "evtx", {}), "3-2": ("pc", "2", "evtx", {})})
    with pytest.raises(ToolFailed, match=r"1 finished job\(s\) with rows that nothing has read"):
        await call("cdexp_clear_jobs")
    assert all(method == "GET" for method, _ in calls)
    srv._results_read["3-1"] = True
    assert (await call("cdexp_clear_jobs"))["cleared"] == ["3-1", "3-2"]
    srv._runs["3-1"] = ("pc", "2", "evtx", {})
    out = await call("cdexp_clear_jobs", even_unread=True)
    assert out["cleared"] == ["3-1", "3-2"]


async def test_clear_jobs_waits_for_a_follower(call, monkeypatch):
    calls = _jobs(monkeypatch, [_analysis(1)], [])
    gate = asyncio.Event()
    for memory in (srv._exports, srv._carves, srv._index_followers):
        task = asyncio.ensure_future(gate.wait())
        memory["3-1"] = task
        with pytest.raises(ToolFailed, match="still following an export"):
            await call("cdexp_clear_jobs", even_unread=True)
        assert not calls
        memory.clear()
        task.cancel()
    done = asyncio.ensure_future(asyncio.sleep(0))
    await done
    srv._exports["3-1"] = srv._carves["3-1"] = done
    await call("cdexp_clear_jobs", even_unread=True)
    assert "3-1" not in srv._exports and "3-1" not in srv._carves  # a finished follower is forgotten with its job


async def test_clear_jobs_is_a_destructive_tool_and_is_described_whole():
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_clear_jobs")
    assert tool.annotations.destructive_hint and not tool.annotations.read_only_hint
    assert "cdexp_flagged first" in tool.description and "started through this server" in tool.description


# -- A3: cdexp_export's streams ------------------------------------------------------------------------------------

@pytest.mark.parametrize("streams, sent_streams", [(None, None), (False, False), (True, True)])
async def test_export_passes_streams_only_when_given(call, monkeypatch, tmp_path, streams, sent_streams):
    root = tmp_path / "exports"
    root.mkdir()
    monkeypatch.setenv(srv.export.ROOT_ENV, str(root))
    posted: list = []

    async def get(*segments, params=None):
        if segments == ("info",):
            return {"version": "x"}, {}
        if segments == ("disks",):
            return [{"name": "pc", "description": "/x.img"}], {}
        return {"volumes": [{"label": "2"}]}, {}

    async def post(*segments, body=None):
        posted.append(body)
        return {"job": {"id": 7, "status": "running", "kind": "export"}}

    async def follow(*args):
        return None

    async def waited(job, *args):
        return job

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_follow_export", follow)
    monkeypatch.setattr(srv, "_wait", waited)
    args = {} if streams is None else {"streams": streams}
    await call("cdexp_export", disk="pc", volume="2", paths=["/a"], purpose="streams test", **args)
    assert posted[-1].get("streams", "absent") == ("absent" if sent_streams is None else sent_streams)


# -- A4 and A5: diff's root_a and root_b; check-archive's all --------------------------------------------------------

async def test_diff_takes_root_a_and_root_b(call, monkeypatch):
    sent = _post(monkeypatch)

    async def saved():
        return {"pc", "old"}

    monkeypatch.setattr(srv, "_saved_names", saved)
    base = {"other_disk": "old", "other_volume": "2"}
    _features(monkeypatch, [])  # review of bb93d39 (D3): an older cdexp ignores them, so they are refused
    for roots in ({"root_a": "/a"}, {"root_b": "/b"}):
        with pytest.raises(ToolFailed, match="no diff-roots support.*c2cd0a0"):
            await _run(call, "diff", {**base, **roots})
    assert not sent
    await _run(call, "diff", base)  # no roots: no feature needed
    assert sent[-1][1] == base
    _features(monkeypatch, [srv.DIFF_ROOTS_FEATURE])
    await _run(call, "diff", {**base, "root_a": "/Users/a", "root_b": "Backups.backupdb/m/2026/Data"})
    assert sent[-1][1] == {**base, "root_a": "/Users/a", "root_b": "Backups.backupdb/m/2026/Data"}
    for bad in (3, "", "  ", "x" * 4097, "a\0b", ["/a"]):
        with pytest.raises(ToolFailed, match="diff root_b: a folder's path on side B"):
            await _run(call, "diff", {**base, "root_b": bad})
    with pytest.raises(ToolFailed, match="diff root_a: a folder's path on side A"):
        await _run(call, "diff", {**base, "root_a": None})
    help_ = srv.ANALYSIS_HELP["diff"]
    assert "root_a, root_b" in help_ and "feature diff-roots, cdexp c2cd0a0+, refused without it" in help_
    assert "ignores them" not in help_ and "diff-roots" in _real_features()


async def test_check_archive_takes_all(call, monkeypatch):
    sent = _post(monkeypatch)
    _features(monkeypatch, [srv.CHECK_ARCHIVE_PATH_FEATURE])
    await _run(call, "check-archive", {"all": False})
    assert sent[-1][1] == {"all": False}
    await _run(call, "check-archive", {"path": "/a.zip", "all": True})
    assert sent[-1][1] == {"path": "/a.zip", "all": True}
    for bad in ("false", 0, None):
        with pytest.raises(ToolFailed, match="check-archive all: true or false"):
            await _run(call, "check-archive", {"all": bad})
    assert "txt report" in srv.ANALYSIS_HELP["check-archive"]


# -- Review of bb93d39 --------------------------------------------------------------------------------------------------

def _live(monkeypatch, jobs, finish_after_get=()):
    """cdexp's job list as it changes: a DELETE drops every job not running; the jobs in finish_after_get end (done,
    with rows) right after the first GET reads the list."""
    state = {"jobs": [dict(j) for j in jobs], "gets": 0}

    async def get(*segments, params=None):
        out = [dict(j) for j in state["jobs"]]
        state["gets"] += 1
        if state["gets"] == 1:
            for job in state["jobs"]:
                if job["id"] in finish_after_get:
                    job.update(status="done", result={"rows": 50})
        return out, {}

    async def request(method, *segments, params=None, body=None):
        assert (method, segments) == ("DELETE", ("jobs",))
        state["jobs"] = [j for j in state["jobs"] if j["status"] == "running"]
        return [dict(j) for j in state["jobs"]], {}

    async def gen():
        return 3

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "request", request)
    monkeypatch.setattr(srv.client, "generation", gen)
    return state


async def test_d1_a_job_that_ends_during_the_clear_is_named_not_cleared_quietly(call, monkeypatch):
    srv._runs["3-7"] = ("pc", "2", "evtx", {})
    _live(monkeypatch, [_analysis(7, "running")], finish_after_get={7})
    with pytest.raises(ToolFailed, match=r"1 job\(s\) are still running.*even_unread"):
        await call("cdexp_clear_jobs")
    _live(monkeypatch, [_analysis(7, "running")], finish_after_get={7})
    out = await call("cdexp_clear_jobs", even_unread=True)
    assert out["cleared"] == ["3-7"] and out["cleared_while_checking"] == ["3-7"]
    assert out["cleared_while_checking_note"] == srv.CLEARED_WHILE_CHECKING
    assert not srv._results_read.get("3-7")  # never counted as read
    _live(monkeypatch, [_analysis(8, "running")])  # still running at the DELETE: kept, nothing raced
    srv._runs["3-8"] = ("pc", "2", "evtx", {})
    out = await call("cdexp_clear_jobs", even_unread=True)
    assert out["cleared"] == [] and "cleared_while_checking" not in out and "3-8" in srv._runs


async def test_d2_offers_a_cleared_run_covered_are_not_asked_for_again(call, monkeypatch):
    covered = {"disk": "pc", "volume": "2", "kind": "evtx"}
    other = {"disk": "pc", "volume": "2", "kind": "sticky-notes"}
    elsewhere = {"disk": "pc", "volume": "2", "kind": "prefetch"}
    for arguments in (covered, other, elsewhere):
        srv._offers[("3", srv._offer_key(arguments))] = {**arguments, "why": "x"}
    srv._offers[("2", srv._offer_key(covered))] = {**covered, "why": "an earlier cdexp gui"}
    srv._runs["3-8"] = ("pc", "2", "evtx", {})
    srv._results_read["3-8"] = True
    started_elsewhere = {**_analysis(9), "analysis": "prefetch", "result": {"rows": 0}}  # not in _runs
    _live(monkeypatch, [_analysis(8), started_elsewhere])
    assert [o["kind"] for o in await srv._offered_not_run()] == ["sticky-notes"]
    await call("cdexp_clear_jobs")
    assert [o["kind"] for o in await srv._offered_not_run()] == ["sticky-notes"]
    assert ("2", srv._offer_key(covered)) in srv._offers  # another generation's offers are not this clear's


async def test_d2_a_failed_run_covered_nothing_and_its_offer_stays(call, monkeypatch):
    covered = {"disk": "pc", "volume": "2", "kind": "evtx"}
    srv._offers[("3", srv._offer_key(covered))] = {**covered, "why": "x"}
    srv._runs["3-8"] = ("pc", "2", "evtx", {})
    _live(monkeypatch, [_analysis(8, "error")])
    await call("cdexp_clear_jobs")
    assert [o["kind"] for o in await srv._offered_not_run()] == ["evtx"]


async def test_d4_streams_description_reaches_the_schema():
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_export")
    text = json.dumps(tool.input_schema["properties"]["streams"])
    for words in ("cp --no-streams", "UDF named streams", "($EA)", "hidden $DATA", "before-recall"):
        assert words in text, words


def test_d5_srum_and_tcc_words():
    assert "no remote endpoints" in srv.ANALYSIS_HELP["srum"] and "network connections" not in srv.ANALYSIS_HELP["srum"]
    assert "network connections" not in srv.TRIAGE_PARITY["windows"][0][1]
    assert "allowed, denied, limited or unknown" in srv.ANALYSIS_HELP["tcc"]


async def test_d5_index_warning_after_its_job_is_cleared(call, monkeypatch):
    srv._incomplete[("pc", "2")] = {"index_job": "3-4", "unreadable_dirs": 2, "paths": ["/a"]}
    srv._incomplete[("pc", "3")] = {"index_job": "3-5", "unreadable_dirs": 1, "paths": []}
    assert srv._index_warning("pc", "2")["index_warning"] == srv.INDEX_WARNING
    _live(monkeypatch, [{"id": 4, "kind": "index", "status": "done"}, {"id": 5, "kind": "index", "status": "running"}])
    await call("cdexp_clear_jobs", even_unread=True)
    assert srv._index_warning("pc", "2")["index_warning"] == srv.INDEX_WARNING_CLEARED
    assert srv._index_warning("pc", "2")["unreadable_dirs"] == 2  # the index itself is still incomplete
    assert srv._index_warning("pc", "3")["index_warning"] == srv.INDEX_WARNING
    assert "no_job" in srv.INDEX_WARNING_CLEARED and "incomplete_note" not in srv.INDEX_WARNING_CLEARED


def test_runs_kept_and_runs_max_are_two_limits():
    assert srv.RUNS_KEPT == 1000 and srv.RUNS_MAX == 4096 and srv.PROBED_PACE_KEPT == 256
    for i in range(srv.RUNS_KEPT + 5):
        srv._remember_run(f"3-{i}", "pc", "2", "evtx", {})
    assert len(srv._runs) == srv.RUNS_KEPT and "3-0" not in srv._runs and f"3-{srv.RUNS_KEPT + 4}" in srv._runs


async def test_probed_paces_are_kept_for_256_disks(monkeypatch):
    for i in range(srv.PROBED_PACE_KEPT):
        srv._probed_pace[(f"d{i}", "2")] = (1e6, 1 << 20)
    monkeypatch.setattr(srv, "_search_pace", {})

    async def size(disk, volume, begin, deadline=None):
        return 4 << 30

    async def remote(disk):
        return "remote"

    async def probe(*args):
        return (1e6, 16 << 20)

    monkeypatch.setattr(srv, "_range_size", size)
    monkeypatch.setattr(srv, "_disk_place", remote)
    monkeypatch.setattr(srv, "_probe_pace", probe)
    await srv._search_too_costly("new", "2", 0, 4 << 30)
    assert len(srv._probed_pace) == srv.PROBED_PACE_KEPT and ("new", "2") in srv._probed_pace and ("d0", "2") not in srv._probed_pace


def test_descriptions_and_instructions_stay_within_what_is_read():
    assert len(srv.INSTRUCTIONS) <= 3896
    assert json.dumps(srv.TRIAGE_PARITY)  # fixed text only
