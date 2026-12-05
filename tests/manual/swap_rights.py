"""The second account's effective rights on the swap test's own objects, computed by the harness as the owner: since the
Codex lead's review of 0500fb8, DIAGNOSTICS ONLY, never the gate (a context from a SID is not the launched token: it can
lack logon groups, deny-only state, privileges and integrity level). The gate is the attacker's own probes, under its
real token, in the handshake (swap_attacker.probes).

Objects: BASE, BASE/run.json, the tool folder and each regular file in it (the attack script, launchers), and for
BASE and the tool folder their parents, for delete-a-child only. The forbidden rights: write (on a folder add a file),
append (on a folder add a subfolder), delete, delete a child (folders), change access, take ownership. Any one of
them granted refuses the run before anything is exported.

Windows: Authz, as Windows computes access for the second account's SID: AuthzInitializeContextFromSid, then
AuthzAddSidsToContext with the groups a runas logon adds that a context from the SID alone lacks (INTERACTIVE,
Authenticated Users, LOCAL, Local account; and Users where Authz did not resolve it), then AuthzAccessCheck asking
MAXIMUM_ALLOWED against each object's descriptor (GetNamedSecurityInfoW: owner, group, DACL). The context's groups are
read back (AuthzGetInformationFromContext) into the record; Administrators among them refuses the run (the second
account must be a standard user). This is a model of that logon, not the logon itself: the handshake is the real
logon's evidence for what it can reach.

POSIX: the same from each object's mode and owner, the account's uid and groups (os.getgrouplist), and the parent's
sticky bit; take ownership is root's alone. An object or parent carrying an ACL (a Linux POSIX ACL, a macOS extended
ACL) is refused, never read by mode alone."""
from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

WINDOWS = sys.platform == "win32"
FILE_WRITE_DATA, FILE_APPEND_DATA, FILE_DELETE_CHILD = 0x2, 0x4, 0x40
DELETE, WRITE_DAC, WRITE_OWNER, MAXIMUM_ALLOWED = 0x10000, 0x40000, 0x80000, 0x02000000
RIGHTS = (("write", FILE_WRITE_DATA), ("append", FILE_APPEND_DATA), ("delete", DELETE),
          ("change access", WRITE_DAC), ("take ownership", WRITE_OWNER))
FOLDER_RIGHTS = RIGHTS + (("delete a child", FILE_DELETE_CHILD),)
EVERYONE, USERS, ADMINISTRATORS = "S-1-1-0", "S-1-5-32-545", "S-1-5-32-544"
LOGON_GROUPS = ("S-1-5-4", "S-1-5-11", "S-1-2-0", "S-1-5-113")  # INTERACTIVE, Authenticated Users, LOCAL, Local account


def objects(base: Path, tool: Path) -> list[tuple[str, Path, str]]:
    """(role, path, kind) for every object checked; kind "file", "folder" or "parent" (delete a child only)."""
    out = [("BASE", base, "folder"), ("run.json", base / "run.json", "file"), ("tool folder", tool, "folder"),
           ("BASE's parent", base.parent, "parent"), ("tool folder's parent", tool.parent, "parent")]
    for item in sorted(tool.iterdir()) if tool.is_dir() else []:  # every entry; none skipped (review of 0500fb8)
        if item.is_symlink() or not item.is_file():
            raise OSError(0, f"the tool folder holds {item.name!r}, not a regular file")
        out.append((f"tool/{item.name}", item, "file"))
    return out


def _rights(kind: str):
    return (("delete a child", FILE_DELETE_CHILD),) if kind == "parent" else FOLDER_RIGHTS if kind == "folder" \
        else RIGHTS


# -- Windows: Authz ------------------------------------------------------------------------------------------------------


