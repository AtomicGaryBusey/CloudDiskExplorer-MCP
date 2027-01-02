"""accounts' account_logs (cdexp 60f660bc, feature linux-account-logs): accounts and groups that only the logs still name."""

from __future__ import annotations

import io
import json
import subprocess
import tarfile

import pytest
from conftest import CDEXP

import clouddiskexplorer_mcp.server as srv


async def _disk(call, cdexp_env, tmp_path, name, gone, lines):
    log = "".join(f"2026-11-{1 + n % 28:02}T10:{n % 60:02}:{k:02}+00:00 host useradd[{n + 1}]: new user: name=gone{n}, UID={2000 + n}, GID={2000 + n}, "
                  f"home=/home/gone{n}, shell=/bin/bash, from=/dev/pts/0\n" for n in range(gone) for k in range(lines))
    files = {"etc/passwd": "root:x:0:0:root:/root:/bin/bash\nann:x:1000:1000::/home/ann:/bin/bash\n", "etc/group": "root:x:0:\nann:x:1000:\n",
             "etc/shadow": "root:*:19000:0:99999:7:::\nann:!:19000:0:99999:7:::\n", "etc/os-release": "ID=debian\n", "var/log/auth.log": log}
    with tarfile.open(tmp_path / f"{name}.tar", "w") as tar:
        for path, text in files.items():
            member = tarfile.TarInfo(path)
            member.size, member.mtime = len(text), 1_795_000_000
            tar.addfile(member, io.BytesIO(text.encode()))
    subprocess.run([str(CDEXP), "add", name, str(tmp_path / f"{name}.tar")], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk=name, volume="0", wait_seconds=60)
    return await call("cdexp_accounts", disk=name, volume="0")


def _logs(out):
    return out["found"][0]["account_logs"]


@pytest.mark.parametrize(("gone", "lines", "cut"), [(2, 1, False), (200, 50, True), (200, 1, True), (3, 50, True)])
async def test_a_busy_log_does_not_take_the_accounts_off_the_page(call, cdexp_env, tmp_path, gone, lines, cut):
    out = await _disk(call, cdexp_env, tmp_path, f"busy{gone}x{lines}", gone, lines)
    if "linux-account-logs" not in (await srv._features() or []):
        pytest.skip("needs cdexp 60f660bc")
    assert [u["name"] for u in out["found"][0]["users"]] == ["root", "ann"] and "oversized" not in out["found"][0]
    only = _logs(out)["log_only"]
    assert only[0]["log_lines"][0]["action"] == "account created" and only[0]["name"].startswith("gone")
    assert out["log_only_note"] == srv.LOG_ONLY_NOTE and len(json.dumps(out)) < srv.PAGE_BUDGET * 1.1
    assert _logs(out).get("log_only_total", len(only)) == gone
    assert [o["log_lines_left_out"] + len(o["log_lines"]) for o in only] == [50] * len(only) if cut and lines == 50 else True
    assert ("account_logs_cut" in out) is cut


def _finding(**more):
    return {"system": "linux", "users": [{"name": "ann", "log_lines": [{"line": n, "basis": "b" * 200} for n in range(50)], "log_lines_left_out": 7}], **more}


def test_the_lines_go_first_and_each_place_of_them():
    gone = {"name": "x", "log_lines": [{"line": n} for n in range(9)]}
    data = {"found": [_finding(backup={"removed": [dict(gone)], "group_changes": [dict(gone)]}, account_logs={"log_only": [dict(gone)], "files": ["f"] * 60})]}
    srv._account_logs(data, 6_000)
    f = data["found"][0]
    assert [x["line"] for x in f["users"][0]["log_lines"]] == [0, 49] and f["users"][0]["log_lines_left_out"] == 55
    for entry in (*f["backup"]["removed"], *f["backup"]["group_changes"], *f["account_logs"]["log_only"]):
        assert [x["line"] for x in entry["log_lines"]] == [0, 8] and entry["log_lines_left_out"] == 7
    assert "log_only_total" not in f["account_logs"] and len(f["account_logs"]["files"]) == 60  # it fits now


@pytest.mark.parametrize(("before", "after"), [({}, 7), ({"log_lines_left_out": 3}, 10), ({"log_lines_left_out": None}, None), ({"log_lines_left_out": "many"}, None)])
def test_an_unknown_number_of_lines_stays_unknown(before, after):
    data = {"found": [{"system": "linux", "users": [{"name": "ann", "log_lines": list(range(9)), **before}]}]}
    srv._account_logs(data, 0)
    assert data["found"][0]["users"][0]["log_lines_left_out"] == after


@pytest.mark.parametrize("found", [None, [], ["x"], [{"system": "linux"}], [{"system": "windows", "account_logs": {"log_only": [1]}}],
                                   [{"system": "linux", "users": None, "backup": None, "account_logs": {"log_only": [], "files": None}}]])
def test_nothing_is_said_where_there_is_none(found):
    data = {"found": found}
    srv._account_logs(data, 0)
    assert data == {"found": found}
