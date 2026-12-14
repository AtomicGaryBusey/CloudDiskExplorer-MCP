"""Fixes from eval round 19."""
from __future__ import annotations

import base64
import hashlib
import io
import quopri
import time
import zipfile
import zlib

import pytest
from conftest import ToolFailed, cost_token

import clouddiskexplorer_mcp.server as srv


def _job(monkeypatch, rows: list[dict], analysis: str, columns: list[str] | None = None) -> list[dict]:
    """A finished job's result pages served from rows; the params of each read are recorded."""
    reads: list[dict] = []

    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        reads.append(dict(params or {}))
        at, limit = int(params["offset"]), int(params["limit"])
        keys = columns or (list(rows[0]) if rows else [])
        return {"analysis": analysis, "total": len(rows), "offset": at,
                "columns": [{"key": k, "label": k} for k in keys], "rows": rows[at:at + limit],
                "summary": {"notes": ["a note"], "lines": 1}}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    return reads


# -- 1: distinct counts ---------------------------------------------------------------------------------------

SEARCHES = ["bing.com/search?q=" + t for t in ["a", "b", "a", "c", "a", "b"]]


async def test_distinct_counts_each_value_most_frequent_first(call, monkeypatch):
    # Round 19: a Bing search page was 19 KB of repeats, and the report lost 3 of its 13 terms.
    rows = [{"url": u, "term": u.rsplit("=", 1)[1], "n": i, "user": "x" if i % 2 else None}
            for i, u in enumerate(SEARCHES)]
    reads = _job(monkeypatch, rows, "browser-history")
    out = await call("cdexp_job_results", job_id="1-1", distinct="term")
    assert out["distinct"]["values"] == [{"value": "a", "count": 3, "first_offset": 0},
                                         {"value": "b", "count": 2, "first_offset": 1},
                                         {"value": "c", "count": 1, "first_offset": 3}]
    assert out["distinct"]["distinct_values"] == 3 and out["distinct"]["other_values"] == 0
    assert "rows" not in out and out["matched"] == 6 and out["rows_read"] == 6 and out["capped"] is False
    assert out["distinct_note"] == srv.DISTINCT_NOTE and reads[0]["limit"] == srv.RESULT_MAX
    # With where, among the matching rows only; first_offset counts matching rows, as offset with where does.
    out = await call("cdexp_job_results", job_id="1-1", distinct="term", where={"n": {"gte": 2}})
    assert [(v["value"], v["count"], v["first_offset"]) for v in out["distinct"]["values"]] == [
        ("a", 2, 0), ("c", 1, 1), ("b", 1, 3)]
    assert out["matched"] == 4
    nulls = await call("cdexp_job_results", job_id="1-1", distinct="user")
    assert {v["value"]: v["count"] for v in nulls["distinct"]["values"]} == {"x": 3, None: 3}
    with pytest.raises(ToolFailed, match="no column 'nope'"):
        await call("cdexp_job_results", job_id="1-1", distinct="nope")


async def test_distinct_values_are_paged_and_the_rest_counted(call, monkeypatch):
    rows = [{"address": f"10.0.{i // 256}.{i % 256}"} for i in range(1500)] + [{"address": "10.9.9.9"}] * 7
    _job(monkeypatch, rows, "logins")
    out = (await call("cdexp_job_results", job_id="1-1", distinct="address", limit=10))["distinct"]
    assert out["values"][0] == {"value": "10.9.9.9", "count": 7, "first_offset": 1500}
    assert [v["value"] for v in out["values"][1:]] == [f"10.0.0.{i}" for i in range(9)]
    assert out["listed"] == 10 and out["distinct_values"] == 1501 and out["next_offset"] == 10
    assert out["other_values"] == 1491 and out["other_rows"] == 1491
    # As many as fit a page (some 400 short values, as DISTINCT_NOTE says), then the next page from next_offset.
    seen, at = [], 0
    while at is not None:
        page = (await call("cdexp_job_results", job_id="1-1", distinct="address", offset=at, limit=5000))["distinct"]
        assert page["offset"] == at and (300 <= page["listed"] <= 500 or page["next_offset"] is None)
        assert at or 300 <= page["listed"] <= 500  # the first page is cut to fit
        assert sum(v["count"] for v in page["values"]) + page["other_rows"] == 1507
        seen += [v["value"] for v in page["values"]]
        at = page["next_offset"]
    assert seen == ["10.9.9.9", *(r["address"] for r in rows[:1500])]
    # A long value is cut, saying how long it was.
    _job(monkeypatch, [{"address": "y" * 5000}], "logins")
    value, = (await call("cdexp_job_results", job_id="1-1", distinct="address"))["distinct"]["values"]
    assert len(value["value"]) == srv.DISTINCT_VALUE_MAX and value["value_cut"] == 5000


