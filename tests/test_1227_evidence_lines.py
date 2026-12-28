"""A disk's evidence list holds more than an acquirer's record: the snapshots of a qcow2 (cdexp abc434d8), a VHD Set or a Parallels
bundle, and a source without a strong version marker. None of these is an image that check-image checks, and in a blind
examination they named the source."""

from __future__ import annotations

import http.server
import json
import re
import subprocess
import tarfile
import threading

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed

import clouddiskexplorer_mcp.server as srv

FIXTURES = CDEXP_SRC / "tests" / "fixtures"
GUID = "{5fbaabe3-6958-40ff-92a7-860e329aab41}"
TAKEN = "2026-12-01T10:00:00Z"


def _add(cdexp_env, name, source):
    subprocess.run([str(CDEXP), "add", name, str(source)], env=cdexp_env, check=True, capture_output=True)


def _unpacked(tmp_path, archive):
    if not (FIXTURES / archive).exists():
        pytest.skip(f"this cdexp has no {archive}")
    with tarfile.open(FIXTURES / archive) as t:
        t.extractall(tmp_path, filter="data")
    return tmp_path


def _evidence(info, key):
    return [e["value"] for e in info["evidence"] if e["key"] == key]


@pytest.fixture
def web():
    """An image from a web server that gives no version marker."""
    data = bytes(4 << 20)

    class Plain(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_HEAD(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()

        def do_GET(self):
            first, last = map(int, re.match(r"bytes=(\d+)-(\d+)", self.headers["Range"]).groups())
            part = data[first:last + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {first}-{first + len(part) - 1}/{len(data)}")
            self.send_header("Content-Length", str(len(part)))
            self.end_headers()
            self.wfile.write(part)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Plain)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/cases/SMITH-laptop.dd"
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("blind", ["", "1"])
async def test_a_source_without_a_version_marker(call, cdexp_env, monkeypatch, web, blind):
    _add(cdexp_env, f"unversioned{blind}", web)
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, blind)
    info = await call("cdexp_disk_info", disk=f"unversioned{blind}")
    assert "check_image_call" not in info and "check_image_note" not in info
    said = _evidence(info, "source version")
    if blind:
        assert said == [srv.HIDDEN_VERSION] and "SMITH" not in json.dumps(info) and "127.0.0.1" not in json.dumps(info)
    else:
        assert len(said) == 1 and "SMITH-laptop.dd" in said[0]


@pytest.mark.parametrize("blind", ["", "1"])
async def test_a_qcow2_with_snapshots(call, cdexp_env, monkeypatch, tmp_path, blind):
    path = _unpacked(tmp_path, "qcow-snapshots.tar.gz") / "many.qcow2"
    _add(cdexp_env, f"qnow{blind}", path)
    _add(cdexp_env, f"qthen{blind}", f"snapshot:2#{path}")
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, blind)
    for name in ("qnow", "qthen"):
        info = await call("cdexp_disk_info", disk=name + blind)
        assert "check_image_call" not in info
        said = _evidence(info, "snapshot")
        assert len(said) == 3 and all(re.search(srv._SNAPSHOT_TIME, line) for line in said)
        shown = json.dumps(info)
        assert ("later" in shown) is not bool(blind)
        if blind:
            assert "first" not in " ".join(said) + info["image"] and "many" not in shown
            assert all(re.fullmatch(re.escape(srv.HIDDEN_SNAPSHOT) + ", " + srv._SNAPSHOT_TIME, line) for line in said)
            assert srv.SNAPSHOTS_HIDDEN in info["image"]
        assert ("not its current state" in info["image"]) is (name == "qthen")


@pytest.mark.parametrize("blind", ["", "1"])
async def test_a_vhd_set(call, cdexp_env, monkeypatch, tmp_path, blind):
    _add(cdexp_env, f"vset{blind}", _unpacked(tmp_path, "vhds-server2025.tar.xz") / "vhds-server2025-second" / "set.vhds")
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, blind)
    info = await call("cdexp_disk_info", disk=f"vset{blind}")
    assert "check_image_call" not in info
    said = _evidence(info, "snapshot")
    assert len(said) == 2 and all(re.search(srv._SNAPSHOT_TIME, line) for line in said) and all((".avhdx" in line) is not bool(blind) for line in said)


