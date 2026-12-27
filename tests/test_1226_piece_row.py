"""cdexp_decode_text where different payloads hold the piece: the error says their rows, and row takes one (r1226 to r1230)."""

import base64

import pytest
from conftest import ToolFailed

import clouddiskexplorer_mcp.server as srv

START = "/*<?php /**/ error_reporting(0); $ip = '192.0.2.1'; "
ONE, TWO = (base64.b64encode((START + tail).encode()).decode() for tail in ("one();", "another(2);"))
PIECE = ONE[8:28]
ROWS = [{"m": "other"}, {"m": f"a=({ONE})"}, {"m": f"b=({ONE})"}, {"m": f"c=({TWO})"}, {"m": f"d=({ONE}) e=({TWO})"}]


def _job(monkeypatch, rows, exact=True):
    asked = []

    async def job_in(_job_id):
        return "7"

    async def get(*segments, params=None):
        assert segments == ("jobs", "7", "result")
        asked.append((params["offset"], params["limit"]))
        at = int(params["offset"])
        return {"rows": rows[at:at + (min(2, params["limit"]) if exact else 2)], "total": len(rows)}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    return asked


async def _decode(call, piece=PIECE, as_="base64", **more):
    return await call("cdexp_decode_text", job_id="1-7", column="m", piece=piece, as_=as_, **more)


async def _refused(call, **more):
    with pytest.raises(ToolFailed) as refused:
        await _decode(call, **more)
    return str(refused.value).removeprefix("Error executing tool cdexp_decode_text: ")


async def test_the_error_names_the_rows_in_numbers_alone(call, monkeypatch):
    _job(monkeypatch, ROWS)
    alike = next(n for n, (a, b) in enumerate(zip(ONE, TWO)) if a != b)
    said = await _refused(call)
    assert said == srv.PIECE_MANY.format(what="payloads", column="'m'", rows=[1, 3], sizes=[len(ONE), len(TWO)], alike=alike,
                                         how=srv.PIECE_BY_ROW.format(rows=[1, 3]))
    assert PIECE not in said and "row: 1 or row: 3" in said


@pytest.mark.parametrize("row, tail", [(1, "one();"), (2, "one();"), (3, "another(2);")])
@pytest.mark.parametrize("exact", [True, False])  # a page longer than was asked for is cut to the row
async def test_row_takes_that_rows_payload(call, monkeypatch, row, tail, exact):
    asked = _job(monkeypatch, ROWS, exact)
    out = await _decode(call, row=row)
    assert out["data"] == START + tail and asked == [(row, 1)]
    assert "rows_read" not in out and "rows" not in out["encoded"]


async def test_two_in_one_cell_still_take_a_longer_piece(call, monkeypatch):
    _job(monkeypatch, ROWS)
    said = await _refused(call, row=4)
    assert said.endswith(srv.PIECE_ONE_CELL) and "row 4's has" in said and "Give row" not in said
    assert (await _decode(call, piece=TWO[-12:], row=4))["data"] == START + "another(2);"


@pytest.mark.parametrize("row", [0, 99])
async def test_a_row_without_the_piece_is_said(call, monkeypatch, row):
    _job(monkeypatch, ROWS)
    assert await _refused(call, row=row) == (f"row {row} of the job has no cell of 'm' that holds this piece, as written "
                                             "(letter case counts)")


async def test_cells_are_told_apart_too(call, monkeypatch):
    _job(monkeypatch, [{"m": "x"}, {"m": "a%20b%21 one"}, {"m": "a%20b%21 three"}])
    said = await _refused(call, piece="a%20b%21", as_="url")
    assert "2 different cells" in said and "row 1's has 12 characters and row 2's 14, the same for the first 9." in said
    assert (await _decode(call, piece="a%20b%21", as_="url", row=2))["data"] == "a b! three"


async def test_row_goes_with_a_job(call):
    with pytest.raises(ToolFailed, match="row goes with job_id"):
        await call("cdexp_decode_text", as_="base64", text="aGk=", row=0)
    with pytest.raises(ToolFailed, match="either text, or job_id"):
        await call("cdexp_decode_text", as_="base64", row=0)
