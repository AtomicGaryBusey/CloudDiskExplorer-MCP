"""The analysis help against cdexp's source (CDEXP_SRC), read by ast: kinds, options, values, column names, feature
names and commits. A name that fails here does not exist in that cdexp, or cdexp offers an option this server neither
offers nor lists here as left out. Not checked: what a sentence says a thing does, a name cdexp has elsewhere given
for the wrong place, and columns, summary fields or values the help leaves out.

Against an older cdexp: an item listed here with the commit that brought it, and a commit the help names, skip when
that commit descends from CDEXP_SRC's HEAD. A commit git does not know, or one off that line, fails as before."""

import ast
import json
import re
import subprocess
import typing

import pytest

from clouddiskexplorer_mcp import server as srv
from conftest import CDEXP_SRC

# API option -> this server's name for it. xfs-deleted and xfs-log take no_hash under its own name.
RENAMED = {"no_hash": "hash", "no_deleted": "deleted", "no_streams": "streams", "target": "targets", "names": "name",
           "list_only": "list", "no_earlier_files": "earlier_files", "uids": "uid", "units": "unit"}
# Read by cdexp's _options without being a KINDS default.
EXTRA = {"diff": {"other_disk", "other_volume", "root_a", "root_b"}, "mail-diff": {"other_disk", "other_volume"},
         "collect": {"max_size"}}
# Not offered: they write files, name a file on the examiner's computer, or only shape the CLI's output.
NOT_OFFERED = {"format", "output", "json", "csv", "extract", "extract_bad", "extract_slack", "extract_unowned",
               "extract_all", "set_files", "rules_text"}
# Not offered as options of cdexp_run_analysis, each with the cdexp commit that brought it (None: not tracked).
LEFT_OUT: dict[tuple[str, str], str | None] = {("diff", "expect_builds"): "446e998e"}  # this server sets it
# Offered options only a cdexp with this commit reads.
OFFERED_SINCE = {("check-image", k): "a994f1fc" for k in ("sample", "seed", "resume")}
OFFERED_SINCE["browser-history", "no_ad_hosts"] = "3093ff64"
OFFERED_SINCE["browser-history", "search_urls"] = "322ec93b"
CLOCK_KINDS = ("execution", "explorer", "jumplists", "launched", "shellbags", "tasks")
OFFERED_SINCE |= {(kind, "clock_corrected"): "f4384b0b" for kind in CLOCK_KINDS} | {("diff", "hash_estimate"): "164023eb", ("diff", "fetch_limit"): "35d3314b", ("diff", "hash_changed"): "c8d81e8a", ("srum", "clock_corrected"): "ffa1f4b8"}
# Whole kinds only a cdexp with this commit has.
NEWER_KIND = {"mft-search": "d47f30c2", "containers": "5c343d33", "linuxaudit": "01f5b480", "ai-agents": "102ab2b7", "ai-settings": "3d80c29a"}
# Names and features a kind's help gives that only a cdexp with this commit has.
NEWER_NAMES = {
    ("fat-orphans", "unplaced_geometries"): "7bd57f33", ("fat-orphans", "data_start"): "7bd57f33",
    ("clock-changes", "until_earlier_seconds"): "f48637d1", ("mail", "mime_parts"): "66a77d68",
               **{("explorer", name): "3093ff64" for name in ("used_estimate", "used_not_before", "used_not_after",
                                                              "used_basis")},
               **{("exif", name): "3093ff64" for name in ("copied", "copied_basis")},
               **{("browser-history", name): "3093ff64" for name in ("no_ad_hosts", "ad_hosts_left_out", "tor_browsers")}}
