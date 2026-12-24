"""cdexp's batch of 2026-12-23 to 7b51b379: what cannot be read of a disk, files whose archive ends inside them, and links
whose target could not be read, as this server says them."""

import gzip
import io
import lzma
import random
import struct
import subprocess
import tarfile
import zlib

import pytest

import clouddiskexplorer_mcp.server as srv
from conftest import CDEXP, FIXTURES

MIB, CLUSTER = 1 << 20, 65536


async def _need(feature: str) -> None:
    if feature not in (await srv._features() or []):
        pytest.skip(f"cdexp without {feature}")


@pytest.fixture
def add(cdexp_env, tmp_path):
    made = []

    def run(name: str, data: bytes, filename: str) -> str:
        (tmp_path / filename).write_bytes(data)
        subprocess.run([str(CDEXP), "add", name, str(tmp_path / filename)], env=cdexp_env, check=True, capture_output=True)
        made.append(name)
        return name
    yield run
    for name in made:
        subprocess.run([str(CDEXP), "remove", name], env=cdexp_env, capture_output=True)


# -- check-disk on an image with a damaged place -----------------------------------------------------------------------

def _qcow2(raw: bytes, damaged: int | None = None) -> bytes:
    """raw as a qcow2, with the table entry of cluster `damaged` pointing where no cluster can start."""
    count = len(raw) // CLUSTER
    header = struct.pack(">4sIQIIQIIQQIIQ", b"QFI\xfb", 2, 0, 0, 16, len(raw), 0, 1, CLUSTER, 0, 0, 0, 0)
    entries = [(1 << 63) | ((3 + n) * CLUSTER + (512 if n == damaged else 0)) for n in range(count)]
    return b"".join(part.ljust(CLUSTER, b"\0") for part in (
        header, struct.pack(">Q", (1 << 63) | 2 * CLUSTER), struct.pack(f">{count}Q", *entries))) + raw


def _mbr_disk() -> bytes:
    raw = bytearray(4 * MIB)
    raw[446:462] = struct.pack("<B3sB3sII", 0, b"\0" * 3, 0x83, b"\0" * 3, 2048, 2048)
    raw[510:512] = b"\x55\xaa"
    raw[3 * MIB:3 * MIB + 512] = bytes(n * 7 % 253 + 1 for n in range(512))
    return bytes(raw)


async def test_check_disk_says_first_what_it_could_not_read(call, add):
    await _need("check-disk-not-readable")
    whole = await call("cdexp_run_analysis", disk=add("dmgok", _qcow2(_mbr_disk()), "ok.qcow2"), kind="check-disk",
                       wait_seconds=60)
    assert whole["job"]["status"] == "done" and "disk_not_read" not in str(whole)
    disk = add("dmgbad", _qcow2(_mbr_disk(), damaged=40), "bad.qcow2")  # 2.5 MiB: after the partition
    out = await call("cdexp_run_analysis", disk=disk, kind="check-disk", wait_seconds=60)
    job = out["job"]
    assert out["disk_not_read"] == {"regions": 1, "bytes": CLUSTER} and out["disk_not_read_note"] == srv.DISK_NOT_READ_NOTE
    assert (await call("cdexp_job_status", job_id=job["id"]))["disk_not_read"] == {"regions": 1, "bytes": CLUSTER}
    page = await call("cdexp_job_results", job_id=job["id"])
    assert page["disk_not_read"] == {"regions": 1, "bytes": CLUSTER}
    [row] = [r for r in page["rows"] if r["what"].startswith("not readable: ")]
    assert (row["offset"], row["length"], row["nonzero"], row["finding"]) == (40 * CLUSTER, CLUSTER, None, True)
    assert any(r["offset"] == 3 * MIB and r["nonzero"] for r in page["rows"])  # what lies after it is still found
    flags = [f for item in (await call("cdexp_flagged"))["flagged"] if item["job_id"] == job["id"] for f in
             item.get("flags", [item])]
    assert {"flag": "disk_not_read", "regions": 1, "bytes": CLUSTER}.items() <= flags[0].items()


@pytest.mark.parametrize("summary, said", [
    ({"not readable": "2 region(s), 1024 bytes outside partitions: what they hold is not known"}, {"regions": 2, "bytes": 1024}),
    ({"not readable": "some of it"}, {"regions": None, "bytes": None}),
    ({"not readable in a volume": "512 bytes at byte 0 (/a/secret.qcow2)"}, {"in_a_volume": True}),
    ({"incomplete": "part x.003 is missing"}, {"incomplete": True}),
    ({"unexplained": "0 region(s), 0 bytes"}, {}), (None, {})])
