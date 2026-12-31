"""cdexp 31a4aab6 and 15aa334d (feature mail-maildir): mail reads Maildir. A message's identifier is its file's name, evidence that no ready
call carries; file_ref, @N, names it there."""

from __future__ import annotations

import io
import subprocess
import tarfile

import pytest
from conftest import CDEXP
from test_round26 import _job
from test_round27 import FsVolume

import clouddiskexplorer_mcp.server as srv

DECLARED = ["mail", "mail-message", "mail-message-store", "mail-message-store-path", "mail-message-store-index", "mail-maildir"]
NAME = "cur/1340141974.M20046P2137.host#1:2,RS"
A, B = "/home/ann/Maildir", "/home/bob/Mail#dir"


def _row(store, ref, name=NAME, **more):
    return {"subject": "s", "store": store, "identifier": name, "file_ref": ref, "body": None, **more}


async def _page(call, monkeypatch, rows, summary=None):
    _job(monkeypatch, rows, "mail", DECLARED, FsVolume("ext4"), **({"summary": summary} if summary else {}))
    monkeypatch.setattr(srv, "_runs", {})
    monkeypatch.setattr(srv, "_job_options", {})
    srv._remember_run("1-1", "pc", "2", "mail", {})
    return await call("cdexp_job_results", job_id="1-1", columns=["subject", "body"])


async def test_a_ready_call_names_a_message_by_its_file_ref(call, monkeypatch):
    out = await _page(call, monkeypatch, [_row(A, "@12"), _row(A, "@13"), _row(A, None, 7)])
    assert out["read_bodies"]["arguments"]["options"] == {"message": ["@12", "@13", "7"]}


@pytest.mark.parametrize("ref", ["@", "@1x", "12", "@١", 12, True, "@12\\n", "@" + "1" * 21])
async def test_only_cdexps_form_goes_in_a_call(call, monkeypatch, ref):
    out = await _page(call, monkeypatch, [_row(A, ref)])
    assert "read_bodies" not in out and out["read_bodies_note"] == srv.BODIES_BY_NAME_NOTE and NAME not in str(out["read_bodies_note"])


def test_messages_of_two_stores_are_named_with_their_stores_numbers():
    rows = [_row(A, "@12"), _row(B, "@40")]
    out = srv._bodies_call(("pc", "2", "mail", {}), rows, True, "path", {A: 0, B: 1})
    assert out["read_bodies"]["arguments"]["options"] == {"message": ["0#@12", "1#@40"]}


@pytest.mark.parametrize("name, note", [("a letter.eml", srv.BODIES_BY_NAME_NOTE), (NAME, srv.BODIES_BY_NAME_NOTE),
                                        (None, srv.BODIES_CALL_WHOLE_NOTE), ("", srv.BODIES_CALL_WHOLE_NOTE)])
async def test_a_file_with_no_number_gets_the_note_in_any_folder(call, monkeypatch, name, note):
    assert (await _page(call, monkeypatch, [_row(A, None, name)]))["read_bodies_note"] == note


@pytest.mark.parametrize("rows, left", [([_row(A, "@12"), _row(A, None), _row(A, None, None)], 2), ([_row(A, "@12"), _row(A, None, 7)], None)])
async def test_rows_that_the_call_cannot_name_are_counted(call, monkeypatch, rows, left):
    out = await _page(call, monkeypatch, rows)
    assert out["read_bodies"]["arguments"]["options"]["message"][0] == "@12" and out.get("read_bodies_not_in_call") == left
    assert out.get("read_bodies_not_in_call_note") == (srv.BODIES_NOT_ALL_NOTE if left else None)


def test_one_file_in_two_stores_is_said_where_the_stores_have_no_numbers():
    rows = [_row(A, "@12"), _row(B, "@12")]  # a hard link
    out = srv._bodies_call(("pc", "2", "mail", {}), rows, True, "path", None)
    assert out["read_bodies_stores_note"] == srv.BODIES_STORES_NOTE.format(stores=2, repeated=1) + srv.BODIES_STORES_FORM


@pytest.mark.parametrize("value", ["@12", "0#@12", "x/" + "n" * 100])
async def test_an_older_cdexp_is_not_asked(call, monkeypatch, value):
    async def features():
        return DECLARED[:-1]

    monkeypatch.setattr(srv, "_features", features)
    with pytest.raises(Exception, match="mail-maildir"):
        await call("cdexp_run_analysis", disk="pc", volume="2", kind="mail", options={"message": [value, "3"]})


