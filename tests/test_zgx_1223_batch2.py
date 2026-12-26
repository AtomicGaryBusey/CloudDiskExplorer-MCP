"""cdexp's batch of 2026-12-23 (899ea5f1 to 29c45212) as this server offers it."""

import copy
import gzip
import json
import lzma
import struct
import subprocess
import tarfile
import uuid
import zlib

import pytest

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import vault
from conftest import CDEXP, CDEXP_PYTHON, CDEXP_SRC, FIXTURES, ZIP_BYTES
from test_round26 import _features, _post


# -- kind systemd-journal (cdexp 01190ed1, feature systemd-journal from 663d85e5) --------------------------------------

JOURNAL = "/var/log/journal/" + "22" * 16 + "/system.journal"
MAKE_JOURNALS = """
import sys
sys.path.insert(0, sys.argv[2])
import journalmaker
T0 = 1_700_000_000_000_000
maker = journalmaker.Maker()
maker.add([("MESSAGE", "Accepted password for root"), ("_SYSTEMD_UNIT", "ssh.service"), ("_PID", "7"),
           ("SYSLOG_IDENTIFIER", "sshd"), ("PRIORITY", "6"), ("_HOSTNAME", "alpha")], T0)
maker.add([("MESSAGE", "Started web."), ("UNIT", "web.service"), ("_SYSTEMD_UNIT", "init.scope")], T0 + 1000)
maker.add([("MESSAGE", "never linked"), ("_SYSTEMD_UNIT", "ssh.service")], T0 + 2000, link=False)
open(sys.argv[1], "wb").write(maker.bytes())
"""


@pytest.fixture(scope="module")
def journal_disk(cdexp_env, tmp_path_factory) -> str:
    work = tmp_path_factory.mktemp("journal")
    subprocess.run([str(CDEXP_PYTHON), "-I", "-c", MAKE_JOURNALS, str(work / "a.journal"), str(FIXTURES.parent)],
                   check=True, capture_output=True)
    with tarfile.open(work / "journal.tar", "w") as tar:
        tar.add(work / "a.journal", arcname=JOURNAL[1:])
    subprocess.run([str(CDEXP), "add", "journal", str(work / "journal.tar")], env=cdexp_env, check=True,
                   capture_output=True)
    return "journal"


async def test_systemd_journal_is_refused_without_its_feature_and_sent_as_cdexp_takes_it(call, monkeypatch):
    posted = _post(monkeypatch)
    _features(monkeypatch, [])
    with pytest.raises(Exception, match="systemd-journal"):
        await call("cdexp_run_analysis", disk="linux", volume="0", kind="systemd-journal")
    assert posted == []
    _features(monkeypatch, ["systemd-journal", "pattern-timeout"])
    options = {"path": JOURNAL, "grep": "root|web", "after": "2023-11-14T22:00:00Z", "before": "2023-11-15",
               "limit": 5, "fields": True}
    await call("cdexp_run_analysis", disk="linux", volume="0", kind="systemd-journal", options={**options, "unit": "ssh"})
    assert posted[-1] == (("disks", "linux", "volumes", "0", "analysis", "systemd-journal"), {**options, "unit": ["ssh"]})
    out = await call("cdexp_run_analysis", disk="linux", volume="0", kind="systemd-journal",
                     options={"under": "/var/log/journal", "since": "2023-11-14", "until": "2023-11-15"})
    assert posted[-1][1] == {"path": "/var/log/journal", "after": "2023-11-14", "before": "2023-11-15"}
    assert len(out["options_read_as"]) == 3


@pytest.mark.parametrize("options, words", [
    ({"unit": 5}, "unit"), ({"unit": []}, None), ({"unit": [""]}, "unit"), ({"grep": ""}, "grep"),
    ({"grep": "x" * 501}, "1 to 500"), ({"grep": "("}, "not a regular expression"), ({"grep": "(a+)+$"}, "nested"),
    ({"after": "yesterday"}, "ISO 8601"), ({"before": 5}, "ISO 8601"), ({"limit": 0}, "limit"), ({"limit": True}, "limit"),
    ({"limit": "3"}, "limit"), ({"fields": "yes"}, "fields"), ({"path": 5}, "path"), ({"priority": 3}, "does not take")])
async def test_systemd_journals_options_are_checked(call, monkeypatch, options, words):
    posted = _post(monkeypatch)
    _features(monkeypatch, ["systemd-journal"])
    if words is None:
        await call("cdexp_run_analysis", disk="linux", volume="0", kind="systemd-journal", options=options)
        return
    with pytest.raises(Exception, match=words):
        await call("cdexp_run_analysis", disk="linux", volume="0", kind="systemd-journal", options=options)
    assert posted == []