def test_what_check_disk_could_not_read_by_its_summary(summary, said):
    assert srv._disk_not_read(summary) == said
    out = srv._unread_note("check-disk", summary)
    assert out == ({"disk_not_read": said, "disk_not_read_note": srv.DISK_NOT_READ_NOTE} if said else {})
    assert srv._unread_note("check-image", summary) == {}


async def test_the_help_says_a_place_that_was_not_read_is_not_zero(call):
    told = str(await call("cdexp_analysis_help", kind="check-disk"))
    assert "not readable: " in told and "never zero" in told
    assert "the archive ends inside" in str(await call("cdexp_analysis_help", kind="check-archive"))


# -- a file its archive ends inside ------------------------------------------------------------------------------------

_random = random.Random(1)
LOG = b"NEEDLE\n" + bytes(_random.choice(b"abcdefgh ijkl\n") for _ in range(30000))
HERE = 9512  # bytes of /log.txt left in the cut tar


def _cut_tar(last: bytes = b"") -> bytes:
    out = io.BytesIO()
    log = LOG[:HERE - len(last)] + last + LOG[HERE:]
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, data in (("a.txt", b"hello"), ("log.txt", log)):
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
    return out.getvalue()[:3 * 512 + HERE]


@pytest.fixture
async def cut_tar(call, add):
    await _need(srv.CUT_SHORT_FEATURE)
    disk = add("cuttar", _cut_tar(b" at the edge"), "cut.tar")
    await call("cdexp_index_volume", disk=disk, volume="0", wait_seconds=60)
    return {"disk": disk, "volume": "0"}


SAID = f"only {HERE} of its {len(LOG)} bytes are here: the archive ends inside it"


async def test_a_listing_says_that_a_file_is_cut_short(call, cut_tar):
    rows = {e["path"]: e for e in (await call("cdexp_ls", path="/", **cut_tar))["entries"]}
    assert rows["/log.txt"]["cut_short"] == SAID and "cut_short" not in rows["/a.txt"]
    [found] = (await call("cdexp_find", pattern="*log*", fields=["cut_short"], **cut_tar))["entries"]
    assert found == {"path": "/log.txt", "cut_short": SAID}


async def test_a_read_says_that_the_file_is_cut_short(call, cut_tar):
    start = await call("cdexp_read_file", path="/log.txt", max_bytes=100, **cut_tar)
    assert start["bytes"] == 100 and start["truncated"] is True and "partial" not in start
    assert start["cut_short"] == SAID and start["cut_short_note"] == srv.CUT_SHORT_NOTE
    for offset in (0, 9000):
        all_ = await call("cdexp_read_file", path="/log.txt", offset=offset, max_bytes=100000, **cut_tar)
        assert all_["bytes"] == HERE - offset and all_["cut_at"] == HERE and all_["truncated"] is None
        assert (all_["partial"], all_["read_error"], all_["partial_note"]) == (True, "cut_short", srv.CUT_SHORT_PARTIAL)
        # One read again at most: the reset that ends such a download can discard bytes not read yet (2026-12-24)
        assert all_.get("read_retries", 1) == 1 and "read_error_message" not in all_
    whole = await call("cdexp_read_file", path="/a.txt", **cut_tar)
    assert whole["truncated"] is False and "cut_short" not in whole


async def test_the_end_of_a_cut_file_is_not_an_empty_one(call, cut_tar):
    with pytest.raises(Exception, match="tail counts back from the size recorded") as info:
        await call("cdexp_read_file", path="/log.txt", tail=True, max_bytes=100, **cut_tar)
    assert SAID in str(info.value)
    with pytest.raises(Exception, match="only 9512 of its") as info:
        await call("cdexp_read_file", path="/log.txt", offset=20000, **cut_tar)
    assert "tail" not in str(info.value)


async def test_several_files_say_which_is_cut_short(call, cut_tar):
    a, log = (await call("cdexp_read_files", paths=["/a.txt", "/log.txt"], max_bytes_each=20000, **cut_tar))["items"]
    assert "cut_short" not in a and log["cut_short"] == SAID and log["read_error"] == "cut_short" and log["cut_at"] == HERE


async def test_a_cut_file_is_not_hashed_and_why(call, cut_tar):
    a, log = (await call("cdexp_hash_files", paths=["/a.txt", "/log.txt"], **cut_tar))["items"]
    assert a["bytes"] == 5 and "cut_short" not in a
    assert "sha256" not in log and log["error"] == srv.CUT_SHORT_HASH.format(said=SAID)


async def test_a_cut_files_type_is_that_of_its_start(call, cut_tar):
    a, log = (await call("cdexp_file_types", items=[{"path": "/a.txt"}, {"path": "/log.txt"}], **cut_tar))["items"]
    assert "cut_short" not in a and "error" not in log and log["cut_short"] == SAID and log["file_type"] == "text"


