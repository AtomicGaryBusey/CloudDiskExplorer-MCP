"""cdexp_timezone with a very long history of zones: the answer fits a page, and names a few of the runs out of order."""

from __future__ import annotations

import json

import pytest
from test_r1104 import Volume, _features

import clouddiskexplorer_mcp.server as srv


@pytest.mark.parametrize(("runs", "disordered", "cut"), [(3, 2, False), (20, 6, False), (3000, 3000, True)])
async def test_the_answer_fits_and_keeps_what_it_says_first(call, monkeypatch, runs, disordered, cut):
    _features(monkeypatch, ["timezone"])
    history = [{"zone": f"Zone {n % 2}", "offset": -480 + 180 * (n % 2), "first": str(1427282400000000000 + n), "last": str(1427282400000000000 + n),
                "first_record": n, "last_record": n, "events": 1, **({"out_of_order": n + 1} if n < disordered else {})} for n in range(runs)]
    found = [{"source": "Windows registry", "location": "system", "name": "Zone 1", "standard_offset": -300, "history": history}]

    async def get(*segments, params=None):
        return ({"found": json.loads(json.dumps(found))}, {}) if segments[-1] == "timezone" else Volume().answer(segments, params)
    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_timezone", disk="pc", volume="2")
    zone = out["found"][0]
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET and zone["name"] == "Zone 1" and zone["standard_offset_utc"] == "UTC-05:00" and "found[0]" in out["use"]
    assert [r["first_record"] for r in zone["history"]] == list(range(len(zone["history"])))  # the start: the cautions' indexes stay right
    assert (zone.get("history_total") == runs and "trimmed_inside" in out and len(zone["history"]) > 50) if cut else len(zone["history"]) == runs
    named = [n for n in range(runs) if srv.TIMEZONE_OUT_OF_ORDER_CAUTION.format(i=0, k=n) in out["caution"]]
    assert named == list(range(min(disordered, 5))) and (f"{disordered - 5} more runs of history have out_of_order" in out["caution"]) is (disordered > 5)
