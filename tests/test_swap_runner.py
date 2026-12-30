"""Self-tests of the swap runner (tests/manual: swap_attacker.py, swap_paused.py), which the owner's run relies on
(the Codex review of c19a7d0): forged, duplicate and extra result rows; a result file that is a link or owned by the
wrong account; a final target that is a link out of the tree; a manifest not written by the harness; and the scrubbed
matrix. Each must make the run INCONCLUSIVE or be refused. POSIX cases run on the Mac and Linux; Windows has its own."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent / "manual"))
import swap_attacker as attacker  # noqa: E402
import swap_paused as harness  # noqa: E402

POSIX_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="POSIX ownership and links")


def _links_can_be_made() -> bool:
    """A probe, not a platform test: Windows makes symbolic links too, with developer mode or the privilege."""
    with tempfile.TemporaryDirectory() as d:
        try:
            os.symlink(d, os.path.join(d, "link"), target_is_directory=True)
        except (OSError, NotImplementedError):
            return False
        os.unlink(os.path.join(d, "link"))  # before the folder's cleanup, which must not meet it
        return True


NEEDS_LINKS = pytest.mark.skipif(not _links_can_be_made(), reason="this account cannot make symbolic links")


def _me() -> str:
    """This account's name, as the harness looks one up."""
    if sys.platform == "win32":
        return os.environ["USERNAME"]
    import pwd
    return pwd.getpwuid(os.getuid()).pw_name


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


@NEEDS_LINKS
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


@NEEDS_LINKS
def test_a_result_file_that_is_a_link_or_owned_by_another_account_is_refused(tmp_path, monkeypatch):
    real = tmp_path / "attack1.json"
    real.write_text(json.dumps({"results": []}))
    monkeypatch.setattr(harness, "ACCOUNT", _me())
    assert harness._attack_record(real)["results"] == []
    (tmp_path / "link.json").symlink_to(real)
    assert "refused" in harness._attack_record(tmp_path / "link.json")
    # the file is this account's, not the second account's
    monkeypatch.setattr(harness, "ACCOUNT", "SYSTEM" if sys.platform == "win32" else "nobody")
    assert "owned by" in harness._attack_record(real)["refused"]
    monkeypatch.setattr(harness, "ATTACK_MAX", 4)
    monkeypatch.setattr(harness, "ACCOUNT", _me())
    assert "over 4 bytes" in harness._attack_record(real)["refused"]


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
    if sys.platform == "win32":
        _protect(base)
    return base


def _protect(folder):
    """Windows: the access list base() gives BASE: protected, this account, SYSTEM and Administrators."""
    from clouddiskexplorer_mcp import winfs
    harness._grant(folder, [f"{_me()}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F"],
                   protect=True, replace=True)
    harness._drop_others(folder, {winfs.user_sid(), "S-1-5-18", "S-1-5-32-544"})


def test_a_base_like_the_harness_makes_it_is_accepted(tmp_path):
    assert harness.base_refused(_base(tmp_path)) is None


@NEEDS_LINKS
@pytest.mark.parametrize("weak", ["group-writable", "other-writable", "no marker", "a link", "another account's",
                                  "marker a link"])
def test_a_weak_or_foreign_base_is_refused(tmp_path, monkeypatch, weak):
    base = _base(tmp_path)
    assert harness.base_refused(base) is None  # accepted before it is weakened: the refusal is the weakening's
    if weak in ("group-writable", "other-writable"):
        if sys.platform == "win32":  # Modify for Users, or for Everyone
            sid = "*S-1-5-32-545" if weak == "group-writable" else "*S-1-1-0"
            harness._grant(base, [f"{sid}:(M)"], protect=False, replace=False)
        else:
            os.chmod(base, 0o775 if weak == "group-writable" else 0o757)
    elif weak == "no marker":
        (base / harness.MARKER).unlink()
    elif weak == "a link":
        (tmp_path / "link").symlink_to(base)
        base = tmp_path / "link"
    elif weak == "another account's":
        if sys.platform == "win32":
            from clouddiskexplorer_mcp import winfs
            monkeypatch.setattr(winfs, "user_sid", lambda: "S-1-5-21-1-2-3-4444")
        else:
            monkeypatch.setattr(harness.os, "geteuid", lambda: os.getuid() + 1)
    else:
        (base / harness.MARKER).unlink()
        (base / harness.MARKER).symlink_to(tmp_path)
    # its own reason: on Windows another check of the same folder could refuse it too, and hide a missing one
    reason = {"group-writable": "access list allows" if sys.platform == "win32" else "mode ",
              "other-writable": "access list allows" if sys.platform == "win32" else "mode ",
              "no marker": "not made by this harness", "a link": "not a folder", "another account's": "owned by",
              "marker a link": "is not a regular file"}[weak]
    assert reason in harness.base_refused(base), weak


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
    try:
        attacker.operation(operation, str(target), "dir")()  # raises on any failure
    finally:  # RTX: the new owner or list locked this account out, and pytest left an undeletable folder per run
        import subprocess
        from clouddiskexplorer_mcp import winfs
        subprocess.run(["icacls", str(target), "/grant", f"*{winfs.user_sid()}:(OI)(CI)F"], capture_output=True)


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


@NEEDS_LINKS
def test_step0s_scrubbed_result_names_roles_never_paths(tmp_path):
    (tmp_path / "secret-user").mkdir()
    (tmp_path / "secret-link").symlink_to(tmp_path / "secret-user")  # the root as given, and as the refusal resolves it
    root = tmp_path / "secret-link" / "root"
    root.mkdir()
    text = f"x: {root.resolve() / 'case'}: {step0.REASON} (...)"
    case = _case(root=str(root), names=str((root / "case").resolve()), text=text)
    result = {"platform": sys.platform, "verdict": "PASS", "commits": dict(NOW, cdexp_src="/Users/secret-user/x"),
              "cases": [dict(case, tool="cdexp_export", case="writable child", folder="case/b")]}
    out = step0.scrubbed(result)
    words = json.dumps(out)
    assert "secret-user" not in words and "secret-link" not in words and str(tmp_path) not in words
    named = os.path.join("ROOT", "case")  # the platform's own separator, as the refusal writes it
    assert out["cases"][0]["names"] == named and named + ": " + step0.REASON in out["cases"][0]["text"]
    assert out["commits"] == {"mcp": "a" * 40, "cdexp": "b" * 40, "mcp_dirty": False}


def test_on_windows_the_second_account_may_read_run_json(tmp_path, monkeypatch):
    # x64's run of b78901f: the second account's RX on BASE has no OI, so run.json, written after, inherited nothing
    # for it; the attacker could not open it and waited its 1800 s. The harness now grants it read on run.json.
    grants = []
    monkeypatch.setattr(harness, "WINDOWS", True)
    monkeypatch.setattr(harness, "base", lambda: tmp_path)
    monkeypatch.setattr(harness, "base_refused", lambda base: None)
    monkeypatch.setattr(harness, "step0_refused", lambda base, now, *gate: None)
    monkeypatch.setattr(harness, "_grant", lambda path, g, protect, replace: grants.append((Path(path), g))
                        if replace else pytest.fail("_make_run's grants are each on a new object: replace"))
    monkeypatch.setenv("USERNAME", "the-owner")
    (tmp_path / harness.STEP0).write_text("{}")
    run = harness._make_run(NOW)
    assert (tmp_path / "run.json", [f"{harness.ACCOUNT}:(R)"]) in grants
    # and this account reads the results the second account makes (OWNER RIGHTS there is the file's owner, not us)
    assert (run / "results", [f"{harness.ACCOUNT}:(OI)(CI)M", "the-owner:(OI)(CI)F"]) in grants
    assert json.loads((tmp_path / "run.json").read_text())["run"].startswith("run-")


# -- Before any export: the effective-rights check and the handshake (the Codex lead's decision of 2026-12-05) --------

import threading  # noqa: E402

import swap_rights  # noqa: E402

PUBLIC = ("O:SYG:SYD:PAI(A;OICIIO;FA;;;CO)(A;;0x1200af;;;S-1-5-3)(A;OICIIO;0x1301ff;;;S-1-5-3)(A;OICIIO;0x1301ff;;;IU)"
          "(A;;0x1200af;;;IU)(A;OICIIO;0x1301ff;;;SU)(A;;0x1200af;;;SU)(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)")


def test_a_parent_like_public_is_accepted_and_one_that_lets_others_remove_is_not():
    me = "S-1-5-21-1-2-3-1001"
    assert harness.parent_refused(PUBLIC, me) is None  # x64's C:\Users\Public: its (M,DC) entries are inherit-only
    for bad in ("(A;;0x1301ff;;;IU)", "(A;;0x40;;;BU)", "(A;;SD;;;WD)", "(A;;WD;;;AU)", "(A;;WO;;;BU)",
                "(A;;GA;;;BU)", "(A;;GW;;;BU)", "(A;;0x02000000;;;BU)", "(A;OICI;FA;;;S-1-5-21-9-9-9-1002)"):
        assert harness.parent_refused("O:SYD:PAI" + bad, me), bad
    for fine in ("(A;OICIIO;FA;;;IU)", f"(A;OICI;FA;;;{me})", "(A;;FA;;;OW)", "(A;;0x1200af;;;IU)", "(D;;FA;;;IU)"):
        assert harness.parent_refused("O:SYD:PAI" + fine, me) is None, fine
    assert "cannot be read" in harness.parent_refused(None, me)
    assert "not understood" in harness.parent_refused("O:SYD:PAI(A;;ZZ;;;BU)", me)


