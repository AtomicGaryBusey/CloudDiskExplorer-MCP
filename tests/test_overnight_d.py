"""Overnight item d (owner decision 2026-12-03, cdexp 30413110, feature unlock-passwords): cdexp_unlock takes up to 16
1Password references for an archive or an encrypted APFS volume, approved in one dialog, each read only after it,
sent as cdexp's passwords with save false, and every value redacted from what comes back."""

from __future__ import annotations

import subprocess

import pytest
from conftest import ToolFailed

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import vault
from clouddiskexplorer_mcp.client import CdexpApiError

REFS = ["op://Vault/cdexp-zip/first", "op://Vault/cdexp-zip/second", "op://Vault/cdexp-zip/third"]
VALUES = {REFS[0]: b"correct horse\n", REFS[1]: b"battery-staple-2026", REFS[2]: b"tr0ub4dor&3"}


@pytest.fixture
def prefix(monkeypatch):
    monkeypatch.setenv(vault.PREFIX_ENV, "op://Vault/cdexp-")
    monkeypatch.setattr(vault, "_denied_at", None)


def test_one_dialog_names_every_reference(prefix, monkeypatch):
    shown = []

    def run(argv, **_kw):
        shown.append(argv[3])
        return subprocess.CompletedProcess(argv, 0, stdout="Approve\n", stderr="")

    monkeypatch.setattr(vault, "_ask_platform", "darwin")  # the other systems' prompts: test_approve.py
    monkeypatch.setattr(vault.subprocess, "run", run)
    assert vault.approve("unlock volume 1 of disk \"a\"", REFS, "open the archive")
    assert len(shown) == 1 and all(ref in shown[0] for ref in REFS) and "these 3 1Password secrets" in shown[0]
    vault.approve("x", REFS[0], "p")
    assert "the 1Password secret:\n" in shown[1]


def _cdexp(monkeypatch, features, answer):
    asked, bodies, read = [], [], []

    async def feats():
        return features

    async def require(feature, since=""):
        if feature not in features:
            raise srv.ToolError(f"this cdexp has no {feature} support")

    async def get(*segments, params=None, **_kw):
        if segments == ("disks",):
            return [{"name": "d"}], {}
        return {"volumes": [{"label": "1", "fs_type": "apfs"}]}, {}

    async def post(*segments, body=None):
        bodies.append(body)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def approve(operation, refs, purpose):
        asked.append(refs)
        return True

    def read_value(ref):
        read.append(ref)
        return VALUES[ref]

    monkeypatch.setattr(srv, "_features", feats)
    monkeypatch.setattr(srv, "_require", require)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(vault, "approve", approve)
    monkeypatch.setattr(vault, "read", read_value)
    return asked, bodies, read


FEATURES = ["unlock-unsaved", srv.UNLOCK_PASSWORDS_FEATURE]


async def test_several_passwords_are_sent_together(call, prefix, monkeypatch):
    asked, bodies, read = _cdexp(monkeypatch, FEATURES, {"unlocked": True, "saved": False})
    out = await call("cdexp_unlock", disk="d", volume="1", method="password", secret_refs=REFS + [REFS[0]],
                     purpose="open the archive")
    assert asked == [REFS] and read == REFS  # one dialog, a reference named twice asked once
    assert bodies == [{"passwords": ["correct horse", "battery-staple-2026", "tr0ub4dor&3"], "save": False}]
    assert out["note"].startswith("held in memory only")


async def test_no_value_reaches_a_result_or_error(call, prefix, monkeypatch, outputs):
    start = len(outputs)
    _cdexp(monkeypatch, FEATURES, CdexpApiError(422, "bad_key", "none of correct horse, battery-staple-2026 or "
                                                               "tr0ub4dor&3 opened it"))
    with pytest.raises(ToolFailed, match="bad_key"):
        await call("cdexp_unlock", disk="d", volume="1", method="passphrase", secret_refs=REFS, purpose="apfs")
    _cdexp(monkeypatch, FEATURES, {"unlocked": True, "saved": False, "note": "opened with tr0ub4dor&3"})
    await call("cdexp_unlock", disk="d", volume="1", method="passphrase", secret_refs=REFS, purpose="apfs")
    for text in outputs[start:]:
        assert not any(v in text for v in ("correct horse", "battery-staple-2026", "tr0ub4dor&3")), text


@pytest.mark.parametrize("args, match", [
    ({"secret_refs": REFS, "secret_ref": REFS[0]}, "not both or neither"),
    ({}, "not both or neither"),
    ({"secret_refs": REFS, "method": "recovery_password"}, "archive"),
    ({"secret_refs": ["op://Vault/other/token"]}, "only references starting with"),
])
async def test_refused_before_any_read(call, prefix, monkeypatch, args, match):
    asked, bodies, read = _cdexp(monkeypatch, FEATURES, {"saved": False})
    with pytest.raises(ToolFailed, match=match):
        await call("cdexp_unlock", **{"disk": "d", "volume": "1", "method": "password", "purpose": "open it", **args})
    assert not read and not bodies


async def test_refused_before_any_dialog_without_the_feature(call, prefix, monkeypatch):
    asked, bodies, read = _cdexp(monkeypatch, ["unlock-unsaved"], {"saved": False})
    with pytest.raises(ToolFailed, match=srv.UNLOCK_PASSWORDS_FEATURE):
        await call("cdexp_unlock", disk="d", volume="1", method="password", secret_refs=REFS, purpose="open it")
    assert not asked and not read and not bodies


async def test_more_than_sixteen_are_refused(call, prefix, monkeypatch):
    _cdexp(monkeypatch, FEATURES, {"saved": False})
    with pytest.raises(ToolFailed):
        await call("cdexp_unlock", disk="d", volume="1", method="password", purpose="open it",
                   secret_refs=[f"op://Vault/cdexp-z/p{i}" for i in range(17)])


async def test_a_denial_reads_nothing(call, prefix, monkeypatch):
    asked, bodies, read = _cdexp(monkeypatch, FEATURES, {"saved": False})
    monkeypatch.setattr(vault, "approve", lambda *_: False)
    with pytest.raises(ToolFailed, match="not approved"):
        await call("cdexp_unlock", disk="d", volume="1", method="password", secret_refs=REFS, purpose="open it")
    assert not read and not bodies