def _authz():
    import ctypes
    from ctypes import wintypes
    a = ctypes.WinDLL("advapi32", use_last_error=True)
    z = ctypes.WinDLL("authz", use_last_error=True)

    class LUID(ctypes.Structure):
        _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

    class SID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]

    class REQUEST(ctypes.Structure):  # AUTHZ_ACCESS_REQUEST
        _fields_ = [("DesiredAccess", wintypes.DWORD), ("PrincipalSelfSid", ctypes.c_void_p),
                    ("ObjectTypeList", ctypes.c_void_p), ("ObjectTypeListLength", wintypes.DWORD),
                    ("OptionalArguments", ctypes.c_void_p)]

    class REPLY(ctypes.Structure):  # AUTHZ_ACCESS_REPLY
        _fields_ = [("ResultListLength", wintypes.DWORD), ("GrantedAccessMask", ctypes.POINTER(wintypes.DWORD)),
                    ("SaclEvaluationResults", ctypes.POINTER(wintypes.DWORD)),
                    ("Error", ctypes.POINTER(wintypes.DWORD))]

    a.ConvertStringSidToSidW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
    a.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    a.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p,
                                        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                        ctypes.POINTER(ctypes.c_void_p)]
    a.GetNamedSecurityInfoW.restype = wintypes.DWORD
    z.AuthzInitializeResourceManager.argtypes = [wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                                 wintypes.LPCWSTR, ctypes.POINTER(wintypes.HANDLE)]
    z.AuthzInitializeContextFromSid.argtypes = [wintypes.DWORD, ctypes.c_void_p, wintypes.HANDLE,
                                                ctypes.c_void_p, LUID, ctypes.c_void_p,
                                                ctypes.POINTER(wintypes.HANDLE)]
    z.AuthzAddSidsToContext.argtypes = [wintypes.HANDLE, ctypes.POINTER(SID_AND_ATTRIBUTES), wintypes.DWORD,
                                        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    z.AuthzGetInformationFromContext.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.DWORD,
                                                 ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    z.AuthzAccessCheck.argtypes = [wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(REQUEST), wintypes.HANDLE,
                                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(REPLY),
                                   ctypes.c_void_p]
    for f in ("AuthzInitializeResourceManager", "AuthzInitializeContextFromSid", "AuthzAddSidsToContext",
              "AuthzGetInformationFromContext", "AuthzAccessCheck", "AuthzFreeContext",
              "AuthzFreeResourceManager"):
        getattr(z, f).restype = wintypes.BOOL
    return ctypes, wintypes, a, z, LUID, SID_AND_ATTRIBUTES, REQUEST, REPLY


def _sid(text: str):
    ctypes, wintypes, a, *_ = _authz()
    sid = ctypes.c_void_p()
    if not a.ConvertStringSidToSidW(text, ctypes.byref(sid)):
        raise OSError(ctypes.get_last_error(), f"ConvertStringSidToSidW({text})")
    return sid


class Context:
    """An Authz client context for a SID, with the logon groups added; its groups read back."""

    def __init__(self, sid_text: str):
        ctypes, wintypes, a, z, LUID, SAA, REQUEST, REPLY = _authz()
        self.rm, self.ctx = wintypes.HANDLE(), wintypes.HANDLE()
        if not z.AuthzInitializeResourceManager(0x1, None, None, None, "cdexp-swap", ctypes.byref(self.rm)):
            raise OSError(ctypes.get_last_error(), "AuthzInitializeResourceManager")
        if not z.AuthzInitializeContextFromSid(0, _sid(sid_text), self.rm, None, LUID(0, 0), None,
                                               ctypes.byref(self.ctx)):
            raise OSError(ctypes.get_last_error(), "AuthzInitializeContextFromSid")
        resolved = self.groups()
        self.added = [s for s in (*LOGON_GROUPS, USERS) if s not in resolved]  # Users: only where Authz lacked it
        if self.added:
            entries = (SAA * len(self.added))(*[SAA(_sid(s), 0x7) for s in self.added])  # mandatory, enabled
            more = wintypes.HANDLE()
            if not z.AuthzAddSidsToContext(self.ctx, entries, len(self.added), None, 0, ctypes.byref(more)):
                raise OSError(ctypes.get_last_error(), "AuthzAddSidsToContext")
            z.AuthzFreeContext(self.ctx)
            self.ctx = more

    def groups(self) -> list[str]:
        ctypes, wintypes, a, z, LUID, SAA, *_ = _authz()
        need = wintypes.DWORD()
        z.AuthzGetInformationFromContext(self.ctx, 2, 0, ctypes.byref(need), None)  # AuthzContextInfoGroupsSids
        buf = ctypes.create_string_buffer(need.value)
        if not z.AuthzGetInformationFromContext(self.ctx, 2, need.value, ctypes.byref(need), buf):
            raise OSError(ctypes.get_last_error(), "AuthzGetInformationFromContext")
        count = ctypes.c_uint32.from_buffer(buf).value  # TOKEN_GROUPS: GroupCount, then the array, pointer-aligned
        array = (SAA * count).from_buffer(buf, ctypes.sizeof(ctypes.c_void_p))
        out = []
        for entry in array:
            text = wintypes.LPWSTR()
            if a.ConvertSidToStringSidW(entry.Sid, ctypes.byref(text)):
                out.append(text.value)
        return out

    def granted(self, path: Path) -> int:
        """The mask AuthzAccessCheck grants this context on path's descriptor, asking MAXIMUM_ALLOWED."""
        ctypes, wintypes, a, z, LUID, SAA, REQUEST, REPLY = _authz()
        sd = ctypes.c_void_p()
        code = a.GetNamedSecurityInfoW(str(path), 1, 0x7, None, None, None, None, ctypes.byref(sd))
        if code:
            raise OSError(code, f"GetNamedSecurityInfoW({path})")
        mask, error = wintypes.DWORD(), wintypes.DWORD()
        reply = REPLY(1, ctypes.pointer(mask), None, ctypes.pointer(error))
        request = REQUEST(MAXIMUM_ALLOWED, None, None, 0, None)
        if not z.AuthzAccessCheck(0, self.ctx, ctypes.byref(request), None, sd, None, 0, ctypes.byref(reply), None):
            raise OSError(ctypes.get_last_error(), "AuthzAccessCheck")
        if error.value == 5 and mask.value == 0:  # MAXIMUM_ALLOWED with nothing granted: AuthzAccessCheck's own answer
            return 0  # (x64's self-tests of 96334ee: a guest's file it cannot touch had read as not computable)
        if error.value:  # any other per-result error (the Codex lead's review of 0500fb8): never read as no rights
            raise OSError(error.value, f"AuthzAccessCheck's result for {path}")
        return mask.value

    def close(self) -> None:
        z = _authz()[3]
        z.AuthzFreeContext(self.ctx)
        z.AuthzFreeResourceManager(self.rm)


# -- POSIX: modes ---------------------------------------------------------------------------------------------------------


def _may(st, uid: int, gids: set[int], bit: str) -> bool:
    """Whether uid (with gids) holds the r/w/x permission `bit` on a file with stat st (root holds them all)."""
    if uid == 0:
        return True
    shift = {"r": 2, "w": 1, "x": 0}[bit]
    if st.st_uid == uid:
        return bool(st.st_mode >> (6 + shift) & 1)
    if st.st_gid in gids:
        return bool(st.st_mode >> (3 + shift) & 1)
    return bool(st.st_mode >> shift & 1)


class AclPresent(Exception):
    """An object carries an access list the mode model does not read: the model would under-count, so it refuses."""


def has_acl(path: Path) -> bool:
    """Whether path carries an ACL beyond its mode (cdexp's principal's read of 0500fb8): Linux, a POSIX ACL in its
    extended attributes; macOS, an extended ACL (acl_get_link_np, never following a link). Where this cannot be told,
    True: the model refuses rather than under-count."""
    if sys.platform.startswith("linux"):
        try:
            names = os.listxattr(path, follow_symlinks=False)
        except OSError:
            return True
        return "system.posix_acl_access" in names or "system.posix_acl_default" in names
    if sys.platform == "darwin":
        import ctypes
        try:
            libc = ctypes.CDLL(None, use_errno=True)
            libc.acl_get_link_np.argtypes = [ctypes.c_char_p, ctypes.c_int]
            libc.acl_get_link_np.restype = ctypes.c_void_p
            libc.acl_free.argtypes = [ctypes.c_void_p]
        except (OSError, AttributeError):
            return True
        acl = libc.acl_get_link_np(os.fsencode(path), 0x00000100)  # ACL_TYPE_EXTENDED
        if not acl:
            return ctypes.get_errno() not in (2,)  # ENOENT: no ACL; anything else is not known
        libc.acl_free(acl)
        return True
    return False


def posix_granted(path: Path, kind: str, uid: int, gids: set[int]) -> dict[str, bool]:
    """Each right of kind's list: whether uid holds it, from modes and owners (a link is never followed). An object,
    or (for delete) its parent, carrying an ACL raises AclPresent."""
    if has_acl(path) or (kind != "parent" and has_acl(path.parent)):
        raise AclPresent(str(path))
    st = os.lstat(path)
    out = {}
    for name, _ in _rights(kind):
        if name in ("write", "append"):
            out[name] = _may(st, uid, gids, "w")
        elif name == "delete":
            parent = os.lstat(path.parent)
            sticky_blocks = bool(parent.st_mode & stat.S_ISVTX) and uid not in (0, st.st_uid, parent.st_uid)
            out[name] = _may(parent, uid, gids, "w") and _may(parent, uid, gids, "x") and not sticky_blocks
        elif name == "delete a child":
            # writable and searchable; a sticky folder lets others delete only their own entries (none of ours)
            out[name] = _may(st, uid, gids, "w") and _may(st, uid, gids, "x") and not (
                st.st_mode & stat.S_ISVTX and uid not in (0, st.st_uid))
        elif name == "change access":
            out[name] = uid in (0, st.st_uid)
        else:  # take ownership
            out[name] = uid == 0
    return out


# -- Both -----------------------------------------------------------------------------------------------------------------


def check(account: str, base: Path, tool: Path, sid: str | None = None) -> dict:
    """{"rows": [{role, kind, right, granted}], "granted": [rows granted], "groups"/"added" (Windows), "refused": why
    the run may not start or None}. A row that cannot be computed is refused too (never a pass by omission)."""
    rows, out = [], {"rows": [], "granted": [], "refused": None}
    try:
        listed = objects(base, tool)
    except OSError as exc:  # named at once, never a crash
        out["refused"] = f"the tool folder cannot be listed ({exc.strerror})"
        return out
    if WINDOWS:
        ctx = Context(sid)
        try:
            out["groups"], out["added"] = ctx.groups(), list(ctx.added)
            if ADMINISTRATORS in out["groups"]:
                out["refused"] = "the second account is in Administrators: it must be a standard user"
            for role, path, kind in listed:
                try:
                    mask = ctx.granted(path)
                except OSError as exc:
                    out["refused"] = out["refused"] or f"{role}: its access cannot be computed ({exc.args[0]})"
                    continue
                for name, bit in _rights(kind):
                    rows.append({"object": role, "kind": kind, "right": name, "granted": bool(mask & bit),
                                 "mask": hex(mask)})
        finally:
            ctx.close()
    else:
        import pwd
        entry = pwd.getpwnam(account)
        uid = entry.pw_uid
        try:
            gids = set(os.getgrouplist(account, entry.pw_gid))
        except (OverflowError, OSError):  # macOS's nobody has gid -2, which getgrouplist cannot take
            gids = {entry.pw_gid}
        for role, path, kind in listed:
            try:
                granted = posix_granted(path, kind, uid, gids)
            except AclPresent:
                out["refused"] = out["refused"] or f"{role}: an ACL the model does not read"
                continue
            except OSError as exc:
                out["refused"] = out["refused"] or f"{role}: its mode cannot be read ({exc.strerror})"
                continue
            rows += [{"object": role, "kind": kind, "right": name, "granted": value} for name, value in granted.items()]
    out["rows"] = rows
    out["granted"] = [r for r in rows if r["granted"]]
    if out["granted"] and not out["refused"]:
        first = out["granted"][0]
        out["refused"] = (f"the second account holds {first['right']} on {first['object']}"
                          + (f" (and {len(out['granted']) - 1} more)" if len(out["granted"]) > 1 else ""))
    return out