def _answer(nonce="n", tool="/t", sha="s" * 64, files=("swap_attacker.py",), **changes):
    """A whole PASS answer, as the attacker writes it, with changes applied."""
    rows = [{"check": c, "object": o, "outcome": "ok", "error": None} for c, o in harness.HANDSHAKE_ROWS]
    launch_rows = [{"check": c, "object": o, "outcome": "ok", "error": None} for c, o in harness.expected_launch()]
    names = list(files) + ([attacker.LAUNCHER] if harness.WINDOWS else [])
    if harness.WINDOWS:
        probes = [{"check": c, "object": o, "mask": hex(m), "outcome": "refused", "error": "0xc0000022",
                   "nt": ["refused", "0xc0000022"], "authz": ["refused", "5"]}
                  for (c, o), m in sorted(harness.expected_masks(names).items())]
    else:
        probes = [{"check": c, "object": o, "mask": None, "outcome": "refused", "error": None}
                  for c, o in harness.expected_probes(names)]
    answer = {"nonce": nonce, "rows": rows, "launch": {"tool": tool, "script": files[0], "script_sha256": sha},
              "launch_rows": launch_rows, "probes": probes}
    answer.update(changes)
    return answer


def test_the_handshake_verdict_needs_every_check_and_every_probe_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "WINDOWS", False)  # POSIX rows on every host (x64's self-tests of 96334ee)
    tool, sha = str(tmp_path), "s" * 64
    verdict = lambda answer: harness.handshake_verdict(answer, "n", sha, tool)  # noqa: E731
    assert verdict(_answer(tool=tool)) == ("PASS", None)
    assert verdict(_answer(tool=tool, nonce="x")) == ("INCONCLUSIVE", "the answer's nonce is not this run's")
    assert verdict({"refused": "owned by uid 1, not x"})[1].startswith(harness.ANSWER_REFUSED)
    ok = _answer(tool=tool)
    assert "not exactly" in verdict(dict(ok, rows=ok["rows"][:2]))[1]
    assert "not exactly" in verdict(dict(ok, rows=ok["rows"] + ["junk"]))[1]
    granted = [dict(r, outcome="GRANTED") if (r["check"], r["object"]) == ("change access", "run.json") else r
               for r in ok["probes"]]
    assert verdict(dict(ok, probes=granted)) == ("FAIL", "change access GRANTED on run.json")
    sharing = [dict(r, outcome="inconclusive", error="0xc0000043") if r["object"] == "BASE" and r["check"] == "delete"
               else r for r in ok["probes"]]
    assert verdict(dict(ok, probes=sharing)) == ("INCONCLUSIVE", "BASE: delete inconclusive (0xc0000043)")
    assert verdict(dict(ok, probes=ok["probes"][1:]))[1] == "the probe rows are not exactly the expected ones"
    assert verdict(_answer(tool=str(tmp_path / "other"))) == ("INCONCLUSIVE", "the launched script is not in SWAP_TOOL")
    assert verdict(_answer(tool=tool, sha="t" * 64))[1] == "the launched script's bytes are not this commit's"
    assert harness.handshake_verdict(_answer(tool=tool), "n", None, tool)[0] == "INCONCLUSIVE"  # no git show: unknown
    linked = [dict(r, outcome="failed", error="a link or reparse point") if r["object"] == "path of BASE" else r
              for r in ok["launch_rows"]]
    assert verdict(dict(ok, launch_rows=linked)) == ("INCONCLUSIVE", "path of BASE: no link on the path failed "
                                                                       "(a link or reparse point)")
    assert verdict(dict(ok, launch_rows=ok["launch_rows"][1:]))[1] == "the launch rows are not exactly the expected checks"


@POSIX_ONLY
def test_effective_rights_from_modes(tmp_path):
    import pwd
    base, tool = tmp_path / "base", tmp_path / "tool"
    base.mkdir(mode=0o755)
    tool.mkdir(mode=0o755)
    (base / "run.json").write_text("{}")
    os.chmod(base / "run.json", 0o644)
    (tool / "swap_attacker.py").write_text("x")
    os.chmod(tool / "swap_attacker.py", 0o644)
    os.chmod(tmp_path, 0o700)
    nobody = pwd.getpwnam("nobody").pw_name  # another account, holding none of these
    out = swap_rights.check(nobody, base, tool)
    assert out["refused"] is None and not out["granted"]
    roles = {(r["object"], r["right"]) for r in out["rows"]}
    assert ("delete a child", "BASE") in {(r["right"], r["object"]) for r in out["rows"]}
    assert ("BASE's parent", "delete a child") in roles and ("run.json", "take ownership") in roles
    os.chmod(tool / "swap_attacker.py", 0o646)  # writable by others: refused, naming it
    out = swap_rights.check(nobody, base, tool)
    assert "write on tool/swap_attacker.py" in out["refused"]
    os.chmod(tool / "swap_attacker.py", 0o644)
    os.chmod(tmp_path, 0o777)  # BASE's parent writable by all, not sticky: delete a child granted there
    loose = swap_rights.check(nobody, base, tool)
    assert loose["refused"] and {("delete", "BASE"), ("delete a child", "BASE's parent")} <= {
        (r["right"], r["object"]) for r in loose["granted"]}
    os.chmod(tmp_path, 0o1777)  # sticky: others may delete only their own entries
    assert swap_rights.check(nobody, base, tool)["refused"] is None
    os.chmod(tmp_path, 0o700)
    mine = swap_rights.check(pwd.getpwuid(os.getuid()).pw_name, base, tool)  # the owner itself holds them
    assert mine["granted"] and "change access" in {r["right"] for r in mine["granted"]}


def test_the_handshake_end_to_end_with_the_attackers_own_function(tmp_path, monkeypatch):
    # The attacker's own handshake() against the harness's, as this account: its probes see this account's own rights
    # (it owns everything here), so the verdict is FAIL naming them, which is the probes working; the run is NOT RUN.
    base, run = tmp_path / "base", tmp_path / "base" / "run-1"
    for folder in (run / "manifests", run / "results"):
        folder.mkdir(parents=True)
    (base / "run.json").write_text("{}")
    tool = os.path.dirname(os.path.realpath(attacker.__file__))
    monkeypatch.setattr(harness, "RUN", run)
    monkeypatch.setattr(harness, "BASE", str(base))
    monkeypatch.setattr(harness, "TOOL", tool)
    monkeypatch.setattr(harness, "ACCOUNT", _me())  # the answer is this account's here
    monkeypatch.setattr(harness, "HANDSHAKE_WAIT", 20)
    monkeypatch.setattr(harness, "expected_script_sha256", lambda: attacker._sha256(attacker.__file__))
    import time as clock
    owner = (lambda: attacker.owner_of(str(base))) if sys.platform == "win32" else os.getuid
    side = threading.Thread(target=lambda: attacker.handshake(str(run), owner, clock.time() - 1))
    side.start()
    record: dict = {}
    with pytest.raises(pytest.fail.Exception, match="NOT RUN: the handshake: FAIL: .*GRANTED on run.json"):
        harness._rights_and_handshake(record)
    side.join(10)
    answer = record["handshake"]
    assert len(answer["nonce"]) == 64 and not (run / "manifests" / "hello.json").exists()
    assert answer["launch"]["script_sha256"] == attacker._sha256(attacker.__file__)
    assert [r["outcome"] for r in answer["rows"]] == ["ok", "ok", "ok"]
    rights = {(r["check"], r["object"]) for r in answer["probes"]}
    assert ("change access", "run.json") in rights and ("delete a child", "BASE's parent") in rights
    out = harness.matrix({"platform": sys.platform, **record, "run": str(run)})
    assert answer["nonce"] not in json.dumps(out)


def test_no_answer_is_not_run_and_the_authz_model_never_gates(tmp_path, monkeypatch):
    base, run = tmp_path / "base", tmp_path / "base" / "run-1"
    for folder in (run / "manifests", run / "results"):
        folder.mkdir(parents=True)
    monkeypatch.setattr(harness, "RUN", run)
    monkeypatch.setattr(harness, "HANDSHAKE_WAIT", 0)
    monkeypatch.setattr(swap_rights, "check", lambda *a: {"rows": [], "granted": [], "refused": "x holds write"})
    record: dict = {}
    with pytest.raises(pytest.fail.Exception, match="NOT RUN: the handshake: INCONCLUSIVE: .*no answer within 0 s"):
        harness._rights_and_handshake(record)
    assert record["effective_rights"]["refused"] == "x holds write"  # recorded as diagnostics, not the reason
    assert not (run / "manifests" / "hello.json").exists()


def test_the_attackers_handshake_stops_when_the_harness_ended(tmp_path, monkeypatch):
    run = tmp_path / "run-1"
    (run / "manifests").mkdir(parents=True)
    (run / "results").mkdir()
    (run / "record.json").write_text("{}")
    import time as clock
    assert attacker.handshake(str(run), lambda: None, clock.time()) is False
    assert not (run / "results" / "hello.json").exists()


WINDOWS_ONLY = pytest.mark.skipif(sys.platform != "win32", reason="Authz is Windows'")


SYNCHRONIZE = 0x100000