@pytest.mark.parametrize("value, shown", [
    (f"1, 'a, 1999-01-01T00:00:00Z, read here', {TAKEN}, read here", f", {TAKEN}"),
    (f"1, 'a\nb', {TAKEN}, with 4096 bytes of the machine's memory and state, open as snapshot:1#SOURCE", f", {TAKEN}"),
    (f"1999-01-01T00:00:00Z, 'a', {TAKEN}, open as snapshot:1999-01-01T00:00:00Z#SOURCE", f", {TAKEN}"),
    (f"1, 'a, 1999-01-01T00:00:00Z, open as snapshot:9', {TAKEN}, read here", f", {TAKEN}"),
    ("1, 'a, 1999-01-01T00:00:00Z, read here', -, read here", ""),
    (f"{GUID}, {TAKEN}, in SMITH.avhdx", f", {TAKEN}"),
    (f"{GUID}, time unknown, in SMITH.avhdx", ""),
    ("1, 'at 1999-01-01T00:00:00Z', -, read here", ""),
    (f"{GUID}, the base, read here, SMITH", ""),
    (None, "")])
def test_a_snapshot_line_keeps_only_its_own_time(value, shown):
    assert srv._blind_evidence({"key": "snapshot", "value": value}) == {"key": "snapshot", "value": srv.HIDDEN_SNAPSHOT + shown}


@pytest.mark.parametrize("entry", [
    {"key": "snapshot", "value": f"{GUID}, the base, open as SOURCE#{GUID}"},
    {"key": "snapshot", "value": f"{GUID}, after {GUID}, current state, read here"},
    {"key": "snapshot", "value": "and 12 more"}, {"key": "stored MD5", "value": "0" * 32}, {"key": ["snapshot"]}, "snapshot", None])
def test_a_line_that_names_nothing_is_shown(entry):
    assert srv._blind_evidence(entry) == entry


def test_an_unreadable_list_and_a_label_are_hidden():
    assert srv._blind_evidence({"key": "snapshots", "value": "unreadable: SMITH.vhds"})["value"] == srv.HIDDEN_SNAPSHOTS_UNREAD
    assert srv._blind_evidence({"key": "examiner", "value": "J. Smith"})["value"] == srv.HIDDEN_LABEL


@pytest.mark.parametrize("blind", ["", "1"])
async def test_a_qcow2_with_a_data_file(call, cdexp_env, monkeypatch, tmp_path, blind):
    """cdexp 1433f7ab: the image line, and the error where the file is not there, name the file."""
    folder = _unpacked(tmp_path, "qcow-datafile.tar.gz")
    path = next(folder.rglob("plain.qcow2"))
    alone = tmp_path / "alone"
    alone.mkdir()
    (alone / "other.qcow2").write_bytes(path.read_bytes())
    _add(cdexp_env, f"qdata{blind}", path)
    _add(cdexp_env, f"qalone{blind}", alone / "other.qcow2")
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, blind)
    info = await call("cdexp_disk_info", disk=f"qdata{blind}")
    with pytest.raises(ToolFailed, match="external data file") as failed:
        await call("cdexp_disk_info", disk=f"qalone{blind}")
    assert ("plain.data" in info["image"]) is not bool(blind) and "its data in the file" in info["image"]
    assert ("plain.data" in str(failed.value)) is not bool(blind)
    if blind:
        assert srv.DATA_FILE_HIDDEN in info["image"] and srv.DATA_FILE_HIDDEN in str(failed.value)
        assert "alone" not in str(failed.value).replace(f"qalone{blind}", "")


def test_a_data_file_is_learned_for_later_errors(monkeypatch):
    monkeypatch.setattr(srv, "_parent_names", set())
    srv._blind_image("qcow2 version 3, 1.00 GiB; its data in the file 'SMITH-disk.raw'; backing file 'JONES-disk.img'")
    assert srv._parent_names == {"SMITH-disk.raw", "JONES-disk.img"}


def test_every_placeholder_survives_the_scrub():
    assert {srv.HIDDEN_VERSION, srv.HIDDEN_SNAPSHOT, srv.HIDDEN_SNAPSHOTS_UNREAD, srv.DATA_FILE_HIDDEN} <= set(srv.PLACEHOLDERS)


@pytest.mark.parametrize("key", ["snapshot", "source version", "snapshots", "acquired"])
def test_only_an_image_that_can_be_checked_is_one(key):
    assert not srv._checked_image({"image": "qcow2 version 3, 1.00 GiB", "evidence": [{"key": key, "value": "x"}]})


@pytest.mark.parametrize("key", ["stored MD5", "stored checksums"])
def test_an_image_that_stored_something_to_compare_is_one(key):
    assert srv._checked_image({"image": "x", "evidence": [None, {"key": key, "value": "x"}]})


def test_a_snapshot_source_names_its_image():
    assert srv._description_forms("snapshot:2#/x/SMITH.qcow2") == srv._description_forms("/x/SMITH.qcow2")
