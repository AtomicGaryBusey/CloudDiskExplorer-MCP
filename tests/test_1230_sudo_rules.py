"""cdexp_accounts counts the sudoers rules that match no account it lists (round r1230, Linux r3)."""

import pytest
from conftest import CDEXP_SRC
from test_r1221 import _accounts_of

import clouddiskexplorer_mcp.server as srv


def _rule(line, file="/etc/sudoers"):
    return {"file": file, "line": line, "rule": "ALL=(ALL:ALL) ALL", "nopasswd": False}


def _user(name, *rules, notes=()):
    return {"name": name, "uid": 1, "sudo": list(rules), "notes": list(notes)}


def _linux(users, total):
    return {"system": "linux", "location": None, "sudoers": ["/etc/sudoers"], "users": users, "groups": [], "sudo_rules": total}


STOCK = [_user("root", _rule(20)), _user("mail", _rule(26)), _user("php", _rule(26)), _user("bin")]


async def test_a_rule_under_no_user_is_counted_and_said(call, monkeypatch):
    _accounts_of(monkeypatch, [_linux(STOCK, 3)])
    out = await call("cdexp_accounts", disk="srv", volume="1")
    assert out["found"][0]["sudo_rules_unmatched"] == 1 and out["sudo_rules_unmatched_note"] == srv.SUDO_UNMATCHED_NOTE
    page = await call("cdexp_accounts", disk="srv", volume="1", section="users", offset=3)  # counted over all the users
    assert page["found"][0]["sudo_rules_unmatched"] == 1 and page["found"][0]["users"] == [_user("bin")]


@pytest.mark.parametrize("users, total", [
    (STOCK, 2),  # every rule is under a user, one of them under two
    ([_user("a", _rule(5), _rule(5, "/etc/sudoers.d/x"))], 2),  # one line number in two files
    ([*STOCK, _user("z", notes=["sudo rules not matched: more than 9 account and rule pairs in all"])], 3),  # not known
    ([_user("a")], True), (STOCK, "3"), (STOCK, None), (None, 3), (["odd"], 3), (STOCK, 1)])
async def test_nothing_is_said_where_there_is_none_or_it_is_not_known(call, monkeypatch, users, total):
    _accounts_of(monkeypatch, [_linux(users, total), {"error": "x"}])
    monkeypatch.setattr(srv, "_note_sudo_accounts", lambda *_a: None)
    out = await call("cdexp_accounts", disk="srv", volume="1")
    assert "sudo_rules_unmatched" not in str(out)


def test_what_it_rests_on_is_cdexps():
    text = (CDEXP_SRC / "cdexp" / "linuxusers.py").read_text()
    assert f'f"{srv.SUDO_NOT_MATCHED}: more than' in text and '"sudo_rules": len(rules)' in text
    assert text.count("rules.append(") == 1  # one rule a line
