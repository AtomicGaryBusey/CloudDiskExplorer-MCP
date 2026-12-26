"""Private export roots (security review H2/H3; owner decision 2026-12-04: shared roots are not supported): the POSIX
check. Windows' is winfs.check_private, tested in test_winfs.py on Windows."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from clouddiskexplorer_mcp import privateroot as pr

POSIX_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="POSIX: Windows' check is winfs.check_private")


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "root"
    r.mkdir(mode=0o700)
    os.chmod(r, 0o700)
    return r.resolve()


def _refused(path, below=None, match=""):
    with pytest.raises(pr.NotPrivate, match=match):
        pr.check(path, below)


@POSIX_ONLY
def test_a_private_root_and_its_private_children_pass(root):
    (root / "a").mkdir(mode=0o700)
    (root / "a" / "b").mkdir(mode=0o700)
    (root / ".cdexp-mcp").mkdir(mode=0o700)
    (root / ".cdexp-mcp" / "log").write_text("x")
    os.chmod(root / ".cdexp-mcp" / "log", 0o600)
    pr.check(root, ["a/b", ".cdexp-mcp/log", "not-made-yet/c"])


@POSIX_ONLY
@pytest.mark.parametrize("mode", [0o720, 0o702, 0o1777, 0o1770])
def test_a_root_writable_by_others_is_refused_sticky_or_not(root, mode):
    os.chmod(root, mode)
    _refused(root, match="writable by its group or by others")


@POSIX_ONLY
def test_a_child_writable_by_others_is_refused(root):
    (root / "a").mkdir()
    os.chmod(root / "a", 0o777)
    _refused(root, ["a/b"], match="a: writable")


@POSIX_ONLY
def test_a_link_anywhere_is_refused(root, tmp_path):
    target = tmp_path / "elsewhere"
    target.mkdir(mode=0o700)
    (root / "a").symlink_to(target)
    _refused(root, ["a"], match="a symbolic link")
    _refused(root / "a", match="a symbolic link")  # the root's own path through a link


@POSIX_ONLY
def test_the_log_file_is_checked_too(root):
    (root / ".cdexp-mcp").mkdir(mode=0o700)
    log = root / ".cdexp-mcp" / "log"
    log.write_text("x")
    os.chmod(log, 0o666)
    _refused(root, [".cdexp-mcp/log"], match="log: writable")


@POSIX_ONLY
def test_a_shared_ancestor_must_be_sticky(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    os.chmod(shared, 0o777)
    (shared / "root").mkdir(mode=0o700)
    _refused(shared / "root", match="shared: writable by its group or by others, and not sticky")
    os.chmod(shared, 0o1777)  # a /tmp-like ancestor: sticky, owned by this account, the next one ours
    pr.check(shared / "root")


@POSIX_ONLY
def test_a_relative_root_is_refused():
    _refused(Path("relative/root"), match="not an absolute path")


@POSIX_ONLY
@pytest.mark.skipif(sys.platform != "darwin", reason="macOS ACLs")
def test_a_mac_acl_grant_to_others_is_refused_and_a_deny_is_not(root):
    subprocess.run(["chmod", "+a", "everyone deny delete", str(root)], check=True)
    try:
        pr.check(root)  # a deny entry takes rights away
        subprocess.run(["chmod", "+a", "everyone allow delete", str(root)], check=True)
        _refused(root, match="an ACL entry lets another principal change it")
    finally:  # else no one can delete this folder, and a later run with the same --basetemp fails in every fixture
        subprocess.run(["chmod", "-N", str(root)], check=True)


@POSIX_ONLY
@pytest.mark.skipif(sys.platform != "darwin", reason="macOS ACLs")
def test_a_mac_acl_add_file_grant_matters_inside_the_root_only(tmp_path):
    above = tmp_path / "above"
    above.mkdir(mode=0o700)
    (above / "root").mkdir(mode=0o700)
    subprocess.run(["chmod", "+a", "everyone allow add_file", str(above)], check=True)
    pr.check(above / "root")  # adding a file above cannot replace the existing root
    subprocess.run(["chmod", "+a", "everyone allow add_file", str(above / "root")], check=True)
    _refused(above / "root", match="an ACL entry")


@POSIX_ONLY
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


@POSIX_ONLY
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


@POSIX_ONLY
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


@POSIX_ONLY
def test_an_ancestor_owned_by_another_account_is_refused(root, monkeypatch):
    _owned(monkeypatch, root.parent, os.geteuid() + 12345)
    _refused(root, match="owned by another account")


@POSIX_ONLY
def test_a_root_owned_by_root_is_refused(root, monkeypatch):
    _owned(monkeypatch, root, 0)  # root may own an ancestor, never the export root or what is below it
    _refused(root, match="not owned by this account")


# -- Windows' rights decisions (winfs), pure: run on every platform -----------------------------------------------------

from clouddiskexplorer_mcp import winfs  # noqa: E402

OTHER = "S-1-5-21-1-2-3-1001"  # another account
TRUSTED = winfs.TRUSTED_SIDS | {"S-1-5-21-1-2-3-1000"}


@pytest.mark.parametrize("mask, inside, refused", [
    (0x10000, False, True), (0x40, False, True), (0x40000, False, True), (0x80000, False, True),  # delete, child,
    (0x10000000, False, True), (0x02000000, False, True),                                        # DAC, owner, all
    (0x2, False, False), (0x4, False, False), (0x40000000, False, False),  # add file/subdir, generic write: above ok
    (0x2, True, True), (0x4, True, True), (0x40000000, True, True),        # inside: refused
    (0x120089, True, False),  # read and execute
])
def test_windows_rights_that_matter(mask, inside, refused):
    assert winfs._dangerous(mask, inside) is refused


@pytest.mark.parametrize("ace_type, flags, sid, refused", [
    (0, 0, OTHER, True),        # an allow ACE for another account, with a right that matters
    (0, 0x08, OTHER, False),    # inherit-only: not this object's
    (1, 0, OTHER, False),       # a deny ACE takes rights away
    (0, 0, "S-1-5-18", False),  # SYSTEM is trusted
    (0, 0, "S-1-5-21-1-2-3-1000", False),  # this account
    (5, 0, OTHER, True),        # an object ACE: not understood, refused
    (5, 0, "S-1-5-18", True),   # not understood, whoever it names
    (0, 0, None, True),         # a SID that cannot be read
])
def test_windows_ace_decisions(ace_type, flags, sid, refused):
    assert winfs._ace_refused(ace_type, flags, 0x10000, sid, frozenset(TRUSTED), True) is refused


# -- automated review of cba05ab: dot components; the Linux mount by device ---------------------------------------------

@POSIX_ONLY
def test_dot_dot_in_the_root_is_refused(root):
    _refused(root / ".." / root.name, match="'.' or '..' component")  # pathlib drops "." itself


@POSIX_ONLY
def test_dot_components_below_are_refused(root):
    _refused(root, ["a/../b"], match="'.' or '..' component")


def test_the_linux_mount_is_found_by_device(monkeypatch, tmp_path):
    lines = (b"22 1 0:21 / /proc rw - proc proc rw\n"
             b"30 1 8:2 / / rw - ext4 /dev/sda2 rw\n"
             b"31 30 0:45 / /home/x\\040y rw - nfs server:/x rw\n"
             b"32 30 7:7 / /a rw - ext4 /dev/b rw\n"
             b"33 30 7:7 / /b rw - vfat /dev/b rw\n")
    info = tmp_path / "mountinfo"
    info.write_bytes(lines)
    real_open, real_stat = open, os.stat
    device = {"value": 0}

    def fake_open(path, *a, **k):
        return real_open(info, *a, **k) if path == "/proc/self/mountinfo" else real_open(path, *a, **k)

    def fake_stat(path, *a, **k):
        if Path(path).as_posix().startswith(("/home/x y", "/anything")):  # Windows spells it \home\x y
            return type("S", (), {"st_dev": device["value"]})()
        return real_stat(path, *a, **k)

    monkeypatch.setattr("builtins.open", fake_open)
    monkeypatch.setattr(pr.os, "stat", fake_stat)
    monkeypatch.setattr(pr.os, "major", lambda d: d >> 8, raising=False)  # os.major is POSIX only
    monkeypatch.setattr(pr.os, "minor", lambda d: d & 0xFF, raising=False)
    device["value"] = (8 << 8) | 2
    assert pr._linux_fs(Path("/home/x y/root")) == "ext4"  # its device, not the nfs mount whose path holds it
    device["value"] = 45
    assert pr._linux_fs(Path("/anything")) == "nfs"
    device["value"] = (9 << 8) | 9
    assert pr._linux_fs(Path("/anything")) is None  # no line: refused
    device["value"] = (7 << 8) | 7
    assert pr._linux_fs(Path("/anything")) is None  # one device, two types: not established, refused


# -- automated review of 77d41b9: inheritable ACEs inside the root; paths below must be relative ------------------------

@pytest.mark.parametrize("flags, inside, sid, refused", [
    (0x08 | 0x1, True, OTHER, True),        # inherit-only, object-inherit: passed to files an export makes
    (0x08 | 0x2, True, OTHER, True),        # inherit-only, container-inherit: passed to its folders
    (0x08 | 0x3, False, OTHER, False),      # above the root: nothing an export makes inherits through it
    (0x08, True, OTHER, False),             # inherit-only with no inheritance: applies to nothing
    (0x08 | 0x3, True, "S-1-3-0", False),   # CREATOR OWNER: whoever creates the child, and only we can
    (0x3, True, "S-1-3-0", False),
    (0x3, True, "S-1-3-1", True),           # CREATOR GROUP: the creator's primary group, which can hold others
    (0, True, "S-1-3-0", True),             # not inheritable: CREATOR OWNER on the object itself is no one trusted
])
def test_windows_inheritable_aces(flags, inside, sid, refused):
    assert winfs._ace_refused(0, flags, 0x10000, sid, frozenset(TRUSTED), inside) is refused


@POSIX_ONLY
def test_an_absolute_path_below_is_refused(root):
    _refused(root, ["/etc"], match="not a relative path")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' check")
@pytest.mark.parametrize("rel", ["C:\\\\x", "\\\\x", "a\\\\..\\\\b"])
def test_windows_paths_below_must_be_relative_and_plain(tmp_path, rel):
    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(pr.NotPrivate):
        pr.check(root, [rel])


# -- wired into export (security review H2/H3) ---------------------------------------------------------------------------

from clouddiskexplorer_mcp import export  # noqa: E402


@POSIX_ONLY
def test_export_root_refuses_a_shared_root(root, monkeypatch):
    monkeypatch.setenv(export.ROOT_ENV, str(root))
    assert export.root() == root
    os.chmod(root, 0o777)
    with pytest.raises(export.ExportError, match="not private to this account.*writable by its group or by others"):
        export.root()


@POSIX_ONLY
def test_an_existing_log_folder_that_others_can_write_is_refused(root):
    (root / export.PRIVATE).mkdir()
    os.chmod(root / export.PRIVATE, 0o777)  # mkdir(exist_ok=True) never repairs it
    with pytest.raises(export.ExportError, match="writable"):
        export.root_log(root)


@POSIX_ONLY
def test_an_append_to_a_log_whose_folder_became_shared_is_refused(root):
    log = export.root_log(root)
    export.append([log], [{"record": "one"}])
    os.chmod(root / export.PRIVATE, 0o777)  # changed after the export began
    with pytest.raises(export.AppendError):
        export.append([log], [{"record": "two"}])
    assert log.read_text().count("\n") == 1


@POSIX_ONLY
@pytest.mark.skipif(sys.platform != "darwin", reason="macOS ACLs")
def test_a_mac_inherit_only_grant_on_the_root_is_refused(root):
    # It applies only to what is made inside the root, but every allow entry is read whatever its flags: refused.
    subprocess.run(["chmod", "+a", "everyone allow add_file,delete,only_inherit,directory_inherit,file_inherit",
                    str(root)], check=True)
    _refused(root, match="an ACL entry")


@POSIX_ONLY
@pytest.mark.skipif(sys.platform != "darwin", reason="macOS ACLs")
def test_a_mac_grant_inherited_by_a_folder_made_inside_is_refused(root):
    (root / "made").mkdir(mode=0o700)
    subprocess.run(["chmod", "+a", "everyone allow delete", str(root / "made")], check=True)
    _refused(root, ["made"], match="made: an ACL entry")


@POSIX_ONLY
def test_a_group_writable_root_is_refused_with_the_fix_named(root):
    os.chmod(root, 0o775)  # as Ubuntu's umask 0002 makes it
    _refused(root, match="chmod go-w on it, or chmod 700")


# -- a log that others can read (security review acf_cd5d8564, owner decision 2026-12-25) ------------------------------------------------

def _mode(path):
    return path.stat().st_mode & 0o777


@POSIX_ONLY
@pytest.mark.parametrize("folder, log", [(0o755, 0o644), (0o700, 0o640), (0o711, 0o600), (0o750, None)])
def test_a_log_that_others_can_read_is_made_private(root, folder, log):
    private = root / export.PRIVATE
    private.mkdir()
    (root / "other").mkdir()
    os.chmod(root / "other", 0o755)
    if log is not None:
        (private / export.LOG_NAME).write_text("{}\n")
        os.chmod(private / export.LOG_NAME, log)
    path = export.root_log(root)
    assert _mode(private) == 0o700 and (log is None or (_mode(path) == 0o600 and path.read_text() == "{}\n"))
    assert _mode(root / "other") == 0o755
    assert export.log_was_shared(root) and not export.log_was_shared(root)
    export.root_log(root)
    assert not export.log_was_shared(root)


@POSIX_ONLY
def test_a_new_log_is_private_and_nothing_is_said(root):
    export.append([export.root_log(root)], [{"record": "one"}])
    export.root_log(root)
    assert _mode(root / export.PRIVATE / export.LOG_NAME) == 0o600 and not export.log_was_shared(root)


@POSIX_ONLY
@pytest.mark.skipif(sys.platform != "darwin", reason="macOS ACLs")
def test_a_mac_read_grant_on_the_log_is_taken_away(root):
    log = export.root_log(root)
    export.append([log], [{"record": "one"}])
    subprocess.run(["chmod", "+a", "everyone allow read", str(log)], check=True)
    export.root_log(root)
    assert "everyone" not in subprocess.run(["ls", "-le", str(log)], capture_output=True, text=True, check=True).stdout
    assert export.log_was_shared(root) and log.read_text() == '{"record": "one"}\n'


@POSIX_ONLY
@pytest.mark.skipif(sys.platform != "darwin", reason="macOS ACLs")
@pytest.mark.parametrize("entry", ["everyone deny delete", "{me} allow read"])
def test_a_mac_entry_that_gives_no_other_account_anything_stays(root, entry):
    log = export.root_log(root)
    export.append([log], [{"record": "one"}])
    entry = entry.format(me=subprocess.run(["id", "-un"], capture_output=True, text=True, check=True).stdout.strip())
    subprocess.run(["chmod", "+a", entry, str(log)], check=True)
    export.root_log(root)
    listed = subprocess.run(["ls", "-le", str(log)], capture_output=True, text=True, check=True).stdout
    subprocess.run(["chmod", "-N", str(log)], check=True)  # an entry that denies deletion would keep pytest's folder
    assert "0:" in listed
    assert not export.log_was_shared(root)


@POSIX_ONLY
def test_a_log_that_cannot_be_made_private_refuses_the_export(root, monkeypatch):
    (root / export.PRIVATE).mkdir()
    os.chmod(root / export.PRIVATE, 0o755)

    def no(*_a):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(os, "fchmod", no)
    with pytest.raises(export.ExportError, match="that cannot be changed"):
        export.root_log(root)


@POSIX_ONLY
def test_only_a_folder_or_file_of_ours_is_changed(root):
    (root / "link").symlink_to(root)
    os.mkfifo(root / "pipe")
    for name in ("link", "pipe", "missing"):
        with pytest.raises(pr.NotPrivate):
            pr.make_private(root / name)


@POSIX_ONLY
@pytest.mark.skipif(sys.platform != "darwin", reason="macOS ACLs")
def test_a_folder_made_here_that_takes_a_grant_from_the_root_is_private_and_nothing_is_said(root):
    subprocess.run(["chmod", "+a", "everyone allow read,search,directory_inherit,file_inherit", str(root)], check=True)
    log = export.root_log(root)
    assert "everyone" not in subprocess.run(["ls", "-lde", str(log.parent)], capture_output=True, text=True, check=True).stdout
    assert not export.log_was_shared(root)


def test_what_was_changed_before_a_failure_is_said_by_the_next_export(root, monkeypatch):
    log = export.root_log(root)
    export.append([log], [{"record": "one"}])
    changed = []

    def once(path):
        changed.append(path.name)
        if path.name == log.name and len(changed) == 2:
            raise pr.NotPrivate(f"{path}: no")
        return len(changed) == 1

    monkeypatch.setattr(pr, "make_private", once)
    with pytest.raises(export.ExportError):
        export.root_log(root)
    export.root_log(root)
    assert changed == [export.PRIVATE, log.name] * 2 and export.log_was_shared(root) and not export.log_was_shared(root)


# -- Linux's access lists (POSIX ACLs) ---------------------------------------------------------------------------------
# A named account's entry is bounded by the list's mask, which st_mode's group bits then are: an entry that lets another
# account read is made to give nothing by them, and stays listed.

LINUX_ONLY = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux POSIX ACLs")


def _setfacl(*args):
    if not shutil.which("setfacl") or not shutil.which("getfacl"):
        pytest.skip("setfacl is not installed")
    done = subprocess.run(["setfacl", *map(str, args)], capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"})
    if "Operation not supported" in done.stderr:
        pytest.skip("this filesystem takes no POSIX ACL")
    assert not done.returncode, done.stderr


def _entry(path):
    """What the entry for account 65534 is and, where the mask takes from it, what it gives: "r--" or "r-- ---"."""
    listed = subprocess.run(["getfacl", "-cnp", str(path)], capture_output=True, text=True, check=True).stdout
    line = next(line for line in listed.splitlines() if line.startswith("user:65534:"))
    return line.removeprefix("user:65534:").replace("#effective:", "").split()


@LINUX_ONLY
@pytest.mark.parametrize("name, gives", [(".", "r-x"), ("log", "r--")])
def test_a_linux_read_entry_on_the_log_or_its_folder_gives_nothing_afterwards(root, name, gives):
    log = export.root_log(root)
    export.append([log], [{"record": "one"}])
    path = log.parent if name == "." else log
    _setfacl("-m", f"u:65534:{gives}", path)
    assert _entry(path) == [gives]
    assert export.root_log(root) == log
    assert _entry(path) == [gives, "---"] and _mode(log.parent) == 0o700 and _mode(log) == 0o600
    assert export.log_was_shared(root) and log.read_text() == '{"record": "one"}\n'
    export.root_log(root)
    assert not export.log_was_shared(root)


@LINUX_ONLY
@pytest.mark.parametrize("on", ["root", "folder"])
def test_a_log_made_under_linux_default_entries_is_private_and_nothing_is_said(root, on):
    """Default entries are taken by what is made inside, in place of the umask: the mode that it is made with bounds them."""
    if on == "folder":
        (root / export.PRIVATE).mkdir(mode=0o700)
    _setfacl("-d", "-m", "u:65534:rwx", root if on == "root" else root / export.PRIVATE)
    log = export.root_log(root)
    export.append([log], [{"record": "one"}])
    assert _entry(log) == ["rwx", "---"] and _mode(log) == 0o600 and _mode(log.parent) == 0o700
    if on == "root":
        assert _entry(log.parent) == ["rwx", "---"]
    export.root_log(root)
    assert not export.log_was_shared(root)


@LINUX_ONLY
@pytest.mark.parametrize("name", [".", "log"])
def test_a_linux_write_entry_on_the_log_or_its_folder_refuses_the_export(root, name):
    log = export.root_log(root)
    export.append([log], [{"record": "one"}])
    path = log.parent if name == "." else log
    _setfacl("-m", "u:65534:rwx", path)
    with pytest.raises(export.ExportError, match="writable by its group or by others"):
        export.root_log(root)
    assert _entry(path) == ["rwx"] and not export.log_was_shared(root)  # refused, not mended
    with pytest.raises(export.AppendError):
        export.append([log], [{"record": "two"}])
    assert log.read_text() == '{"record": "one"}\n'
