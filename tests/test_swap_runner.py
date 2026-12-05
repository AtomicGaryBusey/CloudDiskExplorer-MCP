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
    assert out["commits"] == record["commits"] and len(out["rows"]) == 1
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
