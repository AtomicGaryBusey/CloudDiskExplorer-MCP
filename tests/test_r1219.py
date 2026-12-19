"""Round r1219's server items (section 4a of scores/r1219)."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv


# -- item 2: the FILE_DELETE note for reason with lifecycles too -----------------------------------------------------

@pytest.mark.parametrize("options, noted", [
    ({"lifecycles": True, "reason": "FILE_DELETE"}, True),
    ({"lifecycles": True, "reason": ["usn_reason_file_delete"]}, True),
    ({"reason": "FILE_DELETE"}, False),  # without lifecycles reason picks records, not whole lifecycles
    ({"lifecycles": True, "reason": "RENAME_NEW_NAME"}, False),
])
def test_reason_naming_file_delete_with_lifecycles_says_what_it_leaves_out(monkeypatch, options, noted):
    monkeypatch.setitem(srv._job_options, "1-7", options)
    assert (srv._journal_under("journal", "1-7").get("lifecycle_reason_note") == srv.LIFECYCLE_DELETE_NOTE) is noted


# -- item 3: a subkey's long value cut where other subkeys share the page ---------------------------------------------

async def test_a_subkeys_long_value_is_cut_with_a_call_reading_the_subkey_alone(call, monkeypatch):
    import json
    from test_adopt1109 import _features
    blob = "CD" * 3000

    async def get(*segments, params=None):
        key = "\\".join(json.loads(params["segments"])) if "segments" in params else params.get("key", "")
        if key == "Certs":
            return {"path": key, "written": None, "values": [],
                    "subkeys": [{"name": n, "written": None} for n in ("A", "B")]}, {}
        return {"path": key, "written": None, "subkeys": [],
                "values": [{"name": "Blob", "type": "REG_BINARY", "data": blob}]}, {}
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, ["registry", "registry-segments"])
    out = await call("cdexp_registry", disk="pc", volume="1", hive="/h", key="Certs", subkey_values=True)
    a, b = out["subkeys"]
    value = b["values"][0]
    assert value["data"] == blob[:srv.REG_VALUE_CHARS] + srv.CELL_CUT_MARK and value["data_cut"] == ["data"]
    assert value["read_call"]["arguments"] == {"disk": "pc", "volume": "1", "hive": "/h", "key": "Certs",
                                               "subkey_values": True, "subkey_offset": 1, "limit": 1}
    alone = await call("cdexp_registry", **value["read_call"]["arguments"])
    assert alone["subkeys"][0]["values"][0]["data"] == blob


# -- item 10: the whole-journal refusal says what does not narrow the read --------------------------------------------

def test_the_whole_journal_refusal_names_what_does_not_narrow_it():
    text = srv.COST_REFUSED["journal"]
    assert "reason, lifecycle_reason and exclude" in text and "do not narrow the read" in text
