"""The start of a secret URL's signature, cut by a message and quoted with nothing of the URL before it, is hidden (2026-12-25)."""

from __future__ import annotations

import json

import pytest

import clouddiskexplorer_mcp.server as srv

SIG = "Ab3dEf%2Fh1jKlMnOpQrStUv%3D"
URL = f"https://one.example.net/share/first-disk.vhd?sv=2024-11-04&se=2027-01-01T00%3A00%3A00Z&project=production-of-disks&sig={SIG}"
HIDDEN = srv.SECRET_SOURCE.format(ref="op://V/a/url")


@pytest.fixture
def secret(monkeypatch):
    def put(url=URL):
        monkeypatch.setitem(srv._secret_disks, "s", "op://V/a/url")
        monkeypatch.setitem(srv._secret_urls, "s", url)
    put()
    return put


@pytest.mark.parametrize("said, shown", [
    ("sig=Ab3dEf", "sig=" + HIDDEN), ("bad query sv=2024-11-04&sig=Ab3dEf%2Fh1... (cut)", f"bad query sv=2024-11-04&sig={HIDDEN} (cut)"),
    ("near Ab3dEf%2Fh1jKl here", f"near {HIDDEN} here"), ("near Ab3dEf/h1jKlM here", f"near {HIDDEN} here"),
    ("sig=Ab3dEf/h1", "sig=" + HIDDEN), (f"sig={SIG}&sp=r", f"sig={HIDDEN}&sp=r"), (json.dumps("sig=Ab3dEf/h1jKlMn").replace("/", "\\/"), f'"sig={HIDDEN}"'),
    ("a,sig=Ab3dEf%2Fh1,b", f"a,sig={HIDDEN},b"),
    ("near Ab3dEf\\/h1jKlM here", f"near {HIDDEN} here"), ("near Ab3dEf%2Fh1j here", f"near {HIDDEN} here"),
    # what is left: too little of it, another's signature, and the values that are no signature
    ("sig=Ab3dE", "sig=Ab3dE"), ("Ab3dEf%2Fh1", "Ab3dEf%2Fh1"), ("sig=Zb3dEf%2Fh1jKlMn", "sig=Zb3dEf%2Fh1jKlMn"),
    ("sv=2024-11-04&se=2027-01-01T00%3A", "sv=2024-11-04&se=2027-01-01T00%3A"), ("project=production-of", "project=production-of")])
def test_a_cut_signature_is_hidden_and_nothing_else(secret, said, shown):
    assert srv._scrub(said) == shown and srv._scrub(shown) == shown
    assert srv._scrub_cells([{"m": said}])[0]["m"] == shown


@pytest.mark.parametrize("key, value, hidden", [
    ("X-Amz-Signature", "0123456789abcdef0123456789abcdef", True), ("x-goog-signature", "0123456789abcdef0123456789abcdef", True), ("Signature", "0123456789abcdef", True),
    ("sig", "0123456789abcde", False), ("X-Amz-Security-Token", "IQoJb3JpZ2luX2VjEXAMPLE0123456789", False), ("design", "0123456789abcdef", False)])
def test_only_a_signatures_start_is_looked_for(secret, key, value, hidden):
    secret(f"https://one.example.net/share/first-disk.vhd?{key}={value}")
    said = f"{key}={value[:14]}"
    assert (srv._scrub(said) == f"{key}={HIDDEN}") is hidden and (srv._scrub(said) == said) is not hidden


def test_with_no_secret_disk_nothing_is_looked_for():
    assert srv._scrub(f"sig={SIG}") == f"sig={SIG}"