NEWER_FEATURES = {("mail", "mail-mime-parts"): "66a77d68", ("diff", "diff-categories-windows"): "63080341",
                  ("packages", "packages-per-arch"): "25b6c6ab", ("packages", "packages-dpkg-updates"): "25b6c6ab",
                  ("logins", "logins-arm64"): "25b6c6ab",
                  ("explorer", "explorer-used-estimate"): "3093ff64", ("exif", "exif-copied"): "3093ff64",
                  ("browser-history", "browser-tor"): "3093ff64", ("browser-history", "browser-no-ad-hosts"): "3093ff64",
                  ("launched", "launched-first-why"): "3093ff64",
                  ("check-image", "check-image-sample"): "b41819e0"}
NEWER_NAMES.update({
    ("clock-changes", "after_correction"): "b9cc069f",
    ("clock-changes", "set_clock_read"): "b9cc069f",
    ("clock-changes", "most_fast_seconds"): "b9cc069f",
})
NEWER_NAMES.update({("launched", name): "ed242bb2" for name in ("ran_installed_by_account", "programs_not_read", "programs_for_all_not_whole")})
NEWER_FEATURES.update({
    ("clock-changes", "clock-after-correction"): "b9cc069f",
    ("clock-changes", "clock-estimate-bounds"): "b9cc069f",
})
NEWER_FEATURES.update({(kind, "registry-clock-corrected"): "f4384b0b" for kind in CLOCK_KINDS})
NEWER_FEATURES["srum", "srum-clock-corrected"] = "ffa1f4b8"
NEWER_FEATURES["diff", "diff-hash-estimate"] = "164023eb"
NEWER_FEATURES["diff", "diff-hash-changed"] = "c8d81e8a"
NEWER_FEATURES["clock-changes", "clock-changes-basis"] = "c2846b80"
NEWER_FEATURES["evtx", "evtx-audit-policy"] = NEWER_NAMES["evtx", "audit_policy"] = "22f83642"
NEWER_NAMES.update({("clock-changes", n): "c2846b80" for n in ("basis", "explained_by", "explained_record", "explained_log")})
NEWER_NAMES.update({("fat-orphans", n): "42e72ada" for n in ("unplaced_boot_sectors", "unplaced_boot_sectors_more")})
NEWER_NAMES["fat-orphans", "bytes_not_looked_at"] = "3ef5f53c"
NEWER_FEATURES["diff", "diff-fetch-limit"] = "35d3314b"
NEWER_FEATURES["udf-history", "udf-renamed"] = "7f270b2f"
NEWER_NAMES.update({("udf-history", n): "7f270b2f" for n in ("renamed", "renamed_json", "before_written", "before_offset", "order_uncertain")})
NEWER_FEATURES.update({(kind, kind): commit for kind, commit in NEWER_KIND.items()})
NEWER_FEATURES["check-image", "check-image-dmg"] = "3d2d9295"
NEWER_FEATURES.update({("mail", "mail-maildir"): "31a4aab6", ("mail", "mail-eml"): "b3ac96c2", ("mail", "mail-eudora"): "94825e7d"})
NEWER_NAMES["mail", "file_ref"] = "15aa334d"
NEWER_FEATURES.update({(kind, "phone-places"): "b5489f23" for kind in ("biome", "browser-history")})
NEWER_NAMES["browser-history", "other_places"] = NEWER_NAMES["biome", "device"] = "b5489f23"
NEWER_NAMES["ai-settings", "places_not_known"] = "456f7302"
NEWER_FEATURES["ai-settings", "ai-settings-instructions"] = NEWER_NAMES["ai-settings", "hidden_text"] = "0e10a50a"
NEWER_FEATURES["ext-deleted", "ext-deleted-modified-from"] = NEWER_NAMES["ext-deleted", "modified_from"] = "23d9e4d2"
NEWER_FEATURES["ext-deleted", "ext-deleted-file-key"] = "f1150e70"
NEWER_NAMES.update({("ext-deleted", n): "f1150e70" for n in ("file_key", "file_key_note", "file_copies")})
NEWER_FEATURES["browser-history", "browser-ai-service"] = NEWER_NAMES["browser-history", "ai_services"] = NEWER_NAMES["browser-history", "ai_service"] = "0a016fca"
NEWER_NAMES["ai-agents", "ai_service"] = "0a016fca"
NEWER_FEATURES["launched", "launched-not-compared"] = NEWER_NAMES["launched", "ran_not_compared"] = "c003751d"
NEWER_NAMES["ai-agents", "apps_not_known"] = "d883a5c6"
NEWER_FEATURES["ai-agents", "ai-agents-installed"] = NEWER_NAMES["ai-agents", "installed_not_read"] = "7c12748d"
NEWER_FEATURES["launched", "launched-store-package"] = NEWER_NAMES["launched", "store_package"] = "955398bf"
NEWER_FEATURES["evtx", "left-out-no-time"] = NEWER_NAMES["evtx", "left_out_no_time"] = "fba9bcb9"
NEWER_FEATURES["persistence", "persistence-capabilities"] = "371367a5"
NEWER_FEATURES["persistence", "persistence-windows"] = "4cd64861"
NEWER_NAMES.update({("persistence", n): "4cd64861" for n in ("registry_key", "key_written", "windows_value", "target_state", "not_read_here")})
NEWER_FEATURES["journal", "journal-overwritten-before-delete"] = "3f0d3183"
NEWER_FEATURES["fat-orphans", "fat-orphans-volume-geometry"] = "5655b4e0"
NEWER_NAMES["journal", "overwritten_before_delete"] = "3f0d3183"
NEWER_NAMES["quarantine", "appledouble"] = "e7405f72"
NEWER_NAMES["fat-orphans", "volume_geometry"] = "5655b4e0"
NEWER_FEATURES["browser-history", "browser-searches"] = "322ec93b"
NEWER_FEATURES["hashset", "floppy-never-read"] = "ba47d8a6"
NEWER_FEATURES["check-volume", "check-volume-xfs"] = "f5f5a81d"
NEWER_FEATURES["check-volume", "check-volume-btrfs"] = "baf7121e"
NEWER_FEATURES.update({(kind, "only-zeros"): "f37183e2" for kind in srv.ONLY_ZEROS_COLUMNS})
NEWER_NAMES.update({("hashset", "only_zeros"): "f37183e2", ("reiserfs-deleted", "name_note"): "f37183e2"})
NEWER_NAMES.update({("browser-history", name): "322ec93b" for name in ("search_urls", "search_url_count", "search_copies")})
# Offered and not named by its kind's help or HELP_MORE.
UNNAMED: dict[str, set[str]] = {}
# Hyphenated words in parentheses that are not features.
NOT_FEATURES = {"97-2003", "known-bad", "live-before-reuse", "latest-deleted-entry-before-reuse", "disk-level"}
# Words of a column list that are not columns.
NOT_COLUMNS = {("search-index", "files"), ("ext-journal", "revoked"), ("installs", "bool"), ("ds-store", "sizes")}
# Kinds whose column table is not named for them.
TABLES = {"recycle-bin": ["RECYCLE"], "browser-history": ["BROWSER"], "lnk": ["LNK"], "jumplists": ["JUMPLIST"],
          "shellbags": ["SHELLBAG"], "logins": ["LOGIN"], "google-drive": ["GDRIVE"], "sticky-notes": ["STICKY"],
          "clock-changes": ["CLOCK"], "burns": ["BURN"], "packages": ["PACKAGE"], "text-logs": ["TEXT_LOG"],
          "tasks": ["TASK"], "installs": ["INSTALLS", "INSTALL_FILES"], "webapps": ["WEBAPP"],
          "forte-agent": ["FORTE"], "fat-orphans": ["ORPHAN"], "index-slack": ["SLACK", "REFS_SLACK"],
          "prefetch": ["PREFETCH", "PREFETCH_LIST"],
          "nonzero-map": ["NONZERO"], "ds-store": ["DS_STORE", "DS_STORE_RECORD"], "journal": ["JOURNAL", "LIFECYCLE", "CORRECTED"]}

