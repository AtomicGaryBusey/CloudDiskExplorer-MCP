"""Private export roots (security review H2/H3, owner decision 2026-12-04: shared roots are not supported).

An export's custody holds only where no other local account can replace, rename or redirect any part of the path it
is written through. `check(root, below)` proves that or refuses with the folder and the reason: it walks from the
filesystem's root down to the export root without following a link, then over the existing components below it (an
export's folders, the root's log folder and its log file). The examiner's own account, root and (on Windows) SYSTEM and
Administrators are trusted; any other principal is not. What cannot be established (an owner, an ACL, a filesystem's
enforcement) is refused, never assumed.

POSIX, every component:
- a directory (the log: a regular file), never a symbolic link;
- owned by this user or root;
- at or below the export root: owned by this user, with no group or other write, sticky or not (a sticky directory
  still lets others create entries in it);
- above it: group or other write only where the directory is sticky, owned by root or this user, and the next
  component is owned by this user or root (a /tmp-like ancestor; its owner can still remove children, hence trusted);
- macOS: no ACL allow entry for another principal granting a write, delete, add-child, permission-change or
  ownership right (above the root: delete, delete-child, permission and ownership rights only), and not on a volume
  mounted with ownership ignored; apfs or hfs only;
- Linux: the filesystem one of LINUX_FILESYSTEMS (local, enforcing POSIX permissions); a named ACL entry is bounded
  by the mask the group bits show, so the mode rule covers it;
- the filesystem rules hold for the root and for each existing component below it, each opened inside the one before.
Windows: winfs.check_private (owner SID, DACL rights, reparse points, a filesystem with persistent ACLs).
"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import stat
import sys
from pathlib import Path

LINUX_FILESYSTEMS = frozenset({"ext2", "ext3", "ext4", "xfs", "btrfs", "tmpfs", "f2fs", "zfs"})
MAC_FILESYSTEMS = frozenset({"apfs", "hfs"})


class NotPrivate(Exception):
    """A component of an export path another principal could change, or one whose safety cannot be established."""


def check(root: Path, below: list[str] | None = None) -> None:
    """Refuse (NotPrivate) unless `root` and the existing components `below` it (relative paths, each checked from
    the root down) are private to this user. Raises nothing for a component that does not exist yet below the root:
    it is made private by this server and checked again before use."""
    if sys.platform == "win32":
        from . import winfs
        winfs.check_private(root, below or [])
        return
    root = Path(root)
    if not root.is_absolute():
        raise NotPrivate(f"{root}: not an absolute path")
    # Automated review of cba05ab: a "." or ".." component makes the path walked (and the mount found by it) differ
    # from the folder written; such a path is refused, in the root and in what is below it.
    for rel in below or []:
        if Path(rel).is_absolute():  # automated review of 77d41b9: joined to the root, it would replace it
            raise NotPrivate(f"{root}: {rel!r} below it is not a relative path")
    for part in [*root.parts[1:], *(p for rel in below or [] for p in Path(rel).parts)]:
        if part in (".", ".."):
            raise NotPrivate(f"{root}: a '.' or '..' component")
    _filesystem(root)
    uid = os.geteuid()
    parts = root.parts
    path = Path(parts[0])
    previous = None
    for i, part in enumerate(parts[1:], start=1):
        path = path / part
        st = _lstat(path)
        mine = i == len(parts) - 1
        _component(path, st, uid, inside=mine, previous=previous)
        previous = (path, st)
    for rel in below or []:
        _below(root, Path(rel).parts, uid)


# A component is held while it is examined: by O_PATH where there is one (Linux), which asks no right on it.
_HOLD = getattr(os, "O_PATH", os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)) | getattr(os, "O_NOFOLLOW", 0)


def _hold(name: str | Path, path: Path, inside: int | None = None) -> int:
    try:
        return os.open(name, _HOLD, dir_fd=inside)
    except OSError as exc:
        raise NotPrivate(f"{path}: cannot be examined ({exc.strerror or exc})") from None


def _below(root: Path, parts: tuple[str, ...], uid: int) -> None:
    """Each existing component of parts, from the root down: opened inside the one before it, never through a link, and
    examined by its descriptor (macOS's ACL by its path)."""
    path, fd = root, _hold(root, root)
    try:
        check_filesystem(fd, root)
        for part in parts:
            path = path / part
            try:
                st = os.stat(part, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                break
            _component(path, st, uid, inside=True, previous=None)
            inner = _hold(part, path, fd)
            os.close(fd)
            fd = inner
            held = os.fstat(fd)
            if (held.st_dev, held.st_ino) != (st.st_dev, st.st_ino):
                raise NotPrivate(f"{path}: replaced while it was examined")
            check_filesystem(fd, path)
    finally:
        os.close(fd)


def _lstat(path: Path) -> os.stat_result:
    try:
        return os.lstat(path)
    except OSError as exc:
        raise NotPrivate(f"{path}: cannot be examined ({exc.strerror or exc})") from None


def _component(path: Path, st: os.stat_result, uid: int, inside: bool, previous: tuple | None) -> None:
    if stat.S_ISLNK(st.st_mode):
        raise NotPrivate(f"{path}: a symbolic link")
    if not (stat.S_ISDIR(st.st_mode) or (inside and stat.S_ISREG(st.st_mode))):
        raise NotPrivate(f"{path}: not a directory")
    if st.st_uid not in (uid, 0):
        raise NotPrivate(f"{path}: owned by another account (uid {st.st_uid})")
    writable = st.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
    if inside:
        if st.st_uid != uid:
            raise NotPrivate(f"{path}: not owned by this account")
        if writable:
            # Owner decision (2026-12-04): Ubuntu's umask 0002 makes a new folder group-writable; still refused, with
            # the fix named (ZGX's tier-2 run of mcp-stable-20261204b).
            raise NotPrivate(f"{path}: writable by its group or by others (chmod go-w on it, or chmod 700, makes it "
                             "private; a umask of 0002 makes new folders group-writable)")
    elif writable and not st.st_mode & stat.S_ISVTX:
        raise NotPrivate(f"{path}: writable by its group or by others, and not sticky")
    if previous is not None:
        prev_path, prev_st = previous
        if prev_st.st_mode & (stat.S_IWGRP | stat.S_IWOTH) and st.st_uid not in (uid, 0):
            raise NotPrivate(f"{path}: in a shared folder ({prev_path}) and owned by another account")
    if sys.platform == "darwin":
        _mac_acl(path, inside)


# macOS: the ACL entries that let another principal change what a path names. On a directory, add-file and
# add-subdirectory share bits with write-data and append-data.
_ACL_TYPE_EXTENDED = 0x100
_ACL_EXTENDED_ALLOW = 1
_ACL_WRITE_DATA, _ACL_DELETE, _ACL_APPEND_DATA, _ACL_DELETE_CHILD = 1 << 2, 1 << 4, 1 << 5, 1 << 6
_ACL_WRITE_SECURITY, _ACL_CHANGE_OWNER = 1 << 12, 1 << 13
_ACL_INSIDE = (_ACL_WRITE_DATA, _ACL_DELETE, _ACL_APPEND_DATA, _ACL_DELETE_CHILD, _ACL_WRITE_SECURITY,
               _ACL_CHANGE_OWNER)
_ACL_ABOVE = (_ACL_DELETE, _ACL_DELETE_CHILD, _ACL_WRITE_SECURITY, _ACL_CHANGE_OWNER)
_ID_TYPE_UID = 0
_libc = None


def _mac_libc():
    global _libc
    if _libc is None:
        libc = ctypes.CDLL(ctypes.util.find_library("c") or "/usr/lib/libc.dylib", use_errno=True)
        libc.acl_get_link_np.restype = ctypes.c_void_p
        libc.acl_get_link_np.argtypes = [ctypes.c_char_p, ctypes.c_int]
        libc.acl_get_fd_np.restype = libc.acl_init.restype = ctypes.c_void_p
        libc.acl_get_fd_np.argtypes = [ctypes.c_int, ctypes.c_int]
        libc.acl_init.argtypes = [ctypes.c_int]
        libc.acl_set_fd_np.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
        libc.acl_get_entry.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]
        libc.acl_get_tag_type.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
        libc.acl_get_permset.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        libc.acl_get_perm_np.argtypes = [ctypes.c_void_p, ctypes.c_int]
        libc.acl_get_qualifier.restype = ctypes.c_void_p
        libc.acl_get_qualifier.argtypes = [ctypes.c_void_p]
        libc.mbr_uuid_to_id.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_int)]
        libc.acl_free.argtypes = [ctypes.c_void_p]
        _libc = libc
    return _libc