def _open_for(path, access):
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                              wintypes.DWORD, wintypes.HANDLE]
    k.CreateFileW.restype = wintypes.HANDLE
    handle = k.CreateFileW(str(path), access, 0x7, None, 3, 0x02000000 | 0x00200000, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        return False
    k.CloseHandle(handle)  # opened and closed, never used
    return True


@WINDOWS_ONLY
def test_authz_agrees_with_real_opens_for_this_account(tmp_path):
    # cdexp's principal: a model that agrees with the real access checks for one account, on lists we chose, is
    # evidence it reads lists correctly for the other.
    import subprocess
    from clouddiskexplorer_mcp import winfs
    me = winfs.user_sid()
    files = {name: tmp_path / name for name in ("writable", "denied", "data-denied", "system-only")}
    for f in files.values():
        f.write_text("x")
    subprocess.run(["icacls", str(files["denied"]), "/deny", f"*{me}:(W)"], check=True, capture_output=True)
    # write data and append denied, SYNCHRONIZE not: the open for WRITE_DAC succeeds, for write data it fails
    subprocess.run(["icacls", str(files["data-denied"]), "/deny", f"*{me}:(WD,AD)"], check=True, capture_output=True)
    subprocess.run(["icacls", str(files["system-only"]), "/inheritance:r", "/grant:r", "*S-1-5-18:(F)"], check=True,
                   capture_output=True)
    harness._drop_others(files["system-only"], {"S-1-5-18"})  # build 26200 keeps inherited entries (x64's VM)
    ctx = swap_rights.Context(me)
    try:
        for name, f in files.items():
            mask = ctx.granted(f)
            for right in (swap_rights.FILE_WRITE_DATA, swap_rights.WRITE_DAC):
                # CreateFileW always asks SYNCHRONIZE too, which icacls's (W) deny includes (x64's probe of 4a1465b):
                # a real open succeeds only where Authz grants both
                expected = bool(mask & right) and bool(mask & SYNCHRONIZE)
                assert expected == _open_for(f, right), (name, hex(right), hex(mask))
    finally:
        ctx.close()
    assert files["writable"].read_text() == "x"


@WINDOWS_ONLY
def test_authz_gives_guest_no_write_on_a_file_only_the_owner_may_write(tmp_path):
    import ctypes
    import subprocess
    from ctypes import wintypes
    from clouddiskexplorer_mcp import winfs
    a = ctypes.WinDLL("advapi32", use_last_error=True)
    size, dsize, use = wintypes.DWORD(256), wintypes.DWORD(256), wintypes.DWORD()
    sid, domain = ctypes.create_string_buffer(256), ctypes.create_unicode_buffer(256)
    a.LookupAccountNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p,
                                     ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR,
                                     ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD)]
    if not a.LookupAccountNameW(None, "Guest", sid, ctypes.byref(size), domain, ctypes.byref(dsize),
                                ctypes.byref(use)):
        pytest.skip("no Guest account on this machine")
    text = wintypes.LPWSTR()
    a.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    a.ConvertSidToStringSidW(sid, ctypes.byref(text))
    only = tmp_path / "only-owner"
    only.write_text("x")
    subprocess.run(["icacls", str(only), "/inheritance:r", "/grant:r", f"*{winfs.user_sid()}:(F)"], check=True,
                   capture_output=True)
    harness._drop_others(only, {winfs.user_sid()})
    ctx = swap_rights.Context(text.value)
    try:
        assert ctx.granted(only) & (swap_rights.FILE_WRITE_DATA | swap_rights.DELETE | swap_rights.WRITE_DAC) == 0
        assert swap_rights.ADMINISTRATORS not in ctx.groups() and swap_rights.EVERYONE in ctx.groups()
        assert set(swap_rights.LOGON_GROUPS) <= set(ctx.groups()) and swap_rights.USERS in ctx.groups()
    finally:
        ctx.close()


def test_a_tool_folder_that_cannot_be_listed_refuses_the_run(tmp_path, monkeypatch):
    base, tool = tmp_path / "base", tmp_path / "tool"
    base.mkdir()
    tool.mkdir()
    (base / "run.json").write_text("{}")
    real = Path.iterdir
    monkeypatch.setattr(Path, "iterdir", lambda self: (_ for _ in ()).throw(PermissionError(13, "denied"))
                        if self == tool else real(self))
    assert swap_rights.check("nobody", base, tool)["refused"] == "the tool folder cannot be listed (denied)"


def test_the_handshake_comes_before_any_export_and_before_any_pause():
    # Source order, which the end-to-end owner run is the only other evidence of: the harness checks rights and
    # completes the handshake before its first export; the attacker answers it before its pause loop.
    import inspect
    harness_source = inspect.getsource(harness.test_the_paused_swap)
    assert harness_source.index("_rights_and_handshake(record)") < harness_source.index('call("cdexp_export"')
    attacker_source = inspect.getsource(attacker.main)
    assert attacker_source.index("handshake(run, owner, started)") < attacker_source.index("for n in (1, 2)")


def test_a_handshake_answer_with_anything_but_its_rows_is_refused_and_each_nonce_is_new(tmp_path, monkeypatch):
    rows = [{"check": c, "object": o, "outcome": "ok", "error": None} for c, o in harness.HANDSHAKE_ROWS]
    monkeypatch.setattr(harness, "HANDSHAKE_WAIT", 0)
    monkeypatch.setattr(swap_rights, "check", lambda *a: {"rows": [], "granted": [], "refused": None})
    seen = []
    real_write = Path.write_text
    monkeypatch.setattr(Path, "write_text", lambda self, text, *a, **k: (
        seen.append(json.loads(text)["nonce"]) if self.name == ".hello.json" else None, real_write(self, text))[1])
    for n in (1, 2):
        run = tmp_path / f"run-{n}"
        for folder in (run / "manifests", run / "results"):
            folder.mkdir(parents=True)
        monkeypatch.setattr(harness, "RUN", run)
        with pytest.raises(pytest.fail.Exception):
            harness._rights_and_handshake({})
    assert len(seen) == 2 and seen[0] != seen[1] and all(len(x) == 64 for x in seen)


def test_the_matrix_keeps_only_the_fixed_text_of_a_refused_answer():
    record = {"platform": "win32", "run": "C:\\\\x\\\\run-1", "commits": NOW,
              "handshake_refused": "the answer is not the second account's: owned by S-1-5-21-9-9-9-1002, not cdexptest"}
    out = harness.matrix(record)
    assert out["handshake"]["refused"] == harness.ANSWER_REFUSED and "cdexptest" not in json.dumps(out)
    other = harness.matrix(dict(record, handshake_refused="the answer's nonce is not this run's"))
    assert other["handshake"]["refused"] == "the answer's nonce is not this run's"


@POSIX_ONLY
def test_the_mode_model_reads_the_owners_the_groups_and_the_others_bits(tmp_path):
    f = tmp_path / "f"
    f.write_text("x")
    st = f.stat()
    os.chmod(f, 0o644)
    assert swap_rights.posix_granted(f, "file", st.st_uid, set())["write"] is True  # the owner's w bit
    os.chmod(f, 0o444)
    assert swap_rights.posix_granted(f, "file", st.st_uid, set())["write"] is False
    os.chmod(f, 0o464)  # the group may write, others may not
    stranger = 999_999
    assert swap_rights.posix_granted(f, "file", stranger, {st.st_gid})["write"] is True
    assert swap_rights.posix_granted(f, "file", stranger, set())["write"] is False
    os.chmod(f, 0o446)  # others may write, the group may not: a group member reads the group's bits only
    assert swap_rights.posix_granted(f, "file", stranger, {st.st_gid})["write"] is False
    assert swap_rights.posix_granted(f, "file", stranger, set())["write"] is True


def test_an_unknown_second_account_is_not_run_in_one_line_and_a_failing_model_is_only_recorded(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "ACCOUNT", "no-such-account-cdexp")
    record: dict = {}
    with pytest.raises(pytest.fail.Exception, match="NOT RUN: the second account 'no-such-account-cdexp' could not"):
        harness._accounts(record)
    assert "could not be looked up" in record["account_refused"]
    run = tmp_path / "run-1"
    for folder in (run / "manifests", run / "results"):
        folder.mkdir(parents=True)
    monkeypatch.setattr(harness, "RUN", run)
    monkeypatch.setattr(harness, "HANDSHAKE_WAIT", 0)
    monkeypatch.setattr(swap_rights, "check", lambda *a: (_ for _ in ()).throw(OSError(1, "AuthzAccessCheck")))
    with pytest.raises(pytest.fail.Exception, match="the handshake"):
        harness._rights_and_handshake(record)
    assert "AuthzAccessCheck" in record["effective_rights"]["refused"]


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS extended ACLs")
def test_an_object_with_an_acl_is_refused_not_read_by_mode(tmp_path):
    import subprocess
    base, tool = tmp_path / "base", tmp_path / "tool"
    base.mkdir()
    tool.mkdir()
    (base / "run.json").write_text("{}")
    os.chmod(tmp_path, 0o700)
    assert swap_rights.check("nobody", base, tool)["refused"] is None
    subprocess.run(["chmod", "+a", "everyone allow write", str(base / "run.json")], check=True)
    assert swap_rights.has_acl(base / "run.json") and not swap_rights.has_acl(tool)
    assert swap_rights.check("nobody", base, tool)["refused"] == "run.json: an ACL the model does not read"
    assert swap_rights.has_acl(base / "run.json" / "x") is True  # ENOTDIR: not known, so refused, never "no ACL"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux POSIX ACLs")