# -- 2: the mail note names the folder to pass ----------------------------------------------------------------

def test_mail_note_says_a_folder_reads_every_store_and_files_only_themselves():
    # Round 19: the agent passed only Inbox.dbx and Outbox.dbx and got 1 message; the folder held 27 stores.
    for words in ("folder that holds the .dbx files", "every .dbx under it", "Thunderbird profile's folder",
                  "Mail folder", "leave path out", "Files passed as path are the only ones read"):
        assert words in srv.MAIL_NOTE, words


# -- 3: waited_seconds ----------------------------------------------------------------------------------------

def _running(monkeypatch, finish_after: int | None, kind: str = "analysis") -> None:
    polls = []
    started = time.time() - 100

    async def post(*segments, body=None):
        return {"job": {"id": "5", "kind": kind, "status": "running", "analysis": "logins", "started": started}}

    async def job(job_id):
        polls.append(job_id)
        done = finish_after is not None and len(polls) >= finish_after
        return {"id": job_id, "kind": kind, "status": "done" if done else "running", "started": started,
                "message": "Indexed in 1.0s (300 names)" if done else ""}

    async def finished(job, shown=True):
        return job

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv, "_finished", finished)


async def test_waits_say_how_long_they_waited_and_how_long_the_job_has_run(call, monkeypatch):
    # Round 19: Windows 10 could not tell whether its waits had run their full time.
    _running(monkeypatch, None)
    out = await call("cdexp_run_analysis", disk="meta", volume="0", kind="logins", wait_seconds=1.5)
    assert 1.4 <= out["waited_seconds"] <= 3 and out["still_running_note"] == srv.STILL_RUNNING_NOTE
    assert 100 <= out["elapsed_seconds"] < 200
    status = await call("cdexp_job_status", job_id="1-5", wait_seconds=1)
    assert 0.9 <= status["waited_seconds"] <= 3 and status["still_running_note"] == srv.STILL_RUNNING_NOTE
    _running(monkeypatch, 1)  # done at its first poll
    done = await call("cdexp_job_status", job_id="1-5", wait_seconds=30)
    assert done["waited_seconds"] < 5 and "still_running_note" not in done and "elapsed_seconds" not in done
    assert (await call("cdexp_job_status", job_id="1-5"))["waited_seconds"] == 0
    _running(monkeypatch, None, kind="index")
    index = await call("cdexp_index_volume", disk="meta", volume="0", wait_seconds=1)
    assert index["waited_seconds"] >= 0.9 and index["still_running_note"] == srv.STILL_RUNNING_NOTE


# -- 4: a whole journal or a wide exif on a large volume is refused unless confirmed ----------------------------

