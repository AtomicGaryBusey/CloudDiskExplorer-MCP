"""Backlog of 2026-12-23: a registry value read in parts, links in the file tools, find's folder note, and a time search
that matches nothing in a log."""
import json
import random
import subprocess

import pytest

import clouddiskexplorer_mcp.server as srv
from conftest import CDEXP, CDEXP_PYTHON, FIXTURES, ToolFailed, _archive
from test_adopt1109 import _features

# -- hunt 2 item 3: a registry value of any size, in parts ---------------------------------------------------------

BLOB = bytes(range(256)) * 48  # 12,288 bytes: twice that in hex is more than the values' half of a page
# Under 16 KB as stored (the hive writer's limit), over the values' room as sent. An ASCII letter first: cdexp's reader
# (dissect.regf) takes a text whose first character is past U+00FF for Latin-1, and cuts it at a NUL byte.
TEXT = "a" + ("漢" * 7 + "\U0001f600") * 880
LIST = ["C:\\Program Files\\" + "x" * 90 + str(i) for i in range(70)]
HIVE = """
import json, sys
sys.path.insert(0, sys.argv[2])
import hivewriter as hw
want = json.load(sys.stdin)
root = hw.Key("ROOT")
key = root.key("Big")
key.value("Blob", hw.REG_BINARY, bytes.fromhex(want["blob"]))
key.value("small", hw.REG_SZ, "x")
root.key("One").value("Text", hw.REG_SZ, want["text"])
root.key("Two").value("List", 7, "".join(s + chr(0) for s in want["list"] + [""]).encode("utf-16-le"))
open(sys.argv[1], "wb").write(hw.hive(root))
"""


@pytest.fixture(scope="module")
def regdisk(cdexp_env, tmp_path_factory):
    work = tmp_path_factory.mktemp("bigreg")
    subprocess.run([str(CDEXP_PYTHON), "-I", "-c", HIVE, str(work / "HIVE"), str(FIXTURES.parent)], check=True, text=True,
                   input=json.dumps({"blob": BLOB.hex(), "text": TEXT, "list": LIST}))
    image = _archive(work / "bigreg.tar", {"HIVE": ((work / "HIVE").read_bytes(), 1339009491)})
    subprocess.run([str(CDEXP), "add", "bigreg", str(image)], env=cdexp_env, check=True, capture_output=True)
    yield "bigreg"
    subprocess.run([str(CDEXP), "remove", "bigreg"], env=cdexp_env, capture_output=True)  # other files list the saved disks


async def _joined(call, arguments):
    """Every part's data joined by the read_calls, and the parts themselves."""
    parts = []
    while arguments:
        out = await call("cdexp_registry", **arguments)
        assert srv._size(out) <= srv.PAGE_BUDGET and "cdexp_stat" not in json.dumps(out)
        part, = out["values"]
        assert part["data_offset"] == (parts[-1]["next_data_offset"] if parts else 0)
        parts.append(part)
        assert (part["next_data_offset"] is None) == ("read_call" not in part)
        arguments = part.get("read_call", {}).get("arguments")
        assert len(parts) < 100
    assert sum(p["data_bytes_shown"] for p in parts) == parts[0]["data_bytes"]
    return "".join(p["data"] for p in parts), parts


async def test_a_large_registry_values_parts_joined_are_the_value(call, regdisk):
    await call("cdexp_index_volume", disk=regdisk, volume="0", wait_seconds=60)
    where = {"disk": regdisk, "volume": "0", "hive": "/HIVE"}
    page = await call("cdexp_registry", **where, key="Big")
    cut = page["values"][0]
    assert cut["data_cut"] == ["data"] and cut["data_bytes"] == len(BLOB) and page["values"][1]["data"] == "x"
    data, parts = await _joined(call, cut["read_call"]["arguments"])
    assert bytes.fromhex(data) == BLOB and len(parts) == 2
    assert parts[0]["name"] == "Blob" and {p["type"] for p in parts} == {"REG_BINARY"}
    assert "Blob" not in json.dumps(parts[0]["read_call"])  # its place, never the evidence's name
    assert "NUL" not in parts[0]["data_part_note"] and srv.REG_PART_HOW["last"] in parts[1]["data_part_note"]
    data, parts = await _joined(call, {**where, "key": "One"})
    assert data == TEXT and len(parts) > 1 and parts[0]["data_bytes"] == len(TEXT.encode("utf-16-le"))
    assert parts[0]["data_part_note"].endswith(srv.REG_PART_TEXT)
    data, parts = await _joined(call, {**where, "key": "Two", "value_data_offset": 0})
    assert data.split("\0") == LIST
    named = await call("cdexp_registry", **where, key="Big", value_names=["blob"])
    assert named["values"][0]["read_call"]["arguments"]["value_names"] == ["blob"]
    assert (await _joined(call, {**where, "key": "Big", "value_names": ["blob"]}))[0] == BLOB.hex()