async def test_eml_and_emlx_files_are_read_by_their_ready_call(call, cdexp_env, tmp_path):
    if "mail-eml" not in (await srv._features() or []):
        pytest.skip("this cdexp reads no .eml (before b3ac96c2)")
    text = b"From: a@x.example\nSubject: %s\n\nThe text. " + b"word " * 100 + b"\nend-%s\n"
    loose, apple = text % (b"loose", b"one"), text % (b"apple", b"two")
    with tarfile.open(tmp_path / "e.tar", "w") as tar:
        for name, data in (("home/ann/a #1 letter.eml", loose),
                           ("Users/ann/Library/Mail/V10/U/INBOX.mbox/U/Data/Messages/7.emlx", b"%d\n" % len(apple) + apple)):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    subprocess.run([str(CDEXP), "add", "emlfiles", str(tmp_path / "e.tar")], env=cdexp_env, check=True, capture_output=True)
    on = {"disk": "emlfiles", "volume": (await call("cdexp_disk_info", disk="emlfiles"))["volumes"][0]["label"]}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    assert (await call("cdexp_find", **on, pattern="*.eml*"))["mail_note"] == srv.MAIL_ONE_EACH_NOTE
    job = await call("cdexp_run_analysis", **on, kind="mail", wait_seconds=60)
    page = await call("cdexp_job_results", job_id=job["job"]["id"], columns=["subject", "body"])
    assert {r["subject"] for r in page["rows"]} == {"loose", "apple"} and "read_bodies_not_in_call" not in page
    asked = page["read_bodies"]["arguments"]
    assert len(asked["options"]["message"]) == 2 and "letter" not in str(asked) and "Library" not in str(asked)
    whole = await call("cdexp_run_analysis", **asked, wait_seconds=60)
    rows = (await call("cdexp_job_results", job_id=whole["job"]["id"], columns=["subject", "body"]))["rows"]
    assert sorted(r["body"].strip()[-3:] for r in rows) == ["one", "two"]


async def test_a_message_of_a_real_maildir_is_read_by_its_ready_call(call, cdexp_env, tmp_path):
    if "mail-maildir" not in (await srv._features() or []):
        pytest.skip("this cdexp reads no Maildir (before 31a4aab6)")
    with tarfile.open(tmp_path / "m.tar", "w") as tar:
        for i, name in enumerate([NAME, "new/1340141999.M1P1.host", ".Sent/cur/13401420" + "9" * 90 + ".x:2,S"]):
            folder = tarfile.TarInfo(f"home/ann/Maildir/{name.rsplit('/', 1)[0]}")
            folder.type = tarfile.DIRTYPE
            tar.addfile(folder)
            for box in ("new", "cur"):
                other = tarfile.TarInfo(f"home/ann/Maildir/{'.Sent/' if name.startswith('.Sent') else ''}{box}")
                other.type = tarfile.DIRTYPE
                tar.addfile(other)
            data = f"From: a@x.example\nSubject: number {i}\n\nText {i} of the message. {'word ' * 100}end{i}\n".encode()
            info = tarfile.TarInfo(f"home/ann/Maildir/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    subprocess.run([str(CDEXP), "add", "maildir", str(tmp_path / "m.tar")], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk="maildir"))["volumes"][0]["label"]
    on = {"disk": "maildir", "volume": volume}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    job = await call("cdexp_run_analysis", **on, kind="mail", wait_seconds=60)
    page = await call("cdexp_job_results", job_id=job["job"]["id"], columns=["subject", "identifier", "body"])
    assert len(page["rows"]) == 3 and all(r["file_ref"].startswith("@") for r in page["rows"])
    asked = page["read_bodies"]["arguments"]
    assert set(asked["options"]["message"]) == {r["file_ref"] for r in page["rows"]}
    whole = await call("cdexp_run_analysis", **asked, wait_seconds=60)
    bodies = (await call("cdexp_job_results", job_id=whole["job"]["id"], columns=["subject", "body"]))["rows"]
    assert sorted(b["body"].strip()[-4:] for b in bodies) == ["end0", "end1", "end2"]
    for row in page["rows"]:  # and by the identifier itself, one of them with "#", one of over 64 characters
        one = await call("cdexp_run_analysis", **on, kind="mail", options={"message": row["identifier"]}, wait_seconds=60)
        assert one["job"]["result"]["rows"] == 1
