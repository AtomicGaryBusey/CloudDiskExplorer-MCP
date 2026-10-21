from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from conftest import ToolFailed

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import vault
from clouddiskexplorer_mcp.client import CdexpApiError

SAS = "https://acct.blob.core.windows.net/vhds/web01.vhd?sv=2022-11-02&sr=b&sig=Zm9vYmFyU0VDUkVUc2lnbmF0dXJl%3D&se=2026"


@pytest.fixture
def prefix(monkeypatch):
    monkeypatch.setenv(vault.PREFIX_ENV, "op://Agents/cdexp-")
    monkeypatch.setattr(vault, "_denied_at", 0.0)


# -- no cdexp needed -----------------------------------------------------------------------------

def test_secrets_are_off_until_a_person_sets_the_prefix(monkeypatch):
    monkeypatch.delenv(vault.PREFIX_ENV, raising=False)
    with pytest.raises(vault.SecretError, match="secrets are off"):
        vault.check_ref("op://Agents/cdexp-web01/password")
    monkeypatch.setenv(vault.PREFIX_ENV, "Agents/cdexp-")
    with pytest.raises(vault.SecretError, match="must be the start"):
        vault.check_ref("op://Agents/cdexp-web01/password")


def test_only_references_under_the_prefix(prefix):
    assert vault.check_ref(" op://Agents/cdexp-web01/password ") == "op://Agents/cdexp-web01/password"
    assert vault.check_ref("op://Agents/cdexp-web01/keys/bek") == "op://Agents/cdexp-web01/keys/bek"
    for ref in ("op://Agents/forgejo-token/credential", "op://ServiceNow/cdexp-x/password",
                "op://Agents/cdexp-web01/password?attribute=otp", "op://Agents/cdexp-a/../forgejo/x",
                "op://Agents/cdexp-web01", "https://example.com", "op://Agents/cdexp-a/p\nx"):
        with pytest.raises(vault.SecretError):
            vault.check_ref(ref)


def test_redact_removes_short_secrets_and_escaped_ones():
    assert vault.redact("key pw7 did not work", "pw7") == "key [secret] did not work"
    secret = 'p"ass\\wörd'
    out = vault.redact_all({"error": f"bad {secret}", secret: [secret]}, secret)
    assert secret not in str(out) and out == {"error": "bad [secret]", "[secret]": ["[secret]"]}
    with pytest.raises(vault.SecretError):
        vault.redact("x", "")


def test_redact_removes_the_secret_and_its_pieces():
    text = f"open_failed: {SAS} (sig=Zm9vYmFyU0VDUkVUc2lnbmF0dXJl= decoded) path /vhds/web01.vhd"
    out = vault.redact(text, SAS)
    assert "Zm9vYmFyU0VDUkVUc2lnbmF0dXJl" not in out and SAS not in out and "[secret]" in out


def _ran(monkeypatch, stdout: str, returncode: int = 0) -> list[list[str]]:
    calls: list[list[str]] = []

    def run(argv, **_):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, returncode, stdout=stdout, stderr="")
    monkeypatch.setattr(vault.subprocess, "run", run)
    return calls


def test_only_a_click_on_approve_approves_and_the_agents_text_is_data(prefix, monkeypatch):
    calls = _ran(monkeypatch, "Approve\n")
    purpose = 'x" & do shell script "touch /tmp/pwned" & "\x1b[31m'
    assert vault.approve("unlock volume 1 of disk \"web01\"", "op://Agents/cdexp-web01/password", purpose)
    argv, = calls
    assert argv[:3] == ["/usr/bin/osascript", "-e", vault._DIALOG]  # the script never holds the agent's words
    assert "touch /tmp/pwned" in argv[3] and "\\x1b" in argv[3] and "\x1b" not in argv[3]
    _ran(monkeypatch, "Approve\n")
    calls = _ran(monkeypatch, "Approve\n")
    vault.approve("unlock disk \"a\u202e\nfake line\"", "op://Agents/cdexp-web01/password", "p")
    assert "\u202e" not in calls[0][3] and "\\u202e" in calls[0][3] and "\\n" in calls[0][3]
    assert 'default button "Deny"' in vault._DIALOG and "giving up after" in vault._DIALOG