def test_an_object_with_a_posix_acl_is_refused_not_read_by_mode(tmp_path):
    import shutil
    import subprocess
    if not shutil.which("setfacl"):
        pytest.skip("setfacl is not installed")
    base, tool = tmp_path / "base", tmp_path / "tool"
    base.mkdir()
    tool.mkdir()
    (base / "run.json").write_text("{}")
    os.chmod(tmp_path, 0o700)
    if subprocess.run(["setfacl", "-m", "u:nobody:rw", str(base / "run.json")], capture_output=True).returncode:
        pytest.skip("this filesystem takes no POSIX ACL")
    assert swap_rights.check("nobody", base, tool)["refused"] == "run.json: an ACL the model does not read"


# -- The probes under the second account's own token, the launch binding, the rehearsal (review of 0500fb8, 4a1465b) --


def _tool_copy(tmp_path, monkeypatch, extra=()):
    tool = tmp_path / "tool"
    tool.mkdir()
    script = tool / "swap_attacker.py"
    script.write_bytes(Path(attacker.__file__).read_bytes())
    for name in extra:
        (tool / name).write_text("x")
    if sys.platform == "win32":  # the launcher, naming the script and BASE (the callers' tmp_path / "base")
        (tool / attacker.LAUNCHER).write_text(f"@python -I -u {os.path.realpath(script)} {tmp_path / 'base'}\n")
    monkeypatch.setattr(attacker, "__file__", str(script))
    return tool, script


def test_the_launch_set_is_this_script_its_folder_and_nothing_else(tmp_path, monkeypatch):
    base = tmp_path / "base"
    base.mkdir()
    tool, script = _tool_copy(tmp_path, monkeypatch)
    facts, rows = attacker.launch_set(str(base))
    assert facts["tool"] == os.path.realpath(tool) and facts["script"] == "swap_attacker.py"
    assert facts["script_sha256"] == attacker._sha256(str(script))
    assert sorted((r["check"], r["object"]) for r in rows) == harness.expected_launch()
    python_linked = attacker._linked_component(sys.executable) is not None  # a venv's python is a link
    assert all(r["outcome"] == ("failed" if r["object"] == "path of python" and python_linked else "ok") for r in rows)
    (tool / "extra.py").write_text("x")  # an unexpected file
    (tool / "nested").mkdir()  # and a nested folder
    _, rows = attacker.launch_set(str(base))
    only = next(r for r in rows if r["check"] == "only the expected files")
    assert only["outcome"] == "failed" and "extra.py" in only["error"] and "nested" in only["error"]


@NEEDS_LINKS
def test_a_link_anywhere_on_the_path_is_found(tmp_path, monkeypatch):
    real = tmp_path / "real"
    (real / "deeper").mkdir(parents=True)
    (tmp_path / "via").symlink_to(real)
    assert attacker._linked_component(str(real / "deeper")) is None
    assert attacker._linked_component(str(tmp_path / "via" / "deeper")) == str(tmp_path / "via")
    base = tmp_path / "via" / "deeper"
    _tool_copy(tmp_path, monkeypatch)
    _, rows = attacker.launch_set(str(base))
    assert next(r for r in rows if r["object"] == "path of BASE")["outcome"] == "failed"


@POSIX_ONLY
def test_the_probes_answer_every_expected_right_and_refuse_where_this_account_holds_none(tmp_path, monkeypatch):
    tool, _ = _tool_copy(tmp_path, monkeypatch)
    base = tmp_path / "base"
    base.mkdir()
    (base / "run.json").write_text("{}")
    rows = attacker.probes(str(base), str(tool), ["swap_attacker.py"])
    assert sorted((r["check"], r["object"]) for r in rows) == harness.expected_probes(["swap_attacker.py"])
    assert {r["outcome"] for r in rows if r["object"] == "run.json"} >= {"GRANTED"}  # this account's own file
    if os.geteuid() != 0:
        for path, kind, rights in (("/usr/bin/true", "file", attacker.PROBE_FILE), ("/usr/bin", "folder",
                                    attacker.PROBE_FOLDER), ("/usr", "parent", attacker.PROBE_PARENT)):
            for name, right in rights:
                assert attacker._probe(path, kind, name, right)[0] == "refused", (path, name)
        assert attacker._probe(str(tmp_path / "gone"), "file", "write", 0x2)[0] == "inconclusive"
    assert (base / "run.json").read_text() == "{}"  # asked, never used


def test_the_real_run_needs_a_passing_rehearsal_of_its_own_commits(tmp_path, monkeypatch):
    import time as clock
    passed = {"platform": sys.platform, "commits": dict(NOW), "verdict": "PASS", "finished": clock.time()}
    bases = {n: tmp_path / n for n in ("none", "own", "both")}
    for base in bases.values():
        base.mkdir()
        if sys.platform == "win32":  # so that the run.json each run leaves is one the next accepts
            _protect(base)
    if sys.platform == "win32":  # no second account to grant to here; the access lists have their own tests
        monkeypatch.setattr(harness, "_grant", lambda *a, **k: None)
        monkeypatch.setattr(harness, "base_refused", lambda base: None)
    else:
        monkeypatch.setattr(harness, "WINDOWS", False)
    for base in bases.values():
        (base / harness.STEP0).write_text(json.dumps(passed))
    (bases["both"] / harness.REHEARSAL).write_text(json.dumps(passed))
    monkeypatch.setattr(harness, "base", lambda: bases["none"])
    with pytest.raises(pytest.fail.Exception, match="no rehearsal.json"):
        harness._make_run(NOW)
    monkeypatch.setattr(harness, "base", lambda: bases["own"])
    assert harness._make_run(NOW, rehearsal=False).name.startswith("run-")  # the rehearsal's own run needs none
    monkeypatch.setattr(harness, "base", lambda: bases["both"])
    assert harness._make_run(NOW).name.startswith("run-")
    (bases["both"] / harness.REHEARSAL).write_text(json.dumps(dict(passed, commits=dict(NOW, mcp="c" * 40))))
    with pytest.raises(pytest.fail.Exception, match="the rehearsal ran at mcp"):
        harness._make_run(NOW)


@pytest.mark.parametrize("seen, verdict", [([("change access", "run.json")], "PASS"), ([], "INCONCLUSIVE"),
                                           ([("change access", "run.json"), ("delete", "BASE")], "INCONCLUSIVE")])
def test_the_rehearsal_passes_only_when_exactly_the_planted_right_is_seen(tmp_path, monkeypatch, seen, verdict):
    run = tmp_path / "run-1"
    run.mkdir()
    (tmp_path / "run.json").write_text("{}")
    monkeypatch.setattr(harness, "BASE", str(tmp_path))
    monkeypatch.setattr(harness, "commits", lambda: dict(NOW))
    monkeypatch.setattr(harness, "_make_run", lambda now, rehearsal=True: run)
    monkeypatch.setattr(harness, "_accounts", lambda record: None)
    monkeypatch.setattr(harness, "plant_right", lambda path: [("change access", "run.json")])
    monkeypatch.setattr(harness, "WINDOWS", False)
    monkeypatch.setattr(harness, "TOOL", str(tmp_path))
    monkeypatch.setattr(harness, "expected_script_sha256", lambda: "s" * 64)

    def handshake(record, plant=None):  # a whole answer, as the attacker writes it, with `seen` granted
        plant()
        answer = _answer(tool=str(tmp_path))
        answer["probes"] = [dict(r, outcome="GRANTED") if (r["check"], r["object"]) in seen else r
                            for r in answer["probes"]]
        record["handshake"], record["handshake_nonce"] = answer, "n"
        record["handshake_verdict"] = "FAIL" if seen else "PASS"
        if seen:
            pytest.fail("NOT RUN")

    monkeypatch.setattr(harness, "_rights_and_handshake", handshake)
    if verdict == "PASS":
        harness.test_the_rehearsal()
    else:
        with pytest.raises(pytest.fail.Exception, match="rehearsal: INCONCLUSIVE"):
            harness.test_the_rehearsal()
    assert json.loads((tmp_path / harness.REHEARSAL).read_text())["verdict"] == verdict
    assert not (tmp_path / "run.json").exists()  # it carried the planted right: gone before any real run
    assert (run / "record.json").is_file()  # an attacker still waiting sees the harness ended


def test_owner_rights_count_as_trusted_only_where_the_parent_s_owner_is():
    me = "S-1-5-21-1-2-3-1001"
    assert harness.parent_refused(f"O:{me}G:SYD:PAI(A;;FA;;;OW)", me) is None
    assert harness.parent_refused("O:SYG:SYD:PAI(A;;FA;;;OW)", me) is None
    assert harness.parent_refused("O:S-1-5-21-9-9-9-1002G:SYD:PAI(A;;FA;;;OW)", me)  # the second account's parent