def _key(monkeypatch, values, subkeys=None):
    async def get(*segments, params=None):
        key = "\\".join(json.loads(params["segments"])) if "segments" in params else params.get("key", "")
        if subkeys is not None and key == "K":
            return {"path": key, "written": None, "values": [],
                    "subkeys": [{"name": n, "written": None} for n in subkeys],
                    "replay": {"out_of_sequence": True}}, {}
        return {"path": key, "written": None, "subkeys": [], "values": values,
                "replay": {"out_of_sequence": True}}, {}
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, ["registry", "registry-segments", srv.REG_UNORDERED_FEATURE])


KEY = {"disk": "pc", "volume": "1", "hive": "/h", "key": "K"}


async def test_every_kind_of_text_comes_back_exact(call, monkeypatch):
    pick = random.Random(3)
    text = "".join(pick.choice("a\"\\\n\x01é漢\U0001f600\U00010000") for _ in range(60_000))
    blob = pick.randbytes(300_000).hex()
    _key(monkeypatch, [{"name": "t", "type": "REG_EXPAND_SZ", "data": text}])
    assert (await _joined(call, KEY))[0] == text
    _key(monkeypatch, [{"name": "abcd" * 20_000, "type": "REG_SZ", "data": "beef" * 20_000}])
    data, parts = await _joined(call, {**KEY, "out_of_sequence": True})
    assert data == "beef" * 20_000 and parts[0]["data_bytes"] == 160_000  # text, though it reads as hex
    assert parts[0]["name"].endswith(srv.CELL_CUT_MARK) and parts[0]["data_cut"] == ["name"]
    assert parts[0]["read_call"]["arguments"]["out_of_sequence"] is True
    _key(monkeypatch, [{"name": "b", "type": "REG_BINARY", "data": blob}])
    data, parts = await _joined(call, KEY)
    assert data == blob and parts[1]["data_bytes_shown"] > 14_000  # a part read on fills its page


async def test_what_a_value_starts_with_comes_with_its_first_part_only(call, monkeypatch):
    blob = ("password" * 4000).encode("utf-16-le")
    _key(monkeypatch, [{"name": "POP3 Password2", "type": "REG_BINARY", "data": blob.hex()}])
    data, (first, second, *_) = await _joined(call, KEY)
    assert data == blob.hex() and first["data_cut"] == ["utf16_text"] and first["protected_note"]
    assert not {"utf16_text", "protected_note", "data_cut"} & set(second)


async def test_an_offset_is_answered_from_a_characters_start_and_past_the_end_refused(call, monkeypatch):
    _key(monkeypatch, [{"name": "t", "type": "REG_SZ", "data": "a\U0001f600b"}, {"name": "n", "type": "REG_DWORD", "data": 7}])
    for offset, at, data in ((0, 0, "a\U0001f600b"), (1, 0, "a\U0001f600b"), (2, 2, "\U0001f600b"), (4, 2, "\U0001f600b"),
                             (6, 6, "b"), (8, 8, "")):
        out = await call("cdexp_registry", **KEY, value_data_offset=offset)
        value, = out["values"]
        assert (value["data_offset"], value["data"], value["next_data_offset"]) == (at, data, None), offset
        assert "subkeys" not in out and out["subkeys_note"] == srv.REG_SUBKEYS_UNLISTED
    with pytest.raises(ToolFailed, match="past the end of this value's data .8 bytes"):
        await call("cdexp_registry", **KEY, value_data_offset=9)
    with pytest.raises(ToolFailed, match="no value at value_offset 2"):
        await call("cdexp_registry", **KEY, value_data_offset=0, value_offset=2)
    with pytest.raises(ToolFailed, match="for a subkey's value"):
        await call("cdexp_registry", **KEY, value_data_offset=0, subkey_values=True)
    number = (await call("cdexp_registry", **KEY, value_data_offset=0, value_offset=1))["values"]
    assert number == [{"name": "n", "type": "REG_DWORD", "data": 7}]