async def test_a_real_journal_is_listed_with_its_unlisted_entry_said(call, journal_disk):
    await call("cdexp_index_volume", disk=journal_disk, volume="0", wait_seconds=60)
    done = await call("cdexp_run_analysis", disk=journal_disk, volume="0", kind="systemd-journal", wait_seconds=60,
                      options={"fields": True})
    job = done["job"]
    assert job["status"] == "done" and done["formats"] == ["csv", "json"]
    page = await call("cdexp_job_results", job_id=job["id"])
    assert page["columns_default"] == list(srv.COLUMNS_DEFAULT["systemd-journal"])
    assert [(r["time"][:19], r["unit"], r["about_unit"], r["identifier"], r["pid"], r["level"], r["message"], r["listed"])
            for r in page["rows"]] == [
        ("2023-11-14T22:13:20", "ssh.service", None, "sshd", 7, "info", "Accepted password for root", True),
        ("2023-11-14T22:13:20", "init.scope", "web.service", None, None, None, "Started web.", True),
        ("2023-11-14T22:13:20", "ssh.service", None, None, None, None, "never linked", False)]
    assert page["substance_left_out"] == {"fields": 3}
    summary = page["summary"]
    assert (summary["files"], summary["entries"], summary["shown"], summary["unlisted"]) == (1, 3, 3, 1)
    assert summary["journal_files"][0]["file"] == JOURNAL and "journal_files_total" not in page
    later = await call("cdexp_job_results", job_id=job["id"], offset=1)
    assert "journal_files" not in later["summary"] and later["summary"]["unlisted"] == 1
    asked = await call("cdexp_job_results", job_id=job["id"], columns=["time", "message"],
                       where={"fields._HOSTNAME": {"eq": "alpha"}})
    assert asked["columns_added"] == ["listed", "note"] and asked["matched"] == 1
    assert asked["columns_added_note"] == srv.COLUMNS_ADDED_NOTES["systemd-journal"]
    only = await call("cdexp_run_analysis", disk=journal_disk, volume="0", kind="systemd-journal", wait_seconds=60,
                      options={"unit": "ssh", "limit": 1})
    assert (await call("cdexp_job_results", job_id=only["job"]["id"]))["total"] == 1


def test_systemd_journals_files_are_cut_to_a_page_with_their_count():
    files = [{"file": f"/var/log/journal/x/{n}.journal", "notes": []} for n in range(srv.JOURNAL_FILES_SHOWN + 3)]
    summary = {"files": len(files), "journal_files": files}
    before = copy.deepcopy(summary)
    cut, extra = srv._journal_files_cut("systemd-journal", summary, 0)
    assert cut == {"files": len(files), "journal_files": files[:srv.JOURNAL_FILES_SHOWN]} and summary == before
    assert extra["journal_files_total"] == len(files) and f"first {srv.JOURNAL_FILES_SHOWN} of the" in extra["journal_files_note"]
    assert srv._journal_files_cut("systemd-journal", summary, 50) == ({"files": len(files)}, {})
    few = {"journal_files": files[:srv.JOURNAL_FILES_SHOWN]}
    assert srv._journal_files_cut("systemd-journal", few, 0) == (few, {})
    assert srv._journal_files_cut("text-logs", summary, 0) == (summary, {})
    assert srv._journal_files_cut("systemd-journal", None, 0) == (None, {})


def test_a_run_with_fields_covers_one_without_and_a_narrowed_one_does_not():
    call = {"disk": "d", "volume": "0", "kind": "systemd-journal"}
    assert srv._covered(call, [("d", "0", "systemd-journal", {"fields": True})])
    for narrow in ({"limit": 5}, {"unit": ["ssh"]}):
        assert not srv._covered(call, [("d", "0", "systemd-journal", narrow)])
    assert "fields" not in srv._capped_note("systemd-journal") and "limit" in srv._capped_note("systemd-journal")


@pytest.mark.parametrize("place, options, noted", [("remote", {}, True), ("remote", {"unit": ["ssh"]}, True),
                                                   ("remote", {"limit": 9}, False), ("local", {}, False)])
async def test_a_journal_read_over_a_network_says_what_it_costs(monkeypatch, place, options, noted):
    async def _place(disk):
        return place
    monkeypatch.setattr(srv, "_disk_place", _place)
    assert await srv._cost_note("d", "0", "systemd-journal", options) == (srv.SYSTEMD_JOURNAL_COST_NOTE if noted else None)