async def test_a_search_covers_every_byte_there_is_of_a_cut_file(call, cut_tar):
    out = await call("cdexp_search_file", path="/log.txt", pattern="at the edge", **cut_tar)
    assert [m["offset"] for m in out["matches"]] == [HERE - 11]  # the last bytes there are
    assert (out["stopped"], out["reached_end"], out["scanned_bytes"]) == ("cut_short", False, HERE)
    assert out["cut_short"] == SAID and out["note"] == srv.SEARCH_FILE_NOTES["cut_short"] and "read_error" not in out
    count = await call("cdexp_search_file", path="/log.txt", pattern="at the edge", count_only=True, **cut_tar)
    assert count["count"] == 1 and "counted_before" not in count and count["stopped"] == "cut_short"
    assert count["note"] == srv.SEARCH_FILE_NOTES["cut_short"]
    early = await call("cdexp_search_file", path="/log.txt", pattern="NEEDLE", scan_max_bytes=100, **cut_tar)
    assert early["stopped"] == "scan_max_bytes" and early["cut_short"] == SAID
    assert early["cut_short_note"] == srv.CUT_SHORT_NOTE
    whole = await call("cdexp_search_file", path="/a.txt", pattern="hello", **cut_tar)
    assert whole["reached_end"] is True and whole["stopped"] is None and "cut_short" not in whole


async def test_a_search_of_many_files_names_the_cut_one_without_a_match(call, cut_tar):
    out = await call("cdexp_search_files", pattern="not in there", name="*", **cut_tar)
    [log] = out["files"]
    assert (log["path"], log["stopped"], log["cut_short"], log["matches"]) == ("/log.txt", "cut_short", SAID, [])
    assert srv.SEARCH_FILES_CUT_SHORT in str(out)


