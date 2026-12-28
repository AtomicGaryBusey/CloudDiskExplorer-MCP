"""cdexp_carve's custody_note against what happens: where PhotoRec writes while it runs, seen from a program put in its place that looks,
runs the real PhotoRec and looks again (asked for by Codex's review of mcp-stable-20261228c, 2026-12-28)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import subprocess
import zlib
from pathlib import Path

import pytest
from conftest import CDEXP, _gunzip, cdexp_wrapper
from test_export import export_root  # noqa: F401 - the fixture

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export, process

SPY = """
import json, os, subprocess, sys
REAL, EXPORTS, SEEN = {real!r}, {exports!r}, {seen!r}
def tree(top):
    out = {{}}
    for at, _, names in os.walk(top):
        for name in names:
            path = os.path.join(at, name)
            with open(path, "rb") as f:
                out[os.path.relpath(path, top).replace(os.sep, "/")] = __import__("hashlib").sha256(f.read()).hexdigest()
    return out
if "/version" in sys.argv:
    sys.exit(subprocess.run([REAL, *sys.argv[1:]], stdin=subprocess.DEVNULL).returncode)
before = tree(EXPORTS)
code = subprocess.run([REAL, *sys.argv[1:]], stdin=subprocess.DEVNULL).returncode
told = os.path.dirname(sys.argv[sys.argv.index("/d") + 1])
with open(SEEN, "w", encoding="utf-8") as f:
    json.dump({{"told": told, "cwd": os.getcwd(), "image": sys.argv[sys.argv.index("/cmd") + 1], "before": before,
               "after": tree(EXPORTS), "staging": tree(told)}}, f)
sys.exit(code)
"""


def _png(seed: int) -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    pixels = b"".join(b"\0" + bytes((x * y * seed) % 251 for x in range(96)) for y in range(32))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 32, 32, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))


def _inside(path: str, folder: Path) -> bool:
    return Path(os.path.realpath(path)).is_relative_to(os.path.realpath(folder))


@pytest.mark.parametrize("volume", ["", "0"])
async def test_photorec_writes_in_cdexps_cache_and_never_in_the_export_folder(call, tmp_path, export_root, monkeypatch, volume):  # noqa: F811
    real = os.environ.get("CDEXP_PHOTOREC") or shutil.which("photorec") or shutil.which("photorec_win")
    if not real:
        pytest.skip("PhotoRec is not installed")
    monkeypatch.setenv(srv.CARVE_ENV, "1")
    image = bytearray(_gunzip("ntfs-slack.img.gz", tmp_path).read_bytes())
    at = image.index(bytes(64 << 10), len(image) // 2) + 4095 & ~4095  # an empty place of the volume
    image[at:at + len(_png(3))] = _png(3)
    (tmp_path / "carved.img").write_bytes(image)
    seen = tmp_path / "seen.json"
    (tmp_path / "bin").mkdir()
    spy = cdexp_wrapper(tmp_path / "bin", SPY.format(real=os.path.realpath(real), exports=str(export_root), seen=str(seen)))
    env = {**os.environ, "CDEXP_CONFIG": str(tmp_path / "config"), "CDEXP_CACHE": str(tmp_path / "cache"), "CDEXP_PHOTOREC": spy}
    subprocess.run([str(CDEXP), "add", "place", str(tmp_path / "carved.img")], env=env, check=True, capture_output=True)
    server = process.CdexpServer(executable=str(CDEXP), env=env)
    monkeypatch.setattr(srv.client, "server", server)
    try:
        out = await call("cdexp_carve", disk="place", volume=volume, purpose="where PhotoRec writes", folder="place", types=["png"], wait_seconds=120)
    finally:
        server.stop()
    assert out["job"]["status"] == "done" and out["custody_note"] == srv.CARVE_CUSTODY_NOTE, out["job"]
    saw = json.loads(seen.read_text(encoding="utf-8"))
    # "PhotoRec worked in a private folder of cdexp's cache, never in this one": its output, its log and its input copy
    assert _inside(saw["told"], tmp_path / "cache") and not _inside(saw["told"], export_root) and _inside(saw["cwd"], tmp_path / "cache")
    # The tool's text: a copy in cdexp's cache, or (cdexp 4633ff7f+) a whole plain local raw image itself, which stays as it was
    assert _inside(saw["image"], tmp_path / "cache") or (not volume and os.path.samefile(saw["image"], tmp_path / "carved.img"))
    assert (tmp_path / "carved.img").read_bytes() == image
    assert set(saw["before"]) == {f"place/{export.LOG_NAME}", f"{export.PRIVATE}/{export.LOG_NAME}"} and saw["after"] == saw["before"]
    carved = {name: digest for name, digest in saw["staging"].items() if name.endswith(".png")}
    assert hashlib.sha256(_png(3)).hexdigest() in carved.values() and any(n.endswith("report.xml") for n in saw["staging"])
    # "copied it here ... PhotoRec's own log and report are not kept"
    target = export_root / "place"
    kept = {p.relative_to(target).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in target.rglob("*") if p.is_file()}
    assert {n: d for n, d in kept.items() if n not in (export.LOG_NAME, export.MANIFEST_NAME)} == carved
    assert not os.path.exists(saw["told"])  # and nothing is left in the cache