@pytest.mark.parametrize("kind, options, size, refused", [
    ("journal", {}, 64 << 30, "journal"),
    ("journal", {"reason": ["rename"]}, 64 << 30, "journal"),  # reason narrows rows, not what is read
    ("journal", {}, 1 << 30, None),
    ("journal", {"under": "/Users/x"}, 64 << 30, None),
    ("journal", {"summary": True}, 64 << 30, None),
    ("exif", {"path": "/"}, 64 << 30, "exif"),
    ("exif", {"path": "/users/"}, 64 << 30, "exif"),
    ("exif", {"under": "/Users"}, 64 << 30, "exif"),  # read as path, as round 19's agent passed it
    ("exif", {"path": ["/Users/x/Pictures", "/Users"]}, 64 << 30, "exif"),
    ("exif", {"path": "/Users/x/Pictures"}, 64 << 30, None),
    ("exif", {"path": "/Users"}, 1 << 30, None),
])
async def test_slow_whole_runs_on_large_volumes_need_confirm_cost(call, monkeypatch, kind, options, size, refused):
    started = []

    async def post(*segments, body=None):
        started.append(body)
        return {"job": {"id": "996", "kind": "analysis", "status": "running", "analysis": kind}}

    real_get = srv.client.get

    async def get(*segments, params=None):
        if segments == ("disks", "meta"):
            return {"volumes": [{"label": "0", "size": size}]}, {}
        return await real_get(*segments, params=params)

    async def require(feature, since="ff8be84"):
        return None

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_require", require)
    if refused:
        with pytest.raises(ToolFailed) as failed:
            await call("cdexp_run_analysis", disk="meta", volume="0", kind=kind, options=options)
        assert srv.COST_REFUSED[refused].rsplit(" To run it anyway", 1)[0] in str(failed.value) and not started
        with pytest.raises(ToolFailed, match="true is not enough"):  # round 24: only the token confirms
            await call("cdexp_run_analysis", disk="meta", volume="0", kind=kind, options=options, confirm_cost=True)
        confirmed = await call("cdexp_run_analysis", disk="meta", volume="0", kind=kind, options=options,
                               confirm_cost=cost_token(str(failed.value)))
        assert confirmed["cost_note"] == srv.COST_NOTES[kind] and len(started) == 1
        assert "confirm_cost" not in started[0]  # this server's parameter, never a cdexp option
    else:
        await call("cdexp_run_analysis", disk="meta", volume="0", kind=kind, options=options)
        assert len(started) == 1
    for words in ("under", "since", "until", "name", "ref", "closes_only", "many minutes over a network"):
        assert words in srv.COST_REFUSED["journal"]
    assert "many minutes over a network" in srv.COST_REFUSED["exif"] and "/Users" in srv.COST_REFUSED["exif"]


# -- 5: where diagnostics -------------------------------------------------------------------------------------

PROGRAMS = [{"executable": "C:\\Program Files\\Mozilla Firefox\\firefox.exe", "user": "x", "note": None},
            {"executable": "C:\\Windows\\explorer.exe", "user": None, "note": "seen"},
            {"executable": "C:\\Windows\\notepad.exe", "user": "y", "note": None}]


async def test_whole_value_tests_that_match_nothing_point_to_substring_tests(call, monkeypatch):
    # Round 19: Windows 10's {"in": ["firefox.exe"]} against full paths matched nothing, and said nothing.
    _job(monkeypatch, PROGRAMS, "execution")
    out = await call("cdexp_job_results", job_id="1-1", where={"executable": {"in": ["FIREFOX.EXE", "cmd.exe"]}})
    assert out["matched"] == 0 and out["where_note"] == srv.WHERE_WHOLE_NOTE
    assert out["where_whole_value_columns"] == ["executable"]
    eq = await call("cdexp_job_results", job_id="1-1", where={"executable": {"eq": "explorer.exe"}})
    assert eq["where_note"] == srv.WHERE_WHOLE_NOTE
    # A test that matched a row, or a value found in no cell, gives no note.
    for where in ({"executable": {"in": ["c:\\windows\\explorer.exe", "firefox.exe"]}},
                  {"executable": {"eq": "cmd.exe"}}, {"executable": "firefox.exe"}):
        assert "where_note" not in await call("cdexp_job_results", job_id="1-1", where=where), where
    for words in ("whole values", "plain string", "prefix"):
        assert words in srv.WHERE_WHOLE_NOTE