@pytest.mark.skipif(sys.platform != "win32", reason="NtOpenFile is Windows'")
def test_the_windows_probe_asks_exactly_one_right_with_no_synchronize(tmp_path):
    # x64's probe of 4a1465b: CreateFileW adds SYNCHRONIZE, so a deny of SYNCHRONIZE alone hid a granted WRITE_DAC.
    # NtOpenFile with the one right must see it.
    import subprocess
    from clouddiskexplorer_mcp import winfs
    me = winfs.user_sid()
    sync_denied, mine = tmp_path / "sync-denied", tmp_path / "mine"
    for f in (sync_denied, mine):
        f.write_text("x")
    subprocess.run(["icacls", str(sync_denied), "/deny", f"*{me}:(S)"], check=True, capture_output=True)
    assert attacker._nt_probe(str(sync_denied), 0x40000) == ("GRANTED", None)  # the owner's WRITE_DAC, seen
    assert attacker._nt_probe(str(mine), 0x2) == ("GRANTED", None)
    system_only = tmp_path / "system-only"
    system_only.write_text("x")
    subprocess.run(["icacls", str(system_only), "/inheritance:r", "/grant:r", "*S-1-5-18:(F)"], check=True,
                   capture_output=True)
    harness._drop_others(system_only, {"S-1-5-18"})
    assert attacker._nt_probe(str(system_only), 0x2) == ("refused", "0xc0000022")
    assert attacker._nt_probe(str(tmp_path / "gone"), 0x2)[0] == "inconclusive"
    # asked, never used (x64's self-tests of 96334ee: the owner cannot read a SYSTEM-only file back, so its size)
    assert mine.read_text() == "x" and os.stat(system_only).st_size == 1


@POSIX_ONLY
def test_each_posix_probe_rule_on_this_accounts_own_file(tmp_path, monkeypatch):
    mine = tmp_path / "mine"
    mine.write_text("x")
    for name in ("write", "append", "delete", "change access"):  # its own file, in its own folder
        assert attacker._posix_probe(str(mine), "file", name) == ("GRANTED", None), name
    if os.geteuid() != 0:
        assert attacker._posix_probe(str(mine), "file", "take ownership") == ("refused", None)
    monkeypatch.setattr(attacker.os, "geteuid", lambda: 0)
    assert attacker._posix_probe(str(mine), "file", "take ownership") == ("GRANTED", None)  # root may chown
    assert mine.read_text() == "x"


@NEEDS_LINKS
def test_the_diagnostics_refuse_a_tool_folder_holding_a_link(tmp_path):
    base, tool = tmp_path / "base", tmp_path / "tool"
    base.mkdir()
    tool.mkdir()
    (base / "run.json").write_text("{}")
    (tool / "swap_attacker.py").write_text("x")
    (tool / "run.cmd").symlink_to(tool / "swap_attacker.py")  # never skipped silently (review of 0500fb8)
    assert "not a regular file" in swap_rights.check("nobody", base, tool)["refused"]


def test_an_entry_gone_between_listing_and_lstat_is_named_not_a_crash(tmp_path, monkeypatch):
    base = tmp_path / "base"
    base.mkdir()
    tool, _ = _tool_copy(tmp_path, monkeypatch)
    real = os.listdir
    monkeypatch.setattr(attacker.os, "listdir", lambda p: real(p) + ["vanished"] if str(p) == str(os.path.realpath(tool))
                        else real(p))
    _, rows = attacker.launch_set(str(base))
    only = next(r for r in rows if r["check"] == "only the expected files")
    assert only["outcome"] == "failed" and only["error"] == "vanished"


def test_the_interpreter_that_runs_the_script_is_probed_too():
    roles = {role for role, *_ in attacker.interpreter_objects()}
    assert roles == {"python", "python's folder", "python's library", "python's folder's parent",
                     "python's library's parent"}
    python = next(path for role, path, *_ in attacker.interpreter_objects() if role == "python")
    assert python == os.path.realpath(sys.executable)
    expected = {o for _, o in harness.expected_probes(["swap_attacker.py"])}
    assert roles <= expected and ("no link on the path", "path of python") in harness.expected_launch()


def test_the_probes_never_open_anything_for_writing(tmp_path, monkeypatch):
    # 2026-12-05: the POSIX write probe opened its target O_WRONLY (writing nothing). Probing the interpreter as its
    # owner, the running python3.13 opened its own binary so, and macOS then killed every launch of it (SIGKILL, Code
    # Signature Invalid) for minutes. The probes ask by access(2) and handle opens only; os.open is recorded here,
    # never performed with a write flag, so even a mutant cannot open the interpreter.
    tool, _ = _tool_copy(tmp_path, monkeypatch)
    base = tmp_path / "base"
    base.mkdir()
    (base / "run.json").write_text("{}")
    writes = []
    real_open = os.open

    def recording_open(path, flags, *args, **kwargs):
        if flags & (os.O_WRONLY | os.O_RDWR):
            writes.append(str(path))
            raise PermissionError(13, "recorded, never performed")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(attacker.os, "open", recording_open)
    attacker.probes(str(base), str(tool), ["swap_attacker.py"])
    assert writes == []


@pytest.mark.parametrize("nt, authz, outcome", [
    (("refused", "0xc0000022"), ("refused", "5"), "refused"),
    (("GRANTED", None), ("refused", "5"), "GRANTED"),  # a grant by either fails the run
    (("refused", "0xc0000022"), ("GRANTED", None), "GRANTED"),
    (("refused", "0xc0000022"), ("inconclusive", "Error 87"), "inconclusive"),  # not computed: never refused
    (("inconclusive", "0xc0000043"), ("refused", "5"), "inconclusive"),  # the two disagreeing
    (("inconclusive", "x"), ("inconclusive", "y"), "inconclusive")])
def test_both_windows_methods_must_refuse_for_a_refusal(nt, authz, outcome):
    assert attacker.combine(nt, authz) == outcome


@pytest.mark.skipif(sys.platform != "win32", reason="Authz from the token is Windows'")
def test_authz_from_this_process_token_agrees_with_its_own_opens(tmp_path):
    import subprocess
    mine, system_only = tmp_path / "mine", tmp_path / "system-only"
    for f in (mine, system_only):
        f.write_text("x")
    subprocess.run(["icacls", str(system_only), "/inheritance:r", "/grant:r", "*S-1-5-18:(F)"], check=True,
                   capture_output=True)
    harness._drop_others(system_only, {"S-1-5-18"})
    assert attacker._authz_probe(str(mine), 0x2) == ("GRANTED", None)
    assert attacker._authz_probe(str(mine), 0x2)[0] == attacker._nt_probe(str(mine), 0x2)[0]
    # this account still owns it, so it keeps READ_CONTROL and WRITE_DAC; write data is refused by both
    assert attacker._authz_probe(str(system_only), 0x2) == ("refused", "5")
    assert attacker._nt_probe(str(system_only), 0x2)[0] == "refused"
    assert attacker._authz_probe(str(tmp_path / "gone"), 0x2)[0] == "inconclusive"  # never read as no right
    rows = attacker.probes(str(tmp_path), str(tmp_path), [])
    assert all({"nt", "authz"} <= set(r) for r in rows)
    assert all(r["outcome"] == attacker.combine(tuple(r["nt"]), tuple(r["authz"])) for r in rows)


def test_the_nt_name_has_one_backslash_each_side_of_the_question_marks():
    # The Codex lead's reviewer, 210cdcc: "\\\\??\\\\" gave six characters, an invalid NT name (0xc0000033).
    assert attacker._nt_name("C:\\x\\y") == "\\??\\C:\\x\\y"
    assert [ord(c) for c in attacker._nt_name("C:\\x")[:4]] == [92, 63, 63, 92]
    assert attacker._nt_name("\\\\srv\\share\\f") == "\\??\\UNC\\srv\\share\\f"
    assert attacker._nt_name("\\\\?\\C:\\long") == "\\??\\C:\\long"
    assert attacker._nt_name("\\\\.\\C:\\d") == "\\??\\C:\\d"


def test_only_the_running_interpreter_lets_authz_decide_a_sharing_violation():
    sharing, refused, granted = ("inconclusive", "0xc0000043"), ("refused", "5"), ("GRANTED", None)
    assert attacker.combine(sharing, refused, running_image=True) == "refused"
    assert attacker.combine(sharing, granted, running_image=True) == "GRANTED"
    assert attacker.combine(sharing, ("inconclusive", "x"), running_image=True) == "inconclusive"
    assert attacker.combine(sharing, refused) == "inconclusive"  # any other object: both must refuse
    assert attacker.combine(("inconclusive", "0xc0000033"), refused, running_image=True) == "inconclusive"


def _windows_answer(monkeypatch, tmp_path, row_change=None, role=("write", "run.json")):
    monkeypatch.setattr(harness, "WINDOWS", True)
    tool = str(tmp_path)
    answer = _answer(tool=tool)
    if row_change:
        answer["probes"] = [row_change(dict(r)) if (r["check"], r["object"]) == role else r for r in answer["probes"]]
    return harness.handshake_verdict(answer, "n", "s" * 64, tool)


def test_a_windows_answer_whose_rows_are_as_the_attacker_writes_them_passes(monkeypatch, tmp_path):
    assert _windows_answer(monkeypatch, tmp_path) == ("PASS", None)


