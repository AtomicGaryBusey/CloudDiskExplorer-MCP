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
async def test_an_unread_windows_folder_is_no_none(call, disk_of, seen):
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
        assert "note" not in out and "none_found_note" not in out
        assert ("index_warning" in out) is seen
    triage = await call("cdexp_triage", disk=name, volume=label)
    assert triage["not_read"] is True and triage["unread_folders"] == 1
    assert triage["not_read_note"] == srv.TRIAGE_UNREAD_NOTE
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
