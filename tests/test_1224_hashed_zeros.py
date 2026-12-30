"""cdexp_hash_files says which files are only zeros, or empty: their hashes are those of every such file."""

import hashlib
import io
import subprocess
import tarfile

from conftest import CDEXP

import clouddiskexplorer_mcp.server as srv

FILES = {"zeros": bytes(3 << 20), "last": bytes((3 << 20) - 1) + b"x", "first": b"x" + bytes(3 << 20), "empty": b"", "text": b"abc"}


async def test_hashes_of_zeros_and_of_nothing_are_told(call, cdexp_env, tmp_path):
    archive = tmp_path / "z.tar"
    with tarfile.open(archive, "w") as tar:
        for name, data in FILES.items():
            member = tarfile.TarInfo(name)
            member.size = len(data)
            tar.addfile(member, io.BytesIO(data))
    subprocess.run([str(CDEXP), "add", "hashzeros", str(archive)], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk="hashzeros"))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk="hashzeros", volume=volume, wait_seconds=60)
    out = await call("cdexp_hash_files", disk="hashzeros", volume=volume, paths=[f"/{n}" for n in FILES] + ["/absent"])
    said = {i["path"][1:]: i.get("data_is") for i in out["items"]}
    assert said == {"zeros": "only_zeros", "last": None, "first": None, "empty": "empty", "text": None, "absent": None}
    assert {i["path"][1:]: i["sha256"] for i in out["items"] if "sha256" in i} == {
        n: hashlib.sha256(d).hexdigest() for n, d in FILES.items()}
    assert out["data_is_note"] == srv.HASHED_NOTHING_NOTE
    assert "data_is_note" not in await call("cdexp_hash_files", disk="hashzeros", volume=volume, paths=["/text"])


def test_every_note_on_zeros_names_a_file_whose_contents_are_elsewhere():
    """2026-12-30: cdexp up to 23f72dce reads an APFS file that macOS marks dataless as zeros up to its size."""
    assert "iCloud" in srv.NOT_ON_DISK_HINT and "APFS" in srv.NOT_ON_DISK_HINT and "Linux overlay" in srv.NOT_ON_DISK_HINT
    for note in (srv.HASHED_NOTHING_NOTE, srv.SEARCHED_ZEROS_NOTE, srv.SEARCHED_ZEROS_FILES_NOTE, srv.EXPORT_ZEROS_NOTE):
        assert note.endswith(". " + srv.NOT_ON_DISK_HINT)