# Kinds with no column table in tests/columns.json: text reports, and rows cdexp names another way.
NO_TABLE = {"timeline", "collect", "diff", "pageranges", "check-disk", "check-image"}

KINDS = [k for k in typing.get_args(srv.AnalysisKind)]
COMMIT = re.compile(r"\b(?=[0-9a-f]*[0-9])[0-9a-f]{7,8}\b")
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _help(kind: str) -> str:
    return f"{srv.ANALYSIS_HELP[kind]} {srv.HELP_MORE.get(kind, '')}"


def _git(*args: str) -> bool:
    return subprocess.run(["git", "-C", str(CDEXP_SRC), *args], capture_output=True).returncode == 0


RELEASE_BRANCH_COMMITS = 60


def _newer(commit: str | None) -> bool:
    """Whether commit is one CDEXP_SRC does not have yet: it descends from its HEAD, or from one a little before it (HEAD is on a release's
    own branch, 2026-12-30). A commit that this test lists as later, and that the clone does not hold, is newer too: a clone of one release
    has no other. False where git cannot say."""
    if commit is None or not (CDEXP_SRC / ".git").exists() or _git("merge-base", "--is-ancestor", commit, "HEAD"):
        return False
    if not _git("cat-file", "-e", f"{commit}^{{commit}}"):
        return commit in {*NEWER_NAMES.values(), *NEWER_FEATURES.values()}
    since = subprocess.run(["git", "-C", str(CDEXP_SRC), "rev-list", "--count", f"{commit}..HEAD"], capture_output=True, text=True)
    return since.returncode == 0 and int(since.stdout) <= RELEASE_BRANCH_COMMITS


