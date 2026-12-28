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


LISTED = [{"file": "/etc/sudoers", "line": n, "who": ["%admin"], "rule": "ALL=(ALL) ALL", "nopasswd": False,
           "membership_incomplete": False} for n in (23, 24)]


@pytest.mark.parametrize("given, count", [(LISTED, 2), ([], None), (None, None)])
async def test_the_rules_that_cdexp_lists_are_counted_and_not_sent_for(call, monkeypatch, given, count):
    # cdexp fef7609d (round r1232's ask): the third rule of STOCK would be counted here without its list
    _accounts_of(monkeypatch, [{**_linux(STOCK, 3), "sudo_unmatched": given}])
    out = await call("cdexp_accounts", disk="srv", volume="1")
    assert out["found"][0]["sudo_unmatched"] == given and out["found"][0].get("sudo_rules_unmatched") == count
    assert "sudo_rules_unmatched_note" not in out


async def test_a_long_list_of_them_is_read_on(call, monkeypatch):
    many = [{**LISTED[0], "line": n, "rule": "x" * 200} for n in range(400)]
    _accounts_of(monkeypatch, [{**_linux(STOCK, 402), "sudo_unmatched": many}])
    out = await call("cdexp_accounts", disk="srv", volume="1")
    got, seen = out["found"][0]["sudo_unmatched"], 0
    assert out["found"][0]["sudo_rules_unmatched"] == 400
    while True:
        assert got == many[seen:seen + len(got)] and got
        seen += len(got)
        calls = [c["arguments"] for c in out.get("rest_calls", []) if c["arguments"]["section"] == "sudo_unmatched"]
        if not calls:
            break
        assert calls[0]["offset"] == seen
        out = await call("cdexp_accounts", **calls[0])
        got = out["found"][0]["sudo_unmatched"]
    assert seen == 400


def test_what_it_rests_on_is_cdexps():
    text = (CDEXP_SRC / "cdexp" / "linuxusers.py").read_text()
    assert f'f"{srv.SUDO_NOT_MATCHED}: more than' in text and '"sudo_rules": len(rules)' in text
    assert text.count("rules.append(") == 1  # one rule a line
