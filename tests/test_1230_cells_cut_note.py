"""The note on cut cells says how to keep one column whole on every row, and that call does so (round r1230)."""

from test_r1216 import _job
from test_round28 import _generation

import clouddiskexplorer_mcp.server as srv

ROWS = [{"request": "GET /" + "a" * 300, "agent": "tool " * 60}, {"request": "GET /" + "c" * 300, "agent": "other " * 60}]


async def test_the_note_names_the_object_and_it_works(call, monkeypatch):
    _job(monkeypatch, ROWS, "text-logs", ["text-logs"])
    _generation(monkeypatch)
    page = await call("cdexp_job_results", job_id="1-1", max_cell_chars=40)
    assert page["cells_cut"] == 4 and page["cells_cut_note"] == srv.CELLS_CUT_NOTE
    assert 'names only the columns to cut ({"COLUMN": 120}' in srv.CELLS_CUT_NOTE
    page = await call("cdexp_job_results", job_id="1-1", max_cell_chars={"agent": 40})  # as the note says
    assert page["cells_cut"] == 2 and [r["request"] for r in page["rows"]] == [r["request"] for r in ROWS]
    assert all(r["agent"].endswith(srv.CELL_CUT_MARK) for r in page["rows"])
