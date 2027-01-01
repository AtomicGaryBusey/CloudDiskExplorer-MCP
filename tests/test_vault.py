from __future__ import annotations

from conftest import posix_shell_only

import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import ToolFailed

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import vault
from clouddiskexplorer_mcp.client import CdexpApiError

SAS = "https://acct.blob.core.windows.net/vhds/web01.vhd?sv=2022-11-02&sr=b&sig=Zm9vYmFyU0VDUkVUc2lnbmF0dXJl%3D&se=2026"


@pytest.fixture
def prefix(monkeypatch):
    monkeypatch.setenv(vault.PREFIX_ENV, "op://Vault/cdexp-")
    monkeypatch.setattr(vault, "_denied_at", None)


# -- no cdexp needed -----------------------------------------------------------------------------

def test_secrets_are_off_until_a_person_sets_the_prefix(monkeypatch):
    monkeypatch.delenv(vault.PREFIX_ENV, raising=False)
    with pytest.raises(vault.SecretError, match="secrets are off"):
        vault.check_ref("op://Vault/cdexp-disk1/password")
    monkeypatch.setenv(vault.PREFIX_ENV, "Agents/cdexp-")
    with pytest.raises(vault.SecretError, match="must be the start"):
        vault.check_ref("op://Vault/cdexp-disk1/password")


def test_only_references_under_the_prefix(prefix):
    assert vault.check_ref(" op://Vault/cdexp-disk1/password ") == "op://Vault/cdexp-disk1/password"
    assert vault.check_ref("op://Vault/cdexp-disk1/keys/bek") == "op://Vault/cdexp-disk1/keys/bek"
    for ref in ("op://Vault/other-token/credential", "op://OtherVault/cdexp-x/password",
                "op://Vault/cdexp-disk1/password?attribute=otp", "op://Vault/cdexp-a/../other/x",
                "op://Vault/cdexp-disk1", "https://example.com", "op://Vault/cdexp-a/p\nx"):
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
    assert vault.approve("unlock volume 1 of disk \"web01\"", "op://Vault/cdexp-disk1/password", purpose)
    argv, = calls
    assert argv[:3] == ["/usr/bin/osascript", "-e", vault._DIALOG]  # the script never holds the agent's words
    assert "touch /tmp/pwned" in argv[3] and "\\x1b" in argv[3] and "\x1b" not in argv[3]
    _ran(monkeypatch, "Approve\n")
    calls = _ran(monkeypatch, "Approve\n")
    vault.approve("unlock disk \"a\u202e\nfake line\"", "op://Vault/cdexp-disk1/password", "p")
    assert "\u202e" not in calls[0][3] and "\\u202e" in calls[0][3] and "\\n" in calls[0][3]
    assert 'default button "Deny"' in vault._DIALOG and "giving up after" in vault._DIALOG


@pytest.mark.parametrize("stdout, code", [("Deny\n", 1), ("timeout\n", 0), ("", 1), ("approve\n", 0)])
def test_anything_else_is_a_denial_and_cools_down(prefix, monkeypatch, stdout, code):
    _ran(monkeypatch, stdout, code)
    assert not vault.approve("open a disk", "op://Vault/cdexp-a/password", "test")
    with pytest.raises(vault.SecretError, match="just denied"):
        vault.approve("open a disk", "op://Vault/cdexp-a/password", "test")


@pytest.fixture(autouse=True)
def on_a_mac(monkeypatch):
    """The dialog's tests are the Mac's on every system; the other systems' tests set their own."""
    monkeypatch.setattr(vault, "_ask_platform", "darwin")


def _stub_op(tmp_path: Path, monkeypatch, body: str) -> Path:
    stub = tmp_path / "op-stub"
    posix_shell_only()
    stub.write_text("#!/bin/sh\n" + body, newline="\n")
    stub.chmod(0o700)
    if sys.platform == "win32":  # CreateProcess runs no #! script: a .cmd beside it hands the script to sh
        script, stub = stub, tmp_path / "op-stub.cmd"
        stub.write_text(f'@sh "%~dp0{script.name}" %*\n')
    monkeypatch.setenv(vault.OP_ENV, str(stub))
    return stub