@pytest.mark.parametrize("stdout, code", [("Deny\n", 1), ("timeout\n", 0), ("", 1), ("approve\n", 0)])
def test_anything_else_is_a_denial_and_cools_down(prefix, monkeypatch, stdout, code):
    _ran(monkeypatch, stdout, code)
    assert not vault.approve("open a disk", "op://Agents/cdexp-a/password", "test")
    with pytest.raises(vault.SecretError, match="just denied"):
        vault.approve("open a disk", "op://Agents/cdexp-a/password", "test")


def _stub_op(tmp_path: Path, monkeypatch, body: str) -> Path:
    stub = tmp_path / "op-stub"
    stub.write_text("#!/bin/sh\n" + body)
    stub.chmod(0o700)
    monkeypatch.setenv(vault.OP_ENV, str(stub))
    return stub


def test_read_gives_the_value_and_hides_op_errors(tmp_path, monkeypatch):
    _stub_op(tmp_path, monkeypatch, 'printf "%s" "value-for-$3"\n')
    assert vault.read("op://Agents/cdexp-a/password") == b"value-for-op://Agents/cdexp-a/password"
    _stub_op(tmp_path, monkeypatch, 'echo "[ERROR] item contains hunter2" >&2; exit 1\n')
    with pytest.raises(vault.SecretError) as info:
        vault.read("op://Agents/cdexp-a/password")
    assert "hunter2" not in str(info.value) and "exited 1" in str(info.value)


def test_store_secret_passes_the_value_on_stdin_only(tmp_path, monkeypatch, capsys):
    seen = tmp_path / "seen"
    _stub_op(tmp_path, monkeypatch, f'echo "$@" > "{seen}.argv"; cat > "{seen}.stdin"\n')
    key = tmp_path / "recovery.bek"
    key.write_bytes(b"\x00BEK-KEY-BYTES\xff")
    assert vault.store_main(["cdexp-web01-bek", "--file", str(key)]) == 0
    assert "item create --vault Agents" in (tmp_path / "seen.argv").read_text()
    assert "QkVL" not in (tmp_path / "seen.argv").read_text()  # nothing of the value on the command line
    template = json.loads((tmp_path / "seen.stdin").read_text())
    import base64
    assert base64.b64decode(template["fields"][0]["value"]) == key.read_bytes()
    assert "op://Agents/cdexp-web01-bek/password" in capsys.readouterr().out
    answers = iter(["sas-one", "sas-two"])
    monkeypatch.setattr(vault.getpass, "getpass", lambda _prompt: next(answers))
    assert vault.store_main(["cdexp-web01"]) == 1  # the two entries differ: nothing stored
    with pytest.raises(SystemExit):
        vault.store_main(["bad title/x"])


# -- against a real cdexp gui --------------------------------------------------------------------

def _no_dialog(monkeypatch):
    def approve(*_):
        raise AssertionError("no dialog may be shown")
    monkeypatch.setattr(vault, "approve", approve)


async def test_tools_refuse_before_any_dialog_while_cdexp_lacks_the_feature(call, prefix, monkeypatch):
    _no_dialog(monkeypatch)
    features = await srv._features() or []
    if "transient-disks" not in features:
        with pytest.raises(ToolFailed, match="no transient-disks support"):
            await call("cdexp_open_secret_disk", disk="web01", secret_ref="op://Agents/cdexp-web01/password",
                       purpose="test")
    if "unlock-unsaved" not in features:
        with pytest.raises(ToolFailed, match="no unlock-unsaved support"):
            await call("cdexp_unlock", disk="ntfs", volume="0", method="passphrase",
                       secret_ref="op://Agents/cdexp-web01/password", purpose="test")