def _mac_acl(path: Path, inside: bool) -> None:
    acl = _mac_libc().acl_get_link_np(os.fsencode(path), _ACL_TYPE_EXTENDED)
    if _mac_grants(acl, path, _ACL_INSIDE if inside else _ACL_ABOVE):
        raise NotPrivate(f"{path}: an ACL entry lets another principal change it")


def _mac_grants(acl: int | None, path: Path, rights: tuple[int, ...] | None) -> bool:
    """Whether an ACL as macOS gave it (freed here) has an entry that gives another principal one of these rights (None: any)."""
    libc = _mac_libc()
    if not acl:
        if ctypes.get_errno() in (2, 0):  # ENOENT: no ACL
            return False
        raise NotPrivate(f"{path}: its ACL cannot be read")
    try:
        entry = ctypes.c_void_p()
        which = 0  # ACL_FIRST_ENTRY, then ACL_NEXT_ENTRY (-1)
        while libc.acl_get_entry(acl, which, ctypes.byref(entry)) == 0:
            which = -1
            tag = ctypes.c_int()
            if libc.acl_get_tag_type(entry, ctypes.byref(tag)) != 0:
                raise NotPrivate(f"{path}: an ACL entry cannot be read")
            if tag.value != _ACL_EXTENDED_ALLOW:
                continue  # a deny entry takes rights away
            permset = ctypes.c_void_p()
            if libc.acl_get_permset(entry, ctypes.byref(permset)) != 0:
                raise NotPrivate(f"{path}: an ACL entry's rights cannot be read")
            if rights is not None and not any(libc.acl_get_perm_np(permset, p) == 1 for p in rights):
                continue
            qualifier = libc.acl_get_qualifier(entry)
            who, kind = ctypes.c_uint32(), ctypes.c_int()
            known = qualifier and libc.mbr_uuid_to_id(ctypes.c_void_p(qualifier), ctypes.byref(who),
                                                     ctypes.byref(kind)) == 0
            if qualifier:
                libc.acl_free(ctypes.c_void_p(qualifier))
            if not (known and kind.value == _ID_TYPE_UID and who.value in (os.geteuid(), 0)):
                return True
        return False
    finally:
        libc.acl_free(ctypes.c_void_p(acl))


