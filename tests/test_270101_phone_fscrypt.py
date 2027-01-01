"""What cdexp after 0.1.2 says beside the rows (phone-places b5489f23, evtx-header-time 09d54204), and its filter for encrypted files (fscrypt-said
287aff21)."""

from __future__ import annotations

import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed

import clouddiskexplorer_mcp.server as srv

COUNTS = [("biome", "other_devices"), ("browser-history", "other_places"), ("evtx", "header_times_other")]


@pytest.mark.parametrize(("kind", "name"), COUNTS)
async def test_the_count_leads_the_job_and_every_page_and_is_a_flag(call, monkeypatch, kind, name):
    from test_r1104 import _generation, _job
    from test_round25 import _done
    note = srv.SAID_COUNTS[kind, name]
    assert note.startswith(name) and srv.FLAG_NOTES[name] == note
    assert srv._summary_flags(kind, {name: 4, "left_out_no_time": 2}) == (
        [{"flag": "left_out_no_time", "count": 2}] if kind != "biome" else []) + [{"flag": name, "count": 4}]
    _job(monkeypatch, [], kind, [], summary={name: 4})
    _generation(monkeypatch)
    out = await srv._finished(_done(kind))
    assert (out[name], out[f"{name}_note"]) == (4, note) and list(out).index(name) < list(out).index("id")
    page = await call("cdexp_job_results", job_id="1-1")
    assert (page[name], page[f"{name}_note"]) == (4, note)
    assert set(srv.ROW_COUNTS_TOP) >= {name, f"{name}_note"}


@pytest.mark.parametrize(("kind", "name"), COUNTS)
@pytest.mark.parametrize("value", [0, True, "4", None])
def test_nothing_is_said_without_a_count(kind, name, value):
    assert srv._said_counts(kind, {name: value}) == {} and srv._said_counts("logins", {name: 4}) == {} and srv._said_counts(kind, None) == {}


def test_the_words_claim_no_more_than_cdexp_does():
    devices, places, times = (srv.SAID_COUNTS[c] for c in COUNTS)
    assert "not on this one" in devices and "did not read them" in places and "no browser" in places
    assert "no proof of a change" in times and "another computer or program" in times


async def test_an_older_cdexp_is_not_asked_for_encrypted_files(call, monkeypatch):
    async def older():
        return ["find-filters", srv.FIND_XATTRS_FEATURE]
    monkeypatch.setattr(srv, "_features", older)
    with pytest.raises(ToolFailed, match="fscrypt-said.*287aff21"):
        await call("cdexp_find", disk="floppy", volume="0", with_=["encrypted"])


async def test_files_that_a_real_linux_encrypted_are_found(call, cdexp_env, tmp_path):
    source = CDEXP_SRC / "tests" / "fixtures" / "fscrypt-ext4.img.xz"
    if "fscrypt-said" not in (await srv._features() or []) or not source.exists():
        pytest.skip("this cdexp has no fscrypt-said (before 287aff21)")
    (tmp_path / "d.img").write_bytes(lzma.decompress(source.read_bytes()))
    subprocess.run([str(CDEXP), "add", "fscrypted", str(tmp_path / "d.img")], env=cdexp_env, check=True, capture_output=True)
    on = {"disk": "fscrypted", "volume": (await call("cdexp_disk_info", disk="fscrypted"))["volumes"][0]["label"]}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    every = await call("cdexp_find", **on, count_only=True)
    found = await call("cdexp_find", **on, with_=["encrypted"], kind=["file"], fields=["path", "size"], limit=500)
    assert 0 < found["matched"] < every["matched"] and found["incomplete"] is False
    assert all(e["entry_note"].startswith("encrypted (fscrypt)") for e in found["entries"])