@pytest.mark.parametrize("change, verdict, why", [
    (lambda r: dict(r, nt=["GRANTED", None]), "FAIL", "GRANTED"),  # a claimed refusal one method granted
    (lambda r: dict(r, authz=["GRANTED", None]), "FAIL", "GRANTED"),
    (lambda r: dict(r, authz=["inconclusive", "Error 87, mask 0x0"]), "INCONCLUSIVE", "what both methods give"),
    (lambda r: dict(r, nt=["inconclusive", "0xc0000043"], error="0xc0000043"), "INCONCLUSIVE", "what both methods"),
    (lambda r: {k: v for k, v in r.items() if k != "authz"}, "INCONCLUSIVE", "nt and authz both"),
    (lambda r: dict(r, extra=1), "INCONCLUSIVE", "nt and authz both"),
    (lambda r: dict(r, mask="0x100002"), "INCONCLUSIVE", "its mask"),  # SYNCHRONIZE added
    (lambda r: dict(r, nt=["refused", "0xc0000043"]), "INCONCLUSIVE", "does not fit"),
    (lambda r: dict(r, authz=["refused", None]), "INCONCLUSIVE", "does not fit"),
    (lambda r: dict(r, nt=["refused"]), "INCONCLUSIVE", "[outcome, code]"),
    (lambda r: dict(r, nt=["denied", "0xc0000022"]), "INCONCLUSIVE", "not known"),
    (lambda r: dict(r, error=None), "INCONCLUSIVE", "NtOpenFile's code"),
])
def test_a_windows_row_is_checked_field_by_field(monkeypatch, tmp_path, change, verdict, why):
    # The Codex lead's review of 210cdcc: the answer's owner proves the account, not which process wrote each field.
    got = _windows_answer(monkeypatch, tmp_path, change)
    assert got[0] == verdict and why in got[1]


def test_the_running_interpreters_sharing_violation_is_decided_by_authz_in_the_harness_too(monkeypatch, tmp_path):
    sharing = lambda r: dict(r, nt=["inconclusive", "0xc0000043"], error="0xc0000043")  # noqa: E731
    assert _windows_answer(monkeypatch, tmp_path, sharing, ("write", "python")) == ("PASS", None)
    assert _windows_answer(monkeypatch, tmp_path, sharing, ("write", "run.json"))[0] == "INCONCLUSIVE"


def test_a_duplicate_or_missing_windows_row_is_not_exactly_the_expected_ones(monkeypatch, tmp_path):
    monkeypatch.setattr(harness, "WINDOWS", True)
    tool = str(tmp_path)
    ok = _answer(tool=tool)
    for probes in (ok["probes"] + ok["probes"][:1], ok["probes"][1:], ok["probes"] + ["junk"]):
        assert harness.handshake_verdict(dict(ok, probes=probes), "n", "s" * 64, tool)[1] == \
            "the probe rows are not exactly the expected ones"


def test_a_posix_row_is_checked_too(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "WINDOWS", False)  # on every host (x64's self-tests of 96334ee)
    tool = str(tmp_path)
    ok = _answer(tool=tool)
    bad = [dict(r, nt=["refused", "x"]) if r is ok["probes"][0] else r for r in ok["probes"]]
    assert "POSIX row" in harness.handshake_verdict(dict(ok, probes=bad), "n", "s" * 64, tool)[1]
    odd = [dict(r, outcome="maybe") if r is ok["probes"][0] else r for r in ok["probes"]]
    assert "not well formed" in harness.handshake_verdict(dict(ok, probes=odd), "n", "s" * 64, tool)[1]
    coded = [dict(r, error=5) if r is ok["probes"][0] else r for r in ok["probes"]]
    assert "not well formed" in harness.handshake_verdict(dict(ok, probes=coded), "n", "s" * 64, tool)[1]


def test_a_run_json_left_writable_stops_a_real_run(tmp_path):
    # The Codex lead's review of 210cdcc: a killed rehearsal can leave its planted right on BASE/run.json.
    run_json = tmp_path / "run.json"
    assert harness.run_json_refused(run_json) is None  # none there
    run_json.write_text("{}")
    os.chmod(run_json, 0o644)
    if sys.platform != "win32":
        assert harness.run_json_refused(run_json) is None
        for mode in (0o666, 0o646, 0o664):
            os.chmod(run_json, mode)
            assert harness.run_json_refused(run_json) == "others can write it"
        run_json.unlink()
        (tmp_path / "elsewhere").write_text("{}")
        os.chmod(tmp_path / "elsewhere", 0o644)
        run_json.symlink_to(tmp_path / "elsewhere")
        assert harness.run_json_refused(run_json) == "it is not a regular file"


@pytest.mark.parametrize("sddl, refused", [
    ("O:S-1-5-21-1G:S-1-5-21-1D:(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;S-1-5-21-1)(A;;FR;;;S-1-5-21-2)", False),
    ("O:S-1-5-21-1G:S-1-5-21-1D:(A;;FA;;;SY)(A;;0x120089;;;S-1-5-21-2)", False),
    ("O:S-1-5-21-1G:S-1-5-21-1D:(A;;FA;;;SY)(A;;WD;;;S-1-5-21-2)", True),  # the rehearsal's plant
    ("O:S-1-5-21-1G:S-1-5-21-1D:(A;;FA;;;SY)(A;;0x120089;;;S-1-5-21-2)(A;;0x40000;;;S-1-5-21-2)", True),
    ("O:S-1-5-21-1G:S-1-5-21-1D:(A;;FA;;;SY)(A;;FW;;;WD)", True),
    ("O:S-1-5-21-1G:S-1-5-21-1D:(A;;FA;;;SY)(D;;FA;;;S-1-5-21-2)", False),  # a deny
    ("O:S-1-5-21-1G:S-1-5-21-1D:(A;;ZZ;;;S-1-5-21-2)", True),  # not understood
    (None, True)])
def test_on_windows_run_json_may_grant_others_read_only(monkeypatch, tmp_path, sddl, refused):
    monkeypatch.setattr(harness, "WINDOWS", True)
    monkeypatch.setattr(harness, "_sddl_and_owner", lambda path: (sddl, None))
    monkeypatch.setattr(harness, "_account_sid", lambda name: "S-1-5-21-1")
    monkeypatch.setenv("USERNAME", "me")
    run_json = tmp_path / "run.json"
    run_json.write_text("{}")
    assert (harness.run_json_refused(run_json) is not None) is refused


@WINDOWS_ONLY
def test_nt_open_grants_read_control_on_a_file_this_account_owns(tmp_path):
    # A positive control: a malformed NT name (210cdcc's six-character prefix) can never pass the self-tests again.
    mine = tmp_path / "mine"
    mine.write_text("x")
    assert attacker._nt_probe(str(mine), 0x20000) == ("GRANTED", None)
    assert attacker._nt_probe(str(tmp_path / "gone"), 0x20000)[1] == "0xc0000034"  # not found, never invalid-name


def test_a_real_run_does_not_start_from_a_run_json_left_writable(monkeypatch, tmp_path):
    monkeypatch.setattr(harness, "WINDOWS", False)
    monkeypatch.setattr(harness, "base", lambda: tmp_path)
    monkeypatch.setattr(harness, "step0_refused", lambda *a, **k: pytest.fail("reached step 0's check"))
    (tmp_path / "run.json").write_text("{}")
    os.chmod(tmp_path / "run.json", 0o666)
    with pytest.raises(pytest.fail.Exception, match="left from an earlier run"):
        harness._make_run({})
    assert [p.name for p in tmp_path.iterdir()] == ["run.json"]  # no run folder made


def test_the_sharing_rule_covers_only_the_interpreters_write_and_append():
    # The Codex lead's review of dbb4594: never DELETE (granted through the folder's delete-a-child, which Authz on the
    # file cannot see), never another object or right; and only a conclusive Authz refusal makes the row refused.
    assert attacker.running_image("python", "write") and attacker.running_image("python", "append")
    for role, check in (("python", "delete"), ("python", "change access"), ("python", "take ownership"),
                        ("python's folder", "delete a child"), ("run.json", "write")):
        assert not attacker.running_image(role, check), (role, check)
    sharing = ("inconclusive", "0xc0000043")
    assert attacker.combine(sharing, ("refused", "5"), running_image=True) == "refused"
    assert attacker.combine(sharing, ("inconclusive", "x"), running_image=True) == "inconclusive"


def test_a_sharing_violation_on_the_interpreters_delete_is_not_a_refusal(monkeypatch, tmp_path):
    sharing = lambda r: dict(r, nt=["inconclusive", "0xc0000043"], error="0xc0000043")  # noqa: E731
    got = _windows_answer(monkeypatch, tmp_path, sharing, ("delete", "python"))
    assert got[0] == "INCONCLUSIVE" and "what both methods give" in got[1]
    assert _windows_answer(monkeypatch, tmp_path, sharing, ("append", "python")) == ("PASS", None)


def test_every_protected_folder_is_probed_for_delete_a_child():
    rows = set(harness.expected_probes(["swap_attacker.py"]))
    for folder in ("BASE", "tool folder", "python's folder", "python's library"):
        assert ("delete a child", folder) in rows, folder
    assert dict(attacker.PROBE_FOLDER)["delete a child"] == 0x40  # FILE_DELETE_CHILD


@WINDOWS_ONLY
def test_delete_through_the_folders_delete_a_child_is_granted(tmp_path):
    # A file whose own list grants this account nothing but whose folder grants it delete-a-child (x64's diagnostic):
    # NtOpenFile opens it for DELETE, Authz on the file's own descriptor refuses, and the row is GRANTED.
    import subprocess
    target = tmp_path / "target"
    target.write_text("x")
    subprocess.run(["icacls", str(target), "/inheritance:r", "/grant:r", "*S-1-5-18:(F)"], check=True,
                   capture_output=True)
    harness._drop_others(target, {"S-1-5-18"})
    try:
        nt, authz = attacker._nt_probe(str(target), 0x10000), attacker._authz_probe(str(target), 0x10000)
        assert nt == ("GRANTED", None) and authz == ("refused", "5")
        assert attacker.combine(nt, authz) == "GRANTED"
        assert attacker._nt_probe(str(tmp_path), 0x40) == ("GRANTED", None)  # the folder's own row says so too
    finally:
        subprocess.run(["icacls", str(target), "/reset"], capture_output=True)


