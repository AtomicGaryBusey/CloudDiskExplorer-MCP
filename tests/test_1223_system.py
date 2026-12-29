"""Hunt 3 (2026-12-23): the tools that sum up a system."""
import json
import struct
import subprocess

import pytest

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError
from conftest import CDEXP, CDEXP_PYTHON, FIXTURES, _archive


def _fat16(tree: dict[str, bytes], sectors: int = 40000) -> bytearray:
    """A FAT16 volume of {'A/B/C.TXT': bytes}, names 8.3 and upper-case."""
    per, fat_sectors, root_at = 4, 64, (1 + 2 * 64) * 512
    data_at = root_at + 512 * 32
    image = bytearray(sectors * 512)
    boot = struct.pack("<3s8sHBHBHHBHHHII", b"\xeb\x3c\x90", b"MSDOS5.0", 512, per, 1, 2, 512, sectors, 0xF8,
                       fat_sectors, 63, 255, 0, 0)
    boot += struct.pack("<BBBI11s8s", 0x80, 0, 0x29, 0x12345678, b"NO NAME    ", b"FAT16   ")
    image[:len(boot)] = boot
    image[510:512] = b"\x55\xaa"
    fat = [0xFFF8, 0xFFFF]

    def put(data: bytes) -> int:
        count, first = max(1, -(-len(data) // (per * 512))), len(fat)
        fat.extend(first + i + 1 if i < count - 1 else 0xFFFF for i in range(count))
        at = data_at + (first - 2) * per * 512
        image[at:at + len(data)] = data
        return first

    def entry(name: str, attributes: int, cluster: int, size: int) -> bytes:
        stem, _, suffix = name.partition(".")
        return struct.pack("<8s3sB10sHHHI", stem.ljust(8).encode(), suffix.ljust(3).encode(), attributes, b"\0" * 10,
                           0x7000, 0x4A21, cluster, size)

    dots = struct.pack("<11sB10sHHHI", b".".ljust(11), 0x10, b"\0" * 10, 0x7000, 0x4A21, 0, 0) \
        + struct.pack("<11sB10sHHHI", b"..".ljust(11), 0x10, b"\0" * 10, 0x7000, 0x4A21, 0, 0)

    def folder(items: dict) -> bytes:
        return b"".join(entry(name, 0x10, put(dots + folder(item)), 0) if isinstance(item, dict)
                        else entry(name, 0x20, put(item), len(item)) for name, item in items.items())

    nested: dict = {}
    for path, data in tree.items():
        *folders, name = path.split("/")
        at = nested
        for part in folders:
            at = at.setdefault(part, {})
        at[name] = data
    root = folder(nested)
    image[root_at:root_at + len(root)] = root
    table = struct.pack(f"<{len(fat)}H", *fat)
    for copy in (0, 1):
        at = (1 + copy * fat_sectors) * 512
        image[at:at + len(table)] = table
    return image


def _add(cdexp_env, name, path) -> None:
    subprocess.run([str(CDEXP), "add", name, str(path)], env=cdexp_env, check=True, capture_output=True)


def _remove(cdexp_env, name) -> None:
    subprocess.run([str(CDEXP), "remove", name], env=cdexp_env, check=True, capture_output=True)


HIVES = b"regf" + b"\0" * 600
WINDOWS_TREE = {**{f"WINDOWS/SYSTEM32/CONFIG/{h}": HIVES for h in ("SAM", "SYSTEM", "SOFTWARE")}, "B.TXT": b"b",
                "DOCS/A.TXT": b"a"}


@pytest.fixture
def disk_of(call, cdexp_env, tmp_path):
    """Add a FAT volume whose `unread` folder's entry points past the volume's end, and index it."""
    added = []

    async def make(name: str, tree: dict[str, bytes], unread: str | None) -> tuple[str, dict]:
        image = _fat16(tree)
        if unread:
            at = image.find(unread.ljust(11).encode(), 129 * 512)
            image[at + 26:at + 28] = b"\xf0\xff"
        path = tmp_path / f"{name}.img"
        path.write_bytes(image)
        _add(cdexp_env, name, path)
        added.append(name)
        label = (await call("cdexp_disk_info", disk=name))["volumes"][0]["label"]
        return label, (await call("cdexp_index_volume", disk=name, volume=label, rebuild=True, wait_seconds=60))["job"]

    yield make
    for name in added:
        _remove(cdexp_env, name)


# -- cdexp's own headers are read --------------------------------------------------------------------------------------

async def test_a_real_answers_headers_are_read(call, disk_of):
    label, _ = await disk_of("gaph", {"DOCS/A.TXT": b"a", "B.TXT": b"b"}, "DOCS")
    _, headers = await srv.client.get("disks", "gaph", "volumes", label, "find", params={"pattern": "*.zzz"})
    assert srv._find_unread(headers) and srv._find_partial(headers)
    assert await srv._volume_check("gaph", label, "vista") is None  # the folder can be in the one not read: not "no"
    whole, _ = await disk_of("nogap", {"DOCS/A.TXT": b"a"}, None)
    _, headers = await srv.client.get("disks", "nogap", "volumes", whole, "find", params={"pattern": "*.zzz"})
    assert not srv._find_partial(headers) and await srv._volume_check("nogap", whole, "vista") is False
    cut = type(headers)({"X-Cdexp-Truncated": "1", "X-Cdexp-Unread": "0"})
    assert srv._find_partial(cut) and not srv._find_unread(cut)


# -- item 1: "none" where the folder was never read ---------------------------------------------------------------------

SUMS = ("accounts", "system", "network", "usb", "timezone")


@pytest.mark.parametrize("seen", [True, False])
async def test_an_unread_windows_folder_is_no_none(call, disk_of, monkeypatch, seen):
    name = f"badw{seen}"
    label, job = await disk_of(name, WINDOWS_TREE, "WINDOWS")
    assert job["incomplete"] is True
    if not seen:  # an index built before this server started: only cdexp knows
        srv._incomplete.clear()
    for tool in SUMS:
        out = await call("cdexp_" + tool, disk=name, volume=label)
        assert out["found"] == [] and out["not_read"] is True and out["unread_folders"] == 1, tool
        assert "System32\\config" in out["not_read_note"] and "WINDOWS" not in out["not_read_note"]
        assert "(unread_folders in all)" in out["not_read_note"]
        assert "Building the index again changes nothing" in out["not_read_note"] and "ebuild" not in out["not_read_note"]  # it is damaged
        assert "note" not in out and "none_found_note" not in out
        assert ("index_warning" in out) is seen
    triage = await call("cdexp_triage", disk=name, volume=label)
    assert triage["not_read"] is True and triage["unread_folders"] == 1
    assert triage["not_read_note"] == srv._no_rebuild(srv.TRIAGE_UNREAD_NOTE)
    get = srv.client.get

    async def unanswered(*segments, **more):  # as where the disk's source did not answer: a rebuild can help
        found, headers = await get(*segments, **more)
        return found, {**headers, "X-Cdexp-Note": "1 folder(s) ...; index the volume again to try them again"} if segments[-1] == "find" else headers
    monkeypatch.setattr(srv.client, "get", unanswered)
    monkeypatch.setattr(srv, "UNREAD_HEADER", "x-cdexp-unread")  # (httpx gives lower-case names, once copied)
    again = await call("cdexp_triage", disk=name, volume=label)
    assert again["not_read_note"] == srv.TRIAGE_UNREAD_NOTE
    assert triage["deleted"]["count"] is None and ("index_warning" in triage) is seen


async def test_another_unread_folder_warns_and_keeps_the_answer(call, disk_of):
    label, _ = await disk_of("badd", {**WINDOWS_TREE, "F1.TXT": b"x"}, "DOCS")
    for tool in SUMS:  # the hives here are no hives: the running system's own findings, in error
        out = await call("cdexp_" + tool, disk="badd", volume=label)
        assert out["found"][0]["location"] == "system" and "not_read" not in out and "index_warning" in out, tool
    triage = await call("cdexp_triage", disk="badd", volume=label)
    assert triage["not_read"] is True and triage["deleted"]["count"] is None


async def test_a_volume_read_whole_says_none_and_searches_nothing(call, disk_of, monkeypatch):
    label, _ = await disk_of("good", {"DOCS/A.TXT": b"a"}, None)
    asked, real = [], srv.client.get

    async def get(*segments, params=None):
        asked.append(segments[-1])
        return await real(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    for tool in SUMS:
        out = await call("cdexp_" + tool, disk="good", volume=label)
        assert out["found"] == [] and not {"not_read", "index_warning", "unread_folders"} & set(out), tool
    assert "find" not in asked
    assert "none_found_note" in out
    triage = await call("cdexp_triage", disk="good", volume=label)
    assert triage["deleted"]["count"] == 0 and not {"not_read", "index_warning"} & set(triage)


def _unread(monkeypatch, fs_type, found, unread, note="", exc=None):
    """Mock cdexp: every route gives `found`; an entry under one of `unread` is a 404 with unread true."""
    asked = []

    async def fs(_disk, _volume):
        return fs_type

    async def features():
        return ["accounts", "system", "network", "usb", "timezone", "linux-accounts"]

    async def get(*segments, params=None):
        asked.append((segments[-1], (params or {}).get("path") or (params or {}).get("pattern")))
        if segments[-1] == "entry":
            if exc:
                raise exc
            gone = CdexpApiError(404, "not_found", "x")
            gone.extra = {"unread": params["path"].casefold().startswith(tuple(u.casefold() for u in unread))}
            raise gone
        if segments[-1] == "find":
            return [], {"X-Cdexp-Unread": "1", "X-Cdexp-Note": note}
        return {"found": json.loads(json.dumps(found))}, {}

    monkeypatch.setattr(srv, "_fs_type", fs)
    monkeypatch.setattr(srv, "_features", features)
    monkeypatch.setattr(srv.client, "get", get)
    return asked


NOTE = "7 folder(s) under the volume could not be read when the index was built (/9 folder(s) under the volume): what"
MAC = {"accounts": "/private/var/db/dslocal", "system": "/System/Library", "network": "/Library/Preferences",
       "timezone": "/private/var/db/timezone"}


@pytest.mark.parametrize("fs_type", ["apfs", "hfs"])
@pytest.mark.parametrize("tool", list(MAC))
async def test_macos_own_folders_too(call, monkeypatch, fs_type, tool):
    _unread(monkeypatch, fs_type, [], [MAC[tool]], NOTE)
    out = await call("cdexp_" + tool, disk="mac", volume="1")
    assert out["not_read"] is True and out["unread_folders"] == 7 and "macOS" in out["not_read_note"]
    assert "rebuild: true" in out["not_read_note"]  # cdexp does not say that it is damaged
    _unread(monkeypatch, fs_type, [], ["/Users"], NOTE)
    assert "not_read" not in await call("cdexp_" + tool, disk="mac", volume="1")


async def test_usb_doubts_no_macos_folder(call, monkeypatch):
    asked = _unread(monkeypatch, "apfs", [], ["/"], NOTE)
    assert "not_read" not in await call("cdexp_usb", disk="mac", volume="1")
    assert "entry" not in [route for route, _ in asked]


async def test_winnt_and_an_older_installation_alone(call, monkeypatch):
    older = [{"location": "older installation", "artifact": "/Windows.old/x"}]
    _unread(monkeypatch, "ntfs", older, ["/winnt"], NOTE)
    out = await call("cdexp_network", disk="pc", volume="1")
    assert out["not_read"] is True and out["found"]
    ours = _unread(monkeypatch, "ntfs", [*older, {"location": "system"}], ["/"], NOTE)
    out = await call("cdexp_network", disk="pc", volume="1")
    assert "not_read" not in out and [route for route, _ in ours] == ["network"]


@pytest.mark.parametrize("finding", [{"system": "linux"}, {"system": "macos"}, {"source": "Android property"}])
async def test_a_current_system_of_another_kind_is_asked_nothing_more(monkeypatch, finding):
    asked = _unread(monkeypatch, "ntfs", [], ["/"], NOTE)
    srv._journal_looked.add(("pc", "1"))  # its journal asked about before, as once for every volume
    assert await srv._unread_doubt("pc", "1", "timezone", [finding]) == {} and asked == []


async def test_a_count_cdexp_does_not_give_is_left_out(call, monkeypatch):
    _unread(monkeypatch, "ntfs", [], ["/windows"], "/a " + NOTE)  # a folder's name, not cdexp's count
    out = await call("cdexp_accounts", disk="pc", volume="1")
    assert out["not_read"] is True and "unread_folders" not in out and "unread_folders" not in out["not_read_note"]


@pytest.mark.parametrize("tool", ["system", "network"])
@pytest.mark.parametrize("fs_type", ["ext", "zfs"])
async def test_linux_keeps_its_own_note(call, monkeypatch, tool, fs_type):
    asked = _unread(monkeypatch, fs_type, [], ["/"], NOTE)
    out = await call("cdexp_" + tool, disk="web", volume="1")
    assert "not_read" not in out and out["etc_note"].startswith("this index may not have read /etc")
    assert not [path for route, path in asked if route == "entry" and "config" in path]


@pytest.mark.parametrize("tool", SUMS)
async def test_while_the_source_waits_no_folder_is_asked_for(call, monkeypatch, tool):
    from test_layout_wait import SKIPPED, _cdexp
    asked = _cdexp(monkeypatch, SKIPPED, list(SUMS), {tool: {"found": []}})
    out = await call("cdexp_" + tool, disk="pc", volume="1")
    assert out["etc_note"] == srv.ETC_WAITING_NOTE and "not_read" not in out
    assert not [s for s in asked if s[-1] in ("entry", "find")]


async def test_the_check_never_fails_the_call(call, monkeypatch):
    _unread(monkeypatch, "ntfs", [], [], exc=RuntimeError("x"))
    assert (await call("cdexp_usb", disk="pc", volume="1"))["found"] == []


async def test_triage_counts_are_floors_where_a_folder_was_unread(call, disk_of):
    label, _ = await disk_of("gone", {"DOCS/A.TXT": b"a", "G1.TXT": b"x", "RECYCLED/INFO2": b"\5" + b"\0" * 900}, "DOCS")
    real = srv.client.get

    async def get(*segments, params=None):
        rows, headers = await real(*segments, params=params)
        if segments[-1] == "find" and (params or {}).get("deleted") == "only":
            rows = [{"path": "/G0.TXT", "deleted": True}]
        elif segments[-1] == "find" and (params or {}).get("with") == "truncated-times":
            rows = [{"path": "/G1.TXT"}, {"path": "/G2.TXT"}]
        return rows, headers

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(srv.client, "get", get)
        out = await call("cdexp_triage", disk="gone", volume=label)
    assert out["deleted"]["count"] == "at least 1" and out["recycle_bin"]["index_files"] == "at least 1"
    assert out["anomalies"]["truncated-times"]["count"] == "at least 2"


async def test_a_build_seen_with_gaps_counts_where_cdexp_sends_no_flag(call, disk_of):
    label, _ = await disk_of("oldc", {"DOCS/A.TXT": b"a", "B.TXT": b"b"}, "DOCS")
    real = srv.client.get

    async def get(*segments, params=None):  # a cdexp before find-unread-anywhere; its find stopped at the limit
        rows, headers = await real(*segments, params=params)
        cut = (params or {}).get("deleted") == "only"
        return rows, ({"X-Cdexp-Truncated": "1" if cut else "0", "X-Cdexp-Unread": "0"}
                      if segments[-1] == "find" else headers)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(srv.client, "get", get)
        out = await call("cdexp_triage", disk="oldc", volume=label)
    assert out["not_read"] is True and out["unread_folders"] == 1 and out["deleted"]["count"] == "more than 0"


async def test_triage_leaves_out_a_count_not_known(call, disk_of):
    label, _ = await disk_of("noct", {"DOCS/A.TXT": b"a", "B.TXT": b"b"}, "DOCS")
    srv._incomplete.clear()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(srv, "_UNREAD_FOLDERS", srv.re.compile("(never)"))
        out = await call("cdexp_triage", disk="noct", volume=label)
    assert out["not_read"] is True and "unread_folders" not in out


async def test_usb_on_linux_has_no_etc_to_doubt(call, monkeypatch):
    _unread(monkeypatch, "ext", [], ["/"], NOTE)
    assert "etc_note" not in await call("cdexp_usb", disk="web", volume="1")


async def test_the_doubt_has_room_on_every_full_page(monkeypatch):
    for fill in range(0, 20_000, 300):  # each leaves another amount of the page over after the cut
        found = {"location": "elsewhere", "owner": "x" * fill, "users": [{"name": "x" * 100} for _ in range(600)]}
        _unread(monkeypatch, "ntfs", [found], ["/windows"], NOTE)
        out = await srv._windows_findings("pc", "1", "accounts", frozenset(), ("users",))
        out.pop("_untrusted")
        assert out["not_read"] is True and srv._size(out) <= srv.PAGE_BUDGET - 2000, fill


# -- item 2: the comparison with a shadow copy never costs the installation ----------------------------------------------

def _program(i, pad=""):
    return {"key": "{%08d-1111-2222-3333-444444444444}" % i, "name": f"Program number {i} Redistributable{pad}",
            "version": f"1.{i}", "publisher": "Some Publisher Corporation", "install_date": None,
            "install_location": f"C:\\Program Files\\Program number {i}", "written": 1300000000000000000, "wow64": False}


def _compared(monkeypatch, each, programs=120, installations=1, pad="", copies=("0@vss1",)):
    """cdexp's system answers: `programs` programs, and against a shadow copy `each` added and `each` removed."""
    asked = []

    async def nothing(*_a, **_k):
        return {}

    async def get(*segments, params=None):
        asked.append((segments, params))
        if segments == ("info",):
            return {"features": ["system", srv.SYSTEM_AGAINST_FEATURE]}, {}
        if len(segments) == 2:
            return {"volumes": [{"label": label, "fs_type": "ntfs"} for label in ("0", *copies)]}, {}
        if segments[-1] == "entry":
            return {"path": "/"}, {}
        found = [{"location": "system", "product_name": "Windows 10 Pro", "last_logon": {"user": "alex"},
                  "programs": [_program(i) for i in range(programs)]} for _ in range(installations)]
        for finding in found if (params or {}).get("against") else []:
            finding["programs_against"] = {
                "volume": params["against"], "added": [_program(i, pad) for i in range(each)],
                "removed": [_program(1000 + i, pad) for i in range(each)], "changed": [], "duplicates": []}
        return {"found": found}, {}

    monkeypatch.setattr(srv, "_sticky_present", nothing)
    monkeypatch.setattr(srv, "_offer_on", nothing)
    monkeypatch.setattr(srv.client, "get", get)
    return asked


async def _read_on(call, out, section, key):
    """Every item of a list of the first finding, by rest_calls from the whole answer's own part of it."""
    items = list(key(out["found"][0]))
    rest = [c for c in out.get("rest_calls", []) if c["arguments"]["section"] == section]
    while rest:
        assert rest[0]["tool"] == "cdexp_system" and rest[0]["arguments"]["offset"] == len(items)
        page = await call("cdexp_system", **rest[0]["arguments"])
        assert srv._size(page) <= srv.PAGE_BUDGET
        items += page["found"][0][section]
        rest = page.get("rest_calls", [])
    return items


@pytest.mark.parametrize("each", [10, 30, 40, 50, 100])
async def test_a_long_comparison_keeps_the_installation(call, monkeypatch, each):
    _compared(monkeypatch, each)
    out = await call("cdexp_system", disk="pc", volume="0")
    finding = out["found"][0]
    assert finding["product_name"] == "Windows 10 Pro" and finding["last_logon"] == {"user": "alex"}
    assert finding["programs"] and "oversized" not in finding and srv._size(out) <= srv.PAGE_BUDGET
    against = finding["programs_against"]
    assert against["added"] and against["removed"] and srv._size(against) <= srv.AGAINST_ROOM
    for key in ("added", "removed"):
        assert against.get(f"{key}_total", len(against[key])) == each
    assert out["rest_calls_note"] == srv.ACCOUNTS_REST_NOTE
    names = [p["name"] for p in await _read_on(call, out, "programs", lambda f: f["programs"])]
    assert names == [_program(i)["name"] for i in range(120)]
    gone = await _read_on(call, out, "programs_removed", lambda f: f["programs_against"]["removed"])
    assert [p["key"] for p in gone] == [_program(1000 + i)["key"] for i in range(each)]


async def test_several_installations_and_long_names_share_the_room(call, monkeypatch):
    _compared(monkeypatch, 60, programs=3, installations=4, pad="x" * 3000)
    out = await call("cdexp_system", disk="pc", volume="0")
    assert srv._size(out) <= srv.PAGE_BUDGET and len(out["found"]) == 4
    assert all(f["product_name"] == "Windows 10 Pro" and len(f["programs"]) == 3 for f in out["found"])
    assert sum(srv._size(f["programs_against"]) for f in out["found"]) <= srv.AGAINST_ROOM
    added = next(c["arguments"] for c in out["rest_calls"] if c["arguments"]["section"] == "programs_added")
    assert added["offset"] == min(len(f["programs_against"]["added"]) for f in out["found"])


async def test_a_short_answer_has_no_rest(call, monkeypatch):
    _compared(monkeypatch, 2, programs=3)
    out = await call("cdexp_system", disk="pc", volume="0")
    assert "rest_calls" not in out and len(out["found"][0]["programs_against"]["added"]) == 2


async def test_a_section_reads_one_list(call, monkeypatch):
    asked = _compared(monkeypatch, 3, programs=4)
    out = await call("cdexp_system", disk="pc", volume="0", section="programs", offset=3)
    assert [p["name"] for p in out["found"][0]["programs"]] == [_program(3)["name"]]
    assert "last_logon" not in out["found"][0] and out["found"][0]["programs_total"] == 4
    assert "programs_against_note" not in out and "compare_with" not in out
    assert asked[-1][1] is None or not asked[-1][1].get("against")
    out = await call("cdexp_system", disk="pc", volume="0", section="programs_added")
    assert len(out["found"][0]["programs_added"]) == 3 and "programs" not in out["found"][0]
    assert out["programs_against_note"] == srv.PROGRAMS_AGAINST_NOTE.format(label="0@vss1")


async def test_a_section_needs_what_it_reads(call, monkeypatch):
    _compared(monkeypatch, 3, copies=())
    with pytest.raises(Exception, match="comparison with a shadow copy"):
        await call("cdexp_system", disk="pc", volume="0", section="programs_removed")
    with pytest.raises(Exception, match="offset needs section"):
        await call("cdexp_system", disk="pc", volume="0", offset=5)
    _compared(monkeypatch, 3)

    async def undeclared(_feature):
        return False

    monkeypatch.setattr(srv, "_declared", undeclared)
    with pytest.raises(Exception, match="comparison with a shadow copy"):
        await call("cdexp_system", disk="pc", volume="0", section="programs_removed")


async def test_the_calls_for_the_rest_have_room_on_every_full_page(call, monkeypatch):
    _compared(monkeypatch, 10, programs=30)
    real = srv.client.get
    fill, cut = 0, 0

    async def get(*segments, params=None):
        data, headers = await real(*segments, params=params)
        for finding in data.get("found") or []:
            finding["owner"] = "x" * fill
        return data, headers

    monkeypatch.setattr(srv.client, "get", get)
    for fill in range(20_000, 27_000, 100):  # each leaves another amount of the page over after the cut
        out = await call("cdexp_system", disk="pc", volume="0")
        cut += "rest_calls" in out
        assert srv._size(out) <= srv.PAGE_BUDGET, fill
    assert cut


# -- item 3: the last boots are the last of all --------------------------------------------------------------------------

@pytest.fixture
def add(call, cdexp_env):
    added = []

    async def go(name, path):
        _add(cdexp_env, name, path)
        added.append(name)
        await call("cdexp_index_volume", disk=name, volume="0", wait_seconds=60)

    yield go
    for name in added:
        _remove(cdexp_env, name)


async def test_the_last_boots_are_the_last_of_all(call, add, tmp_path):
    from datetime import datetime, timedelta
    times = [datetime(2020, 1, 1) + timedelta(hours=8 * i) for i in range(300)]
    log = "".join(f"{t:%b} {t.day:2d} {t:%H:%M:%S} web kernel: [    0.000000] Linux version 4.15.0-{i}-generic (b@l) #1\n"
                  for i, t in enumerate(times))
    await add("manyboots", _archive(tmp_path / "l.tar", {
        "etc/os-release": (b'ID=debian\nPRETTY_NAME="Debian"\n', 1.6e9), "etc/passwd": (b"root:x:0:0:r:/root:/bin/sh\n", 1.6e9),
        "var/log/kern.log": (log.encode(), datetime(2020, 12, 30).timestamp())}))
    out = await call("cdexp_system", disk="manyboots", volume="0")
    finding = next(f for f in out["found"] if f.get("system") == "linux")
    shown = [b["kernel"] for b in finding["boots"]]
    assert shown == [f"4.15.0-{i}-generic" for i in (*range(5), *range(285, 300))] and finding["boots_total"] == 300
    assert "the last 15 of 300" in finding["boots_note"]
    rest = next(c["arguments"] for c in out["rest_calls"] if c["arguments"]["section"] == "boots")
    page = await call("cdexp_system", **rest)
    boots = next(f for f in page["found"] if f.get("system") == "linux")
    assert boots["boots"][0]["kernel"] == "4.15.0-5-generic" and boots["boots_total"] == 300
    assert page["rest_calls"][0]["arguments"]["offset"] == 5 + len(boots["boots"])


async def test_the_edge_boots_are_never_halved(call, monkeypatch):
    _compared(monkeypatch, 0, copies=())
    real = srv.client.get

    async def get(*segments, params=None):
        data, headers = await real(*segments, params=params)
        if segments[-1] == "system":
            data["found"] = [{"system": "linux", "boots": [{"logged": str(i), "kernel": "k" * 1500} for i in range(20)],
                              "kernels": [{"version": "v" * 900} for _ in range(12)]}]
        return data, headers

    monkeypatch.setattr(srv.client, "get", get)
    found = (await call("cdexp_system", disk="web", volume="0"))["found"][0]
    assert [b["logged"] for b in found["boots"]] == [str(i) for i in range(20)] and "boots_note" not in found
    assert found["kernels_total"] == 12


# -- item 4: unpaired volumes counted, and the newest kept, before the page's cut ------------------------------------------

def _hives(tmp_path, script: str) -> dict:
    before = "import sys\nsys.path.insert(0, sys.argv[2])\nimport hivewriter as hw\nout = sys.argv[1]\n"
    subprocess.run([str(CDEXP_PYTHON), "-I", "-c", before + script, str(tmp_path), str(FIXTURES.parent)], check=True,
                   capture_output=True)
    return {f"Windows/System32/config/{name}": ((tmp_path / name).read_bytes(), 1.6e9) for name in ("SYSTEM", "SOFTWARE")}


STICKS = """
s = hw.Key("ROOT"); s.key("Select").value("Current", hw.REG_DWORD, 1); s.key("ControlSet001").key("Enum").key("USBSTOR")
w = hw.Key("ROOT"); names = w.key("Microsoft").key("Windows NT").key("CurrentVersion").key("EMDMgmt")
for i in range(COUNT): names.key("ABCD__STICK%d_%d" % (i, 1000 + i), 130000000000000000 + i * 10**10)
open(out + "/SYSTEM", "wb").write(hw.hive(s)); open(out + "/SOFTWARE", "wb").write(hw.hive(w))
"""


@pytest.mark.skipif(not (FIXTURES.parent / "hivewriter.py").is_file(), reason="needs cdexp's hivewriter")
async def test_every_unpaired_volume_is_counted_and_the_newest_listed(call, add, tmp_path):
    await add("sticks", _archive(tmp_path / "u.tar", _hives(tmp_path, STICKS.replace("COUNT", "160"))))
    out = await call("cdexp_usb", disk="sticks", volume="0")
    listed = out["found"][0]["volume_names"]
    assert out["unpaired_volumes"] == 160 == out["found"][0]["volume_names_total"] and len(listed) < 160
    assert [v["label"] for v in listed] == [f"STICK{159 - i}" for i in range(len(listed))]
    assert out["order_note"] == srv.USB_ORDER_NOTE and srv._unpaired_seen[("sticks", "0")] == 160


def _usb_answer(monkeypatch, finding):
    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": ["usb"]}, {}
        if segments == ("jobs",):
            return [], {}
        return {"found": [{"location": "system", **json.loads(json.dumps(finding))}]}, {}

    monkeypatch.setattr(srv.client, "get", get)


async def test_unpaired_ones_all_cut_off_are_still_counted(call, monkeypatch):
    volumes = [{"label": f"P{i}", "written": 2000 + i, "pad": "x" * 200} for i in range(200)]
    volumes += [{"label": f"U{i}", "written": None if i else 1000, "unpaired": "no device", "pad": "x" * 200}
                for i in range(3)]
    _usb_answer(monkeypatch, {"volume_names": volumes})
    out = await call("cdexp_usb", disk="pc", volume="0")
    assert not any(v.get("unpaired") for v in out["found"][0]["volume_names"]) and out["unpaired_volumes"] == 3
    assert out["unpaired_note"].startswith(srv.UNPAIRED_NOTE)


async def test_a_short_usb_answer_keeps_cdexps_order(call, monkeypatch):
    _usb_answer(monkeypatch, {"volume_names": [{"label": "A", "written": 1}, {"label": "B", "written": 2}]})
    out = await call("cdexp_usb", disk="pc", volume="0")
    assert [v["label"] for v in out["found"][0]["volume_names"]] == ["A", "B"] and "order_note" not in out


def test_newest_first_takes_an_entrys_latest_time_and_leaves_the_rest():
    big = 1300000000000000000
    data = {"found": [{"devices": [{"n": 1, "installed": big}, {"n": 2, "installed": 5, "last_arrival": str(big + 1)},
                                   {"n": 3}, {"n": 4, "installed": "03/14/2019"}, "odd"],
                       "mounted": [{"n": 1}, {"n": 2}], "volume_names": None}, "odd"]}
    srv._newest_first(data)
    assert [d["n"] if isinstance(d, dict) else d for d in data["found"][0]["devices"]] == [2, 1, 3, 4, "odd"]
    assert data["found"][0]["mounted"] == [{"n": 1}, {"n": 2}]


# -- item 5: what was learned of a disk is not told of another given its name ----------------------------------------------

STICKY = "Users/bo/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt"


@pytest.mark.skipif(not (FIXTURES.parent / "hivewriter.py").is_file(), reason="needs cdexp's hivewriter")
async def test_a_name_given_to_another_disk_starts_anew(call, cdexp_env, tmp_path):
    first = _archive(tmp_path / "a.tar", _hives(tmp_path, STICKS.replace("COUNT", "1")))
    plain = _archive(tmp_path / "b.tar", {"readme.txt": (b"no windows here", 1.6e9)})
    notes = _archive(tmp_path / "c.tar", {STICKY: (b"\xd0\xcf\x11\xe0" + b"\0" * 600, 1.6e9)})

    async def index():
        await call("cdexp_index_volume", disk="evid", volume="0", rebuild=True, wait_seconds=60)

    async def swap(path):
        _remove(cdexp_env, "evid")
        _add(cdexp_env, "evid", path)
        await call("cdexp_disk_info", disk="evid", refresh=True)

    _add(cdexp_env, "evid", first)
    try:
        await index()
        assert (await call("cdexp_usb", disk="evid", volume="0"))["unpaired_volumes"] == 1
        assert "sticky_notes" not in await call("cdexp_triage", disk="evid", volume="0")
        srv._search_pace[("evid", "0")] = srv._search_pace[("other", "0")] = 1.0
        await swap(plain)
        assert ("evid", "0") not in srv._unpaired_seen and ("evid", "0") not in srv._search_pace
        assert srv._search_pace.pop(("other", "0")) == 1.0
        await index()
        assert "sticky_notes" not in await call("cdexp_triage", disk="evid", volume="0")
        await swap(notes)
        await index()
        assert "sticky_notes" in await call("cdexp_triage", disk="evid", volume="0")
    finally:
        _remove(cdexp_env, "evid")


INFO = {"description": "/a.dd", "size": 9, "image": "raw", "vhd": None, "evidence": [], "partition_table": {},
        "volumes": [{"label": "0"}]}


def test_the_identity_of_a_disk():
    same = srv._disk_identity(INFO)
    assert srv._disk_identity({**INFO, "volumes": [], "written_bytes": 3}) == same  # an unlock's, not the image's
    for key in srv.DISK_IDENTITY:
        assert srv._disk_identity({**INFO, key: "other"}) != same, key
    assert srv._disk_identity({**INFO, "layout_skipped": True}) is None and srv._disk_identity([]) is None
    assert srv._disk_identity({"volumes": []}) is None
    assert srv._disk_identity({**INFO, "description": "\udcff"})  # a name that is not text


def _fill(monkeypatch):
    """One entry for disk pc and one for disk other in every memory _forget_disk_facts drops from; their names."""
    def pair(key):
        return {key("pc"): 1, key("other"): 1}

    filled = {
        **{n: pair(lambda d: (d, "0")) for n in (
            "_search_pace", "_nonzero_pace", "_mft_pace", "_probed_pace", "_file_seconds", "_files_run", "_files_probed", "_lnk_pace",
            "_journal_pace", "_unpaired_seen", "_index_newest")},
        **{n: pair(lambda d: (1, d, "0")) for n in ("_exfat_bitmap", "_ranges", "_clock_affected", "_typed_documents",
                                                    "_probe_failed")},
        "_listed_deleted": pair(lambda d: (1, d, "0", "ext-deleted")), "_entry_pages": pair(lambda d: ("f", d, "0", "")),
        "_has_cache": pair(lambda d: (1, d, "0", "vista")), "_has_facts": pair(lambda d: (1, d, "0", "x")),
        "_ls_indexed": pair(lambda d: (d, "0", "/")), "_prefetch_pace": pair(lambda d: d),
        "_waiting_last": pair(lambda d: d), "_cost_tokens": {"t1": ("index", "pc", "0"), "t2": ("index", "other", "0")},
        "_sides_cache": {("pc", "0", "x", "0"): 1, ("x", "0", "pc", "0"): 1, ("other", "0", "x", "0"): 1},
        "_grep_costly": {srv._grep_binding(d, "0", {}): None for d in ("pc", "other")},
        "_tool_flags": {("accounts", "pc", "0"): {}, ("accounts-moved", "pc", "0"): {}, ("accounts", "other", "0"): {}},
        "_incomplete": {("pc", "0"): {"index_job": "1-5"}, ("pc", "1"): {"index_job": "2-5"},
                        ("other", "0"): {"index_job": "1-6"}},
        "_prefetch_stopped": {("pc", "0"): "1-5", ("other", "0"): "1-6"}, "_prefetch_cleared": {("pc", "0"), ("other", "0")},
        "_index_beside_seen": {("pc", "0"): {"index_job": "1-5"}, ("pc", "2"): {"index_job": "2-7"},
                               ("other", "0"): {"index_job": "1-6"}}}
    for name, value in filled.items():
        monkeypatch.setattr(srv, name, value)
    return filled


def test_another_image_behind_the_name_drops_every_memory_of_the_first(monkeypatch):
    filled = _fill(monkeypatch)
    before = json.dumps({k: sorted(map(str, v)) for k, v in filled.items()})
    monkeypatch.setattr(srv, "_generation_now", lambda: 1)
    srv._know_disk("pc", INFO)
    srv._know_disk("pc", {"layout_skipped": True})  # says nothing of which image it is
    srv._know_disk("pc", INFO)
    assert json.dumps({k: sorted(map(str, v)) for k, v in filled.items()}) == before
    srv._know_disk("pc", {**INFO, "size": 10})
    for memory, held in filled.items():
        assert not [k for k in held if "pc" in str(k) or "pc" in str(held[k] if isinstance(held, dict) else "")], memory
        assert held, memory  # the other disk's stays


def test_after_a_restart_the_new_disks_own_build_is_kept(monkeypatch):
    filled = _fill(monkeypatch)
    monkeypatch.setattr(srv, "_generation_now", lambda: 1)
    srv._know_disk("pc", INFO)
    monkeypatch.setattr(srv, "_generation_now", lambda: 2)
    filled["_prefetch_stopped"][("pc", "3")] = "2-9"
    srv._know_disk("pc", {**INFO, "size": 10})
    assert set(filled["_incomplete"]) == {("pc", "1"), ("other", "0")}
    assert set(filled["_index_beside_seen"]) == {("pc", "2"), ("other", "0")}
    assert set(filled["_prefetch_stopped"]) == {("pc", "3"), ("other", "0")}


async def test_a_refresh_and_a_new_build_forget_what_the_index_showed(monkeypatch):
    filled = _fill(monkeypatch)
    async with srv._watch_parse("GET", ("disks", "pc")) as seen:
        seen["data"] = INFO
    assert (1, "pc", "0", "vista") in filled["_has_cache"]
    async with srv._watch_parse("GET", ("disks", "pc"), {"refresh": 1}) as seen:
        seen["data"] = INFO
    assert (1, "pc", "0", "vista") not in filled["_has_cache"] and ("pc", "0") in filled["_search_pace"]
    async with srv._watch_parse("GET", ("disks", "pc"), {"refresh": 1}) as seen:
        seen["data"] = {**INFO, "description": "/b.dd"}
    assert ("pc", "0") not in filled["_search_pace"]
    _fill(monkeypatch)
    srv._has_cache[(1, "pc", "1", "vista")] = True
    monkeypatch.setattr(srv, "_index_newest", {})
    job = {"id": "1-9", "status": "done", "disk": "pc", "volume": "0", "finished": 5.0, "message": "Indexed"}
    srv._index_seen(job)
    assert (1, "pc", "0", "vista") not in srv._has_cache and (1, "pc", "1", "vista") in srv._has_cache
    srv._has_cache[(1, "pc", "0", "vista")] = True
    srv._index_seen(job)  # the same build read again
    assert (1, "pc", "0", "vista") in srv._has_cache


async def test_closing_a_disk_forgets_it(call, monkeypatch):
    async def get(*_segments, **_k):
        return [{"name": "pc", "transient": True}], {}

    async def request(*_a, **_k):
        return {}, {}

    filled = _fill(monkeypatch)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "request", request)
    await call("cdexp_close_inner", disk="pc")
    assert ("pc", "0") not in filled["_incomplete"] and ("pc", "0") not in filled["_lnk_pace"]
    assert ("accounts", "pc", "0") in filled["_tool_flags"]  # still to be reported


async def test_no_unpaired_volume_now_is_none_remembered(call, monkeypatch):
    srv._unpaired_seen[("pc", "0")] = 4
    _usb_answer(monkeypatch, {"volume_names": []})
    await call("cdexp_usb", disk="pc", volume="0")
    assert ("pc", "0") not in srv._unpaired_seen


# -- item 6: a long note keeps its text, author and time -------------------------------------------------------------------

def _notes(monkeypatch, lines):
    async def get(*segments, params=None):
        return ({"features": [srv.CASE_NOTES_FEATURE]} if segments == ("info",) else json.loads(json.dumps(lines))), {}

    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)
    monkeypatch.setattr(srv.client, "get", get)


@pytest.mark.parametrize("text", ["".join(chr(97 + i % 26) for i in range(45_000)), "\u20ac\"\n" * 21_000, "\0" * 65_000],
                         ids=["ascii", "wide", "nul"])
async def test_a_long_note_is_read_in_parts(call, monkeypatch, text):
    _notes(monkeypatch, [{"seq": 3, "event": "note", "text": "first"},
                         {"seq": 4, "event": "note", "at": "2026-12-01T10:00:00Z", "written_by": "x", "text": text},
                         {"seq": 5, "event": "note", "text": "short"}])
    out = await call("cdexp_case_notes")
    assert [line["seq"] for line in out["lines"]] == [3] and out["next_offset"] == 1 and "text_cut_note" not in out
    got, arguments = "", {"offset": 1}
    while arguments:
        out = await call("cdexp_case_notes", **arguments)
        line = out["lines"][0]
        assert (line["seq"], line["at"], line["written_by"]) == (4, "2026-12-01T10:00:00Z", "x")
        assert line["text_cut"] is True and line["text_chars"] == len(text) and line["text_from"] == len(got)
        assert srv.PAGE_BUDGET - 6000 < srv._size(out) <= srv.PAGE_BUDGET or "text_rest_call" not in out
        assert out["text_cut_note"] == srv.CASE_TEXT_CUT_NOTE and out["next_offset"] == 2 and len(out["lines"]) == 1
        got += line["text"]
        arguments = out.get("text_rest_call", {}).get("arguments")
    assert got == text
    past = await call("cdexp_case_notes", offset=1, text_offset=len(text) + 9)
    assert past["lines"][0]["text"] == "" and "text_rest_call" not in past
    assert (await call("cdexp_case_notes", offset=2))["lines"] == [{"seq": 5, "event": "note", "text": "short"}]


async def test_a_long_path_leaves_the_notes_text_room(call, monkeypatch):
    item = {"disk": "pc", "path": "/" + "p\u202e" * 16_000, "size": 3}
    _notes(monkeypatch, [{"seq": 1, "event": "bookmark", "at": "t", "text": "why it matters", "item": item}])
    out = await call("cdexp_case_notes")
    line = out["lines"][0]
    assert line["text"] == "why it matters" and line["at"] == "t" and line["item"]["size"] == 3
    assert srv.TRIM_CUT.strip() in line["item"]["path"] and srv._size(out) <= srv.PAGE_BUDGET
    _notes(monkeypatch, [{"seq": 1, "event": "bookmark", "item": item}])
    line = (await call("cdexp_case_notes"))["lines"][0]
    assert line["seq"] == 1 and "text" not in line


async def test_a_long_path_and_a_long_text_share_a_page(call, monkeypatch):
    _notes(monkeypatch, [{"seq": 1, "event": "bookmark", "text": "t" * 60_000, "item": {"path": "/" + "p\u202e" * 16_000}}])
    out = await call("cdexp_case_notes")
    assert out["text_rest_call"] and srv._size(out) <= srv.PAGE_BUDGET


async def test_a_short_text_is_read_from_an_offset_too(call, monkeypatch):
    _notes(monkeypatch, [{"seq": 1, "event": "note", "text": "abcdef"}, {"seq": 2, "event": "note", "text": "next"}])
    out = await call("cdexp_case_notes", text_offset=4)
    assert out["lines"] == [{"seq": 1, "event": "note", "text_cut": True, "text_from": 4, "text_chars": 6, "text": "ef"}]
    assert "text_rest_call" not in out and out["next_offset"] == 1


@pytest.mark.parametrize("hidden", [5000, 12_200])  # 12,200: the line fits, and with the path's escaped form it does not
@pytest.mark.parametrize("text", ["why it matters", "t" * 60_000], ids=["short", "long"])
async def test_a_paths_escaped_form_counts_too(call, monkeypatch, text, hidden):
    _notes(monkeypatch, [{"seq": 1, "event": "bookmark", "text": text, "item": {"path": "/" + "\u202e" * hidden}}])
    out = await call("cdexp_case_notes")
    line = out["lines"][0]
    assert line["seq"] == 1 and text.startswith(line["text"]) and len(line["text"]) >= 14
    assert "oversized" not in line and srv._size(out) <= srv.PAGE_BUDGET


# -- item 7: a Recycle Bin of more files than cdexp's find gives ------------------------------------------------------------

async def test_more_recycled_files_than_a_find_gives(call, add, tmp_path):
    await add("bigbin", _archive(tmp_path / "b.tar", {
        f"$Recycle.Bin/S-1-5-21-1-2-3-1001/$I{i:06d}.txt": (b"\2" + b"\0" * 30, 1.6e9) for i in range(5010)}))
    assert (await call("cdexp_triage", disk="bigbin", volume="0"))["recycle_bin"]["index_files"] == "at least 5000"


async def test_a_bin_listed_whole_is_a_number(call, add, tmp_path):
    await add("smallbin", _archive(tmp_path / "s.tar", {"$Recycle.Bin/S-1/$I000001.txt": (b"\2" + b"\0" * 30, 1.6e9)}))
    assert (await call("cdexp_triage", disk="smallbin", volume="0"))["recycle_bin"]["index_files"] == 1


async def test_either_find_cut_off_makes_the_count_a_floor(call, add, tmp_path, monkeypatch):
    await add("cutbin", _archive(tmp_path / "s.tar", {"$Recycle.Bin/S-1/$I000001.txt": (b"\2" + b"\0" * 30, 1.6e9),
                                                      "RECYCLER/S-1/INFO2": (b"\5" + b"\0" * 30, 1.6e9)}))
    real = srv.client.get

    async def get(*segments, params=None):
        rows, headers = await real(*segments, params=params)
        return rows, {"X-Cdexp-Truncated": "1"} if (params or {}).get("pattern") == "INFO2" else headers

    monkeypatch.setattr(srv.client, "get", get)
    assert (await call("cdexp_triage", disk="cutbin", volume="0"))["recycle_bin"]["index_files"] == "at least 2"


def test_a_name_given_to_another_image_retires_the_first_ones_runs(monkeypatch):
    # The join of hunt 3's item 5 with hunt 4's item 6: the first image's runs cover nothing on the second.
    now = {"generation": 1}
    monkeypatch.setattr(srv, "_generation_now", lambda: now["generation"])
    srv._know_disk("pc", INFO)
    srv._remember_run("1-1", "pc", "0", "timeline", {})
    srv._know_disk("pc", INFO)  # the same image: nothing changes
    assert srv._runs["1-1"][0] == "pc" and not srv._closed_jobs
    srv._know_disk("pc", {**INFO, "size": 10})
    assert srv._runs["1-1"][0] != "pc" and srv._closed_jobs == {"1-1"}
    # After a restart of cdexp a run can come before the first answer that shows the change: it is the new image's.
    srv._remember_run("1-2", "pc", "0", "timeline", {})
    now["generation"] = 2
    srv._remember_run("2-1", "pc", "0", "timeline", {})
    srv._know_disk("pc", {**INFO, "size": 11})
    assert srv._runs["1-2"][0] != "pc" and srv._runs["2-1"][0] == "pc" and srv._closed_jobs == {"1-1", "1-2"}