def test_systemd_journals_help_claims_no_more_than_cdexp():
    help_ = srv.ANALYSIS_HELP["systemd-journal"]
    for words in ("not one list in time order", "any program can write them", "cdexp cannot say why",
                  "Not checked: the entries' hashes", "deleted journal files are not read", "still reads each file to its end",
                  "not the newest", "untrusted"):
        assert words in help_, words
    assert "systemd-journal" in srv.cdexp_run_analysis.__doc__ and "systemd-journal" not in srv.BASE_KINDS
# -- APFS containers and ZFS pools at an offset (cdexp 9cc24047, feature volume-at-containers) --------------------------

MIB = 1 << 20
MAKE_PLACES = """
import lzma, sys, tarfile
from pathlib import Path
from cdexp import cli
from cdexp.disk import volumes
fixtures, out = Path(sys.argv[1]), Path(sys.argv[2])
(out / "tank2.img").write_bytes(lzma.open(fixtures / "zfs" / "tank2.img.xz").read())
with lzma.open(fixtures / "apfs-encrypted.tar.xz") as src, tarfile.open(fileobj=src) as tar:
    tar.extractall(out, filter="data")
with open(out / "places.img", "wb") as image:
    for name in ("tank2.img", "apfs-encrypted.sparseimage"):
        disk = cli.open_any(str(out / name))
        part = next(v for v in volumes(disk, detect=False) if v.holds)
        at = (image.seek(0, 2) + (1 << 20)) >> 20 << 20
        part.fh.seek(0)
        image.truncate(at)
        while chunk := part.fh.read(1 << 20):
            image.seek(at) if not chunk.strip(b"\\0") else (image.seek(at), image.write(chunk))
            at += len(chunk)
        image.truncate(at)
        print((at - part.size) if part.size else 0)
        disk.close()
"""


@pytest.fixture(scope="module")
def places(cdexp_env, tmp_path_factory) -> tuple[str, str]:
    """A disk with no partition table: at:OFFSET of a ZFS pool, and of an encrypted Mac's APFS container."""
    work = tmp_path_factory.mktemp("places")
    made = subprocess.run([str(CDEXP_PYTHON), "-I", "-c", MAKE_PLACES, str(FIXTURES), str(work)], check=True,
                          capture_output=True, text=True)
    subprocess.run([str(CDEXP), "add", "places", str(work / "places.img")], env=cdexp_env, check=True,
                   capture_output=True)
    pool, mac = made.stdout.split()
    return f"at:{pool}", f"at:{mac}"


@pytest.fixture
def asked(monkeypatch) -> list[str]:
    secrets = {"op://Vault/cdexp-zfs/password": "cdexp-zfs-test",
               "op://Vault/cdexp-mac/password": json.loads((FIXTURES / "apfs-encrypted.json").read_text())["password"]}
    out: list[str] = []
    monkeypatch.setenv(vault.PREFIX_ENV, "op://Vault/cdexp-")
    monkeypatch.setattr(vault, "approve", lambda operation, ref, purpose: out.append(operation) or True)
    monkeypatch.setattr(vault, "read", lambda ref: secrets[ref].encode())
    return out


async def test_volumes_at_an_offset_are_listed_unlocked_and_read_by_their_labels(call, places, asked):
    pool, mac = places
    for place, inside, secret in ((pool, ":zfs68", "zfs"), (mac, ":apfs1", "mac")):
        rows = {v["label"]: v for v in (await call("cdexp_volume_info", disk="places", volume=place))["volumes"]}
        assert rows[place + inside]["locked"] and not rows[place + inside]["indexed"]
        with pytest.raises(Exception, match="cdexp_unlock"):
            await call("cdexp_ls", disk="places", volume=place + inside)
        done = await call("cdexp_unlock", disk="places", volume=place + inside, method="passphrase",
                          secret_ref=f"op://Vault/cdexp-{secret}/password", purpose="read it")
        assert done["unlocked"] and done["saved"] is False
        await call("cdexp_index_volume", disk="places", volume=place + inside, wait_seconds=60)
        listed = await call("cdexp_ls", disk="places", volume=place + inside)
        assert "hello.txt" in {e["name"] for e in listed["entries"]}
    assert len(asked) == 2 and all("volume at:" in operation for operation in asked)


