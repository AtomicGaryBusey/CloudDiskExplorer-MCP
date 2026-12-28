"""What Windows was set to audit, beside its Security log (cdexp 22f83642, evtx-audit-policy): grouped by setting, on the first page."""

from __future__ import annotations

import subprocess
import tarfile

import pytest
from conftest import CDEXP, CDEXP_PYTHON, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv

BASE = {"log": "/w/SecEvent.Evt", "artifact": "/w/SECURITY", "key": "Policy\\PolAdtEv", "written": "2004-08-19T16:59:09Z", "enabled": True, "error": None}


def _set(category, subcategory, setting="no auditing"):
    return {"category": category, "subcategory": subcategory, "setting": setting}


def test_the_names_are_given_by_setting():
    policy = {**BASE, "settings": [_set("System", "IPsec Driver"), _set("Logon/Logoff", "Logon", "success"), _set("Object Access", "SAM"),
                                   _set("Object Access", "number 15", "success"), _set("Account Logon", None, "failure")]}
    out, extra = srv._audit_policy("evtx", {"rows": 0, "audit_policy": [policy]}, 0)
    assert out == {"rows": 0, "audit_policy": [{**BASE, "by_setting": {
        "no auditing": ["IPsec Driver", "SAM"], "success": ["Logon", "Object Access: number 15"], "failure": ["Account Logon"]}}]}
    assert extra == {"audit_policy_note": srv.AUDIT_POLICY_NOTE} and "settings" in policy  # cdexp's own answer is not changed


def test_a_long_list_is_cut_with_its_count(monkeypatch):
    monkeypatch.setattr(srv, "AUDIT_NAMES_SHOWN", 2)
    got = srv._audit_policy_grouped({"settings": [_set("c", str(n)) for n in range(5)] + [_set("c", str(n), "success") for n in range(3)]})
    assert got == {"by_setting": {"no auditing": ["0", "1"], "success": ["0", "1"]}, "names_left_out": 4}


@pytest.mark.parametrize("policy", [None, "x", {"error": "e"}, {"settings": None}, {"settings": [None]}, {"settings": 7}, {"settings": ["x"]}, {"settings": [_set(None, "x")]},
                                    {"settings": [_set("c", 7)]}, {"settings": [_set("c", "s", None)]}])
def test_another_form_is_given_as_it_is(policy):
    assert srv._audit_policy_grouped(policy) == policy


@pytest.mark.parametrize("analysis, summary, offset, left", [
    ("evtx", {"audit_policy": [BASE], "lines": 1}, 5, {"lines": 1}), ("evtx", {"audit_policy": []}, 0, {"audit_policy": []}),
    ("evtx", {"audit_policy": "x"}, 0, {"audit_policy": "x"}), ("evtx", None, 0, None),
    ("logins", {"audit_policy": [{"settings": []}]}, 0, {"audit_policy": [{"settings": []}]})])
def test_nothing_is_said_elsewhere(analysis, summary, offset, left):
    assert srv._audit_policy(analysis, summary, offset) == (left, {})


MAKE = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[2])
import test_auditpolicy as t
config = Path(sys.argv[1])
(config / "SecEvent.Evt").write_bytes(t._log())
(config / "SysEvent.Evt").write_bytes(t._log(3))
(config / "SECURITY").write_bytes(t._hive(getattr(t, sys.argv[3])))
"""


@pytest.mark.parametrize("value, enabled, said", [("XP", False, "was set to audit nothing"), ("TEN", True, "Special Logon (success)")])
async def test_an_empty_security_log_with_a_real_cdexp(call, cdexp_env, tmp_path, value, enabled, said):
    if "evtx-audit-policy" not in (await srv._features() or []):
        pytest.skip("this cdexp has no evtx-audit-policy")
    config = tmp_path / "tree" / "Windows" / "System32" / "config"
    config.mkdir(parents=True)
    subprocess.run([str(CDEXP_PYTHON), "-I", "-c", MAKE, str(config), str(CDEXP_SRC / "tests"), value], check=True, capture_output=True)
    with tarfile.open(tmp_path / f"{value}.tar", "w") as tar:
        tar.add(tmp_path / "tree" / "Windows", arcname="Windows")
    disk = f"audit-{value.lower()}"
    subprocess.run([str(CDEXP), "add", disk, str(tmp_path / f"{value}.tar")], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk=disk, volume="0", wait_seconds=60)
    ran = await call("cdexp_run_analysis", disk=disk, volume="0", kind="evtx", options={}, wait_seconds=60)
    page = await call("cdexp_job_results", job_id=ran["job"]["id"], limit=1)
    (policy,), (note,) = page["summary"]["audit_policy"], [n for n in page["summary"]["notes"] if "to audit" in n]
    names = [name for names in policy["by_setting"].values() for name in names]
    assert policy["enabled"] is enabled and len(names) == (59 if enabled else 9) and said in note and policy["log"].endswith("SecEvent.Evt")
    assert ("Logon" in policy["by_setting"]["success and failure"]) if enabled else (set(policy["by_setting"]) == {"no auditing"})
    assert page["audit_policy_note"] == srv.AUDIT_POLICY_NOTE and said in str(ran["job"])
    later = await call("cdexp_job_results", job_id=ran["job"]["id"], offset=1)
    assert "audit_policy" not in later["summary"] and "audit_policy_note" not in later
    assert '"subcategory"' not in str(await call("cdexp_job_status", job_id=ran["job"]["id"])).replace("'", '"')