async def test_a_cut_gzip_says_that_its_size_is_not_known(call, add):
    await _need(srv.CUT_SHORT_FEATURE)
    packed = gzip.compress(LOG, mtime=0)
    here = zlib.decompressobj(31).decompress(packed[:len(packed) // 2])
    disk = add("cutgz", packed[:len(packed) // 2], "x.log.gz")
    await call("cdexp_index_volume", disk=disk, volume="0", wait_seconds=60)
    [row] = (await call("cdexp_ls", disk=disk, volume="0", path="/"))["entries"]
    out = await call("cdexp_read_file", disk=disk, volume="0", path=row["path"], tail=True, max_bytes=50)
    assert out["bytes"] == 50 and out["read_error"] == "cut_short" and "size of the whole is not known" in out["cut_short"]
    assert here.endswith(out["data"].encode())


async def test_a_source_that_fails_inside_a_cut_file_is_a_read_error(monkeypatch):
    """The header alone does not say that the bytes end where a download broke off."""
    said = "only 9 of its 20 bytes are here: the archive ends inside it"
    answers = [([b"abc"], "the download was cut off"), ([], "the source did not answer"), ([b"def"], "the download was cut off"),
               ([b"ghi"], "the download was cut off"), ([], f"cannot read /x: cut short after 0 bytes of the range: {said}")]
    asked = []

    async def pieces(headers=None):
        data, error = answers.pop(0)
        if headers is not None:
            headers["X-Cdexp-Cut-Short"] = said.replace(" ", "%20")
        for chunk in data:
            yield chunk
        raise srv.CdexpApiError(0, "read_failed", error)

    async def yes(*_):
        return True

    def ranged(disk, volume, body, offset):
        asked.append(offset)
        return pieces()

    monkeypatch.setattr(srv, "_declared", yes)
    monkeypatch.setattr(srv.client, "chunks", lambda *a, headers=None, **k: pieces(headers))
    monkeypatch.setattr(srv, "_ranged_download", ranged)
    cut = {}
    got = [c async for c in srv._download_resumed("d", "0", {"path": "/x"}, "t", float("inf"), cut, yes)]
    assert b"".join(got) == b"abcdefghi" and asked == [3, 3, 6, 9] and answers == []
    assert cut["error"].code == srv.CUT_SHORT and cut["said"] == said and cut["retries"] == 3


async def test_a_download_that_was_not_said_to_be_cut_stays_a_read_error(monkeypatch):
    """cdexp's words in an error are not enough: without the header, how much is there is not known."""
    async def pieces(data, error):
        for chunk in data:
            yield chunk
        raise srv.CdexpApiError(0, "read_failed", error)

    async def yes(*_):
        return True

    monkeypatch.setattr(srv, "_declared", yes)
    monkeypatch.setattr(srv.client, "chunks", lambda *a, **k: pieces([b"abc"], "the download was cut off"))
    monkeypatch.setattr(srv, "_ranged_download", lambda *a: pieces([], "cut short after 0 bytes of the range"))
    cut = {}
    assert [c async for c in srv._download_resumed("d", "0", {"path": "/x"}, "t", float("inf"), cut, yes)] == [b"abc"]
    assert cut["error"].code == "read_failed" and srv._cut_fields(cut) == {}


@pytest.mark.parametrize("code, found", [(srv.CUT_SHORT, ["/c.pcap"]), ("read_failed", None)])
async def test_a_capture_its_archive_ends_inside_is_still_a_capture(monkeypatch, code, found):
    async def post(*_, **__):
        return {"ticket": "t"}

    async def resumed(disk, volume, body, ticket, deadline, cut, can, **_):
        yield bytes.fromhex("d4c3b2a10200")
        cut["error"] = srv.CdexpApiError(0, code, "x")

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_download_resumed", resumed)
    assert await srv._captures_among("d", "0", ["/c.pcap"]) == found


# -- a link whose target could not be read -----------------------------------------------------------------------------

LINK = "/links/700"


def _link_image() -> tuple[bytearray, int]:
    """cdexp's ext4 image written by Linux, and where the block with the target of its 700-byte link is."""
    image = bytearray(lzma.decompress((FIXTURES / "kernel-ext4.img.xz").read_bytes()))
    at = -1
    while True:  # one copy is a deleted link's, whose extent is gone
        at = image.index(b"target " * 100 + b"\0", at + 1)
        if at % 1024 == 0 and struct.pack("<IHHI", 0, 1, 0, at // 1024) in image:
            return image, at


async def _links(call, add, name: str, image: bytes, filename: str) -> dict:
    disk = add(name, image, filename)
    await call("cdexp_index_volume", disk=disk, volume="0", wait_seconds=60)
    return {"disk": disk, "volume": "0"}


@pytest.fixture(params=["damaged", "past the end"])
async def lost_link(request, call, add):
    """(the disk, whether cdexp says why): the target's block in a damaged cluster of the image, or past its end."""
    if not (FIXTURES / "kernel-ext4.img.xz").exists():
        pytest.skip("cdexp without the kernel-ext4 fixture")
    await _need(srv.CUT_SHORT_FEATURE)  # the same batch of cdexp: links not read have no feature of their own
    image, target = _link_image()
    if request.param == "damaged":
        return await _links(call, add, "lostlink", _qcow2(bytes(image), damaged=target // CLUSTER), "ext4.qcow2"), True
    extent = image.index(struct.pack("<IHHI", 0, 1, 0, target // 1024))
    struct.pack_into("<I", image, extent + 8, 0x7fffffff)
    return await _links(call, add, "farlink", bytes(image), "ext4.img"), False


WHY = "its link target could not be read"


async def test_a_listing_says_that_a_links_target_is_not_known(call, lost_link):
    place, said = lost_link
    rows = {e["path"]: e for e in (await call("cdexp_ls", path="/links", **place))["entries"]}
    assert rows[LINK]["link"] is None and rows[LINK].get("entry_note", "").startswith(WHY) == said
    assert rows["/links/59"]["link"].startswith("target ") and "entry_note" not in rows["/links/59"]
    [found] = (await call("cdexp_find", pattern="700", under="/links", fields=["link", "entry_note"], **place))["entries"]
    assert not found["link"] and (found["entry_note"] or "").startswith(WHY) == said


async def test_a_path_behind_such_a_link_is_not_called_absent(call, lost_link):
    place, said = lost_link
    with pytest.raises(Exception, match="a link whose target is not known") as info:
        await call("cdexp_stat", path=LINK + "/x.txt", **place)
    assert "gives its target" not in str(info.value)
    out = await call("cdexp_find", pattern="*", under=LINK, **place)
    assert out["under_note"] == srv.UNDER_LINK_UNREAD_NOTE and out["under_link"]["target"] is None
    assert out["under_link"].get("entry_note", "").startswith(WHY) == said
    out = await call("cdexp_find", pattern="*", under="/links/59", **place)  # one whose target is known
    assert out["under_note"] == srv.UNDER_LINK_NOTE and out["under_link"]["target"].startswith("target ")


async def test_reading_such_a_link_is_no_empty_file(call, lost_link):
    place, _ = lost_link
    for tool in ("cdexp_hash_files", "cdexp_read_files"):
        [item] = (await call(tool, paths=[LINK], **place))["items"]
        assert "cannot read /links/700" in item["error"] and "sha256" not in item and "bytes" not in item