async def test_an_offset_label_that_names_nothing_to_unlock_shows_no_dialog(call, places, asked, monkeypatch):
    pool, mac = places
    for label, words in ((pool, "is not locked"), (pool + ":zfs9999", "there is no volume"),
                         (mac + ":zfs68", "there is no volume"), (mac + ":apfs1@snap1", "unlocked with its volume"),
                         ("at:5 (your Mac's FileVault)", "is named at:OFFSET")):
        with pytest.raises(Exception, match=words):
            await call("cdexp_unlock", disk="places", volume=label, method="passphrase",
                       secret_ref="op://Vault/cdexp-zfs/password", purpose="test")
    _features(monkeypatch, ["unlock-unsaved", "volume-metadata"])
    with pytest.raises(Exception, match="volume-at-containers"):
        await call("cdexp_unlock", disk="places", volume=pool + ":zfs68", method="passphrase",
                   secret_ref="op://Vault/cdexp-zfs/password", purpose="test")
    assert asked == []


async def test_a_place_that_cannot_be_read_is_not_called_locked(call, asked, monkeypatch):
    """Only cdexp's "locked" says a place is locked: another error is given as it is, and no dialog is shown."""
    async def get(*segments, **_):
        if segments[-1] == "metadata":
            raise srv.CdexpApiError(502, "source_error", "the source did not answer")
        return ([{"name": "d"}] if segments == ("disks",) else {"volumes": []}), None
    _features(monkeypatch, ["unlock-unsaved", "volume-metadata", "volume-at-containers"])
    monkeypatch.setattr(srv.client, "get", get)
    for label in ("at:4096", "at:4096:apfs0"):
        with pytest.raises(Exception, match="the source did not answer"):
            await call("cdexp_unlock", disk="d", volume=label, method="passphrase",
                       secret_ref="op://Vault/cdexp-zfs/password", purpose="test")
    assert asked == []


async def test_a_locked_place_is_unlocked_by_its_own_label_first(call, asked, monkeypatch):
    posted = []

    async def get(*segments, **_):
        if segments[-1] == "metadata":
            raise srv.CdexpApiError(423, "locked", "volume at:4096 is LUKS-encrypted")
        return ([{"name": "d"}] if segments == ("disks",) else {"volumes": []}), None

    async def post(*segments, **kwargs):
        posted.append(segments)
        return {"unlocked": True}
    _features(monkeypatch, ["unlock-unsaved", "volume-metadata", "volume-at-containers"])
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    ask = {"disk": "d", "method": "passphrase", "secret_ref": "op://Vault/cdexp-zfs/password", "purpose": "test"}
    with pytest.raises(Exception, match="unlock at:4096 first"):
        await call("cdexp_unlock", volume="at:4096:apfs0", **ask)
    assert asked == posted == []
    await call("cdexp_unlock", volume="at:4096", **ask)
    assert len(asked) == 1 and posted == [("disks", "d", "volumes", "at:4096", "unlock")]


async def test_a_long_list_of_volumes_at_an_offset_is_cut_with_its_count(call, monkeypatch):
    held = [{"label": f"at:0:zfs{n}"} for n in range(srv.AT_VOLUMES_SHOWN + 1)]

    async def get(*segments, **_):
        return {"volume": "at:0", "volumes": list(held)}, None
    _features(monkeypatch, ["volume-metadata"])
    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_volume_info", disk="d", volume="at:0")
    assert (len(out["volumes"]), out["volumes_total"]) == (srv.AT_VOLUMES_SHOWN, len(held)) and out["volumes_note"]
    held.pop()
    assert "volumes_total" not in await call("cdexp_volume_info", disk="d", volume="at:0")


async def test_the_volume_parameter_names_the_volumes_at_an_offset():
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_ls")
    assert '"at:OFFSET:apfs0"' in tool.input_schema["properties"]["volume"]["description"]

# -- volume 0:zip (cdexp 600807b4, feature zip-beside-volume) -----------------------------------------------------------

def _gz(name: str) -> bytearray:
    return bytearray(gzip.decompress((FIXTURES / name).read_bytes()))


def _add(cdexp_env, folder, name: str, data: bytes, file: str = "") -> str:
    path = folder / (file or name + ".img")
    path.write_bytes(data)
    subprocess.run([str(CDEXP), "add", name, str(path)], env=cdexp_env, check=True, capture_output=True)
    return name


async def test_a_zip_at_the_end_of_a_disk_is_noted_beside_its_volume(call, cdexp_env, tmp_path):
    image = _gz("linux-ext4.img.gz")
    plain = await call("cdexp_disk_info", disk=_add(cdexp_env, tmp_path, "nozip", image))
    assert "zip_beside_note" not in plain and len(plain["volumes"]) == 1
    image[-8192:-8192 + len(ZIP_BYTES)] = ZIP_BYTES
    info = await call("cdexp_disk_info", disk=_add(cdexp_env, tmp_path, "withzip", image))
    assert [v["label"] for v in info["volumes"]] == ["0", "0:zip"] and info["volumes"][0]["fs_type"] == "ext"
    assert info["zip_beside_note"] == srv.ZIP_BESIDE_NOTE and "Examine volume 0 first" in srv.ZIP_BESIDE_NOTE