def test_a_commit_the_clone_does_not_hold():
    if not (CDEXP_SRC / ".git").exists():
        pytest.skip("CDEXP_SRC is not a git checkout")
    listed = NEWER_NAMES["quarantine", "appledouble"]
    assert not _git("cat-file", "-e", "0000000^{commit}") and not _newer("0000000")  # a mistyped one is still a failure
    NEWER_NAMES["quarantine", "gone"] = "0000001"
    try:
        assert _newer("0000001") and listed in NEWER_NAMES.values()
    finally:
        del NEWER_NAMES["quarantine", "gone"]


def _skip_if_newer(commit: str | None) -> None:
    if _newer(commit):
        pytest.skip(f"rests on cdexp {commit}, which CDEXP_SRC does not have")


def _tree(path: str) -> ast.Module:
    return ast.parse((CDEXP_SRC / path).read_text(encoding="utf-8"))


def _assigned(path: str, name: str) -> ast.expr:
    for node in ast.walk(_tree(path)):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            return node.value
    raise AssertionError(f"cdexp's {path} assigns no {name}")


def _strings(node: ast.AST) -> set[str]:
    return {n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def _cdexp_options() -> dict[str, set[str]]:
    table = _assigned("cdexp/gui/analysis.py", "KINDS")
    return {kind.value: {key.value for key in value.elts[1].keys} for kind, value in zip(table.keys, table.values)}


@pytest.fixture(scope="module")
def cdexp_words() -> set[str]:
    words: set[str] = set()
    for path in (CDEXP_SRC / "cdexp").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                words.update(WORD.findall(node.value))
            elif isinstance(node, ast.keyword) and node.arg:
                words.add(node.arg)
    return words


def _server_names() -> set[str]:
    """The keys and argument names this server itself writes (its help texts, being sentences, give none)."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(open(srv.__file__, encoding="utf-8").read())):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and WORD.fullmatch(node.value):
            names.add(node.value)
        elif isinstance(node, (ast.keyword, ast.arg)) and node.arg:
            names.add(node.arg)
    return names


def _options(kind: str) -> set[str]:
    return set(srv.DISK_ANALYSES.get(kind, srv.ANALYSIS_OPTIONS.get(kind, frozenset())))


def _columns(kind: str) -> set[str]:
    _skip_if_newer(NEWER_KIND.get(kind))
    record = json.loads((CDEXP_SRC / "tests" / "columns.json").read_text(encoding="utf-8"))
    own = {"zipscan": ["zipscan.COLUMNS"], "crypto-inventory": ["cryptoinv.COLUMNS"], "linuxaudit": ["linuxaudit.COLUMNS", "linuxaudit.RECORD_COLUMNS"], "ai-agents": ["ops.AI_AGENT_COLUMNS"], "ai-settings": ["ops.AI_SETTING_COLUMNS"],
           "check-volume": ["ops.FINDING_COLUMNS"], "check-times": ["ops.FINDING_COLUMNS"],
           "check-archive": ["ops.ARCHIVE_COLUMNS"]}
    if kind == "check-disk":  # no table: its rows' keys are written in the function that makes them
        return next(_strings(n) for n in _tree("cdexp/analyses/checks.py").body
                    if isinstance(n, ast.FunctionDef) and n.name == "run_check_disk")
    if kind == "containers":  # not in columns.json
        return next(_strings(n.value) for n in _tree("cdexp/containers.py").body
                    if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "COLUMNS")
    if kind in NO_TABLE:
        return set()
    names = own.get(kind) or [f"ops.{t}_COLUMNS" for t in TABLES.get(kind, [kind.upper().replace("-", "_")])]
    return {c[0] if isinstance(c, list) else c for n in names for c in record[n]}  # a KeyError: map its table


def test_every_kind_is_cdexps_and_every_kind_of_cdexps_is_offered():
    theirs = set(_cdexp_options()) | {kind for kind, commit in NEWER_KIND.items() if _newer(commit)}
    assert set(KINDS) - theirs == {"pageranges"}  # disk-level, run without options
    assert "run_pageranges" in (CDEXP_SRC / "cdexp" / "gui" / "analysis.py").read_text(encoding="utf-8")
    assert theirs - set(KINDS) == {"carve"}  # the cdexp_carve tool
    assert set(srv.ANALYSIS_HELP) == set(KINDS)


def _readable(kind: str, theirs: set[str]) -> set[str]:
    """What cdexp reads for a kind, under this server's names, without what is never offered."""
    keep = {"no_hash"} if kind.startswith("xfs-") else set()
    own = {"kinds": "kind"} if kind == "linuxaudit" else {}  # its request says kind, its default kinds (cdexp 01f5b480)
    return {o if o in keep else own.get(o, RENAMED.get(o, o)) for o in theirs - NOT_OFFERED} | EXTRA.get(kind, set())


def test_options_match_cdexps_both_ways():
    for kind, theirs in _cdexp_options().items():
        if kind == "carve":
            continue
        readable = _readable(kind, theirs)
        later = {o for (k, o), commit in OFFERED_SINCE.items() if k == kind and _newer(commit)}  # its own case
        assert _options(kind) - readable - later == set(), (kind, "offered, not cdexp's")
        unpinned = {o for o in readable - _options(kind) if (kind, o) not in LEFT_OUT}
        assert unpinned == set(), (kind, "cdexp's, not offered")


if LEFT_OUT:  # an empty table would be a skip
    @pytest.mark.parametrize("kind, option", LEFT_OUT)
    def test_an_option_pinned_as_left_out_is_cdexps_and_not_offered(kind, option):
        _skip_if_newer(LEFT_OUT[kind, option])
        assert option in _readable(kind, _cdexp_options()[kind]) - _options(kind)


@pytest.mark.parametrize("kind, option", OFFERED_SINCE)
def test_a_newer_offered_option_is_cdexps(kind, option):
    _skip_if_newer(OFFERED_SINCE[kind, option])
    assert option in _readable(kind, _cdexp_options()[kind]) & _options(kind)


@pytest.mark.parametrize("kind", KINDS)
def test_the_help_names_its_kinds_options(kind):
    text = _help(kind)
    unnamed = {o for o in _options(kind) if not re.search(rf"(?<![\w.]){o}(?![\w-])", text)}
    assert unnamed == UNNAMED.get(kind, set())
    if _options(kind):
        assert not re.search(r"\bNo options\b", text)


def test_accepted_values_are_cdexps():
    gui = "cdexp/gui/analysis.py"
    allowed: list[set[str]] = [
        _strings(node.args[1]) for node in ast.walk(_tree(gui))
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "strings" and len(node.args) == 2
        and isinstance(node.args[1], ast.Set)]
    for ours in (srv.BROWSER_KINDS, srv.UNIFIED_KINDS, srv.UNIFIED_LEVELS):
        assert set(ours) in allowed, ours
    assert set(srv.TIMES_CHECKS) == _strings(_assigned(gui, "TIMES_CHECKS"))
    assert set(srv.EXECUTION_SOURCES) == _strings(_assigned("cdexp/ops.py", "EXECUTION_SOURCES"))
    flags = _assigned("cdexp/fsevents.py", "FLAGS")
    assert set(srv.FSEVENTS_FLAGS) == {pair.elts[1].value for pair in flags.elts}
    for value in _strings(_assigned("cdexp/ops.py", "HASHSET_SHOW")):
        assert re.search(rf"(?<![\w-]){value}(?![\w-])", srv.ANALYSIS_HELP["hashset"]), value


def test_ext_journals_block_types_are_cdexps():
    listed = re.search(r"block_type \((.*?)\), group", srv.ANALYSIS_HELP["ext-journal"]).group(1)
    values = [v.strip() for v in re.split(r", (?![^()]*\))", listed)]
    theirs = _strings(_tree("cdexp/extdeleted.py")) | _strings(_tree("cdexp/jbd2.py"))
    assert len(values) > 3 and [v for v in values if v not in theirs] == []


@pytest.mark.parametrize("kind", KINDS)
def test_a_column_list_names_only_cdexps_columns(kind):
    text = srv.ANALYSIS_HELP[kind]
    while (shorter := re.sub(r"\([^()]*\)", "", text)) != text:
        text = shorter
    columns = _columns(kind) | _options(kind)
    lists = re.finditer(r"(?:Columns:|[Oo]ne row per [^:.]{0,60}:|a row per [^:.]{0,40}:|rows? add)\s*(.*?)(?:\.\s|$)", text)
    for found in lists:
        wrong = [w for w in (t.strip() for t in re.split(r"[,;]", found.group(1)))
                 if re.fullmatch(r"[a-z_0-9]+", w) and w not in columns and (kind, w) not in NOT_COLUMNS]
        assert wrong == []


def test_this_servers_column_tables_name_only_cdexps_columns():
    named: dict[str, set[str]] = {}
    for table in (srv.COLUMNS_DEFAULT, srv.SUBSTANCE_COLUMNS):
        for kind, columns in table.items():
            named.setdefault(kind, set()).update(columns)
    for kind, table in srv.COLUMNS_WITH.items():
        named.setdefault(kind, set()).update(table, *table.values())
    for kind, table in srv.COLUMN_ALIASES.items():
        named.setdefault(kind, set()).update(table.values())
    for kind, table in srv.COLUMN_HINTS.items():
        named.setdefault(kind, set()).update(*(hint[0] for hint in table.values()))
    for kind, commit in NEWER_KIND.items():  # its own cases
        if _newer(commit):
            named.pop(kind, None)
    for (kind, name), commit in NEWER_NAMES.items():  # its own case
        if _newer(commit):
            named.get(kind, set()).discard(name)
    assert {kind: sorted(c - _columns(kind)) for kind, c in named.items() if c - _columns(kind)} == {}


@pytest.mark.parametrize("kind", KINDS)
def test_names_in_the_help_exist(kind, cdexp_words):
    text = _help(kind)
    known = cdexp_words | _server_names() | _columns(kind) | _options(kind)
    later = {name for (k, name), commit in NEWER_NAMES.items() if k == kind and _newer(commit)}  # its own case
    known |= later
    assert [w for w in re.findall(r"(?<![\w./-])[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b", text)
            if w not in known and not hasattr(srv, w)] == []
    assert [w for w in re.findall(r"\bsummary\.([a-z_0-9]+)", text) if w not in cdexp_words | later] == []


def _features() -> set[str]:
    return _strings(_assigned("cdexp/gui/server.py", "FEATURES"))


@pytest.mark.parametrize("kind, name", NEWER_NAMES)
def test_a_newer_name_is_cdexps(kind, name, cdexp_words):
    assert NEWER_NAMES[kind, name] in _help(kind) and name in _help(kind)
    _skip_if_newer(NEWER_NAMES[kind, name])
    assert name in cdexp_words


@pytest.mark.parametrize("kind, feature", NEWER_FEATURES)
def test_a_newer_feature_is_declared(kind, feature):
    assert NEWER_FEATURES[kind, feature] in _help(kind) and feature in _help(kind)
    _skip_if_newer(NEWER_FEATURES[kind, feature])
    assert feature in _features()


def test_features_named_in_the_help_are_declared():
    declared = _features()
    for kind, text in ((k, _help(k)) for k in srv.ANALYSIS_HELP):
        hyphened = r"([a-z0-9]+(?:-[a-z0-9]+)+)"
        named = set()
        for pattern in (rf"\bfeatures? {hyphened}", rf"{hyphened},? \(?cdexp [0-9a-f]{{7}}", rf"\({hyphened}[),:;]"):
            named.update(re.findall(pattern, text))
        later = {f for (k, f), commit in NEWER_FEATURES.items() if k == kind and _newer(commit)}  # its own case
        assert named - declared - NOT_FEATURES - later == set(), kind


TEXTS = [*srv.ANALYSIS_HELP.values(), *srv.HELP_MORE.values(), *srv.NEWER_KINDS.values()]


def test_the_help_names_no_commit_as_after_another():
    # "after X" names no commit: a cdexp one past X can lack what the sentence describes
    assert [m for text in TEXTS for m in re.findall(r"cdexp after [0-9a-f]{7,8}", text)] == []


@pytest.mark.parametrize("commit", sorted({c for text in TEXTS for c in COMMIT.findall(text)}))
def test_a_commit_named_is_in_cdexps_history(commit):
    if not (CDEXP_SRC / ".git").exists():
        pytest.skip("CDEXP_SRC is not a git checkout")
    _skip_if_newer(commit)
    assert _git("merge-base", "--is-ancestor", commit, "HEAD"), commit


def test_a_document_with_no_preview_says_why_in_its_note():
    # cdexp's doc-meta has a note column and no text_note: its readers' text_note is added to note
    assert "text_note" not in _columns("doc-meta") and "note" in _columns("doc-meta")
    assert "text_note" not in srv.ANALYSIS_HELP["doc-meta"]
    assert "the row's note says why a document gives none" in srv.ANALYSIS_HELP["doc-meta"]


@pytest.mark.parametrize("kind", ["fat-orphans", "udf-history"])
def test_the_recovery_kinds_say_their_hash_option(kind):
    assert "hash: bool (default true; false skips sha256)" in srv.ANALYSIS_HELP[kind]
    assert "hash" in _options(kind) and "sha256" in _columns(kind)


@pytest.mark.parametrize("kind, commit", [("zipscan", "a6b8952e"), ("launched", "221bf915")])
def test_the_help_names_the_commit_that_brought_it(kind, commit):
    assert commit in srv.ANALYSIS_HELP[kind]


def test_ext_journals_revoked_blocks_are_rows_not_a_column():
    assert "rows of block_type revoked" in srv.ANALYSIS_HELP["ext-journal"]
