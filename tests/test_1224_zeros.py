"""cdexp_match_hashes: a hash of zeros or of nothing is no match of two files, whichever analysis gave the row."""

from __future__ import annotations

import hashlib

import clouddiskexplorer_mcp.server as srv


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _jobs(monkeypatch, rows: dict[str, list[dict]]) -> list[int]:
    noted: list[int] = []

    async def get(*segments, **_kw):
        return {"analysis": "fat-orphans", "rows": rows[segments[1]], "total": len(rows[segments[1]])}, {}

    async def number(job_id):
        return job_id
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_job_in", number)
    monkeypatch.setattr(srv, "_note_hashes_across", lambda jobs, n: noted.append(n))
    return noted


async def test_files_of_zeros_and_empty_ones_are_not_the_same_file(call, monkeypatch):
    size = (1 << 20) + 5
    real, zeros, empty = _sha(b"text"), _sha(bytes(size)), _sha(b"")
    noted = _jobs(monkeypatch, {
        "1": [{"path": "/a", "sha256": real, "size": 4}, {"path": "/z", "sha256": zeros, "size": None},
              {"path": "/e", "sha256": empty}],
        "2": [{"path": "/b", "sha256": real, "size": 4}, {"path": "/y", "sha256": zeros, "size": str(size)},
              {"path": "/f", "sha256": empty, "size": 0}]})
    out = await call("cdexp_match_hashes", job_ids=["1", "2"])
    said = {g["sha256"]: [r.get("data_is") for r in g["rows"]] for g in out["groups"]}
    assert said == {real: [None, None], zeros: ["only_zeros"] * 2, empty: ["empty"] * 2}
    assert out["groups_total"] == 3 and out["groups_across_jobs"] == 1 and noted == [1]
    assert out["groups_with_other_data"] == 2 and "every empty file has that hash" in out["other_data_note"]


async def test_times_of_such_files_give_no_offset(call, monkeypatch):
    def rows(hour: int) -> list[dict]:
        return [{"path": f"/{n}", "sha256": _sha(bytes(n)), "size": n, "modified": f"2020-01-01T{hour:02}:00:00Z"}
                for n in range(1, 30)]
    _jobs(monkeypatch, {"1": rows(1), "2": rows(3)})
    out = await call("cdexp_match_hashes", job_ids=["1", "2"])
    assert out["groups_with_other_data"] == 29 and "time_offset" not in out


def test_what_a_row_says_itself_stays_and_the_work_is_bounded(monkeypatch):
    zeros = _sha(bytes(100))
    group = {"sha256": zeros, "rows": [{"size": 100, "data_is": "overwritten"}, {"size": 100}]}
    srv._mark_nothing_held([group])
    assert [r["data_is"] for r in group["rows"]] == ["overwritten", "only_zeros"]
    hashed: list[int] = []
    monkeypatch.setattr(srv, "_zeros_sha256", lambda size: hashed.append(size) or f"{size:064x}")
    monkeypatch.setattr(srv, "ZEROS_EACH", 100)
    monkeypatch.setattr(srv, "ZEROS_ALL", 250)
    groups = [{"sha256": "f" * 64, "rows": [{"size": s}, {"size": s}]} for s in (100, 101, -1, True, None, "x", 100, 99, 98, 40)]
    srv._mark_nothing_held(groups)
    assert hashed == [0, 100, 99, 40] and not any("data_is" in r for g in groups for r in g["rows"])