async def test_a_zip_over_the_start_is_not_said_to_be_near_the_end(call, cdexp_env, tmp_path):
    if not (CDEXP_SRC / "cdexp" / "xfsreplay.py").is_file():
        pytest.skip("this cdexp lists no 0:zip-end")
    image = _gz("linux-ext4.img.gz")
    image[:len(ZIP_BYTES)] = ZIP_BYTES
    one = await call("cdexp_disk_info", disk=_add(cdexp_env, tmp_path, "zipstart", image))
    assert one["zip_start_note"] == srv.ZIP_START_NOTE and "zip_beside_note" not in one
    image[-8192:-8192 + len(ZIP_BYTES)] = ZIP_BYTES
    two = await call("cdexp_disk_info", disk=_add(cdexp_env, tmp_path, "zipboth", image))
    assert [v["label"] for v in two["volumes"]] == ["0", "0:zip", "0:zip-end"]
    assert two["zip_start_note"] == srv.ZIP_START_NOTE
    assert two["zip_beside_note"].startswith("volume 0:zip-end is a ZIP archive that ends near the end")


def test_where_a_zip_lies_decides_and_an_unknown_place_is_as_before():
    said = srv._zips_beside
    assert said([{"label": "0", "offset": 0}, "odd", {"label": ["x"]}]) == {}
    assert list(said([{"label": "0:zip"}])) == list(said([{"label": "0:zip", "offset": 512}])) == ["zip_beside_note"]
    assert list(said([{"label": "0:zip", "offset": 0}])) == ["zip_start_note"]

# -- a GPT read from its second copy (cdexp 9255b980, feature gpt-backup) -----------------------------------------------

def _gpt() -> bytearray:
    """A 1 MiB disk with one GPT partition (sectors 100 to 899), written as both copies."""
    sectors, image = 2048, bytearray(MIB)
    image[446:462], image[510:512] = struct.pack("<B3xB3xII", 0, 0xEE, 1, sectors - 1), b"\x55\xaa"
    entries = bytearray(128 * 128)
    entries[:128] = (uuid.UUID("0fc63daf-8483-4772-8e79-3d69d8477de4").bytes_le + uuid.UUID(int=1).bytes_le
                     + struct.pack("<QQQ", 100, 899, 0) + "one".encode("utf-16-le").ljust(72, b"\0"))
    for here, other, at in ((1, sectors - 1, 2), (sectors - 1, 1, sectors - 33)):
        header = bytearray(struct.pack("<8sIIIIQQQQ16sQIII", b"EFI PART", 0x10000, 92, 0, 0, here, other, 34,
                                       sectors - 34, bytes(16), at, 128, 128, zlib.crc32(entries)))
        header[16:20] = struct.pack("<I", zlib.crc32(header))
        image[here * 512:here * 512 + 92], image[at * 512:at * 512 + len(entries)] = header, entries
    return image


async def test_a_gpt_read_from_its_second_copy_is_noted(call, cdexp_env, tmp_path):
    image = _gpt()
    whole = await call("cdexp_disk_info", disk=_add(cdexp_env, tmp_path, "gptwhole", image))
    assert "gpt_backup_note" not in whole and whole["volumes"][0]["offset"] == 51200
    image[2 * 512 + 33] ^= 2  # the first copy's entry alone: its partition begins elsewhere
    info = await call("cdexp_disk_info", disk=_add(cdexp_env, tmp_path, "gptdamaged", image))
    assert info["volumes"][0]["offset"] == 51200 and "read from the backup GPT" in info["volumes"][0]["description"]
    assert {e["in"] for e in info["partition_table"]["entries"]} >= {"GPT", "GPT backup"}
    assert info["gpt_backup_note"] == srv.GPT_BACKUP_NOTE and "listed twice" in srv.GPT_BACKUP_NOTE
    job = (await call("cdexp_run_analysis", disk="gptdamaged", kind="check-disk", wait_seconds=60))["job"]
    told = (await call("cdexp_analysis_help", kind="check-disk"))["help"]
    named = [r["what"] for r in (await call("cdexp_job_results", job_id=job["id"]))["rows"]]
    said = "unexplained: data in a GPT's unused entries"
    assert any(what.startswith(said) for what in named) and said in told, named

