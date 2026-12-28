"""The export root's file-system check, for the root and for each folder below it (ZGX, 2026-12-23)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import ToolFailed
from test_carve import _carving_on, _cdexp  # noqa: F401 - a fixture (autouse), and the stand-in cdexp
from test_export import export_root  # noqa: F401 - the fixture

from clouddiskexplorer_mcp import export
from clouddiskexplorer_mcp import privateroot as pr

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX: Windows' check is winfs.check_private")


@pytest.fixture
def typed(monkeypatch):
    """typed(path, kind): from now on `path` is on a filesystem of that type, whether asked by path or descriptor."""
    kinds: dict[tuple[int, int], str] = {}

    def kind_of(where):
        st = os.stat(where)
        return kinds.get((st.st_dev, st.st_ino))

    if sys.platform == "darwin":
        real = pr._mac_libc()

        class Libc:
            def __getattr__(self, name):
                return getattr(real, name)

            @staticmethod
            def _asked(call, where, out):
                code = call(where, out)
                if (kind := kind_of(where)) is not None:
                    out._obj.f_fstypename = kind.encode()
                return code

            def statfs(self, path, out):
                return self._asked(real.statfs, path, out)

            def fstatfs(self, fd, out):
                return self._asked(real.fstatfs, fd, out)

        libc = Libc()
        monkeypatch.setattr(pr, "_mac_libc", lambda: libc)
    else:
        real_fs = pr._linux_fs
        monkeypatch.setattr(pr, "_linux_fs", lambda where: kind_of(where) or real_fs(where))

    def put(path: Path, kind: str) -> None:
        st = os.stat(path)
        kinds[(st.st_dev, st.st_ino)] = kind
    return put


ALLOWED = "hfs" if sys.platform == "darwin" else "tmpfs"


@pytest.fixture
def root(tmp_path):
    made = tmp_path / "root"
    (made / "case" / "inner").mkdir(parents=True, mode=0o700)
    return made.resolve()


@pytest.mark.parametrize("name", ["case", "case/inner"])
def test_a_folder_below_is_checked_as_the_root_is(root, typed, name):
    pr.check(root, ["case/inner/new"])
    typed(root / name, ALLOWED)
    pr.check(root, ["case/inner/new"])
    typed(root / name, "nfs")
    with pytest.raises(pr.NotPrivate, match=f"{name}: on a nfs"):
        pr.check(root, ["case/inner/new"])
    pr.check(root, ["other/new"])


def test_a_file_below_is_checked_as_the_root_is(root, typed):
    log = root / "case" / "log"
    log.write_text("x")
    typed(log, "nfs")
    with pytest.raises(pr.NotPrivate, match="log: on a nfs"):
        pr.check(root, ["case/log"])


def test_the_root_is_checked_by_descriptor_too(root, typed, monkeypatch):
    monkeypatch.setattr(pr, "_filesystem", lambda _root: None)  # by its path
    pr.check(root, ["case"])
    typed(root, "nfs")
    with pytest.raises(pr.NotPrivate, match="root: on a nfs"):
        pr.check(root, ["case"])


@pytest.mark.parametrize("by", ["folder", "link"])
def test_a_component_replaced_while_it_is_examined_is_refused(root, monkeypatch, by):
    real, moved = os.stat, []

    def stat(path, *args, **kw):
        st = real(path, *args, **kw)
        if path == "case" and not moved:
            moved.append(os.rename(root / "case", root / "was"))
            if by == "folder":
                (root / "case").mkdir(mode=0o700)
            else:  # to the same folder: only an open that follows no link tells them apart
                (root / "case").symlink_to(root / "was")
        return st
    monkeypatch.setattr(pr.os, "stat", stat)
    with pytest.raises(pr.NotPrivate, match="case: (replaced while it was|cannot be) examined"):
        pr.check(root, ["case"])


@pytest.mark.parametrize("name", ["", "case", "case/inner"])
def test_open_folder_checks_what_it_holds_before_it_makes_anything(root, typed, name):
    typed(root / name, "nfs")
    before = sorted(root.rglob("*"))
    with pytest.raises(export.ExportError, match="on a nfs"):
        export.open_folder(root, "case/inner/new")
    assert sorted(root.rglob("*")) == before


def test_open_folder_checks_the_folder_it_made(root, typed, monkeypatch):
    real = export._mkdir_at

    def mkdir(fd, part):
        real(fd, part)
        typed(root / "case" / "new", "nfs")
    monkeypatch.setattr(export, "_mkdir_at", lambda fd, part: mkdir(fd, part) if part == "new" else real(fd, part))
    with pytest.raises(export.ExportError, match="new: on a nfs"):
        export.open_folder(root, "case/new")
    assert not (root / "case" / "new" / export.LOG_NAME).exists()


@pytest.mark.parametrize("folder", ["case/new", "case\\new"])
@pytest.mark.parametrize("tool", ["cdexp_export", "cdexp_export_range", "cdexp_export_results", "cdexp_export_find", "cdexp_carve"])
async def test_each_tool_checks_the_folders_before_it_makes_anything(call, export_root, typed,  # noqa: F811
                                                                     monkeypatch, tool, folder):
    if tool in ("cdexp_export", "cdexp_export_results", "cdexp_export_find"):
        await call("cdexp_index_volume", disk="ntfs", volume="0", wait_seconds=60)
    if tool == "cdexp_carve":
        _cdexp(monkeypatch)
        arguments = {"disk": "pc", "volume": "1"}
    elif tool == "cdexp_export":
        arguments = {"disk": "ntfs", "volume": "0", "paths": ["/big/renamed-201.txt"]}
    elif tool == "cdexp_export_results":
        job = await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="index-slack", wait_seconds=60)
        arguments = {"job_id": job["job"]["id"]}
    elif tool == "cdexp_export_find":
        arguments = {"disk": "ntfs", "volume": "0", "search": {}}
    else:
        arguments = {"disk": "hidden", "offset": 0, "length": 512}
    (export_root / "case").mkdir(mode=0o700)
    typed(export_root / "case", "nfs")
    with pytest.raises(ToolFailed, match="case: on a nfs"):
        await call(tool, purpose="the folders are checked", folder=folder, **arguments)
    assert [p.name for p in export_root.rglob("*")] == ["case"]


# Real mounts, in a user namespace of its own. Every id but this account's is unmapped there, so what root owns above
# the export root reads as the overflow account's: the child takes that as root's, above the root only.
MOUNTS = r"""
import os, sys
from pathlib import Path
from clouddiskexplorer_mcp import export, privateroot as pr
root, real = Path(sys.argv[1]), pr._lstat
nobody = int(Path("/proc/sys/kernel/overflowuid").read_text())
def lstat(path):
    st = real(path)
    return os.stat_result([0 if i == 4 and v == nobody else v for i, v in enumerate(st)])