async def test_a_large_value_leaves_room_for_the_others(call, monkeypatch):
    big = ["s" * 100] * 400  # a list: not cut as a long text is
    _key(monkeypatch, [{"name": "l", "type": "REG_MULTI_SZ", "data": big}, {"name": "x", "type": "REG_SZ", "data": "x"}])
    out = await call("cdexp_registry", **KEY)
    first, second = out["values"]
    assert 0 < len(first["data"]) <= srv.REG_VALUE_CHARS and second["data"] == "x" and out["next_value_offset"] is None
    assert first["read_call"]["arguments"]["value_offset"] == 0
    assert "\0".join(big).startswith(first["data"])


@pytest.mark.parametrize("subkeys", [["A"], ["A", "B"]])
async def test_a_subkeys_large_value_gives_its_first_part_and_its_place(call, monkeypatch, subkeys):
    blob = "CD" * 30_000
    _key(monkeypatch, [{"name": "s", "type": "REG_SZ", "data": "x"}, {"name": "Blob", "type": "REG_BINARY", "data": blob}],
         subkeys)
    out = await call("cdexp_registry", **KEY, subkey_values=True, value_names=["blob"], out_of_sequence=True)
    entry = out["subkeys"][-1]
    value, = entry["values"]
    assert "oversized" not in json.dumps(out) and srv._size(out) <= srv.PAGE_BUDGET
    assert value["type"] == "REG_BINARY" and value["data_bytes"] == 30_000 and blob.startswith(value["data"])
    assert value["read_on"] == {"value_offset": 1, "limit": 1, "value_data_offset": value["next_data_offset"],
                                "out_of_sequence": True}
    assert "subkey's own key" in out["subkeys"][0]["values"][0]["data_part_note"]
    assert out["subkeys"][0]["values_note"] == srv.REG_SUBKEY_NOTES["cut"] and entry["values_note"]
    assert (len(value["data"]) <= srv.REG_VALUE_CHARS) == (len(subkeys) > 1)
    assert ("read_call" in entry) == (len(subkeys) > 1)
    rest = (await call("cdexp_registry", **{**KEY, "key": "K\\A"}, **value["read_on"]))["values"][0]
    assert rest["data_offset"] == value["next_data_offset"]


async def test_a_subkey_too_large_for_a_page_is_not_sent_to_stat(call, monkeypatch):
    _key(monkeypatch, [], ["n" * 60_000])
    out = await call("cdexp_registry", **KEY)
    entry, = out["subkeys"]
    assert entry["name"].startswith("nnn") and len(entry["name"]) < 1100
    assert entry["oversized"] == srv.REG_SUBKEY_OVERSIZED and "cdexp_stat" not in json.dumps(out)


def test_no_text_promises_a_whole_value():
    assert "alone, whole" not in srv.REG_VALUE_CUT_NOTE and "how to read on" in srv.REG_VALUE_CUT_NOTE


def test_a_cut_text_beside_a_number_has_no_data_size():
    cut = srv._cut_registry_value({"name": "n", "type": "REG_DWORD", "data": 1, "text": "t" * 3000}, {})
    assert cut["data_cut"] == ["text"] and "data_bytes" not in cut


@pytest.mark.parametrize("value", [{"name": "b", "type": "REG_BINARY", "data": "ab" * 30_000},
                                   {"name": "t", "type": "REG_SZ", "data": "é\n" * 30_000}])
def test_a_part_keeps_to_its_room_and_always_reads_on(value):
    part = srv._registry_part(value, 0, 6000, KEY, 0)
    assert 5000 < srv._size(part) <= 6000
    crowded = srv._registry_part(value, 0, 10, KEY, 0)
    assert 0 < crowded["data_bytes_shown"] == crowded["next_data_offset"] <= srv.REG_PART_MIN