# -- fat-orphans' end_check and unplaced@BYTE rows (cdexp 3bd61328 and f719cc7f) ----------------------------------------

UNPLACED_DIR = 40  # clusters of the FAT16 volume made here
MISPLACED = 60


def _slot(name: bytes, cluster: int, attributes: int = 0x10, size: int = 0) -> bytes:
    raw = bytearray(32)
    raw[0:11], raw[11] = name, attributes
    raw[14:16] = raw[22:24] = struct.pack("<H", 0x6000)
    raw[16:20] = struct.pack("<HH", 0x5A21, 0x5A21)
    raw[24:32] = struct.pack("<HHI", 0x5A21, cluster, size)
    return bytes(raw)


@pytest.fixture(scope="module")
def orphans(cdexp_env, tmp_path_factory) -> tuple[str, int]:
    """A FAT16 volume (16 MiB, 2 KiB clusters) whose free clusters hold an orphaned folder with a whole PNG and a cut
    one, and a folder of another geometry with a REPORT.DOC whose recorded cluster is here some other data."""
    image = bytearray(16 * MIB)
    image[:62] = struct.pack("<3s8sHBHBHHBHHHIIBBBI11s8s", b"\xeb\x3c\x90", b"MSDOS5.0", 512, 4, 4, 2, 512, 32768, 0xF8,
                             32, 63, 255, 0, 0, 0x80, 0, 0x29, 1, b"NO NAME    ", b"FAT16   ")
    image[510:512] = b"\x55\xaa"
    for fat in (4, 36):
        image[fat * 512:fat * 512 + 4] = b"\xf8\xff\xff\xff"
    data = (4 + 2 * 32 + 32) * 512

    def put(cluster: int, content: bytes) -> int:
        at = data + (cluster - 2) * 2048
        image[at:at + len(content)] = content
        return at
    png = b"\x89PNG\r\n\x1a\n" + bytes(range(1, 200)) + bytes(4) + b"IEND\xaeB`\x82"
    put(20, _slot(b".          ", 20) + _slot(b"..         ", 0) + _slot(b"WHOLE   PNG", 21, 0x20, len(png))
        + _slot(b"CUT     PNG", 22, 0x20, len(png)))
    put(21, png)
    put(22, png[:-12] + b"another file")
    at = put(UNPLACED_DIR, _slot(b".          ", 11492) + _slot(b"..         ", 7)
             + _slot(b"REPORT  DOC", MISPLACED, 0x20, 100))
    put(MISPLACED, b"NOT ITS CONTENTS " * 10)
    return _add(cdexp_env, tmp_path_factory.mktemp("orphans"), "orphans", bytes(image)), at


@pytest.fixture
async def orphan_job(call, orphans) -> str:
    await call("cdexp_index_volume", disk="orphans", volume="0", wait_seconds=60)
    done = await call("cdexp_run_analysis", disk="orphans", volume="0", kind="fat-orphans", wait_seconds=60)
    assert done["job"]["status"] == "done", done
    return done["job"]["id"]


async def test_end_check_comes_with_contents_and_is_told(call, orphan_job):
    page = await call("cdexp_job_results", job_id=orphan_job, columns=["name", "contents"])
    ends = {r["name"]: r["end_check"] for r in page["rows"] if r["name"].endswith("PNG")}
    assert ends["WHOLE.PNG"].startswith("ends as a PNG should") and ends["CUT.PNG"].startswith("does not end as a PNG")
    assert page["columns_added"] == ["end_check"] and "not thereby whole" in page["columns_added_note"]
    told = (await call("cdexp_analysis_help", kind="fat-orphans"))["help"]
    assert "files_not_ending_as_their_type" in told and page["summary"]["files_not_ending_as_their_type"] == 1


async def test_an_unplaced_directorys_rows_carry_no_call_and_are_counted_apart(call, orphans, orphan_job):
    page = await call("cdexp_job_results", job_id=orphan_job, columns=["name", "kind", "size", "first_cluster"])
    rows = {r["name"]: r for r in page["rows"] if r["directory"] == f"unplaced@{orphans[1]}"}
    assert set(rows) == {"", "REPORT.DOC"} and rows["REPORT.DOC"]["first_cluster"] == MISPLACED
    assert "cannot be told" in rows["REPORT.DOC"]["contents"] and page["summary"]["unplaced_directories"] == 1
    assert "doc-meta" not in json.dumps(page)  # REPORT.DOC is the one document named
    # what lies in the cluster REPORT.DOC records is not in it, and the row is not one of a file with no data
    found = await call("cdexp_search_bytes", disk="orphans", volume="0", pattern="NOT ITS CONTENTS", recovered=orphan_job)
    assert found["matches"] and not any(m.get("recovered") for m in found["matches"])
    placed = next(v for v in found.values() if isinstance(v, dict) and "rows_read" in v)
    assert placed["rows_of_no_known_geometry"] == 1 and "rows_without_data" not in placed
    with pytest.raises(Exception, match="geometry"):
        await call("cdexp_read_file", disk="orphans", volume="0", path=f"@{orphans[1] + 64}")


