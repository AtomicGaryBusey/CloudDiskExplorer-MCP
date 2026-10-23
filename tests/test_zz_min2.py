import re
from test_tools import _disk_in_memory, _search_bytes

async def test_min2(monkeypatch):
    disk = b"xxbab"
    _disk_in_memory(monkeypatch, disk, 64)
    kw = dict(pattern=["a", "bab"], encodings=["utf-8"], context=0, max_seconds=300, case_sensitive=True)
    for count_only in (True, False):
        start, resume, seen = 0, None, []
        while start is not None:
            out = await _search_bytes(start=start, resume=resume, count_only=count_only, length=1, max_matches=50, **kw)
            seen.append((start, out.get("counts_by_pattern"), [(m["offset"], m.get("pattern_index")) for m in out.get("matches", [])], out["next_start"], out["resume"]))
            start, resume = out["next_start"], out["resume"]
        print("\ncount_only", count_only, seen)
    print("finditer", [(m.start(), m.lastindex - 1) for m in re.compile(b"(a)|(bab)").finditer(disk)])
    out = await _search_bytes(start=0, count_only=True, length=None, max_matches=50, **kw)
    print("one call", out["counts_by_pattern"])