def make_private(path: Path) -> bool:
    """Take every other account's access from this folder or file of ours, which check() has passed: whether there was any
    (owner decision 2026-12-25). NotPrivate where it cannot be taken."""
    if sys.platform == "win32":
        from . import winfs
        try:
            return winfs.make_private(winfs.plain(path), path.is_dir())
        except OSError as exc:
            raise NotPrivate(f"{path}: another account can read it, and that cannot be changed ({exc.strerror})") from None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError as exc:
        raise NotPrivate(f"{path}: cannot be examined ({exc.strerror})") from None
    try:
        st = os.fstat(fd)
        if st.st_uid != os.geteuid() or not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)):
            raise NotPrivate(f"{path}: not a folder or a file of this account")
        shared = bool(st.st_mode & 0o077)
        if shared:  # on Linux this bounds every named ACL entry too: the group bits are the ACL's mask
            os.fchmod(fd, stat.S_IMODE(st.st_mode) & 0o700)
        if sys.platform == "darwin":
            libc = _mac_libc()
            if _mac_grants(libc.acl_get_fd_np(fd, _ACL_TYPE_EXTENDED), path, None):
                empty = libc.acl_init(0)
                try:
                    if not empty or libc.acl_set_fd_np(fd, empty, _ACL_TYPE_EXTENDED) != 0:
                        raise NotPrivate(f"{path}: another account can read it, and its ACL cannot be changed")
                finally:
                    if empty:
                        libc.acl_free(ctypes.c_void_p(empty))
                shared = True
        return shared
    except OSError as exc:
        raise NotPrivate(f"{path}: another account can read it, and that cannot be changed ({exc.strerror})") from None
    finally:
        os.close(fd)