def test_a_document_that_can_be_placed_still_offers_doc_meta():
    row = {"directory": "orphan@20", "name": "REPORT.DOC", "kind": "file"}
    assert srv._names_documents([row]) and not srv._names_documents([{**row, "directory": "unplaced@83968"}])


async def test_the_unplaced_rows_limits_are_told(call):
    told = (await call("cdexp_analysis_help", kind="fat-orphans"))["help"]
    assert "never read, hash, export or look up" in told and "unplaced_directories" in told
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_owner")
    assert "never an unplaced@BYTE row's" in tool.input_schema["properties"]["cluster"]["description"]

# -- check-disk's placed and fill_pattern (cdexp f367459d, feature check-disk-placed) -----------------------------------

async def test_check_disk_places_a_region_and_counts_a_fills_patterns(call, cdexp_env, tmp_path):
    image = _gz("luks-detached.img.gz")  # its first partition starts at 1 MiB
    boot = bytearray(512)
    boot[:3], boot[71:90], boot[510:] = b"\xeb\x00\x90", b"OLD STICK  FAT32   ", b"\x55\xaa"
    struct.pack_into("<HBHBHHBHHHII", boot, 11, 512, 32, 22, 2, 0, 0, 0xF8, 0, 63, 128, 32, 7821280)
    struct.pack_into("<IHHIHH", boot, 36, 8, 0, 0, 2, 1, 6)
    at = 16384 + 38 * 512 + 3 * 32 * 512  # cluster 5 of the FAT32 file system that boot sector tells of
    image[16384:16896], image[at:at + 1024] = boot, b"\xcc\x33" * 256 + b"\xc3" * 512
    disk = _add(cdexp_env, tmp_path, "fills", image)
    job = (await call("cdexp_run_analysis", disk=disk, kind="check-disk", wait_seconds=60))["job"]
    page = await call("cdexp_job_results", job_id=job["id"], columns=["offset", "what"])
    row = next(r for r in page["rows"] if r["offset"] == at)
    assert row["placed"].endswith("its cluster 5") and page["columns_added"] == ["placed"]
    assert "written over it since" in page["columns_added_note"]
    whole = (await call("cdexp_job_results", job_id=job["id"]))["rows"]
    fill = next(r["fill_pattern"] for r in whole if r["offset"] == at)
    assert [(u["unit"], u["sectors"]) for u in fill["by_sector"]] == [("cc 33", 1), ("c3", 1)] and fill["runs_total"] == 2
    told = (await call("cdexp_analysis_help", kind="check-disk"))["help"]
    assert "by_sector gives every repeated unit" in told and "assumes they describe what was there" in told

# -- owner's shared notes (cdexp 58fd313b) ------------------------------------------------------------------------------

async def test_a_shortened_owner_note_says_where_it_is_whole(call, cdexp_env, tmp_path):
    disk = _add(cdexp_env, tmp_path, "disc", _gz("udf-history-rm3.img.gz"))
    volume = (await call("cdexp_disk_info", disk=disk))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk=disk, volume=volume, wait_seconds=60)
    offsets = [n * 2048 for n in (300, 301, 302)]
    out = await call("cdexp_owner", disk=disk, volume=volume, offsets=offsets, wait_seconds=60)
    first, second, _ = [r["note"] for r in out["rows"]]
    assert "(same as [" not in first and "(same as [" in second and out["shared_notes_note"] == srv.OWNER_SHARED_NOTE
    assert any("in 3 rows' notes: " in note for note in out["summary"]["notes"])
    # the first row alone is whole; a later page has the shortened notes only, and summary.notes is on the first page
    whole = await call("cdexp_job_results", job_id=out["job"], limit=1)
    assert "shared_notes_note" not in whole
    later = await call("cdexp_job_results", job_id=out["job"], offset=1)
    assert later["shared_notes_note"] == srv.OWNER_SHARED_NOTE
    assert "notes" not in later["summary"] and "offset 0" in later["shared_notes_note"]
    matches = [{"offset": at} for at in offsets]
    assert (await srv._owners_of(disk, volume, volume, matches, 10 ** 6))["shared_notes_note"] == srv.OWNER_SHARED_NOTE
    assert "shared_notes_note" not in await srv._owners_of(disk, volume, volume, [{"offset": offsets[0]}], 10 ** 6)
    told = (await call("cdexp_analysis_help", kind="owner"))["help"]
    assert "(same as [N] above" in told and "it does not say which" in told

