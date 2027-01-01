"""cdexp 062b9348 (store-packages) and 955398bf (launched-store-package): apps of the Microsoft Store have no Uninstall key, so a list of programs
without them is no proof that one is not installed."""

from __future__ import annotations

import pytest
from test_270101_one_account_programs import NEW, PROGRAM, _found

import clouddiskexplorer_mcp.server as srv

PACKAGE = {"name": "Maker.App", "display_name": None, "version": "1.2.3.4", "architecture": "x64", "publisher_id": "8wekyb3d8bbwe",
           "package": "Maker.App_1.2.3.4_x64__8wekyb3d8bbwe", "location": "C:\\Program Files\\WindowsApps\\Maker.App", "written": 133500000000 * 10 ** 7,
           "user": "ann", "hive": "/Users/ann/AppData/Local/Microsoft/Windows/UsrClass.dat", "profile": "\\users\\ann"}
STORE = {"store_packages": [PACKAGE], "store_packages_not_read": [], "store_packages_accounts_left_out": False}
WIN10 = {"product_name": "Windows 10 Pro", "build": "19045", "programs": [PROGRAM], **NEW}


@pytest.mark.parametrize("section", [None, "programs"])
@pytest.mark.parametrize("fields, said", [({}, True), ({"build": "9200"}, True), ({"build": "7601"}, False), ({"build": None}, False), ({"programs": None}, False),
                                          (STORE, False)])
async def test_a_cdexp_that_does_not_list_them_is_said_to_be_one(call, monkeypatch, section, fields, said):
    _found(monkeypatch, {**WIN10, **fields})
    out = await call("cdexp_system", disk="pc", volume="0", **({"section": section} if section else {}))
    assert out.get("store_not_listed_note") == (srv.STORE_NOT_LISTED_NOTE if said else None) and "store_not_whole_note" not in out


@pytest.mark.parametrize("section", [None, "programs", "store_packages"])
@pytest.mark.parametrize("fields, said", [({"store_packages_not_read": ["eve"]}, True), ({"store_packages_not_read": None}, True), ({"store_packages_accounts_left_out": True}, True),
                                          ({"store_packages_accounts_left_out": "yes"}, False), ({}, False)])
async def test_a_list_that_is_not_whole_says_so(call, monkeypatch, section, fields, said):
    _found(monkeypatch, {**WIN10, **STORE, **fields})
    out = await call("cdexp_system", disk="pc", volume="0", **({"section": section} if section else {}))
    assert out.get("store_not_whole_note") == (srv.STORE_NOT_WHOLE_NOTE if said else None)


async def test_many_packages_give_way_to_the_programs_and_are_read_on(call, monkeypatch):
    many = [{**PACKAGE, "package": f"Maker.App{i}"} for i in range(400)]
    programs = [{**PROGRAM, "name": f"P{i}"} for i in range(40)]
    _found(monkeypatch, {**WIN10, **STORE, "programs": programs, "store_packages": many})
    out = await call("cdexp_system", disk="pc", volume="0")
    kept = out["found"][0]
    assert srv._size(out) <= srv.PAGE_BUDGET and len(kept["programs"]) == 40 and kept["store_packages_total"] == 400
    assert srv.STORE_KEPT <= len(kept["store_packages"]) < 400
    rest = next(c["arguments"] for c in out["rest_calls"] if c["arguments"]["section"] == "store_packages")
    assert rest["offset"] == len(kept["store_packages"])
    page = (await call("cdexp_system", **rest))["found"][0]
    assert page["store_packages"][0]["package"] == f"Maker.App{rest['offset']}" and page["store_packages_total"] == 400


async def test_the_time_of_a_packages_key_is_given_in_utc(call, monkeypatch):
    _found(monkeypatch, {**WIN10, **STORE})
    package = (await call("cdexp_system", disk="pc", volume="0"))["found"][0]["store_packages"][0]
    assert package["written_utc"] == srv._ns_time(PACKAGE["written"]) and package["user"] == "ann"


@pytest.mark.parametrize("summary, said", [({"ran_not_installed": ["a.exe"]}, True), ({"ran_not_installed": []}, False), ({"ran_not_installed": "a.exe"}, False),
                                           ({}, False), (None, False)])
async def test_launched_says_that_a_store_app_is_named_there_too(call, monkeypatch, summary, said):
    from test_r1104 import _generation, _job
    from test_round25 import _done
    assert srv._store_apps_ran("launched", summary) == ({"store_ran_note": srv.STORE_RAN_NOTE} if said else {})
    assert srv._store_apps_ran("execution", summary) == {} and "store_ran_note" in srv.ROW_COUNTS_TOP
    _job(monkeypatch, [], "launched", [], summary=summary or {})
    _generation(monkeypatch)
    assert ("store_ran_note" in await srv._finished(_done("launched"))) is said
    assert ("store_ran_note" in await call("cdexp_job_results", job_id="1-1")) is said