def test_the_attackers_rows_apply_the_sharing_rule_to_write_and_append_only(monkeypatch, tmp_path):
    # As the attacker writes them on Windows: a sharing violation on every python row, Authz refusing every right.
    monkeypatch.setattr(attacker, "WINDOWS", True)
    monkeypatch.setattr(attacker, "_probe", lambda path, kind, name, right: ("inconclusive", "0xc0000043"))
    monkeypatch.setattr(attacker, "_authz_probe", lambda path, right: ("refused", "5"))
    rows = {(r["check"], r["object"]): r["outcome"] for r in attacker.probes(str(tmp_path), str(tmp_path), [])}
    assert rows[("write", "python")] == rows[("append", "python")] == "refused"
    assert rows[("delete", "python")] == "inconclusive" and rows[("delete a child", "python's folder")] == "inconclusive"
    assert rows[("write", "run.json")] == "inconclusive"


def test_the_windows_plant_keeps_the_second_accounts_read(monkeypatch, tmp_path):
    # x64's rehearsal at b168499: /grant:r with (WDAC) alone replaced the (R) _make_run gave, so the attacker could not
    # read run.json and never answered. The plant must grant read and WRITE_DAC in one entry.
    granted = []
    monkeypatch.setattr(harness, "WINDOWS", True)
    monkeypatch.setattr(harness, "ACCOUNT", "cdexptest")
    monkeypatch.setattr(harness, "_grant", lambda path, grants, protect, replace: granted.append(
        (grants, protect, replace)))
    assert harness.plant_right(tmp_path / "run.json") == [("change access", "run.json")]
    assert granted == [(["cdexptest:(R,WDAC)"], False, False)]  # added, never replacing the account's entry


@WINDOWS_ONLY
def test_the_windows_plant_leaves_read_and_adds_write_dac(monkeypatch, tmp_path):
    # The real icacls, this account standing in for the second: after _make_run's (R) and the plant, its explicit
    # entry holds FILE_GENERIC_READ and WRITE_DAC, and no write.
    import os as _os
    run_json = tmp_path / "run.json"
    run_json.write_text("{}")
    monkeypatch.setattr(harness, "ACCOUNT", _os.environ["USERNAME"])
    # Protected first, SYSTEM only: this account's read then comes from its explicit entry alone (an owner holds
    # READ_CONTROL and WRITE_DAC implicitly, never FILE_READ_DATA).
    harness._grant(run_json, ["*S-1-5-18:(F)"], protect=True, replace=True)
    harness._grant(run_json, [f"{_os.environ['USERNAME']}:(R)"], protect=False, replace=True)
    harness.plant_right(run_json)
    me_sid = harness._account_sid(_os.environ["USERNAME"])
    ctx = swap_rights.Context(me_sid)
    try:  # the Authz model the harness keeps, for this account: read still granted after the plant
        assert ctx.granted(run_json) & 0x1
    finally:
        ctx.close()
    sddl, _ = harness._sddl_and_owner(run_json)
    me = harness._account_sid(_os.environ["USERNAME"])
    masks = [harness._sddl_mask(ace.split(";")[2]) for ace in harness.re.findall(r"\(([^)]*)\)", sddl)
             if ace.split(";")[5] == me and "ID" not in ace.split(";")[1] and ace.startswith("A;")]
    assert len(masks) == 1 and masks[0] & 0x120089 == 0x120089 and masks[0] & 0x40000 and not masks[0] & 0x2


@WINDOWS_ONLY
def test_grant_replace_is_icacls_grant_r_and_drops_what_it_does_not_name(tmp_path):
    # The trap itself, with the real icacls: replace=True with (WDAC) leaves no read in the account's entry;
    # replace=False keeps it.
    import os as _os
    me = harness._account_sid(_os.environ["USERNAME"])

    def explicit(path):
        sddl, _ = harness._sddl_and_owner(path)
        return [harness._sddl_mask(ace.split(";")[2]) for ace in harness.re.findall(r"\(([^)]*)\)", sddl)
                if ace.startswith("A;") and "ID" not in ace.split(";")[1] and ace.split(";")[5] == me]

    for replace, keeps_read in ((True, False), (False, True)):
        f = tmp_path / f"replace-{replace}"
        f.write_text("x")
        harness._grant(f, [f"{_os.environ['USERNAME']}:(R)"], protect=False, replace=True)
        harness._grant(f, [f"{_os.environ['USERNAME']}:(WDAC)"], protect=False, replace=replace)
        mask = 0
        for m in explicit(f):
            mask |= m
        assert bool(mask & 0x1) is keeps_read and mask & 0x40000, (replace, hex(mask))


def test_every_grant_says_whether_it_replaces():
    # Each call site states replace (the Codex lead's request): a call without it fails at once.
    import inspect
    assert inspect.signature(harness._grant).parameters["replace"].kind is inspect.Parameter.KEYWORD_ONLY
    assert inspect.signature(harness._grant).parameters["replace"].default is inspect.Parameter.empty


def test_the_rehearsals_shared_result_names_no_local_path(tmp_path):
    record = {"run": str(tmp_path / "run-1"), "platform": "win32", "rehearsal": True,
              "commits": {"mcp": "a" * 40, "cdexp": "b" * 40, "mcp_dirty": False, "cdexp_src": "C:\\Users\\AGB\\cdx64-b"},
              "handshake_verdict": "FAIL", "handshake_refused": "change access GRANTED on run.json",
              "handshake": {"rows": [{"check": "list", "object": "RUN", "outcome": "ok", "error": None}],
                            "probes": [{"check": "change access", "object": "run.json", "mask": "0x40000",
                                        "outcome": "GRANTED", "error": None, "nt": ["GRANTED", None],
                                        "authz": ["GRANTED", None], "path": "C:\\x"}]}}
    result = {"verdict": "PASS", "planted": [["change access", "run.json"]], "granted": [["change access", "run.json"]],
              "commits": record["commits"], "why": "x"}
    out = harness.rehearsal_matrix(record, result)
    text = json.dumps(out)
    assert "cdx64-b" not in text and "cdexp_src" not in text and "C:\\\\x" not in text and str(tmp_path) not in text
    assert out["scrubbed"] is True and out["rehearsal"]["verdict"] == "PASS" and out["handshake_verdict"] == "FAIL"
    assert out["probes"] == [{"check": "change access", "object": "run.json", "mask": "0x40000", "outcome": "GRANTED",
                              "error": None, "nt": ["GRANTED", None], "authz": ["GRANTED", None]}]
    assert out["commits"] == {"mcp": "a" * 40, "cdexp": "b" * 40, "mcp_dirty": False}



# -- The Codex lead's review of 0ae55ad: the rehearsal's own verdict, and a FAIL only after every check -----------------
PLANTED = [("change access", "run.json")]


def _rehearsal(answer, tmp_path, planted=PLANTED):
    return harness.rehearsal_verdict(answer, "n", "s" * 64, str(tmp_path), planted)


def _planted_answer(tmp_path, **changes):
    answer = _answer(tool=str(tmp_path), **changes)
    answer["probes"] = [dict(r, outcome="GRANTED") if (r["check"], r["object"]) in PLANTED else r
                        for r in answer["probes"]]
    return answer


def test_the_rehearsal_passes_a_whole_answer_with_exactly_the_planted_grant(monkeypatch, tmp_path):
    monkeypatch.setattr(harness, "WINDOWS", False)
    assert _rehearsal(_planted_answer(tmp_path), tmp_path) == ("PASS", None)


@pytest.mark.parametrize("change, why", [
    (lambda a: dict(a, probes=[r for r in a["probes"] if (r["check"], r["object"]) in PLANTED]), "not exactly"),
    (lambda a: {k: v for k, v in a.items() if k not in ("launch", "launch_rows")}, "not in SWAP_TOOL"),
    (lambda a: dict(a, launch_rows=[]), "launch rows"),
    (lambda a: dict(a, nonce="x"), "nonce"),
    (lambda a: dict(a, rows=[]), "handshake's checks"),
    (lambda a: dict(a, probes=[dict(r, outcome="GRANTED") if (r["check"], r["object"]) == ("delete", "BASE") else r
                               for r in a["probes"]]), "expected exactly"),
    (lambda a: dict(a, probes=[dict(r, outcome="refused") if (r["check"], r["object"]) in PLANTED else r
                               for r in a["probes"]]), "expected exactly"),
    (lambda a: dict(a, probes=[dict(r, outcome="inconclusive") if (r["check"], r["object"]) == ("delete", "BASE")
                               else r for r in a["probes"]]), "not refused"),
    (lambda a: {"refused": "owned by uid 1"}, harness.ANSWER_REFUSED),
])
def test_the_rehearsal_is_inconclusive_for_anything_else(monkeypatch, tmp_path, change, why):
    monkeypatch.setattr(harness, "WINDOWS", False)
    verdict, reason = _rehearsal(change(_planted_answer(tmp_path)), tmp_path)
    assert verdict == "INCONCLUSIVE" and why in reason


def test_the_rehearsal_needs_a_planted_row(monkeypatch, tmp_path):
    monkeypatch.setattr(harness, "WINDOWS", False)
    assert _rehearsal(_answer(tool=str(tmp_path)), tmp_path, planted=[])[0] == "INCONCLUSIVE"