async def test_values_end_the_page_where_they_no_longer_fit(call, monkeypatch):
    _key(monkeypatch, [{"name": f"v{i}", "type": "REG_SZ", "data": "x" * 1000} for i in range(60)])
    out = await call("cdexp_registry", **KEY)
    assert 10 < len(out["values"]) < 30 and out["next_value_offset"] == len(out["values"])
    assert srv._size(out) <= srv.PAGE_BUDGET


async def test_a_large_list_is_read_by_its_place_in_the_key(call, monkeypatch):
    many = {"name": "l", "type": "REG_MULTI_SZ", "data": ["s" * 100] * 400}
    small = {"name": "x", "type": "REG_SZ", "data": "x"}
    _key(monkeypatch, [small, many, small])
    first, second = (await call("cdexp_registry", **KEY, value_offset=1))["values"]
    assert first["read_call"]["arguments"]["value_offset"] == 1 and second["data"] == "x"
    own = await call("cdexp_registry", **KEY, subkey_values=True, value_names=["l"])  # which chooses the subkeys' values
    assert "value_names" not in own["values"][1]["read_call"]["arguments"]
    _key(monkeypatch, [many, small], ["A"])
    subkey, = (await call("cdexp_registry", **KEY, subkey_values=True))["subkeys"]
    assert len(subkey["values"]) == 2 and subkey["values"][1]["data"] == "x"  # alone, but not one value alone


def test_data_that_is_not_hex_is_read_as_text():
    assert srv._registry_data({"type": "REG_LINK", "data": "zz"}) == ("text", "zz", 4)


# -- hunt 2 item 4: a symbolic link in cdexp_hash_files, cdexp_file_types and cdexp_search_file ----------------------------

@pytest.fixture(scope="module")
def linkdisk(cdexp_env, tmp_path_factory):
    image = _archive(tmp_path_factory.mktemp("links") / "links.tar", {
        "etc/passwd": (b"root:x:0:0\n", 1339009491), "ln.jpg": ("etc/passwd", 1339009491)})
    subprocess.run([str(CDEXP), "add", "links", str(image)], env=cdexp_env, check=True, capture_output=True)
    yield "links"
    subprocess.run([str(CDEXP), "remove", "links"], env=cdexp_env, capture_output=True)  # other files list the saved disks


async def test_a_link_says_so_in_every_file_tool(call, linkdisk):
    where = {"disk": linkdisk, "volume": "0"}
    await call("cdexp_index_volume", **where, wait_seconds=60)
    hashed = await call("cdexp_hash_files", **where, paths=["/ln.jpg", "/etc/passwd"])
    typed = await call("cdexp_file_types", **where, items=[{"path": "/ln.jpg"}, {"path": "/etc/passwd"}])
    searched = await call("cdexp_search_file", **where, path="/ln.jpg", pattern="root")
    for entry, what in ((hashed["items"][0], "hash"), (typed["items"][0], "type"), (searched, "search")):
        assert (entry["kind"], entry["link"]) == ("symlink", "etc/passwd")
        assert entry["link_note"] == srv.LINK_OWN_NOTE.format(what=srv.LINK_OWN_WHAT[what])
    for out in (hashed, typed, searched):
        assert out["_untrusted"]
    assert hashed["items"][0]["md5"] != hashed["items"][1]["md5"]
    plain = await call("cdexp_search_file", **where, path="/etc/passwd", pattern="root")
    for entry in (hashed["items"][1], typed["items"][1], plain):
        assert not {"kind", "link", "link_note"} & set(entry)
    assert plain["matches"]


def test_a_links_target_is_scrubbed_then_cut(monkeypatch):
    monkeypatch.setattr(srv, "_scrub_cells", lambda v: {k: t.replace("secret", "x") for k, t in v.items()})
    out = srv._link_fields({"kind": "symlink", "link": "a" * (srv.DOWNLOAD_LINK_MAX - 3) + "secret" + "b" * 9}, "hash")
    assert out["link"] == "a" * (srv.DOWNLOAD_LINK_MAX - 3) + "xbb" and out["link_cut"] is True
    assert "link_cut" not in srv._link_fields({"kind": "symlink", "link": "a" * srv.DOWNLOAD_LINK_MAX}, "hash")
    assert srv._link_fields({"kind": "symlink", "link": None}, "type")["link_note"]
    assert srv._link_fields({"kind": "file", "link": "/t"}, "type")["link"] == "/t"  # a link target, whatever the kind
    assert srv._link_fields({"kind": "file", "link": None}, "type") == {} == srv._link_fields({"kind": "file", "link": ""}, "type")