pr._lstat = lstat
for name in ("plain", "bound", "memory", "layered"):
    for how in (lambda: pr.check(root, [name]), lambda: os.close(export.open_folder(root, name + "/new")[1])):
        try:
            how()
            print(name, "passes")
        except (pr.NotPrivate, export.ExportError) as exc:
            print(name, "refused", "on a overlay filesystem" in str(exc), sorted(os.listdir(root / name)))
"""


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux user namespaces")
def test_real_mounts_below_the_root(tmp_path):
    root = tmp_path / "root"
    for name in ("plain", "bound", "memory", "layered"):
        (root / name).mkdir(parents=True, mode=0o700)
    for name in ("source", "lower", "upper", "work"):
        (tmp_path / name).mkdir(mode=0o700)
    pr.check(root)  # the folder the suite runs in is itself one that passes
    mounts = ('mount --bind source root/bound && mount -t tmpfs -o mode=700 t root/memory && '
              'mount -t overlay o -o lowerdir=lower,upperdir=upper,workdir=work root/layered || exit 77; '
              'exec "$0" -c "$1" "$2"')
    try:
        done = subprocess.run(["unshare", "-Urm", "sh", "-c", mounts, sys.executable, MOUNTS, str(root)], cwd=tmp_path,
                              capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        pytest.skip("no unshare here")
    finally:
        for left in (tmp_path / "work").iterdir():  # overlay's own folder has no permissions: pytest cannot remove it
            os.chmod(left, 0o700)
    if done.returncode == 77 or "unshare:" in done.stderr:
        pytest.skip(f"this kernel allows no such mounts to a user namespace: {done.stderr.strip()[:200]}")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == ["plain passes"] * 2 + ["bound passes"] * 2 + ["memory passes"] * 2 + [
        "layered refused True []"] * 2
