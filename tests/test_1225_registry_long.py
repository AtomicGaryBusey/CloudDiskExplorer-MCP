"""Round r1228: one long value cost its subkey the others (6 of 160 shown), where subkeys share a page."""

from __future__ import annotations

import json

import clouddiskexplorer_mcp.server as srv


def _hive(monkeypatch, values):
    from test_adopt1109 import _features

    async def get(*segments, params=None):
        key = "\\".join(json.loads(params["segments"])) if "segments" in params else params.get("key", "")
        if key == "Prefs":
            return {"path": key, "written": None, "values": [],
                    "subkeys": [{"name": n, "written": None} for n in ("one", "two")]}, {}
        return {"path": key, "written": None, "subkeys": [],
                "values": [dict(v) for v in values] if key.endswith("one") else []}, {}
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, ["registry", "registry-segments"])


def _small(n):
    return [{"name": f"v{i}", "type": "REG_SZ", "data": "x" * 20} for i in range(n)]


LONG = {"name": "ca/Cert", "type": "REG_SZ", "data": "/M" * 2500, "java_name": "caCert", "java_data": "M" * 2500}


async def _page(call):
    return await call("cdexp_registry", disk="pc", volume="1", hive="/h", key="Prefs", subkey_values=True)


async def test_a_long_value_leaves_room_for_the_others_of_its_subkey(call, monkeypatch):
    _hive(monkeypatch, [LONG, *_small(60)])
    out = await _page(call)
    one = out["subkeys"][0]
    assert [v["name"] for v in one["values"]] == ["ca/Cert", *(f"v{i}" for i in range(60))]
    assert "values_note" not in one and srv._size(out) <= srv.PAGE_BUDGET
    big = one["values"][0]
    assert big["data"] == LONG["data"][:srv.REG_VALUE_CHARS] + srv.CELL_CUT_MARK
    assert big["java_data"] == LONG["java_data"][:srv.REG_VALUE_CHARS] + srv.CELL_CUT_MARK
    assert big["data_cut"] == ["data", "java_data"] and big["data_bytes"] == len(LONG["data"]) * 2
    alone = await call("cdexp_registry", **big["read_call"]["arguments"])
    whole = alone["subkeys"][0]["values"][0]
    assert (whole["data"], whole["java_data"]) == (LONG["data"], LONG["java_data"])


async def test_long_values_are_cut_shorter_only_where_the_values_do_not_all_fit(call, monkeypatch):
    _hive(monkeypatch, [LONG, *_small(400)])
    one = (await _page(call))["subkeys"][0]
    big = one["values"][0]
    assert big["data"] == LONG["data"][:srv.REG_VALUE_CHARS_TIGHT] + srv.CELL_CUT_MARK
    assert big["java_data"] == LONG["java_data"][:srv.REG_VALUE_CHARS_TIGHT] + srv.CELL_CUT_MARK
    assert 60 < len(one["values"]) < 401 and one["values_total"] == 401
    assert one["values_note"] == srv.REG_SUBKEY_NOTES["cut"] and one["read_call"]["arguments"]["subkey_offset"] == 0
    # A value between the two lengths is whole where all fit, and cut where they do not.
    middle = {"name": "m", "type": "REG_SZ", "data": "y" * (srv.REG_VALUE_CHARS_TIGHT + 1)}
    _hive(monkeypatch, [middle, *_small(3)])
    assert (await _page(call))["subkeys"][0]["values"][0]["data"] == middle["data"]
    _hive(monkeypatch, [middle, *_small(400)])
    assert (await _page(call))["subkeys"][0]["values"][0]["data_cut"] == ["data"]


async def test_a_keys_own_long_java_text_is_cut_too(call, monkeypatch):
    from test_adopt1109 import _features

    async def get(*segments, params=None):
        return {"path": "burp", "written": None, "subkeys": [], "values": [dict(LONG), *_small(3)]}, {}
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, ["registry"])
    out = await call("cdexp_registry", disk="pc", volume="1", hive="/h", key="burp")
    assert out["values"][0]["data_cut"] == ["data", "java_data"] and len(out["values"]) == 4


async def test_a_value_larger_than_the_share_comes_as_a_shorter_part_too(call, monkeypatch):
    huge = {"name": "h", "type": "REG_SZ", "data": "z" * 30_000, "java_data": "j" * 3000}
    _hive(monkeypatch, [huge, *_small(3)])
    first = (await _page(call))["subkeys"][0]["values"][0]
    assert first["read_on"]["value_offset"] == 0 and srv.REG_VALUE_CHARS_TIGHT < len(first["data"]) <= srv.REG_VALUE_CHARS
    _hive(monkeypatch, [huge, *_small(400)])
    one = (await _page(call))["subkeys"][0]
    tight = one["values"][0]
    assert 0 < len(tight["data"]) <= srv.REG_VALUE_CHARS_TIGHT and len(tight["java_data"]) <= srv.REG_VALUE_CHARS_TIGHT
    assert tight["read_on"]["value_data_offset"] == tight["data_bytes_shown"] and len(one["values"]) > 60