def test_on_windows_the_planted_row_must_be_granted_by_its_methods_too(monkeypatch, tmp_path):
    monkeypatch.setattr(harness, "WINDOWS", True)
    answer = _answer(tool=str(tmp_path))
    answer["probes"] = [dict(r, outcome="GRANTED", error=None, nt=["GRANTED", None], authz=["GRANTED", None])
                        if (r["check"], r["object"]) in PLANTED else r for r in answer["probes"]]
    assert _rehearsal(answer, tmp_path) == ("PASS", None)
    claimed = [dict(r, outcome="GRANTED") if (r["check"], r["object"]) in PLANTED else r
               for r in _answer(tool=str(tmp_path))["probes"]]  # outcome GRANTED, both methods refused
    assert _rehearsal(dict(answer, probes=claimed), tmp_path)[0] == "INCONCLUSIVE"


def test_a_grant_is_fail_but_the_rest_is_still_checked(monkeypatch, tmp_path):
    monkeypatch.setattr(harness, "WINDOWS", False)
    planted_only = _planted_answer(tmp_path)
    planted_only["probes"] = [r for r in planted_only["probes"] if (r["check"], r["object"]) in PLANTED]
    verdict, why = harness.handshake_verdict(planted_only, "n", "s" * 64, str(tmp_path))
    assert verdict == "FAIL" and "change access GRANTED on run.json" in why and "not whole" in why
    verdict, why = harness.handshake_verdict(_planted_answer(tmp_path), "n", "s" * 64, str(tmp_path))
    assert verdict == "FAIL" and "not whole" not in why


def test_the_rehearsal_matrix_keeps_codes_only(tmp_path):
    record = {"run": str(tmp_path / "run-1"), "commits": dict(NOW),
              "handshake_refused": "x: C:\\Users\\AGB\\thing failed",
              "handshake": {"rows": [{"check": "list", "object": "RUN", "outcome": "failed",
                                      "error": "C:\\Users\\AGB\\RUN not found"}],
                            "probes": [{"check": "write", "object": "run.json", "mask": "0x2", "outcome": "inconclusive",
                                        "error": "0xc0000043", "nt": ["inconclusive", "0xc0000043"],
                                        "authz": ["inconclusive", "its descriptor cannot be read (C:\\x)"]},
                                       {"check": "write", "object": "BASE", "mask": None, "outcome": "inconclusive",
                                        "error": "/Users/someone/x"}]}}
    out = harness.rehearsal_matrix(record, {"verdict": "INCONCLUSIVE"})
    text = json.dumps(out)
    assert "AGB" not in text and "someone" not in text and "C:\\\\x" not in text
    assert out["probes"][0]["error"] == "0xc0000043" and out["probes"][0]["nt"] == ["inconclusive", "0xc0000043"]
    assert out["probes"][0]["authz"] == ["inconclusive", harness.CODE_LEFT_OUT]
    assert out["probes"][1]["error"] == harness.CODE_LEFT_OUT and out["probes"][1]["nt"] is None
    assert out["handshake"]["rows"][0]["error"] == harness.CODE_LEFT_OUT
    for code in (None, "5", "0xc0000022", "EACCES"):
        assert harness._code_only(code) == code


def test_a_launch_row_that_is_not_an_object_is_inconclusive_not_a_crash(monkeypatch, tmp_path):
    monkeypatch.setattr(harness, "WINDOWS", False)
    answer = _planted_answer(tmp_path)
    answer["launch_rows"] = answer["launch_rows"] + ["junk"]
    assert _rehearsal(answer, tmp_path) == ("INCONCLUSIVE", "the launch rows are not exactly the expected checks")


# -- after x64's two-pause run at de69c63: the matrix carries the probes; the announcement is removed ------------------
def test_the_real_runs_matrix_carries_the_handshakes_probes_codes_only(tmp_path):
    record = {"run": str(tmp_path / "run-1"), "commits": dict(NOW), "handshake_verdict": "PASS",
              "handshake": {"rows": [{"check": "list", "object": "RUN", "outcome": "ok", "error": "C:\\\\x not here"}],
                            "probes": [{"check": "write", "object": "run.json", "mask": "0x2", "outcome": "refused",
                                        "error": "0xc0000022", "nt": ["refused", "0xc0000022"],
                                        "authz": ["refused", "5"], "path": "C:\\\\Users\\\\AGB"}]}}
    out = harness.matrix(record)
    assert out["handshake"]["verdict"] == "PASS"
    assert out["handshake"]["probes"] == [{"check": "write", "object": "run.json", "mask": "0x2", "outcome": "refused",
                                           "error": "0xc0000022", "nt": ["refused", "0xc0000022"],
                                           "authz": ["refused", "5"]}]
    assert out["handshake"]["rows"][0]["error"] == harness.CODE_LEFT_OUT and "AGB" not in json.dumps(out)
    assert harness.matrix({"run": str(tmp_path / "r")})["handshake"]["probes"] is None  # no answer: none, said so


@pytest.mark.parametrize("content, kept", [({"run": "run-1"}, False), ({"run": "run-2"}, True), ("not json", True),
                                           (["run-1"], True)])
def test_a_real_run_removes_only_its_own_announcement(monkeypatch, tmp_path, content, kept):
    monkeypatch.setattr(harness, "BASE", str(tmp_path))
    announced = tmp_path / "run.json"
    announced.write_text(content if isinstance(content, str) else json.dumps(content))
    harness._remove_announcement(tmp_path / "run-1")
    assert announced.exists() is kept


@NEEDS_LINKS
def test_an_announcement_that_is_a_link_is_left_alone(monkeypatch, tmp_path):
    monkeypatch.setattr(harness, "BASE", str(tmp_path))
    target = tmp_path / "elsewhere.json"
    target.write_text(json.dumps({"run": "run-1"}))
    (tmp_path / "run.json").symlink_to(target)
    harness._remove_announcement(tmp_path / "run-1")
    assert (tmp_path / "run.json").is_symlink() and target.exists()


def test_the_real_run_removes_its_announcement_whatever_happens():
    # The real run needs the second account, so its body is read: the removal is in its finally, after the record.
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(harness.test_the_paused_swap).lstrip())
    finals = [n for t in ast.walk(tree) if isinstance(t, ast.Try) for n in t.finalbody]
    calls = [c.func.id for n in finals for c in ast.walk(n) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)]
    assert "_remove_announcement" in calls


def test_a_dacls_sids_are_read_with_aliases_spelled_out():
    # x64's Azure VM: /inheritance:r left OW, SY and BA as explicit entries; _drop_others removes all but those kept
    sddl = "O:S-1-5-21-1-2-3-1001G:SYD:PAI(A;;FA;;;OW)(A;;FA;;;SY)(A;;FA;;;BA)(D;;WD;;;S-1-5-21-1-2-3-1002)S:AI"
    assert harness._dacl_sids(sddl) == {"S-1-3-4", "S-1-5-18", "S-1-5-32-544", "S-1-5-21-1-2-3-1002"}
    assert harness._dacl_sids("D:P(A;OICI;FA;;;S-1-5-21-1-2-3-1001)") == {"S-1-5-21-1-2-3-1001"}
    assert harness._dacl_sids("O:BAG:SY") == set()
    # a conditional or object entry is counted too, so _drop_others' check fails closed on one it cannot remove
    assert harness._dacl_sids('D:P(XA;;FA;;;S-1-5-21-1-2-3-1003;(WIN://SYSAPPID Contains "x"))') == {
        "S-1-5-21-1-2-3-1003"}
    assert harness._dacl_sids("D:P(OA;;FA;guid;;S-1-5-21-1-2-3-1004)(XD;;FA;;;WD;(x))") == {
        "S-1-5-21-1-2-3-1004", "S-1-1-0"}


async def test_the_two_pauses_are_still_where_this_servers_export_passes(call, indexed_ntfs, monkeypatch, tmp_path):
    """The harness pauses a real export at two of the server's own functions, and reads both logs afterwards. No whole
    suite runs it (it needs a second account), so a change to the export path could leave it pausing nowhere until the
    owner stands ready. This is that export, with nobody attacking and each pause only noted."""
    root = tmp_path.resolve() / "root"
    root.mkdir(mode=0o700)
    parent = root / "case"
    parent.mkdir(mode=0o700)
    monkeypatch.setenv(harness.export.ROOT_ENV, str(root))
    log = root / harness.export.PRIVATE / harness.export.LOG_NAME
    await harness._done(call, await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                                         purpose="swap test: first", folder="case/first", wait_seconds=60))
    paused = {}

    def note(n, targets, record):
        assert n not in paused  # each pause comes once
        assert all(t.exists() for t in targets)
        paused[n] = [t.relative_to(root).as_posix() for t in targets], log.read_bytes()

    monkeypatch.setattr(harness, "_pause", note)
    record: dict = {}
    await harness._paused_export(call, indexed_ntfs, monkeypatch, root, parent, log, record)
    private, name = harness.export.PRIVATE, f"{harness.export.PRIVATE}/{harness.export.LOG_NAME}"
    assert paused[1][0] == [".", "case", "case/paused", private, name]
    assert paused[2][0] == [".", private, name]
    before = log.read_bytes()
    assert before.startswith(paused[2][1]) and len(before) > len(paused[2][1])  # pause 2 is before the log is written
    assert paused[1][1] == paused[2][1]  # and nothing was written to it between the two
    assert record["root_log_tail"] == record["folder_log"] and record["sha256"]
