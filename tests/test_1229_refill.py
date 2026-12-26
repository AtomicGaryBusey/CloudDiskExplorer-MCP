"""Round r1229: a page whose lists were halved to fit gets back the items that still fit it."""

import copy

import clouddiskexplorer_mcp.server as srv


def _data(users=29, groups=58, user_chars=1300, group_chars=60):
    return {"found": [{"system": "linux",
                       "users": [{"name": f"u{i}", "x": "u" * user_chars} for i in range(users)],
                       "groups": [{"name": f"g{i}", "x": "g" * group_chars} for i in range(groups)]}]}


def test_a_short_list_that_halving_cut_comes_whole_again():
    data, whole = _data(), _data()["found"][0]
    srv._trim_lists(data, ("users", "groups"), 38_000)
    found = data["found"][0]
    assert found["groups"] == whole["groups"] and found["groups_total"] == 58
    assert 14 < len(found["users"]) < 29 and found["users"] == whole["users"][:len(found["users"])]
    assert found["users_total"] == 29 and data["trimmed"] == srv.TRIM_NOTES["lists"]
    room = 38_000 - srv.TRIM_REFILL_ROOM
    assert srv._size(data) <= room
    found["users"] = whole["users"][:len(found["users"]) + 1]  # one more would not have fitted
    assert srv._size(data) > room


def test_the_list_with_the_fewest_bytes_left_out_is_filled_first():
    # The longest list by count holds the fewest bytes: it is the one that comes whole, wherever it stands in keys.
    for keys in (("users", "groups"), ("groups", "users")):
        data = _data()
        srv._trim_lists(data, keys, 38_000)
        assert len(data["found"][0]["groups"]) == 58


def test_a_page_that_fits_is_left_alone():
    data = _data(users=3)
    before = copy.deepcopy(data)
    srv._trim_lists(data, ("users", "groups"), 38_000)
    assert data == before


def test_a_list_over_the_refills_room_keeps_what_halving_left():
    # Halving ends between the refill's budget and the page's: nothing is given back, and nothing more is taken.
    data = _data(users=32, groups=0, user_chars=2200)
    srv._trim_lists(data, ("users",), 38_000)
    assert 36_000 < srv._size(data) <= 38_000 and len(data["found"][0]["users"]) == 16


def test_each_findings_list_is_refilled_from_its_own():
    data = {"found": [{"users": [{"name": f"{n}{i}", "x": "u" * 900} for i in range(40)]} for n in "ab"]}
    srv._trim_lists(data, ("users",), 38_000)
    a, b = data["found"]
    assert all(u["name"][0] == "a" for u in a["users"]) and all(u["name"][0] == "b" for u in b["users"])
    assert srv._size(data) > 34_500 and a["users_total"] == b["users_total"] == 40


def test_a_short_list_cut_after_the_long_one_still_comes_first():
    data = _data(users=60, groups=40, user_chars=1300)  # users is halved first, then groups
    srv._trim_lists(data, ("users", "groups"), 38_000)
    found = data["found"][0]
    assert found["groups_total"] == 40 and len(found["groups"]) == 40 and 15 <= len(found["users"]) < 60


def test_a_second_findings_list_gets_its_items_back_too():
    data = {"found": [{"users": [{"name": f"{n}{i}", "x": "u" * chars} for i in range(40)]}
                      for n, chars in (("a", 2000), ("b", 200))]}
    srv._trim_lists(data, ("users",), 38_000)
    a, b = data["found"]
    assert b["users_total"] == 40 and len(b["users"]) == 40 and len(a["users"]) < 40