@pytest.mark.parametrize("features, told", [(("download-kind-header",), True), ((), False)])
async def test_a_searched_links_headers_are_read_only_where_declared(call, monkeypatch, features, told):
    from test_adopt1113b import _download
    asked = _download(monkeypatch, {"x-cdexp-kind": "symlink", "x-cdexp-link": "a%2Fb"}, features=features)
    out = await call("cdexp_search_file", disk="ext", volume="1", path="/l", pattern="target")
    assert asked == [told] and out["matches"] and ("link_note" in out) is told
    assert out.get("link") == ("a/b" if told else None)


async def test_a_searched_links_target_cut_by_cdexp_says_so(call, monkeypatch):
    from test_adopt1113b import _download
    for features, header, key in (((srv.DOWNLOAD_KIND_FEATURE, srv.LINK_CUT_FEATURE), {"x-cdexp-link-cut": "1"}, "link_cut"),
                                  ((srv.DOWNLOAD_KIND_FEATURE,), {}, "link_may_be_cut")):
        _download(monkeypatch, {"x-cdexp-link": "a" * srv.DOWNLOAD_LINK_MAX, **header}, features=features)
        assert (await call("cdexp_search_file", disk="ext", volume="1", path="/l", pattern="target"))[key] is True


# -- evals item 5: a folder among find's matches ------------------------------------------------------------------------

async def test_find_says_that_a_matching_folders_contents_were_not_searched(call):
    linked = {"disk": "linked", "volume": "0"}
    await call("cdexp_index_volume", **linked, wait_seconds=60)
    out = await call("cdexp_find", **linked, pattern="docs")
    assert any(e["kind"] == "dir" for e in out["entries"]) and out["folder_match_note"] == srv.FOLDER_MATCH_NOTE
    assert (await call("cdexp_find", **linked, pattern="docs", count_only=True))["folder_match_note"]
    for quiet in ({"pattern": "*"}, {"pattern": "*.pdf"}, {"pattern": "docs", "kind": ["dir"]},
                  {"pattern": "docs", "by_folder": True}):
        assert "folder_match_note" not in await call("cdexp_find", **linked, **quiet), quiet


def test_the_folder_note_is_for_few_live_folders():
    folder, file = {"path": "/a", "kind": "dir"}, {"path": "/b", "kind": "file"}
    few = [folder] + [file] * (srv.FOLDER_MATCH_FEW - 1)
    assert srv._folder_match(few, "a*") and not srv._folder_match([*few, file], "a*")
    assert not srv._folder_match([{**folder, "deleted": True}], "a") and not srv._folder_match([], "a")
    assert not srv._folder_match([{**folder, "stream": "s"}], "a") and not srv._folder_match([folder], "*?*")


# -- evals item 6: a time that matches nothing in a text log --------------------------------------------------------------

@pytest.mark.parametrize("pattern, is_time", [
    ("08:15", True), ("Mar 16 08:", True), ("Mar  6", True), ("2019-03-16", True), ("16/Mar/2019", True),
    (r"Mar 1[67] 0[89]:", True), (r"\d\d:\d\d", True), (r"0[89]:[0-5]\d", True), (r"\s08:15", True),
    (["root", "23:59:01"], True), (r"\d{2}:\d{2}", True), (r"Mar\s+16", True), (r"^\[?08:15", True),
    ("sshd", False), ("10.0.0.1:22", False), ("00:1a:2b:3c:4d:5e", False), ("00:11:22:33:44:55", False),
    ("fe80::1:22", False), ("Marine 5", False), ("uid=0:0", False), ("1234:5678", False), ("192.168.1.10", False)])
def test_what_reads_as_a_time(pattern, is_time):
    assert srv._searches_time(pattern) is is_time


