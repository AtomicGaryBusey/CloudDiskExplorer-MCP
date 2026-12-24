"""A recovered file whose clusters read as only zeros (cdexp f37183e2, feature only-zeros), in every kind that says it."""

from __future__ import annotations

import ast
import json
import lzma
import shutil
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv

SAID = "only zeros: its blocks were discarded (TRIM), never written, zero-filled when used again, or the file held zeros"
IN_USE = "only zeros: what its clusters hold now, allocated again"
CELLS = {"contents": "contiguous and free; " + SAID, "data": SAID + "; all blocks are free now",
         "blocks_state": "free now (they may still have been overwritten while free); " + SAID, "note": "in use; " + IN_USE}
NOT = ("contiguous and free", "contiguous and free; 3 of its 8 clusters hold only zeros", "a file named only zeros: its x", None, 5)


def test_these_are_cdexps_own_words():
    source = CDEXP_SRC / "cdexp" / "onlyzeros.py"
    if not source.is_file():
        pytest.skip("this cdexp has no only-zeros")
    said = {n.targets[0].id: ast.literal_eval(n.value) for n in ast.parse(source.read_text()).body
            if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)}
    assert (said["ONLY_ZEROS"], said["ZEROS_IN_USE"]) == (SAID, IN_USE)


@pytest.mark.parametrize("kind", srv.ONLY_ZEROS_COLUMNS)
async def test_such_rows_are_told_in_every_kind(kind):
    column = srv.ONLY_ZEROS_COLUMNS[kind]
    rows = [{column: cell} for cell in (*NOT, CELLS[column])]
    assert [srv._other_data(r) for r in rows] == [None] * len(NOT) + ["only_zeros"]
    assert srv._ext_data_shown(kind, rows) == {"only_zeros_shown": [len(NOT)],
                                               "only_zeros_shown_note": srv.EXT_ZEROS_SHOWN_NOTE}
    assert srv._ext_data_shown(kind, rows[:-1]) == {} and srv._ext_data_shown("mail", rows) == {}
    if kind != "hashset":  # its summary counts them
        counts = await srv._row_counts(f"oz-{kind}", kind, rows, len(rows))
        assert counts["only_zeros_rows"] == 1 and "names no file" in srv.ANALYSIS_HELP[kind]
        assert counts["only_zeros_rows_note"] == srv.EXT_ZEROS_NOTE
        assert "only_zeros_rows" not in await srv._row_counts(f"oz2-{kind}", kind, rows[:-1], len(rows) - 1)


@pytest.mark.parametrize("kind, asked", [(kind, "blocks_sha256" if kind == "xfs-deleted" else "sha256")
                                         for kind in srv.ONLY_ZEROS_COLUMNS])
async def test_a_page_of_hashes_brings_the_column_that_says_it(call, monkeypatch, kind, asked):
    column = srv.ONLY_ZEROS_COLUMNS[kind]
    rows = [{"path": "/a", asked: "a" * 64, column: CELLS[column]}]

    async def get(*segments, **_kw):
        if segments[-1] == "result":
            return {"analysis": kind, "columns": [{"key": k, "label": k} for k in ("path", asked, column)],
                    "rows": rows, "total": 1, "summary": {}}, {}
        return ([] if segments == ("jobs",) else {"id": "3", "kind": "analysis", "analysis": kind, "status": "done",
                                                  "disk": "d", "volume": "1"}), {}

    async def number(job_id):
        return "3"
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_job_in", number)
    page = await call("cdexp_job_results", job_id="oz-page", columns=[asked])
    assert page["columns_added"] == [column] and page["only_zeros_shown"] == [0]
    assert page["columns_added_note"] == srv.COLUMNS_ADDED_NOTES[kind]


async def test_a_match_of_such_a_row_with_no_size_is_no_match(call, monkeypatch):
    async def get(*segments, **_kw):
        return {"analysis": "f2fs-deleted", "total": 1, "rows": [{"path": "/a", "sha256": "a" * 64, "data": CELLS["data"]}]}, {}

    async def number(job_id):
        return job_id
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_job_in", number)
    out = await call("cdexp_match_hashes", job_ids=["1", "2"])
    assert out["groups_total"] == 1 and out["groups_across_jobs"] == 0 and out["groups_with_other_data"] == 1


@pytest.mark.parametrize("kind, fixture, known, path", [
    ("xfs-deleted", "xfs-deleted", "xfs-deleted", "/big.txt"), ("xfs-log", "xfs-log-clean", "xfs-log", "/block/gone.txt")])
async def test_an_xfs_jobs_status_counts_them(call, cdexp_env, tmp_path, kind, fixture, known, path):
    folder = CDEXP_SRC / "tests" / "fixtures"
    if "only-zeros" not in (await srv._features() or []) or not (folder / f"{fixture}.img.xz").is_file():
        pytest.skip("this cdexp has no only-zeros")
    file = json.loads((folder / f"{known}.json").read_text(encoding="utf-8"))[path]
    file = file[0] if isinstance(file, list) else file
    image = tmp_path / "zeros.img"
    with lzma.open(folder / f"{fixture}.img.xz") as src, open(image, "wb") as dst:
        shutil.copyfileobj(src, dst)
    with open(image, "r+b") as disk:  # as a TRIM leaves the deleted file's blocks
        for _, block, count in file["extents"]:
            disk.seek(block * 4096)
            disk.write(bytes(count * 4096))
    name = f"zeros-{kind}"
    subprocess.run([str(CDEXP), "add", name, str(image)], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk=name, volume="0", wait_seconds=120)
    job = (await call("cdexp_run_analysis", kind=kind, disk=name, volume="0", wait_seconds=120))["job"]
    page = await call("cdexp_job_results", job_id=job["id"], where={"inode": file["inode"]}, limit=200)
    zeros = [i for i, r in enumerate(page["rows"]) if srv._says_only_zeros(r)]
    assert zeros and page["next_offset"] is None and page["only_zeros_shown"] == zeros
    status = await call("cdexp_job_status", job_id=job["id"])
    status = status.get("job", status)
    assert status["only_zeros_rows"] == len(zeros) and status["only_zeros_rows_note"] == srv.EXT_ZEROS_NOTE