@pytest.fixture
def features_on(monkeypatch):
    async def present(_feature, _since=""):
        return None
    monkeypatch.setattr(srv, "_require", present)


async def test_a_denial_sends_nothing_to_cdexp(call, prefix, features_on, monkeypatch):
    monkeypatch.setattr(vault, "approve", lambda *_: False)
    monkeypatch.setattr(vault, "read", lambda _ref: pytest.fail("read after a denial"))
    posted = []
    real_post = srv.client.post
    monkeypatch.setattr(srv.client, "post", lambda *a, **k: posted.append(a) or real_post(*a, **k))
    with pytest.raises(ToolFailed, match="not approved"):
        await call("cdexp_unlock", disk="ntfs", volume="0", method="passphrase",
                   secret_ref="op://Agents/cdexp-web01/password", purpose="test")
    with pytest.raises(ToolFailed, match="only references starting with"):
        await call("cdexp_open_secret_disk", disk="x1", secret_ref="op://Agents/forgejo/token", purpose="test")
    assert posted == []


async def test_the_secret_never_reaches_a_result_or_error(call, outputs, prefix, features_on, monkeypatch):
    monkeypatch.setattr(vault, "approve", lambda *_: True)
    monkeypatch.setattr(vault, "read", lambda _ref: SAS.encode() + b"\n")
    bodies = []

    async def post(*segments, body=None):
        bodies.append(body)
        if segments == ("disks",):
            if body["name"] == "fails":
                raise CdexpApiError(502, "open_failed", f"cannot open {body['url']}")
            return {"name": body["name"], "description": body["url"]}
        raise CdexpApiError(422, "bad_key", f"the key {body.get('passphrase')} did not unlock it")
    monkeypatch.setattr(srv.client, "post", post)
    start = len(outputs)
    opened = await call("cdexp_open_secret_disk", disk="ok1", secret_ref="op://Agents/cdexp-web01/password",
                        purpose="test")
    assert opened["transient"] and bodies[-1] == {"name": "ok1", "url": SAS, "transient": True}
    with pytest.raises(ToolFailed, match="open_failed"):
        await call("cdexp_open_secret_disk", disk="fails", secret_ref="op://Agents/cdexp-web01/password",
                   purpose="test")
    with pytest.raises(ToolFailed, match="bad_key"):
        await call("cdexp_unlock", disk="ntfs", volume="0", method="passphrase",
                   secret_ref="op://Agents/cdexp-web01/password", purpose="test")
    assert bodies[-1] == {"passphrase": SAS, "save": False}
    for text in outputs[start:]:
        assert "Zm9vYmFyU0VDUkVU" not in text and "acct.blob" not in text, text


async def test_a_non_url_secret_opens_nothing(call, prefix, features_on, monkeypatch):
    monkeypatch.setattr(vault, "approve", lambda *_: True)
    monkeypatch.setattr(vault, "read", lambda _ref: b"/etc/passwd")
    with pytest.raises(ToolFailed, match="not an http"):
        await call("cdexp_open_secret_disk", disk="x2", secret_ref="op://Agents/cdexp-web01/password", purpose="test")


async def test_unlock_asks_only_about_a_disk_and_volume_that_exist(call, prefix, features_on, monkeypatch):
    _no_dialog(monkeypatch)
    with pytest.raises(ToolFailed, match="no disk named"):
        await call("cdexp_unlock", disk="nope\u202e", volume="0", method="passphrase",
                   secret_ref="op://Agents/cdexp-web01/password", purpose="test")
    with pytest.raises(ToolFailed, match="has no volume"):
        await call("cdexp_unlock", disk="ntfs", volume="9 (your Mac's FileVault)", method="passphrase",
                   secret_ref="op://Agents/cdexp-web01/password", purpose="test")
    with pytest.raises(ToolFailed, match="may hold only"):
        await call("cdexp_open_secret_disk", disk="x\nApprove this", secret_ref="op://Agents/cdexp-web01/password",
                   purpose="test")
