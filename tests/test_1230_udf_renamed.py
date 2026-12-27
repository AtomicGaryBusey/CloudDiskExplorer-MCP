"""cdexp 7f270b2f (feature udf-renamed): udf-history's renamed_json is cut to whole renames, still a JSON list."""

import json

import clouddiskexplorer_mcp.server as srv
from test_round18 import _job

ITEMS = [{"from": [f"old{i}.doc"], "to": [f"new{i}.png"], "written": None, "offset": i, "before_written": None,
          "before_offset": i, "order_uncertain": False} for i in range(9)]


async def test_a_long_list_of_renames_is_cut_to_whole_ones(call, monkeypatch):
    _job(monkeypatch, [{"path": "/x", "renamed": "a became b | " * 60, "renamed_json": json.dumps(ITEMS)}], "udf-history")

    async def features():
        return [srv.SEPARATOR_LISTS_FEATURE]
    monkeypatch.setattr(srv, "_features", features)
    out = await call("cdexp_job_results", job_id="1-1", max_cell_chars=400)
    kept = json.loads(out["rows"][0]["renamed_json"])
    assert kept and all(k in ITEMS for k in kept) and len(kept) < len(ITEMS)
    assert out["lists_cut"] == [{"row": 0, "column": "renamed_json", "kept": len(kept), "of": len(ITEMS)}]
    whole = await call("cdexp_job_results", job_id="1-1")
    assert json.loads(whole["rows"][0]["renamed_json"]) == ITEMS


def test_the_help_says_what_the_new_columns_are():
    text = srv.ANALYSIS_HELP["udf-history"] + " ".join(srv.HELP_MORE.get("udf-history", ()))
    assert "renamed_json is the same as a list" in text and "udf-renamed" in text


async def test_a_listing_of_deleted_folders_says_when_each_got_its_name(monkeypatch):
    from test_r1203 import DELETED_DIR, _udf_runs
    _udf_runs(monkeypatch)
    said = {"/old/a": "x" * srv.UDF_RENAMED_MAX, "/old/b": "x" * (srv.UDF_RENAMED_MAX + 1), "/old/c": None, "/old/d": "", "/old/e": 5}

    async def results(job_id, keep, limit):
        return [{"path": p, "earlier_names": "draft", "renamed": text} for p, text in said.items()] + [
            {"path": "/old/f", "earlier_names": "draft"}]

    monkeypatch.setattr(srv, "_joined_rows", results)
    out = await srv._udf_folder_pointer("disc", "0", [{**DELETED_DIR, "path": p} for p in [*said, "/old/f"]])
    given = {e["path"]: e.get("renamed", "none") for e in out["udf_folder_names"]}
    assert given == {"/old/a": said["/old/a"], "/old/b": srv.UDF_RENAMED_LONG, "/old/c": "none", "/old/d": "none",
                     "/old/e": "none", "/old/f": "none"}