# -- damaged and incomplete images (cdexp 36cd81c1, cbc21e1e, 54913c5c, 7a159da9) ---------------------------------------

def _qcow2(second: int) -> bytes:
    """A 1.5 GiB qcow2 (64 KiB clusters) with an MBR; `second` is where the tables of its second 512 MiB are."""
    c = 65536
    raw = bytearray(4 * c)
    raw[:72] = struct.pack(">4sIQIIQIIQQIIQ", b"QFI\xfb", 2, 0, 0, 16, 3 << 29, 0, 3, c, 0, 0, 0, 0)
    raw[c:c + 24] = struct.pack(">QQQ", 1 << 63 | 2 * c, second and 1 << 63 | second, 0)
    raw[2 * c:2 * c + 8] = struct.pack(">Q", 1 << 63 | 3 * c)
    raw[3 * c + 446:3 * c + 462] = struct.pack("<B3xB3xII", 0, 0x83, 2048, 20480)
    raw[3 * c + 510:3 * c + 512] = b"\x55\xaa"
    return bytes(raw)


async def test_a_read_where_the_image_is_damaged_is_no_empty_place(call, cdexp_env, tmp_path):
    empty = _add(cdexp_env, tmp_path, "qcowok", _qcow2(0), "ok.qcow2")
    assert (await call("cdexp_read_bytes", disk=empty, offset=1 << 29, length=16))
    bad = _add(cdexp_env, tmp_path, "qcowbad", _qcow2(2 * 65536 + 512), "bad.qcow2")
    with pytest.raises(Exception, match="the image is damaged") as info:
        await call("cdexp_read_bytes", disk=bad, offset=1 << 29, length=16)
    assert srv.IMAGE_DAMAGED_NOTE in str(info.value) and "not an empty place" in srv.IMAGE_DAMAGED_NOTE


@pytest.mark.parametrize("message, damaged", [
    ("block 3 has payload state 5, which the format does not define: the block table is damaged", True),
    ("the block map at byte 5 and the data at byte 7: not both at a whole sector, so the header is damaged", True),
    ("chunk table 2 (no name) is damaged: 4 bytes, starting b'mish', for 0 chunks", True),
    ("no file /the image is damaged.txt", False)])
def test_cdexps_words_for_a_damaged_image(message, damaged):
    text = srv._describe(srv.CdexpApiError(500, "read_failed", message))
    assert (srv.IMAGE_DAMAGED_NOTE in text) == damaged


async def test_a_split_set_with_a_part_missing_is_said_to_be_part_of_a_disk(call, cdexp_env, tmp_path, monkeypatch):
    for part in ("002", "004"):
        (tmp_path / f"smithcase.{part}").write_bytes(bytes(MIB))
    disk = _add(cdexp_env, tmp_path, "split", bytes(MIB), "smithcase.001")
    info = await call("cdexp_disk_info", disk=disk)
    assert info["size"] == 2 * MIB and "part smithcase.003 is missing" in info["image"]
    assert info["image_incomplete_note"] == srv.IMAGE_INCOMPLETE_NOTE and "not shown to be absent" in srv.IMAGE_INCOMPLETE_NOTE
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    blind = await call("cdexp_disk_info", disk=disk)
    assert "smithcase" not in json.dumps(blind) and "only the 2 parts before it are read" in blind["image"]
    assert blind["image_incomplete_note"] == srv.IMAGE_INCOMPLETE_NOTE


async def test_a_vhd_opened_by_its_footers_copy_is_said_to_be_cut(call, cdexp_env, tmp_path):
    whole = lzma.decompress((FIXTURES / "vhd-dynamic.vhd.xz").read_bytes())
    kept = await call("cdexp_disk_info", disk=_add(cdexp_env, tmp_path, "vhdwhole", whole, "whole.vhd"))
    cut = await call("cdexp_disk_info", disk=_add(cdexp_env, tmp_path, "vhdcut", whole[:-512], "cut.vhd"))
    assert "image_cut_note" not in kept and cut["image_cut_note"] == srv.VHD_BY_COPY_NOTE and cut["volumes"]