async def test_not_tests_report_rows_dropped_for_a_null_cell(call, monkeypatch):
    _job(monkeypatch, PROGRAMS, "execution")
    out = await call("cdexp_job_results", job_id="1-1", where={"user": {"not": "y"}})
    assert out["matched"] == 1 and out["dropped_null"] == {"user": 1}
    assert out["dropped_null_note"] == srv.DROPPED_NULL_NOTE
    # A row that another test drops is not counted as dropped for its null cell.
    out = await call("cdexp_job_results", job_id="1-1",
                     where={"user": {"not_prefix": "y"}, "executable": "firefox"})
    assert out["dropped_null"] == {"user": 0} and "dropped_null_note" not in out
    out = await call("cdexp_job_results", job_id="1-1", where={"note": {"not": "zzz"}, "user": {"not": "zzz"}})
    assert out["matched"] == 0 and out["dropped_null"] == {"note": 2, "user": 1}
    assert "dropped_null" not in await call("cdexp_job_results", job_id="1-1", where={"user": "x"})


# -- 6: CRC-32 beside the other digests -----------------------------------------------------------------------

async def test_hash_files_gives_the_crc32_a_zip_records(call, indexed_ntfs):
    # Round 19: usb-drive-diff could not match ZIP members' CRCs to the loose PDFs.
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("renamed-201.txt", b"file 201")
    member = zipfile.ZipFile(archive).getinfo("renamed-201.txt")
    out = await call("cdexp_hash_files", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"], crc32=True)
    item, = out["items"]
    assert item["crc32"] == f"{member.CRC:08x}" and item["sha256"] == hashlib.sha256(b"file 201").hexdigest()
    plain = await call("cdexp_hash_files", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"])
    assert "crc32" not in plain["items"][0]
    # Over many chunks: the CRC runs on from one chunk to the next.
    big = await call("cdexp_hash_files", disk=indexed_ntfs, volume="0", paths=["/$MFT"], crc32=True)
    data = b""
    while len(data) < big["items"][0]["bytes"]:
        part = await call("cdexp_read_file", disk=indexed_ntfs, volume="0", path="/$MFT", offset=len(data),
                          max_bytes=srv.READ_MAX, encoding="base64")
        data += base64.b64decode(part["data"])
    assert hashlib.sha256(data).hexdigest() == big["items"][0]["sha256"] and len(data) > 64 * 1024
    assert big["items"][0]["crc32"] == f"{zlib.crc32(data):08x}"


# -- 7: cdexp_decode_text -------------------------------------------------------------------------------------

PAYLOAD = "<?php system($_GET['c']); ?>\n"


@pytest.mark.parametrize("as_, text", [
    ("base64", base64.b64encode(PAYLOAD.encode()).decode()),
    ("base64", base64.b64encode(PAYLOAD.encode()).decode().rstrip("=")),  # padding left off, as payloads often are
    ("base64", "\n".join(base64.b64encode(PAYLOAD.encode()).decode()[i:i + 8] for i in range(0, 40, 8))),
    ("base64url", base64.urlsafe_b64encode(PAYLOAD.encode()).decode()),
    ("url", "%3C%3Fphp%20system(%24_GET%5B'c'%5D)%3B%20%3F%3E%0A"),
    ("hex", PAYLOAD.encode().hex()),
    ("hex", " ".join(f"0x{b:02X}" for b in PAYLOAD.encode())),
    ("hex", "".join(f"\\x{b:02x}" for b in PAYLOAD.encode())),
    ("quoted-printable", quopri.encodestring(PAYLOAD.encode(), quotetabs=True).decode()),
])
async def test_decode_text_decodes_and_detects_text(call, as_, text):
    # Round 19: the Linux agent decoded the Drupal payload by hand.
    out = await call("cdexp_decode_text", text=text, as_=as_)
    assert out["data"] == PAYLOAD and out["encoding"] == "utf-8" and out["decoded_bytes"] == len(PAYLOAD)
    assert out["_untrusted"] == srv.UNTRUSTED and out["as"] == as_


async def test_decode_text_shows_binary_and_utf16_as_read_file_does(call):
    command = base64.b64encode("Get-Process".encode("utf-16-le")).decode()  # PowerShell's -EncodedCommand
    assert (await call("cdexp_decode_text", text=command, as_="base64"))["data"] == "Get-Process"
    binary = bytes(range(256)) * 4
    out = await call("cdexp_decode_text", text=binary.hex(), as_="hex")
    assert out["encoding"] == "base64" and base64.b64decode(out["data"]) == binary
    rest = await call("cdexp_decode_text", text=binary.hex(), as_="hex", offset=1000, encoding="hex")
    assert rest["data"] == binary[1000:].hex() and rest["offset"] == 1000
    plus = await call("cdexp_decode_text", text="a+b%20c", as_="url")
    assert plus["data"] == "a+b c" and plus["plus_note"] == srv.PLUS_NOTE


@pytest.mark.parametrize("as_, text, why", [
    ("base64", "aGVsbG8*", "not base64"),
    ("base64", "aGVsb", "leave one over"),
    ("base64", "aGVs===", "not base64"),
    ("base64url", "a+b/", "not base64url"),
    ("hex", "abc", "not hex"),
    ("hex", "zz", "not hex"),
])
async def test_decode_text_refuses_what_it_cannot_decode_without_quoting_it(call, as_, text, why):
    with pytest.raises(ToolFailed, match=why) as failed:
        await call("cdexp_decode_text", text=text, as_=as_)
    assert text not in str(failed.value)


async def test_decode_text_input_is_bounded(call):
    with pytest.raises(ToolFailed):
        await call("cdexp_decode_text", text="A" * (srv.DECODE_TEXT_MAX + 1), as_="base64")
    assert "cdexp_decode_text" in srv.INSTRUCTIONS


# -- 8: small items -------------------------------------------------------------------------------------------

async def test_index_of_few_names_on_fat_or_exfat_comes_with_the_hint(call, monkeypatch):
    built = await call("cdexp_index_volume", disk="fat", volume="0", rebuild=True, wait_seconds=60)
    assert built["job"]["status"] == "done" and "hint" not in built  # the floppy has enough names
    monkeypatch.setattr(srv, "TRIAGE_FEW_NAMES", 10 ** 6)
    fat = await call("cdexp_index_volume", disk="fat", volume="0", rebuild=True, wait_seconds=60)
    assert fat["hint"] == srv.TRIAGE_FAT_HINT + srv.FAT_LOST_SENTENCE  # cdexp declares check-volume-fat
    exfat = await call("cdexp_index_volume", disk="exfat", volume="0", rebuild=True, wait_seconds=60)
    assert exfat["job"]["status"] == "done" and exfat["hint"] == srv.TRIAGE_EXFAT_HINT
    # fat-orphans is FAT only: cdexp refuses it on exFAT, so the exFAT hint does not send the agent there.
    assert "FAT only" in srv.TRIAGE_EXFAT_HINT and "kind fat-orphans" not in srv.TRIAGE_EXFAT_HINT
    ntfs = await call("cdexp_index_volume", disk="ntfs", volume="0", rebuild=True, wait_seconds=60)
    assert ntfs["job"]["status"] == "done" and "hint" not in ntfs


async def test_disk_searches_with_owners_give_each_match_its_volume_offset(call):
    label = "at:1048576"
    await call("cdexp_index_volume", disk="hidden", volume=label, wait_seconds=30)
    text = (await call("cdexp_read_file", disk="hidden", volume=label, path="/README.TXT", max_bytes=24,
                       encoding="latin-1"))["data"]
    on_volume = await call("cdexp_search_bytes", disk="hidden", volume=label, pattern=text, encodings=["utf-8"],
                           case_sensitive=True, owners=label)
    on_disk = await call("cdexp_search_bytes", disk="hidden", pattern=text, encodings=["utf-8"],
                         case_sensitive=True, owners=label)
    hit = on_disk["matches"][0]
    assert hit["owner"][0]["path"] == "/README.TXT"
    assert hit["volume_offset"] == hit["offset"] - 1048576 == on_volume["matches"][0]["offset"]
    assert "volume_offset" not in on_volume["matches"][0]  # a volume search's offsets are the volume's already
