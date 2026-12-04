"""Private export roots (security review H2/H3; owner decision 2026-12-04: shared roots are not supported): the POSIX
check. Windows' is winfs.check_private, tested in test_winfs.py on Windows."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from clouddiskexplorer_mcp import privateroot as pr

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX: Windows' check is winfs.check_private")


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "root"
    r.mkdir(mode=0o700)
    os.chmod(r, 0o700)
    return r.resolve()


def _refused(path, below=None, match=""):
    with pytest.raises(pr.NotPrivate, match=match):
        pr.check(path, below)


def test_a_private_root_and_its_private_children_pass(root):
    (root / "a").mkdir(mode=0o700)
    (root / "a" / "b").mkdir(mode=0o700)
    (root / ".cdexp-mcp").mkdir(mode=0o700)
    (root / ".cdexp-mcp" / "log").write_text("x")
    os.chmod(root / ".cdexp-mcp" / "log", 0o600)
    pr.check(root, ["a/b", ".cdexp-mcp/log", "not-made-yet/c"])


@pytest.mark.parametrize("mode", [0o720, 0o702, 0o1777, 0o1770])
def test_a_root_writable_by_others_is_refused_sticky_or_not(root, mode):
    os.chmod(root, mode)
    _refused(root, match="writable by its group or by others")


def test_a_child_writable_by_others_is_refused(root):
    (root / "a").mkdir()
    os.chmod(root / "a", 0o777)
    _refused(root, ["a/b"], match="a: writable")


def test_a_link_anywhere_is_refused(root, tmp_path):
    target = tmp_path / "elsewhere"
    target.mkdir(mode=0o700)
    (root / "a").symlink_to(target)
    _refused(root, ["a"], match="a symbolic link")
    _refused(root / "a", match="a symbolic link")  # the root's own path through a link


def test_the_log_file_is_checked_too(root):
    (root / ".cdexp-mcp").mkdir(mode=0o700)
    log = root / ".cdexp-mcp" / "log"
    log.write_text("x")
    os.chmod(log, 0o666)
    _refused(root, [".cdexp-mcp/log"], match="log: writable")


def test_a_shared_ancestor_must_be_sticky(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    os.chmod(shared, 0o777)
    (shared / "root").mkdir(mode=0o700)
    _refused(shared / "root", match="shared: writable by its group or by others, and not sticky")
    os.chmod(shared, 0o1777)  # a /tmp-like ancestor: sticky, owned by this account, the next one ours
    pr.check(shared / "root")


def test_a_relative_root_is_refused():
    _refused(Path("relative/root"), match="not an absolute path")


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS ACLs")
def test_a_mac_acl_grant_to_others_is_refused_and_a_deny_is_not(root):
    subprocess.run(["chmod", "+a", "everyone deny delete", str(root)], check=True)
    pr.check(root)  # a deny entry takes rights away
    subprocess.run(["chmod", "+a", "everyone allow delete", str(root)], check=True)
    _refused(root, match="an ACL entry lets another principal change it")


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS ACLs")
def test_a_mac_acl_add_file_grant_matters_inside_the_root_only(tmp_path):
    above = tmp_path / "above"
    above.mkdir(mode=0o700)
    (above / "root").mkdir(mode=0o700)
    subprocess.run(["chmod", "+a", "everyone allow add_file", str(above)], check=True)
    pr.check(above / "root")  # adding a file above cannot replace the existing root
    subprocess.run(["chmod", "+a", "everyone allow add_file", str(above / "root")], check=True)
    _refused(above / "root", match="an ACL entry")


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS statfs")
def test_a_mac_volume_that_ignores_ownership_is_refused(root, monkeypatch):
    real = pr._mac_libc().statfs

    class Fake:
        def __getattr__(self, name):
            return getattr(pr._mac_libc(), name)

        @staticmethod
        def statfs(path, out):
            code = real(path, out)
            out._obj.f_flags |= pr._MNT_IGNORE_OWNERSHIP
            return code

    monkeypatch.setattr(pr, "_mac_libc", lambda: Fake())
    _refused(root, match="ignores ownership")


def test_an_unsupported_filesystem_is_refused(root, monkeypatch):
    if sys.platform == "darwin":
        class Fake:
            def __getattr__(self, name):
                return getattr(pr._libc, name)

            @staticmethod
            def statfs(path, out):
                out._obj.f_fstypename = b"msdos"
                return 0

        pr._mac_libc()
        monkeypatch.setattr(pr, "_mac_libc", lambda: Fake())
        _refused(root, match="msdos volume")
    else:
        monkeypatch.setattr(pr, "_linux_fs", lambda _root: "nfs")
        _refused(root, match="nfs filesystem")


def test_another_owner_is_refused(root, monkeypatch):
    real = os.geteuid()
    monkeypatch.setattr(os, "geteuid", lambda: real + 12345)  # as if another account ran this
    _refused(root, match="owned by another account|not owned by this account")


def _owned(monkeypatch, path, uid):
    real = os.lstat

    def lstat(p, *a, **k):
        st = real(p, *a, **k)
        if Path(p) == path:
            fields = list(st)
            fields[4] = uid  # st_uid
            return os.stat_result(fields)
        return st

    monkeypatch.setattr(pr.os, "lstat", lstat)


def test_an_ancestor_owned_by_another_account_is_refused(root, monkeypatch):
    _owned(monkeypatch, root.parent, os.geteuid() + 12345)
    _refused(root, match="owned by another account")


def test_a_root_owned_by_root_is_refused(root, monkeypatch):
    _owned(monkeypatch, root, 0)  # root may own an ancestor, never the export root or what is below it
    _refused(root, match="not owned by this account")