class _StatFs(ctypes.Structure):  # macOS's struct statfs (64-bit inodes)
    _fields_ = [("f_bsize", ctypes.c_uint32), ("f_iosize", ctypes.c_int32), ("f_blocks", ctypes.c_uint64),
                ("f_bfree", ctypes.c_uint64), ("f_bavail", ctypes.c_uint64), ("f_files", ctypes.c_uint64),
                ("f_ffree", ctypes.c_uint64), ("f_fsid", ctypes.c_int32 * 2), ("f_owner", ctypes.c_uint32),
                ("f_type", ctypes.c_uint32), ("f_flags", ctypes.c_uint32), ("f_fssubtype", ctypes.c_uint32),
                ("f_fstypename", ctypes.c_char * 16), ("f_mntonname", ctypes.c_char * 1024),
                ("f_mntfromname", ctypes.c_char * 1024), ("f_flags_ext", ctypes.c_uint32),
                ("f_reserved", ctypes.c_uint32 * 7)]


_MNT_IGNORE_OWNERSHIP = 0x00200000


def _filesystem(root: Path) -> None:
    check_filesystem(root, root)


def check_filesystem(where: Path | int, root: Path) -> None:
    """Refuse a root, or a component below it, on a filesystem whose permissions this check cannot rely on: `where` is
    its path or an open descriptor of it, `root` the path named in the error."""
    if sys.platform == "darwin":
        fs = _StatFs()
        libc = _mac_libc()
        if (libc.fstatfs(where, ctypes.byref(fs)) if isinstance(where, int)
                else libc.statfs(os.fsencode(where), ctypes.byref(fs))) != 0:
            raise NotPrivate(f"{root}: its volume cannot be examined")
        kind = fs.f_fstypename.decode("ascii", "replace")
        if kind not in MAC_FILESYSTEMS:
            raise NotPrivate(f"{root}: on a {kind} volume, whose permissions are not relied on (apfs or hfs only)")
        if fs.f_flags & _MNT_IGNORE_OWNERSHIP:
            raise NotPrivate(f"{root}: on a volume that ignores ownership")
    elif sys.platform.startswith("linux"):
        kind = _linux_fs(where)
        if kind not in LINUX_FILESYSTEMS:
            raise NotPrivate(f"{root}: on a {kind or 'unknown'} filesystem, whose permissions are not relied on "
                             f"({', '.join(sorted(LINUX_FILESYSTEMS))} only)")
    else:
        raise NotPrivate(f"{root}: private roots are not established on this platform")


def _linux_fs(root: Path | int) -> str | None:
    """The type of the mount holding root (a path, or an open descriptor): the /proc/self/mountinfo line whose major:minor is root's own device (the
    automated review of cba05ab: matching mount points as strings could pick another mount). None where no line, or
    more than one type, matches: refused."""
    try:
        dev = os.stat(root).st_dev
        wanted = f"{os.major(dev)}:{os.minor(dev)}".encode()
        with open("/proc/self/mountinfo", "rb") as f:
            kinds = {line.split(b" - ", 1)[1].split()[0].decode("ascii", "replace")
                     for line in f if b" - " in line and len(line.split()) > 2 and line.split()[2] == wanted
                     and line.split(b" - ", 1)[1].split()}
    except OSError:
        return None
    return next(iter(kinds)) if len(kinds) == 1 else None
