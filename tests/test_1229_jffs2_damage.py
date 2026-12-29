"""cdexp after 2cb6a167: a live JFFS2 file with a damaged node is told wherever it is read, not only where it is listed."""

from __future__ import annotations

import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_PYTHON, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv

HARM = """
import io, sys
from cdexp import jffs2
data = bytearray(open(sys.argv[1], "rb").read())
fs = jffs2.JFFS2(io.BytesIO(bytes(data)))
entry = max((e for e in fs.entries() if e.kind == "file"), key=lambda e: len(fs.data[e.ino]))
nodes = fs.data[entry.ino]
at = nodes[len(nodes) // 2].at
data[at + 4:at + 12] = bytes(8)
open(sys.argv[1], "wb").write(data)
print(entry.path)
"""


async def test_a_file_with_a_damaged_node_is_marked_by_every_tool_that_reads_it(call, cdexp_env, tmp_path):
    image = tmp_path / "x.img"
    image.write_bytes(lzma.decompress((CDEXP_SRC / "tests" / "fixtures" / "jffs2.img.xz").read_bytes()))
    harmed = subprocess.run([str(CDEXP_PYTHON), "-c", HARM, str(image)], env=cdexp_env, check=True, capture_output=True, text=True).stdout.strip()
    subprocess.run([str(CDEXP), "add", "jffs2-harmed", str(image)], env=cdexp_env, check=True, capture_output=True)
    on = {"disk": "jffs2-harmed", "volume": "0"}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    note = (await call("cdexp_stat", **on, path=harmed))["entry"].get("entry_note") or ""
    if "are in no node left" not in note:
        pytest.skip("this cdexp says nothing of a live JFFS2 file's lost nodes")
    hashed = await call("cdexp_hash_files", **on, paths=[harmed, "/etc/passwd"])
    if "damage_passed" not in hashed["items"][0]:
        if "lost_of" not in (CDEXP_SRC / "cdexp" / "files.py").read_text(encoding="utf-8").split("def place_damage_said")[1].split("\ndef ")[0]:
            pytest.skip("this cdexp's downloads do not say it")
    assert hashed["items"][0]["damage_passed"] is True and "damage_passed" not in hashed["items"][1]
    assert hashed["damage_passed_note"] == srv.DAMAGE_PASSED_NOTE
    assert (await call("cdexp_read_file", **on, path=harmed, max_bytes=64))["damage_passed"] is True
    searched = await call("cdexp_search_file", **on, path=harmed, pattern="no such text")
    assert searched["matches"] == [] and searched["damage_passed"] is True