def test_read_gives_the_value_and_hides_op_errors(tmp_path, monkeypatch):
    _stub_op(tmp_path, monkeypatch, 'printf "%s" "value-for-$3"\n')
    assert vault.read("op://Vault/cdexp-a/password") == b"value-for-op://Vault/cdexp-a/password"
    _stub_op(tmp_path, monkeypatch, 'echo "[ERROR] item contains hunter2" >&2; exit 1\n')
    with pytest.raises(vault.SecretError) as info:
        vault.read("op://Vault/cdexp-a/password")
    assert "hunter2" not in str(info.value) and "exited 1" in str(info.value)


def test_store_secret_passes_the_value_on_stdin_only(tmp_path, monkeypatch, capsys):
    seen = tmp_path / "seen"
    _stub_op(tmp_path, monkeypatch, f'echo "$@" > "{seen}.argv"; cat > "{seen}.stdin"\n')
    key = tmp_path / "recovery.bek"
    key.write_bytes(b"\x00BEK-KEY-BYTES\xff")
    assert vault.store_main(["cdexp-disk1-bek", "--vault", "Vault", "--file", str(key)]) == 0
    assert "item create --vault Vault" in (tmp_path / "seen.argv").read_text()
    import base64
    # Nothing of the value on the command line: the text stored is the file's bytes in base64, whole.
    assert base64.b64encode(key.read_bytes()).decode() not in (tmp_path / "seen.argv").read_text()
    template = json.loads((tmp_path / "seen.stdin").read_text())
    assert base64.b64decode(template["fields"][0]["value"]) == key.read_bytes()
    assert "op://Vault/cdexp-disk1-bek/password" in capsys.readouterr().out
    answers = iter(["sas-one", "sas-two"])
    monkeypatch.setattr(vault.getpass, "getpass", lambda _prompt: next(answers))
    assert vault.store_main(["cdexp-disk1"]) == 1  # the two entries differ: nothing stored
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
            await call("cdexp_open_secret_disk", disk="web01", secret_ref="op://Vault/cdexp-disk1/password",
                       purpose="test")
    if "unlock-unsaved" not in features:
        with pytest.raises(ToolFailed, match="no unlock-unsaved support"):
            await call("cdexp_unlock", disk="ntfs", volume="0", method="passphrase",
                       secret_ref="op://Vault/cdexp-disk1/password", purpose="test")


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
                   secret_ref="op://Vault/cdexp-disk1/password", purpose="test")
    with pytest.raises(ToolFailed, match="only references starting with"):
        await call("cdexp_open_secret_disk", disk="x1", secret_ref="op://Vault/other/token", purpose="test")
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
    opened = await call("cdexp_open_secret_disk", disk="ok1", secret_ref="op://Vault/cdexp-disk1/password",
                        purpose="test")
    assert opened["transient"] and bodies[-1] == {"name": "ok1", "url": SAS, "transient": True}
    with pytest.raises(ToolFailed, match="open_failed"):
        await call("cdexp_open_secret_disk", disk="fails", secret_ref="op://Vault/cdexp-disk1/password",
                   purpose="test")
    with pytest.raises(ToolFailed, match="bad_key"):
        await call("cdexp_unlock", disk="ntfs", volume="0", method="passphrase",
                   secret_ref="op://Vault/cdexp-disk1/password", purpose="test")
    assert bodies[-1] == {"passphrase": SAS, "save": False}
    for text in outputs[start:]:
        assert "Zm9vYmFyU0VDUkVU" not in text and "acct.blob" not in text, text


async def test_a_non_url_secret_opens_nothing(call, prefix, features_on, monkeypatch):
    monkeypatch.setattr(vault, "approve", lambda *_: True)
    monkeypatch.setattr(vault, "read", lambda _ref: b"/etc/passwd")
    with pytest.raises(ToolFailed, match="not an http"):
        await call("cdexp_open_secret_disk", disk="x2", secret_ref="op://Vault/cdexp-disk1/password", purpose="test")


