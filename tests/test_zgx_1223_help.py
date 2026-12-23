"""The analysis help against cdexp's source (CDEXP_SRC), read by ast: kinds, options, values, column names, feature
names and commits. A name that fails here does not exist in that cdexp, or cdexp offers an option this server neither
offers nor lists here as left out. Not checked: what a sentence says a thing does, a name cdexp has elsewhere given
for the wrong place, and columns, summary fields or values the help leaves out."""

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
# Not offered as options of cdexp_run_analysis. check-image's are cdexp a994f1fc's (check-image-sample), newer than the
# adopted set: not decided yet.
LEFT_OUT = {"evtx": {"ranges"}, "check-image": {"sample", "seed", "resume"}}
# Offered and not named by its kind's help: evtx's help is held under 1,300 characters.
UNNAMED = {"evtx": {"clock_corrected", "events"}}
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
    record = json.loads((CDEXP_SRC / "tests" / "columns.json").read_text(encoding="utf-8"))
    own = {"zipscan": ["zipscan.COLUMNS"], "crypto-inventory": ["cryptoinv.COLUMNS"],
           "check-volume": ["ops.FINDING_COLUMNS"], "check-times": ["ops.FINDING_COLUMNS"],
           "check-archive": ["ops.ARCHIVE_COLUMNS"]}
    if kind == "check-disk":  # no table: its rows' keys are written in the function that makes them
        return next(_strings(n) for n in _tree("cdexp/analyses/checks.py").body
                    if isinstance(n, ast.FunctionDef) and n.name == "run_check_disk")
    if kind in NO_TABLE:
        return set()
    names = own.get(kind) or [f"ops.{t}_COLUMNS" for t in TABLES.get(kind, [kind.upper().replace("-", "_")])]
    return {c[0] if isinstance(c, list) else c for n in names for c in record[n]}  # a KeyError: map its table


def test_every_kind_is_cdexps_and_every_kind_of_cdexps_is_offered():
    theirs = set(_cdexp_options())
    assert set(KINDS) - theirs == {"pageranges"}  # disk-level, run without options
    assert "run_pageranges" in (CDEXP_SRC / "cdexp" / "gui" / "analysis.py").read_text(encoding="utf-8")
    assert theirs - set(KINDS) == {"carve"}  # the cdexp_carve tool
    assert set(srv.ANALYSIS_HELP) == set(KINDS)


def test_options_match_cdexps_both_ways():
    for kind, theirs in _cdexp_options().items():
        if kind == "carve":
            continue
        keep = {"no_hash"} if kind.startswith("xfs-") else set()
        readable = {o if o in keep else RENAMED.get(o, o) for o in theirs - NOT_OFFERED} | EXTRA.get(kind, set())
        assert _options(kind) - readable == set(), (kind, "offered, not cdexp's")
        assert readable - _options(kind) == LEFT_OUT.get(kind, set()), (kind, "cdexp's, not offered")


@pytest.mark.parametrize("kind", KINDS)
def test_the_help_names_its_kinds_options(kind):
    text = srv.ANALYSIS_HELP[kind]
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
    assert {kind: sorted(c - _columns(kind)) for kind, c in named.items() if c - _columns(kind)} == {}


@pytest.mark.parametrize("kind", KINDS)
def test_names_in_the_help_exist(kind, cdexp_words):
    text = srv.ANALYSIS_HELP[kind]
    known = cdexp_words | _server_names() | _columns(kind) | _options(kind)
    assert [w for w in re.findall(r"(?<![\w./-])[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b", text)
            if w not in known and not hasattr(srv, w)] == []
    assert [w for w in re.findall(r"\bsummary\.([a-z_0-9]+)", text) if w not in cdexp_words] == []


def test_features_named_in_the_help_are_declared():
    declared = _strings(_assigned("cdexp/gui/server.py", "FEATURES"))
    for kind, text in srv.ANALYSIS_HELP.items():
        hyphened = r"([a-z0-9]+(?:-[a-z0-9]+)+)"
        named = set()
        for pattern in (rf"\bfeatures? {hyphened}", rf"{hyphened},? \(?cdexp [0-9a-f]{{7}}", rf"\({hyphened}[),:;]"):
            named.update(re.findall(pattern, text))
        assert named - declared - NOT_FEATURES == set(), kind


def test_commits_named_are_in_cdexps_history():
    if not (CDEXP_SRC / ".git").exists():
        pytest.skip("CDEXP_SRC is not a git checkout")
    texts = [*srv.ANALYSIS_HELP.values(), *srv.NEWER_KINDS.values()]
    # "after X" names no commit: a cdexp one past X can lack what the sentence describes
    assert [m for t in texts for m in re.findall(r"cdexp after [0-9a-f]{7,8}", t)] == []
    for commit in sorted({c for t in texts for c in COMMIT.findall(t)}):
        done = subprocess.run(["git", "-C", str(CDEXP_SRC), "merge-base", "--is-ancestor", commit, "HEAD"],
                              capture_output=True)
        assert done.returncode == 0, commit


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