@pytest.fixture(scope="module")
def logdisk(cdexp_env, tmp_path_factory):
    line = (b"Mar 16 08:15:01 host sshd[1]: session opened\n", 1339009491)
    image = _archive(tmp_path_factory.mktemp("logs") / "logs.tar", {
        "var/log/auth.log": line, "srv/app.log": line, "srv/app.log.1": line, "srv/notes": line, "srv/app.login": line,
        "srv/old.log": (line[0].replace(b"08:15", b"09:30"), line[1]), "var/zz.log": line,
        "var/log/syslog.2.gz": line, "srv/link.log": ("app.log", 1339009491)})
    subprocess.run([str(CDEXP), "add", "logs", str(image)], env=cdexp_env, check=True, capture_output=True)
    yield "logs"
    subprocess.run([str(CDEXP), "remove", "logs"], env=cdexp_env, capture_output=True)  # other files list the saved disks


async def test_a_time_not_found_in_a_log_says_which_clock_logs_use(call, logdisk):
    where = {"disk": logdisk, "volume": "0"}
    await call("cdexp_index_volume", **where, wait_seconds=60)

    async def note(path, pattern, **more):
        return (await call("cdexp_search_file", **where, path=path, pattern=pattern, **more)).get("log_time_note")
    assert await note("/var/log/auth.log", "12:15:01") == srv.LOG_TIME_NOTE + srv.LOG_TIME_KIND
    assert await note("/srv/app.log", "12:15:01") == await note("/srv/app.log.1", "12:15", count_only=True) == srv.LOG_TIME_NOTE
    assert await note("/srv/app.log", "Mar 17", distinct=True) == srv.LOG_TIME_NOTE
    assert await note("/srv/app.log", "08:15:01") is None  # found
    assert await note("/srv/app.log", "08:15:01", count_only=True) is None
    assert await note("/srv/app.log", "nobody") is None
    for path in ("/var/log/syslog.2.gz", "/srv/notes", "/srv/app.login", "/srv/link.log"):  # compressed, no log by its name, a link
        assert await note(path, "12:15:01") is None, path


async def test_a_time_not_found_in_many_files_says_so_once(call, logdisk, monkeypatch):
    where = {"disk": logdisk, "volume": "0"}
    await call("cdexp_index_volume", **where, wait_seconds=60)

    async def note(pattern, name, **more):
        return (await call("cdexp_search_files", **where, pattern=pattern, name=name, **more)).get("log_time_note")
    assert await note("12:15:01", "*") == srv.LOG_TIME_NOTE + srv.LOG_TIME_KIND  # app.log is read first, auth.log after it
    assert await note("12:15:01", "*", under="/srv") == srv.LOG_TIME_NOTE
    assert await note("12:15:01", "*.log*") == srv.LOG_TIME_NOTE + srv.LOG_TIME_KIND
    assert await note("08:15:01", "*") is None  # found, though not in old.log
    assert await note("09:30:01", "*") is None  # found in old.log, and in no file after it
    assert await note(["12:15:01", "opened"], "*") is None  # one of the two was found
    assert await note("nobody", "*") is None and await note("12:15:01", "notes") is None
    assert await note("12:15:01", "*", scan_max_bytes=1) is None  # no file was searched
    monkeypatch.setattr(srv, "PAGE_BUDGET", 100)  # found, and no match fits the page
    out = await call("cdexp_search_files", **where, pattern="08:15:01", name="app.log")
    assert out["matches"] == 0 and out["files"][0]["matches_left_out"] == 1 and "log_time_note" not in out


async def test_the_time_note_names_text_logs_only_where_cdexp_has_it(call, monkeypatch):
    from test_adopt1113b import _download
    _download(monkeypatch, {}, features=(), data=b"Mar 16 08:15:01 x\n")
    out = await call("cdexp_search_file", disk="ext", volume="1", path="/var/log/syslog", pattern="12:15")
    assert out["log_time_note"] == srv.LOG_TIME_NOTE


@pytest.mark.parametrize("regex", [True, False])
async def test_the_utf16_note_stays_a_regexs(call, monkeypatch, regex):
    from test_adopt1113b import _download
    _download(monkeypatch, {}, features=(), data=("nothing here at all, " * 9).encode("utf-16-le"))
    out = await call("cdexp_search_file", disk="ext", volume="1", path="/x", pattern="absent", regex=regex)
    assert ("utf16_note" in out) is regex