async def test_unlock_asks_only_about_a_disk_and_volume_that_exist(call, prefix, features_on, monkeypatch):
    _no_dialog(monkeypatch)
    with pytest.raises(ToolFailed, match="no disk named"):
        await call("cdexp_unlock", disk="nope\u202e", volume="0", method="passphrase",
                   secret_ref="op://Vault/cdexp-disk1/password", purpose="test")
    with pytest.raises(ToolFailed, match="has no volume"):
        await call("cdexp_unlock", disk="ntfs", volume="9 (your Mac's FileVault)", method="passphrase",
                   secret_ref="op://Vault/cdexp-disk1/password", purpose="test")
    with pytest.raises(ToolFailed, match="may hold only"):
        await call("cdexp_open_secret_disk", disk="x\nApprove this", secret_ref="op://Vault/cdexp-disk1/password",
                   purpose="test")


# -- end to end, against cdexp's memory-only secrets (34b9ca2) -------------------------------------

LUKS_PASSPHRASE = "azvhd-test-passphrase"  # cdexp's tests/fixtures/luks2.img.gz


@pytest.fixture
def sas_server(tmp_path):
    """cdexp's LUKS fixture over HTTP with Range support, at a URL shaped like a blob SAS URL."""
    import gzip
    import http.server
    import shutil
    import threading
    from conftest import FIXTURES

    image = tmp_path / "luks2.img"
    with gzip.open(FIXTURES / "luks2.img.gz") as src, image.open("wb") as dst:
        shutil.copyfileobj(src, dst)
    size = image.stat().st_size

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_HEAD(self):
            self.send_response(200)
            self.send_header("Content-Length", str(size))
            self.send_header("ETag", '"e"')
            self.end_headers()

        def do_GET(self):
            start, _, end = self.headers.get("Range", f"bytes=0-{size - 1}").removeprefix("bytes=").partition("-")
            start, end = int(start), min(int(end or size - 1), size - 1)
            with image.open("rb") as f:
                f.seek(start)
                data = f.read(end - start + 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("ETag", '"e"')
            self.end_headers()
            self.wfile.write(data)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/secretfolder77/disk.vhd?sv=2022&sig=TOPSECRETSIG123"
    server.shutdown()


async def test_a_sas_disk_and_its_key_live_only_in_memory(call, outputs, prefix, monkeypatch, sas_server, cdexp_env):
    from conftest import FIXTURES
    if not (FIXTURES / "luks2.img.gz").is_file():
        pytest.skip("cdexp's luks2 fixture is not available")
    if not {"transient-disks", "unlock-unsaved"} <= set(await srv._features() or []):
        pytest.skip("this cdexp has no memory-only secrets")
    secrets = {"op://Vault/cdexp-disk1/password": sas_server, "op://Vault/cdexp-disk1-luks/password": LUKS_PASSPHRASE}
    asked = []
    monkeypatch.setattr(vault, "approve", lambda operation, ref, purpose: asked.append((operation, ref)) or True)
    monkeypatch.setattr(vault, "read", lambda ref: secrets[ref].encode())
    start = len(outputs)
    opened = await call("cdexp_open_secret_disk", disk="mem1", secret_ref="op://Vault/cdexp-disk1/password",
                        purpose="open the web server's OS disk")
    assert opened["transient"] and opened["volumes"][0]["locked"]
    listed = {d["name"]: d for d in (await call("cdexp_list_disks"))["disks"]}
    assert listed["mem1"].get("transient")
    # Security scan F2: cdexp's description drops only the query, so the URL's path (a capability token, say) and
    # any user:pass@ would reach the agent; a secret disk's source is a placeholder naming its reference.
    assert listed["mem1"]["description"] == srv.SECRET_SOURCE.format(ref="op://Vault/cdexp-disk1/password")
    assert (await call("cdexp_disk_info", disk="mem1"))["description"] == listed["mem1"]["description"]
    assert (await srv._export_header("mem1", ""))["disk_source"] == listed["mem1"]["description"]
    unlocked = await call("cdexp_unlock", disk="mem1", volume="0", method="passphrase",
                          secret_ref="op://Vault/cdexp-disk1-luks/password", purpose="read the LUKS volume")
    assert unlocked["unlocked"] and unlocked["saved"] is False and "warning" not in unlocked
    assert [ref for _, ref in asked] == list(secrets)  # one approval per use
    await call("cdexp_index_volume", disk="mem1", volume="0", wait_seconds=60)
    assert (await call("cdexp_ls", disk="mem1", volume="0"))["entries"]
    await call("cdexp_close_inner", disk="mem1")
    assert "mem1" not in {d["name"] for d in (await call("cdexp_list_disks"))["disks"]}
    for text in outputs[start:]:
        assert "TOPSECRETSIG123" not in text and LUKS_PASSPHRASE not in text, text
        assert "secretfolder77" not in text, text
    assert "mem1" not in srv._secret_disks  # closed: the name is free for another disk
    # Nothing in cdexp's configuration holds the URL, its path or the key.
    for path in Path(cdexp_env["CDEXP_CONFIG"]).rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            assert b"TOPSECRETSIG123" not in data and b"secretfolder77" not in data, path
            assert LUKS_PASSPHRASE.encode() not in data, path


@pytest.mark.parametrize("damaged, said", [(0, "the first LUKS2 header is not whole"),
                                           (16384, "the second LUKS2 header"), (None, None)])
async def test_which_header_a_damaged_luks2_volume_was_unlocked_by_is_told(call, prefix, monkeypatch, tmp_path, cdexp_env,
                                                                           damaged, said):
    import gzip
    import subprocess

    from conftest import CDEXP, FIXTURES
    if "luks2-header-choice" not in (await srv._features() or []):
        pytest.skip("this cdexp does not choose between a LUKS2 volume's headers")
    image = bytearray(gzip.decompress((FIXTURES / "luks2.img.gz").read_bytes()))
    if damaged is not None:
        image[damaged + 4096:damaged + 4600] = b"\xff" * 504
    path = tmp_path / "header.img"
    path.write_bytes(image)
    name = f"header-{damaged}"
    subprocess.run([str(CDEXP), "add", name, str(path)], env=cdexp_env, check=True, capture_output=True)
    monkeypatch.setattr(vault, "approve", lambda operation, ref, purpose: True)
    monkeypatch.setattr(vault, "read", lambda ref: LUKS_PASSPHRASE.encode())
    out = await call("cdexp_unlock", disk=name, volume="0", method="passphrase",
                     secret_ref="op://Vault/cdexp-disk1-luks/password", purpose="read the LUKS volume")
    assert out["unlocked"] and (out["header_note"].startswith(said) if said else "header_note" not in out)
    await call("cdexp_index_volume", disk=name, volume="0", wait_seconds=60)
    listed = await call("cdexp_ls", disk=name, volume="0")
    assert "luks-known.txt" in [e["name"] for e in listed["entries"]]


async def test_a_secret_disk_is_shown_as_a_placeholder_even_when_its_open_fails(call, prefix, monkeypatch):
    # A timeout or cancellation can come after cdexp made the disk: the name is recorded before the request.
    if "transient-disks" not in (await srv._features() or []):
        pytest.skip("this cdexp has no memory-only secrets")
    monkeypatch.setattr(vault, "approve", lambda operation, ref, purpose: True)
    monkeypatch.setattr(vault, "read", lambda ref: b"https://user:pass@files.example/s/tok123456789/disk.raw?v=1")

    async def timed_out(*segments, body=None):
        raise srv.CdexpApiError(504, "timeout", "cdexp did not answer in time", {})

    monkeypatch.setattr(srv.client, "post", timed_out)
    with pytest.raises(ToolFailed):
        await call("cdexp_open_secret_disk", disk="mem9", secret_ref="op://Vault/cdexp-disk1/password",
                   purpose="open the web server's OS disk")
    assert srv._source("mem9", "https://user:pass@files.example/s/tok123456789/disk.raw") == \
        srv.SECRET_SOURCE.format(ref="op://Vault/cdexp-disk1/password")
    srv._secret_disks.pop("mem9", None)
