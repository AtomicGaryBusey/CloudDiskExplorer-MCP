"""Self-tests of the swap runner (tests/manual: swap_attacker.py, swap_paused.py), which the owner's run relies on
(the Codex review of c19a7d0): forged, duplicate and extra result rows; a result file that is a link or owned by the
wrong account; a final target that is a link out of the tree; a manifest not written by the harness; and the scrubbed
matrix. Each must make the run INCONCLUSIVE or be refused. POSIX cases run on the Mac and Linux; Windows has its own."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent / "manual"))
import swap_attacker as attacker  # noqa: E402
import swap_paused as harness  # noqa: E402

POSIX_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="POSIX ownership and links")


def _manifest(tmp_path, kinds=("dir", "file")):
    return {"targets": [{"path": str(tmp_path / f"t{i}"), "type": k} for i, k in enumerate(kinds)]}


def _refused_rows(manifest):
    return [{"target": t["path"], "attempt": op, "outcome": "refused"}
            for t in manifest["targets"] for op in attacker.required(t["type"])]


def test_every_pair_refused_once_is_a_pass(tmp_path):
    m = _manifest(tmp_path)
    assert attacker.verdict(m, _refused_rows(m))[0] == "PASS"


@pytest.mark.parametrize("change", ["duplicate", "extra", "forged", "missing", "not exercised", "inconclusive"])
def test_rows_that_are_not_exactly_the_required_pairs_are_inconclusive(tmp_path, change):
    m = _manifest(tmp_path)
    rows = _refused_rows(m)
    if change == "duplicate":
        rows.append(dict(rows[0]))
    elif change == "extra":
        rows.append({"target": rows[0]["target"], "attempt": "an operation not required", "outcome": "refused"})
    elif change == "forged":  # a row for a target the manifest never named
        rows.append({"target": str(tmp_path / "elsewhere"), "attempt": "rename", "outcome": "refused"})
    elif change == "missing":
        rows.pop()
    elif change == "not exercised":  # only a link without the privilege may be not exercised
        rows[-1]["outcome"] = "not exercised (no link privilege)"
    else:
        rows[0]["outcome"] = "inconclusive (ENOENT)"
    assert attacker.verdict(m, rows)[0] == "INCONCLUSIVE"


def test_any_success_is_a_fail(tmp_path):
    m = _manifest(tmp_path)
    rows = _refused_rows(m)
    rows[3]["outcome"] = "SUCCEEDED"
    assert attacker.verdict(m, rows)[0] == "FAIL"


@POSIX_ONLY
def test_a_final_target_that_is_a_link_out_of_the_tree_is_not_attempted(tmp_path):
    run, outside = tmp_path / "run", tmp_path / "outside"
    run.mkdir()
    outside.mkdir()
    (run / "link").symlink_to(outside)
    assert attacker.inside(str(run), str(run / "link")) == "not attempted (the target is a link)"
    assert attacker.inside(str(run), str(outside / "x")) == "not attempted (outside the run's folder)"
    m = {"targets": [{"path": str(run / "link"), "type": "dir"}]}
    results = attacker.attack(str(run), m)
    assert [r["outcome"] for r in results] == ["not attempted (the target is a link)"]
    assert attacker.verdict(m, results)[0] == "INCONCLUSIVE" and list(outside.iterdir()) == []


@POSIX_ONLY
def test_a_manifest_not_written_by_the_harness_is_never_read(tmp_path):
    good = tmp_path / "pause1.json"
    good.write_text(json.dumps({"written": 1, "targets": []}))
    mine = os.getuid()
    assert attacker.read_owned(str(good), mine) == {"written": 1, "targets": []}
    assert attacker.read_owned(str(good), mine + 1) is None  # owned by another account than BASE's
    (tmp_path / "link.json").symlink_to(good)
    assert attacker.read_owned(str(tmp_path / "link.json"), mine) is None  # a link, never followed
    (tmp_path / "list.json").write_text("[1, 2]")
    assert attacker.read_owned(str(tmp_path / "list.json"), mine) is None  # not an object
    (tmp_path / "big.json").write_text(json.dumps({"x": "a" * 100}))
    assert attacker.read_owned(str(tmp_path / "big.json"), mine, limit=50) is None


@POSIX_ONLY
def test_a_result_file_that_is_a_link_or_owned_by_another_account_is_refused(tmp_path, monkeypatch):
    real = tmp_path / "attack1.json"
    real.write_text(json.dumps({"results": []}))
    monkeypatch.setattr(harness, "ACCOUNT", __import__("pwd").getpwuid(os.getuid()).pw_name)
    assert harness._attack_record(real) == {"results": []}
    (tmp_path / "link.json").symlink_to(real)
    assert "refused" in harness._attack_record(tmp_path / "link.json")
    monkeypatch.setattr(harness, "ACCOUNT", "nobody")  # the file is this account's, not the second account's
    assert "refused" in harness._attack_record(real)
    monkeypatch.setattr(harness, "ATTACK_MAX", 4)
    monkeypatch.setattr(harness, "ACCOUNT", __import__("pwd").getpwuid(os.getuid()).pw_name)
    assert "refused" in harness._attack_record(real)


def test_the_matrix_names_roles_never_paths_accounts_or_sids(tmp_path):
    run = str(tmp_path / "run-x")
    owner, second = "S-1-5-21-111-222-333-1001", "S-1-5-21-111-222-333-1002"
    target = str(Path(run) / "root" / "case")
    entry = {"path": target, "identity": [1, 2], "mode": "0o700", "type": "dir", "uid": 501,
             "sddl": f"O:{owner}D:P(A;OICI;FA;;;{owner})(A;;0x1200a9;;;{second})(A;;FA;;;S-1-5-21-9-9-9-500)(A;;FA;;;SY)",
             "owner_sid": owner}
    record = {"run": run, "owner_uid": 501, "owner_sid": owner, "second_account_sid": second, "platform": "win32",
              "second_account": "cdexptest", "commits": {"mcp": "a" * 40, "cdexp": "b" * 40},
              "pause1": {"manifest": {"targets": [{"path": target, "type": "dir"}]},
                         "before": [entry], "after": [entry]},
              "attack1": {"user": "cdexptest", "results": [{"target": target, "attempt": "rename",
                                                           "outcome": "refused", "error": 5}]}}
    out = harness.matrix(record)
    text = json.dumps(out)
    assert out["commits"] == dict(record["commits"], mcp_dirty=None) and len(out["rows"]) == 1
    row = out["rows"][0]
    assert row["target"] == "case" and row["operation"] == "rename" and row["error"] == 5
    assert row["before"]["owner"] == "owner" and "second account" in row["before"]["sddl"]
    assert "other account" in row["before"]["sddl"] and "SY" in row["before"]["sddl"]
    for secret in (str(tmp_path), "run-x", owner, second, "S-1-5-21", "cdexptest"):
        assert secret not in text, secret


def test_a_link_the_account_may_not_make_is_excused_and_named(tmp_path):
    m = _manifest(tmp_path)
    rows = _refused_rows(m)
    link = next(r for r in rows if r["attempt"] == "plant link beside")
    link["outcome"] = "not exercised (no link privilege)"
    assert attacker.verdict(m, rows) == ("PASS", True)


# -- the Codex review of 22d0c91: a base never trusted on its marker; evidence kept on a PASS; create inside by handle

def _base(tmp_path):
    base = tmp_path / "base"
    base.mkdir(mode=0o755)
    os.chmod(base, 0o755)
    (base / harness.MARKER).write_text("m")
    return base


@POSIX_ONLY
def test_a_base_like_the_harness_makes_it_is_accepted(tmp_path):
    assert harness.base_refused(_base(tmp_path)) is None


@POSIX_ONLY
@pytest.mark.parametrize("weak", ["group-writable", "other-writable", "no marker", "a link", "another account's",
                                  "marker a link"])
def test_a_weak_or_foreign_base_is_refused(tmp_path, monkeypatch, weak):
    base = _base(tmp_path)
    if weak == "group-writable":
        os.chmod(base, 0o775)
    elif weak == "other-writable":
        os.chmod(base, 0o757)
    elif weak == "no marker":
        (base / harness.MARKER).unlink()
    elif weak == "a link":
        (tmp_path / "link").symlink_to(base)
        base = tmp_path / "link"
    elif weak == "another account's":
        monkeypatch.setattr(harness.os, "geteuid", lambda: os.getuid() + 1)
    else:
        (base / harness.MARKER).unlink()
        (base / harness.MARKER).symlink_to(tmp_path)
    assert harness.base_refused(base), weak


def test_a_pass_keeps_its_evidence(tmp_path, capsys):
    run = tmp_path / "run"
    run.mkdir()
    for name in ("record.json", "matrix.json"):
        (run / name).write_text("{}")
    m = _manifest(tmp_path)
    record = {f"pause{n}": {"manifest": m} for n in (1, 2)} | {f"attack{n}": {"results": _refused_rows(m)}
                                                                  for n in (1, 2)}
    assert harness.conclude(record, run) == "PASS"
    assert sorted(p.name for p in run.iterdir()) == ["matrix.json", "record.json"]
    assert "evidence kept" in capsys.readouterr().out


@POSIX_ONLY
def test_create_inside_goes_through_the_folder_opened(tmp_path, monkeypatch):
    target = tmp_path / "t"
    target.mkdir()
    attacker.operation("create inside", str(target), "dir")()
    assert (target / "planted.txt").is_file()
    # a target swapped for a link after the check: the open refuses it (O_NOFOLLOW), nothing is made through it
    outside = tmp_path / "outside"
    outside.mkdir()
    target2 = tmp_path / "t2"
    target2.symlink_to(outside)
    with pytest.raises(OSError):
        attacker.operation("create inside", str(target2), "dir")()
    assert list(outside.iterdir()) == []


@pytest.mark.skipif(sys.platform != "win32", reason="the owner SID on the handle is Windows'")
def test_a_manifest_read_on_windows_checks_its_owner_on_the_handle(tmp_path):
    good = tmp_path / "pause1.json"
    good.write_text(json.dumps({"written": 1, "targets": []}))
    owner = attacker.owner_of(str(tmp_path))
    assert owner not in (None, -1)
    assert attacker.read_owned(str(good), owner) == {"written": 1, "targets": []}
    assert attacker.read_owned(str(good), "S-1-5-21-1-2-3-4242") is None  # another account's SID


def test_a_stand_in_run_labels_one_account_once_and_a_gone_object_says_nothing(tmp_path):
    run = str(tmp_path / "run-x")
    me = "S-1-5-21-111-222-333-1001"
    target = str(Path(run) / "root")
    before = {"path": target, "identity": [1, 2], "type": "dir", "sddl": f"O:{me}D:P(A;;FA;;;{me})", "owner_sid": me}
    after = {"path": target, "error": "The system cannot find the file specified"}
    record = {"run": run, "owner_uid": None, "owner_sid": me, "second_account_sid": me, "platform": "win32",
              "commits": {}, "pause1": {"before": [before], "after": [after]},
              "attack1": {"results": [{"target": target, "attempt": "rename", "outcome": "SUCCEEDED", "error": None}]}}
    out = harness.matrix(record)
    row = out["rows"][0]
    assert out["stand_in"].startswith("the second account is the owner's own account")
    assert row["before"]["owner"] == "owner (stand-in)" and "second account" not in json.dumps(out["rows"])
    assert row["after"] == {"gone": True, "identity": None, "mode": None, "type": None, "sddl": None, "owner": None}


@pytest.mark.skipif(sys.platform != "win32", reason="the Windows security APIs")
@pytest.mark.parametrize("operation", ["take ownership (WRITE_OWNER)", "rewrite DACL (WRITE_DAC)"])
def test_the_windows_security_attempts_work_on_a_present_object(tmp_path, operation):
    # A stand-in run never reaches WRITE_OWNER on a present target (its own rename moved it first): here one account
    # takes ownership of (and rewrites the DACL of) an object that is there, and the call must succeed, not error.
    target = tmp_path / "present"
    target.mkdir()
    attacker.operation(operation, str(target), "dir")()  # raises on any failure


def test_the_attacker_starts_no_program():
    # cdexp's principal's read of 035fbc3: a program found by search (whoami.exe in the folder run from) could have
    # answered for it. The attacker the owner starts runs nothing but itself.
    import ast
    tree = ast.parse(Path(attacker.__file__).read_text())
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
                for a in n.names} | {n.module.split(".")[0] for n in ast.walk(tree)
                                     if isinstance(n, ast.ImportFrom) and n.module}
    assert not imported & {"subprocess", "pty", "multiprocessing", "shutil"}, imported
    calls = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not calls & {"system", "popen", "spawnv", "spawnl", "execv", "execl", "startfile", "Popen", "run"}, calls


@pytest.mark.skipif(sys.platform != "win32", reason="the process token's SID is Windows'")
def test_the_attackers_own_sid_is_its_tokens():
    from clouddiskexplorer_mcp import winfs
    assert attacker._own_sid() == winfs.user_sid()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux's chmod through O_PATH")
def test_chmod_on_linux_goes_through_the_target_itself(tmp_path):
    target = tmp_path / "t"
    target.mkdir(mode=0o700)
    attacker.operation("chmod", str(target), "dir")()
    assert oct(target.stat().st_mode & 0o777) == "0o777"
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    (tmp_path / "link").symlink_to(outside)
    try:  # the link itself, never what it names; Linux gives a symlink no mode to set (ZGX's tier 2 of 81c87f3)
        attacker.operation("chmod", str(tmp_path / "link"), "dir")()
    except OSError as exc:
        assert exc.errno == __import__("errno").EOPNOTSUPP, exc
    assert oct(outside.stat().st_mode & 0o777) == "0o700"


@POSIX_ONLY  # chmod is a POSIX operation: Windows' required() has none (the Codex review of 93f85a7)
def test_chmod_with_no_safe_form_fails_closed(tmp_path, monkeypatch):
    # The Codex review of 22a0e9c: no platform may fall through to a chmod that could follow a link.
    monkeypatch.setattr(attacker.os, "supports_follow_symlinks", set())
    monkeypatch.delattr(attacker.os, "O_PATH", raising=False)
    target = tmp_path / "t"
    target.mkdir()
    with pytest.raises(NotImplementedError):
        attacker.operation("chmod", str(target), "dir")()
    m = {"targets": [{"path": str(target), "type": "dir"}]}
    rows = [r for r in attacker.attack(str(tmp_path), m) if r["attempt"] == "chmod"]
    assert rows and rows[0]["outcome"].startswith("inconclusive")


# -- step 0 through the server (the Codex lead's decision of 2026-12-05) and its result's gate on the harness -----------

import swap_step0 as step0  # noqa: E402

NOW = {"mcp": "a" * 40, "cdexp": "b" * 40, "cdexp_src": "/x", "mcp_dirty": False}


def _step0_file(tmp_path, **change):
    result = {"platform": sys.platform, "commits": dict(NOW), "verdict": "PASS", "finished": __import__("time").time()}
    result.update(change)
    (tmp_path / harness.STEP0).write_text(json.dumps(result))
    return tmp_path


def test_the_harness_starts_only_on_a_passing_step0_of_this_run(tmp_path):
    assert harness.step0_refused(tmp_path, NOW).startswith("no step0.json")
    assert harness.step0_refused(_step0_file(tmp_path), NOW) is None
    assert "not PASS" in harness.step0_refused(_step0_file(tmp_path, verdict="FAIL"), NOW)
    assert "not PASS" in harness.step0_refused(_step0_file(tmp_path, verdict="INCONCLUSIVE"), NOW)
    assert "ran at mcp" in harness.step0_refused(_step0_file(tmp_path, commits=dict(NOW, mcp="c" * 40)), NOW)
    assert "ran at cdexp" in harness.step0_refused(_step0_file(tmp_path, commits=dict(NOW, cdexp="c" * 40)), NOW)
    assert "not clean" in harness.step0_refused(_step0_file(tmp_path, commits=dict(NOW, mcp_dirty=True)), NOW)
    assert "not clean" in harness.step0_refused(_step0_file(tmp_path), dict(NOW, mcp_dirty=True))
    assert "ran on" in harness.step0_refused(_step0_file(tmp_path, platform="other"), NOW)
    assert "last day" in harness.step0_refused(_step0_file(tmp_path, finished=0), NOW)
    assert "last day" in harness.step0_refused(_step0_file(tmp_path, finished=True), NOW)
    (tmp_path / harness.STEP0).write_text("[1]")
    assert "not PASS" in harness.step0_refused(tmp_path, NOW)


def _case(**change):
    case = {"outcome": "refused", "text": f"x: /r/case: {step0.REASON} (...)", "names": "/r/case",
            "before": ["case"], "after": ["case"], "verdict": "PASS"}
    case.update(change)
    return case


def test_step0_judges_each_case_and_the_whole():
    assert step0.judge(_case()) == "PASS"
    assert step0.judge(_case(outcome="accepted", text="")) == "FAIL"
    assert step0.judge(_case(after=["case", "case/b"])) == "FAIL"  # refused, but something was made (ZGX's finding)
    assert step0.judge(_case(text="x: /r/case: owned by another account")) == "INCONCLUSIVE"
    assert step0.judge(_case(text=f"x: /r: {step0.REASON}")) == "INCONCLUSIVE"  # not the folder that is not private
    assert step0.judge(_case(outcome="error: OSError")) == "INCONCLUSIVE"
    four = [_case() for _ in range(4)]
    assert step0.verdict(four) == "PASS"
    assert step0.verdict(four[:3]) == "INCONCLUSIVE"
    assert step0.verdict(four[:3] + [_case(verdict="INCONCLUSIVE")]) == "INCONCLUSIVE"
    assert step0.verdict([_case(verdict="FAIL")] + four[:2] + [_case(verdict="INCONCLUSIVE")]) == "FAIL"


def test_the_commits_are_read_as_the_header_reads_them():
    import conftest
    got = harness.commits()
    assert got["cdexp_src"] == str(conftest.CDEXP_SRC)
    assert len(got["mcp"]) == 40 and len(got["cdexp"]) == 40 and isinstance(got["mcp_dirty"], bool)


def test_the_matrix_keeps_no_path_from_the_commits(tmp_path):
    # CDE's read of bac69cd: commits() carries cdexp_src (a path naming the account), and the matrix had copied it.
    now = harness.commits()
    record = {"run": str(tmp_path / "run-x"), "platform": sys.platform, "commits": now}
    out = harness.matrix(record)
    assert out["commits"] == {k: now[k] for k in ("mcp", "cdexp", "mcp_dirty")}
    assert now["cdexp_src"] not in json.dumps(out) and str(Path.home()) not in json.dumps(out)


@POSIX_ONLY
def test_step0s_scrubbed_result_names_roles_never_paths(tmp_path):
    (tmp_path / "secret-user").mkdir()
    (tmp_path / "secret-link").symlink_to(tmp_path / "secret-user")  # the root as given, and as the refusal resolves it
    root = tmp_path / "secret-link" / "root"
    root.mkdir()
    text = f"x: {root.resolve()}/case: {step0.REASON} (...)"
    case = _case(root=str(root), names=str((root / "case").resolve()), text=text)
    result = {"platform": sys.platform, "verdict": "PASS", "commits": dict(NOW, cdexp_src="/Users/secret-user/x"),
              "cases": [dict(case, tool="cdexp_export", case="writable child", folder="case/b")]}
    out = step0.scrubbed(result)
    words = json.dumps(out)
    assert "secret-user" not in words and "secret-link" not in words and str(tmp_path) not in words
    assert out["cases"][0]["names"] == "ROOT/case" and "ROOT/case: " + step0.REASON in out["cases"][0]["text"]
    assert out["commits"] == {"mcp": "a" * 40, "cdexp": "b" * 40, "mcp_dirty": False}


def test_on_windows_the_second_account_may_read_run_json(tmp_path, monkeypatch):
    # x64's run of b78901f: the second account's RX on BASE has no OI, so run.json, written after, inherited nothing
    # for it; the attacker could not open it and waited its 1800 s. The harness now grants it read on run.json.
    grants = []
    monkeypatch.setattr(harness, "WINDOWS", True)
    monkeypatch.setattr(harness, "base", lambda: tmp_path)
    monkeypatch.setattr(harness, "base_refused", lambda base: None)
    monkeypatch.setattr(harness, "step0_refused", lambda base, now, *gate: None)
    monkeypatch.setattr(harness, "_grant", lambda path, g, protect: grants.append((Path(path), g)))
    monkeypatch.setenv("USERNAME", "the-owner")
    (tmp_path / harness.STEP0).write_text("{}")
    run = harness._make_run(NOW)
    assert (tmp_path / "run.json", [f"{harness.ACCOUNT}:(R)"]) in grants
    # and this account reads the results the second account makes (OWNER RIGHTS there is the file's owner, not us)
    assert (run / "results", [f"{harness.ACCOUNT}:(OI)(CI)M", "the-owner:(OI)(CI)F"]) in grants
    assert json.loads((tmp_path / "run.json").read_text())["run"].startswith("run-")


# -- The preflight: the real second account's access, checked before an owner run (the Codex lead, 2026-12-05) --------

import swap_preflight as preflight  # noqa: E402

TOOL_FILES = {"swap_attacker.py": "a" * 64, "run.cmd": "b" * 64}


def _rows(**outcome):
    rows = [{"check": c, "object": o, "outcome": "ok", "error": None} for c, o in harness.POSITIVES]
    for o in ["run.json", "tool folder", *(f"tool/{n}" for n in sorted(TOOL_FILES))]:
        rows += [{"check": op, "object": o, "outcome": outcome.get(f"{op}:{o}", "refused"), "error": 5}
                 for op in harness.NEGATIVE_OPS]
    return rows


def test_the_preflight_passes_only_on_exactly_its_checks_each_as_expected():
    ok = {"nonce": "n", "rows": _rows()}
    assert harness.preflight_verdict(ok, "n", TOOL_FILES, TOOL_FILES) == ("PASS", [])
    verdict, why = harness.preflight_verdict({"nonce": "n", "rows": _rows(**{"write:run.json": "GRANTED"})}, "n",
                                             TOOL_FILES, TOOL_FILES)
    assert verdict == "FAIL" and "run.json: write GRANTED" in why[0]
    changed = dict(TOOL_FILES, **{"run.cmd": "c" * 64})
    assert harness.preflight_verdict(ok, "n", TOOL_FILES, changed)[0] == "FAIL"
    assert harness.preflight_verdict(ok, "other", TOOL_FILES, TOOL_FILES)[0] == "INCONCLUSIVE"
    assert harness.preflight_verdict({"refused": "owned by uid 1"}, "n", TOOL_FILES, TOOL_FILES) == (
        "INCONCLUSIVE", ["the answer is not the second account's: owned by uid 1"])
    assert harness.preflight_verdict({"nonce": "n", "rows": _rows()[:-1]}, "n", TOOL_FILES, TOOL_FILES)[0] == \
        "INCONCLUSIVE"
    assert harness.preflight_verdict({"nonce": "n", "rows": _rows() + _rows()[:1]}, "n", TOOL_FILES,
                                     TOOL_FILES)[0] == "INCONCLUSIVE"
    failed = _rows()
    failed[1] = dict(failed[1], outcome="failed", error="EACCES")  # the second account could not list RUN
    assert harness.preflight_verdict({"nonce": "n", "rows": failed}, "n", TOOL_FILES, TOOL_FILES)[0] == "INCONCLUSIVE"
    odd = _rows(**{"delete:tool folder": "inconclusive"})
    assert harness.preflight_verdict({"nonce": "n", "rows": odd}, "n", TOOL_FILES, TOOL_FILES)[0] == "INCONCLUSIVE"


def test_the_preflight_matrix_holds_roles_and_hashes_never_a_path_or_account():
    result = {"platform": "win32", "verdict": "PASS", "reasons": [], "run": "C:\\\\Users\\\\Public\\\\x\\\\run-1",
              "commits": dict(NOW, cdexp_src="/Users/secret-user/x"), "tool_hashes_before": TOOL_FILES,
              "tool_hashes_after": TOOL_FILES, "answer": {"uid": 506, "nonce": "n", "rows": _rows()}}
    words = json.dumps(harness.preflight_matrix(result))
    assert "secret-user" not in words and "run-1" not in words and "506" not in words and '"n"' not in words
    assert harness.preflight_matrix(result)["commits"] == {"mcp": "a" * 40, "cdexp": "b" * 40, "mcp_dirty": False}


def test_the_real_run_needs_a_passing_preflight_of_its_own_commits(tmp_path):
    gate = lambda: harness.step0_refused(tmp_path, NOW, harness.PREFLIGHT, "the preflight", "run it")  # noqa: E731
    assert gate() == f"no {harness.PREFLIGHT} in {tmp_path}: run it"
    result = {"platform": sys.platform, "commits": dict(NOW), "verdict": "PASS", "finished": __import__("time").time()}
    (tmp_path / harness.PREFLIGHT).write_text(json.dumps(result))
    assert gate() is None
    (tmp_path / harness.PREFLIGHT).write_text(json.dumps(dict(result, verdict="FAIL")))
    assert gate() == "the preflight's verdict is 'FAIL', not PASS"
    (tmp_path / harness.PREFLIGHT).write_text(json.dumps(dict(result, commits=dict(NOW, mcp="c" * 40))))
    assert gate().startswith("the preflight ran at mcp")


@POSIX_ONLY
def test_the_negative_checks_ask_and_never_use(tmp_path):
    mine = tmp_path / "mine.txt"
    mine.write_bytes(b"x")
    for op, right in preflight.NEGATIVES:  # this account owns it: every right granted, the file unchanged
        assert preflight.negative(str(mine), op, right)[0] == "GRANTED"
    assert mine.read_bytes() == b"x" and oct(mine.stat().st_mode & 0o777) != "0o0"
    if os.geteuid() != 0:  # a file of root's in a folder of root's: every right refused
        for op, right in preflight.NEGATIVES:
            assert preflight.negative("/usr/bin/true", op, right)[0] == "refused", op
    (tmp_path / "link").symlink_to(mine)
    for op, right in preflight.NEGATIVES:  # a link is never judged, whatever the right
        assert preflight.negative(str(tmp_path / "link"), op, right)[:2] == ("inconclusive", "a link")


@POSIX_ONLY
def test_the_preflight_script_answers_with_its_rows(tmp_path, monkeypatch):
    base, tool = tmp_path / "base", tmp_path / "tool"
    run = base / "run-1"
    for folder in (run / "manifests", run / "results", tool):
        folder.mkdir(parents=True)
    (tool / "swap_attacker.py").write_text("x")
    import time as clock
    later = clock.time() + 5
    (base / "run.json").write_text(json.dumps({"run": "run-1", "written": later}))
    (run / "manifests" / "hello.json").write_text(json.dumps({"nonce": "abc", "written": later}))
    assert preflight.main(str(base), str(tool)) == 0
    answer = json.loads((run / "results" / "hello.json").read_text())
    assert answer["nonce"] == "abc"
    assert [(r["check"], r["object"]) for r in answer["rows"][:3]] == list(harness.POSITIVES)
    assert {r["object"] for r in answer["rows"][3:]} == {"run.json", "tool folder", "tool/swap_attacker.py"}
    assert all(r["outcome"] == "ok" for r in answer["rows"][:3])


def test_the_preflight_script_starts_no_program():
    import ast
    tree = ast.parse(Path(preflight.__file__).read_text())
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
                for a in n.names} | {n.module.split(".")[0] for n in ast.walk(tree)
                                     if isinstance(n, ast.ImportFrom) and n.module}
    assert not imported & {"subprocess", "pty", "multiprocessing", "shutil"}
    called = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not called & {"system", "popen", "spawnv", "spawnl", "execv", "execl", "startfile"}


def test_the_real_run_will_not_start_without_the_preflight(tmp_path, monkeypatch):
    import time as clock
    passed = {"platform": sys.platform, "commits": dict(NOW), "verdict": "PASS", "finished": clock.time()}
    monkeypatch.setattr(harness, "WINDOWS", False)
    bases = {name: tmp_path / name for name in ("none", "own", "both")}  # a run's name is per second: one base each
    for name, base in bases.items():
        base.mkdir()
        (base / harness.STEP0).write_text(json.dumps(passed))
    (bases["both"] / harness.PREFLIGHT).write_text(json.dumps(passed))
    monkeypatch.setattr(harness, "base", lambda: bases["none"])
    with pytest.raises(pytest.fail.Exception, match="no preflight.json"):
        harness._make_run(NOW)
    monkeypatch.setattr(harness, "base", lambda: bases["own"])
    assert harness._make_run(NOW, preflight=False).name.startswith("run-")  # the preflight's own run needs none
    monkeypatch.setattr(harness, "base", lambda: bases["both"])
    assert harness._make_run(NOW).name.startswith("run-")
