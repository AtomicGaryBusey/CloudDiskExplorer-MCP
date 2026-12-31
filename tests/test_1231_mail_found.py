"""Files that hold one mail message each (Maildir, .eml, .emlx) lead to the mail analysis, where this cdexp reads them."""
import pytest

import clouddiskexplorer_mcp.server as srv

EML, MAILDIR = "mail-eml", srv.MAIL_MAILDIR_FEATURE
BOX = "/home/ann/Maildir/cur/1700000000.M1P2.host,S=12:2,S"


@pytest.mark.parametrize("path, feature", [
    ("/home/ann/a letter.EML", EML), ("/Users/ann/Library/Mail/V10/INBOX.mbox/Messages/7.partial.emlx", EML), (BOX, MAILDIR),
    (BOX.replace("/cur/", "/new/").replace(":2,S", ""), MAILDIR), ("C:\\Users\\ann\\x.eml", EML)])
def test_the_note_comes_where_cdexp_reads_them(monkeypatch, path, feature):
    for declared, said in (([feature], True), ([EML, MAILDIR], True), ([EML if feature == MAILDIR else MAILDIR], False), (None, False)):
        monkeypatch.setattr(srv, "_features_seen", declared)
        assert srv._mail_note([{"path": "/x"}, {"path": path}]) == ({"mail_note": srv.MAIL_ONE_EACH_NOTE} if said else {})


@pytest.mark.parametrize("path", ["/home/ann/eml", "/a/b.emlxx", "/usr/new/1.0", "/srv/cur/1700000000", BOX + "/x",
                                  "/home/ann/Maildir/tmp/1700000000.M1P2.host", "/home/ann/current/1700000000.a"])
def test_other_names_get_none(monkeypatch, path):
    monkeypatch.setattr(srv, "_features_seen", [EML, MAILDIR])
    assert srv._mail_note([{"path": path}]) == {}


def test_a_store_of_many_messages_is_named_first(monkeypatch):
    monkeypatch.setattr(srv, "_features_seen", [EML, MAILDIR])
    assert srv._mail_note([{"path": "/x.eml"}, {"path": "/x.dbx"}]) == {"mail_note": srv.MAIL_NOTE}


@pytest.mark.parametrize("lines, feature", [(srv.TRIAGE_LINUX_NEWER, MAILDIR), (srv.TRIAGE_PARITY["macos"], EML),
                                            (srv.TRIAGE_PARITY["windows"], EML)])
def test_triage_names_it_on_each_system(lines, feature):
    assert dict(lines)[feature].startswith("mail ")
