"""Round r1229: a Linux accounts page that does not fit leaves out the fields that hold nothing, and says which."""

import copy

import clouddiskexplorer_mcp.server as srv


def _user(n, **more):
    return {"name": f"u{n}", "uid": n, "password": {"algorithm": None, "locked": True, "empty": False, "expires": None},
            "groups": ["g"], "sudo": [], "notes": [], "since_backup": None, "login_shell": False, "count": 0, "gecos": "", **more}


def _data(system="linux", users=None):
    return {"found": [{"system": system, "users": users or [_user(i) for i in range(5)], "shadow": None, "rules": [],
                       "groups": [{"name": "g", "gid": 1, "members": []}, {"name": "h", "gid": 2, "members": ["u1"]}]}]}


def _restored(data, nulls, empties):
    for entry in [e for key in ("users", "groups") for e in data["found"][0][key]]:
        for name in nulls + empties:
            at, k = (entry.get("password"), name[9:]) if name.startswith("password.") else (entry, name)
            if at is not None and ("uid" in entry) is (name != "members"):
                at.setdefault(k, None if name in nulls else [])
    return data


def test_the_fields_that_hold_nothing_go_and_are_named():
    data = _data()
    whole = copy.deepcopy(data)
    srv._lighter_accounts(data, 0)
    assert data["found"][0]["users"][1] == {"name": "u1", "uid": 1, "password": {"locked": True, "empty": False}, "groups": ["g"],
                                            "login_shell": False, "count": 0, "gecos": ""}
    assert data["found"][0]["groups"] == [{"name": "g", "gid": 1}, {"name": "h", "gid": 2, "members": ["u1"]}]
    assert data["found"][0]["shadow"] is None and data["found"][0]["rules"] == []  # the finding's own fields stay
    note = data.pop("empty_fields_note")
    assert ("was null (password.algorithm, password.expires, since_backup) or an empty list (members, notes, sudo), unless") in note
    assert _restored(data, ["password.algorithm", "password.expires", "since_backup"], ["members", "notes", "sudo"]) == whole


def test_a_field_that_is_null_in_one_entry_and_empty_in_another_loses_only_its_nulls():
    data = _data(users=[_user(1, sudo=None), _user(2)])
    srv._lighter_accounts(data, 0)
    one, two = data["found"][0]["users"]
    assert "sudo" not in one and two["sudo"] == []
    assert "since_backup, sudo) or an empty list (members, notes)" in data["empty_fields_note"]


def test_only_a_linux_page_that_does_not_fit_changes():
    for data, budget in ((_data(), srv._size(_data())), (_data("windows"), 0), (_data("macos"), 0), ({"found": None}, 0), ({}, 0)):
        whole = copy.deepcopy(data)
        srv._lighter_accounts(data, budget)
        assert data == whole


def test_odd_shapes_are_left_alone():
    data = {"found": ["x", {"system": "linux", "users": None, "groups": "y"}, {"system": "linux", "users": ["z", {"name": "a", "password": None}]}]}
    srv._lighter_accounts(data, 0)
    assert data["found"][:2] == ["x", {"system": "linux", "users": None, "groups": "y"}]
    assert data["found"][2]["users"] == ["z", {"name": "a"}]
    assert "was null (password), unless" in data["empty_fields_note"] and "empty list" not in data["empty_fields_note"]
    full = {"found": [{"system": "linux", "users": [{"name": "a"}]}]}
    srv._lighter_accounts(full, 0)
    assert "empty_fields_note" not in full


async def test_the_tool_does_so_before_it_cuts_its_lists(monkeypatch):
    seen = {}

    async def findings(_disk, _volume, _route, _times, _lists, **kwargs):
        data = _data(users=[_user(i, gecos="x" * 300) for i in range(80)])
        kwargs["before_trim"](data)
        seen["size"] = srv._size(data)
        return data

    monkeypatch.setattr(srv, "_windows_findings", findings)
    monkeypatch.setattr(srv, "_note_sudo_accounts", lambda *_a: None)
    out = await srv.cdexp_accounts("d", "0")
    assert "empty_fields_note" in out and "sudo" not in out["found"][0]["users"][0]
