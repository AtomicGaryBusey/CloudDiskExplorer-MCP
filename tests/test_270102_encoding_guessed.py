"""Text in an older encoding, shown as cp1252: the answer says that this is a guess."""

from __future__ import annotations

import io
import subprocess
import tarfile

import pytest
from conftest import CDEXP

import clouddiskexplorer_mcp.server as srv


@pytest.mark.parametrize(("text", "codec"), [
    ("Der Schl\u00fcssel f\u00fcr die T\u00fcr", "cp1252"), ("\u042d\u0442\u043e \u0437\u0430\u043f\u0438\u0441\u044c \u0432\u0441\u0442\u0440\u0435\u0447\u0438", "cp1251"),
    ("\uc774\uac83\uc740 \ube44\ubc00 \ud68c\uc758\uc758 \uae30\ub85d", "euc_kr")])
def test_a_guess_is_said(text, codec):
    out = srv._encode(text.encode(codec))
    assert out["encoding"] == "cp1252" and out["encoding_basis"] == "guessed" and out["encoding_note"] == srv.ENCODING_GUESSED_NOTE
    asked = srv._encode(text.encode(codec), "cp1252")  # the agent's own choice
    assert asked["data"] == out["data"] and "encoding_basis" not in asked and "encoding_note" not in asked


@pytest.mark.parametrize("data", [b"plain words", "\u042d\u0442\u043e".encode() * 5, "plain words".encode("utf-16-le"), bytes(range(256)),
                                  b"plain words, and one control byte \x02 that no text has" * 3])
def test_what_is_no_guess_of_a_code_page_says_nothing(data):
    assert "encoding_basis" not in srv._encode(data)


@pytest.mark.parametrize("size", [300, 200_000])
async def test_a_read_of_a_file_says_it_and_fits_a_page(call, cdexp_env, tmp_path, size):
    line = "\u042d\u0442\u043e \u0437\u0430\u043f\u0438\u0441\u044c \u0432\u0441\u0442\u0440\u0435\u0447\u0438.\r\n".encode("cp1251")
    data = (line * (size // len(line) + 1))[:size]
    with tarfile.open(tmp_path / "a.tar", "w") as tar:
        entry = tarfile.TarInfo("notes.txt")
        entry.size = len(data)
        tar.addfile(entry, io.BytesIO(data))
    disk = f"oldtext{size}"
    subprocess.run([str(CDEXP), "add", disk, str(tmp_path / "a.tar")], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk=disk))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk=disk, volume=volume, wait_seconds=60)
    out = await call("cdexp_read_file", disk=disk, volume=volume, path="/notes.txt")
    assert out["encoding"] == "cp1252" and out["encoding_basis"] == "guessed" and srv._sent_bytes(out) <= srv.PAGE_BUDGET
