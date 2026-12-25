"""Exports into a folder a person configured, with a provenance log of every file exported.

The copying is cdexp's own export job (the GUI's Export): it sanitizes names from the evidence, never
overwrites, hashes what it writes and appends a row per file to `cdexp-manifest.csv`. This module adds:
- confinement: an agent names only a new folder inside CDEXP_MCP_EXPORT_ROOT, which a person sets;
- the provenance log, `cdexp-mcp-provenance.jsonl`, in the export folder and (for every export) in the root's
  `.cdexp-mcp` folder: an `export` record (who asked, why, from which image), one `file` record per file
  (source, destination, hashes, the entry's full metadata, and our own re-hash of the written file), and an
  `end` record. A log with no `end` record belongs to an export that was interrupted.

Every export gets a folder of its own, created new and never inside another export's folder: exported
evidence can hold files named like our log or cdexp's manifest, and reusing a folder would let them stand in
for either. The folder's log is created before cdexp starts, so evidence of that name gets a suffix.
"""

from __future__ import annotations

import csv
import errno
import hashlib
import io
import json
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any

ROOT_ENV = "CDEXP_MCP_EXPORT_ROOT"
LOG_NAME = "cdexp-mcp-provenance.jsonl"
MANIFEST_NAME = "cdexp-manifest.csv"
PRIVATE = ".cdexp-mcp"  # in the root: the log of every export. cdexp never writes there, nor can an agent's folder
# The manifest columns provenance needs (cdexp's are documented in its docs/user-guide/cli.md, "The manifest").
MANIFEST_NEEDS = ("source", "volume", "path", "size", "md5", "sha1", "sha256", "deleted", "output", "ref")
BACKOFF_LINES = 64  # an unfinished quoted row is looked for this many lines back, then left for the next read

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_DIRECTORY = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | _NOFOLLOW
# POSIX: every part is made and opened with dir_fd. Windows has no dir_fd and Python cannot open a folder: there
# winfs does the same by handle, natively (owner decision 2026-12-03). Anywhere else export is refused (root()).
DIR_FD_SUPPORTED = {os.open, os.mkdir, os.stat} <= os.supports_dir_fd
if os.name == "nt":
    from . import winfs as _win
else:
    _win = None  # type: ignore[assignment]
HANDLES_SUPPORTED = DIR_FD_SUPPORTED or _win is not None
# Names Windows reserves for devices, with or without an extension: refused in every folder part and file name, on
# every platform, so an export folder copied to Windows opens there (CLAUDE.md had left them out while no export ran
# on Windows). Windows before 11 drops spaces before the first dot too: "NUL .txt" is the device there.
_RESERVED = re.compile(r"(?i)(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[0-9\u00b9\u00b2\u00b3]|LPT[0-9\u00b9\u00b2\u00b3]) *(\..*)?")
FREE_RESERVE = 1 << 30  # as cdexp's own export: a range export never leaves less than this free where it writes


class ExportError(Exception):
    pass


def io_path(path: str | os.PathLike[str]) -> Path:
    """The path to open `path` by: on Windows a long one in its extended form (winfs.extended), else `path` itself. What
    is shown and recorded stays `path`."""
    return Path(_win.extended(path)) if _win is not None else Path(path)


def _plain(path: Path) -> Path:
    """`path` to compare or show: without Windows' extended prefix."""
    return Path(_win.plain(path)) if _win is not None else path


def root() -> Path:
    """The export root a person configured, resolved; an error saying how to configure it if not."""
    value = os.environ.get(ROOT_ENV, "")
    if not value:
        raise ExportError(f"export is off: a person turns it on by setting {ROOT_ENV} to a folder for exports "
                          "in this MCP server's configuration")
    if not HANDLES_SUPPORTED:
        raise ExportError("export is not offered on this platform: it makes and writes each folder through an open "
                          "descriptor of the one before it (dir_fd), which this operating system does not support")
    path = Path(value).expanduser()
    if not path.is_absolute() or not io_path(path).is_dir():
        raise ExportError(f"{ROOT_ENV} must name an existing folder by its absolute path")
    opened = io_path(path)
    path = opened.resolve() if opened == path else _plain(opened.resolve())  # extended here only: shown without it
    _private(path)  # security review H2/H3: at the start of every export
    return path


def _private(root: Path, below: list[str] | None = None) -> None:
    """privateroot.check, as an ExportError naming the folder and the reason (owner decision 2026-12-04: shared export
    roots are not supported)."""
    from .privateroot import NotPrivate, check
    try:
        check(root, below)
    except NotPrivate as exc:
        raise _not_private(exc) from None


def _not_private(exc: Exception) -> ExportError:
    return ExportError(f"the export root is not private to this account, so exports are refused: {exc}. Use a "
                       "folder only this account can change (shared roots are not supported)")


def _held_filesystem(fd: Any, path: Path) -> None:
    """privateroot's filesystem check of an open folder, before anything is made in it (Windows' is winfs.check_private)."""
    if _win is not None:
        return
    from .privateroot import NotPrivate, check_filesystem
    try:
        check_filesystem(fd, path)
    except NotPrivate as exc:
        raise _not_private(exc) from None


CLOUD_SYNCED_NOTE = ("the export root is inside a folder a cloud service syncs ({}): what is exported there is "
                     "uploaded to that service, so the evidence leaves this machine. Choose a root outside it if that "
                     "is not intended")


def cloud_synced(root: Path) -> str | None:
    """The cloud service whose synced folder holds `root`, or None (owner decision, 2026-12-04: warned of, not
    refused; RTX found Documents redirected to OneDrive passing the private check). OneDrive's folders from its own
    environment variables (Windows); on macOS, a File Provider folder under ~/Library/CloudStorage (OneDrive, Dropbox,
    Google Drive and others) and iCloud Drive (~/Library/Mobile Documents). By path only: a sync client configured
    elsewhere is not seen. The root is resolved, so each place is compared resolved too: OneDrive's variable can name
    its folder through a junction, or by a short (8.3) name."""
    root = Path(os.path.normcase(_plain(root)))
    places: list[tuple[str, str]] = [(os.environ[v], "OneDrive") for v in
                                     ("OneDrive", "OneDriveCommercial", "OneDriveConsumer") if os.environ.get(v)]
    home = Path.home()
    places += [(str(home / "Library" / "Mobile Documents"), "iCloud Drive")]
    cloud = home / "Library" / "CloudStorage"
    try:
        places += [(str(p), p.name.split("-", 1)[0]) for p in cloud.iterdir()] if cloud.is_dir() else []
    except OSError:
        pass
    for place, service in places:
        for named in (Path(place), *((_resolved(Path(place)),) if Path(place).is_absolute() else ())):
            base = Path(os.path.normcase(_plain(named)))
            if root == base or base in root.parents:
                return service
    return None


def default_name(disk: str, volume: str, when: str) -> str:
    """A new folder per export: disk, volume and the UTC time, in characters safe on any filesystem."""
    return "_".join(_UNSAFE.sub("-", part).strip("-.") or "-" for part in (disk, volume, when))


# A range export's one file: a plain name, never a path, never hidden, never one of the export's own files.
_FILE_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._ -]{0,199}")
RESERVED = frozenset({LOG_NAME.casefold(), MANIFEST_NAME.casefold()})  # casefold: APFS folds case
# cdexp 14dd905b (stable-20261211b)'s evidence seal: files.SEAL_NAME, the names it keeps at an export folder's top for
# the manifest's seal. A range export's file of such a name could pass for a seal, so it is refused, as the log's is.
SEAL_NAME = re.compile(r"cdexp-manifest\.csv\.seal(-[^/\\]*)?\.json", re.IGNORECASE)


def file_name(name: str) -> str:
    """An agent's name for a range export's file, refused unless it is plainly safe (never altered silently)."""
    if not _FILE_NAME.fullmatch(name) or name.endswith((".", " ")) or _RESERVED.fullmatch(name):
        raise ExportError("name must be a plain file name: letters, digits, '.', '_', '-' and spaces, not starting "
                          f"with a dot or ending in a dot or space, at most 200 characters: {name!r}")
    if name.casefold() in RESERVED:
        raise ExportError(f"name {name!r} is the export's own provenance log or manifest: choose another")
    if SEAL_NAME.fullmatch(name):
        raise ExportError(f"name {name!r} is the name cdexp keeps for a manifest's seal: choose another")
    return name


def range_file_name(disk: str, volume: str, offset: int, length: int, runs: bool = False) -> str:
    """DISK-VOLUME-OFFSET-LENGTH.bin, or for runs DISK-VOLUME-runs-FIRSTOFFSET-TOTAL.bin, in characters safe on
    any filesystem ("disk" for the whole disk), at most 199 characters: 78 for each name, 20 digits for an offset
    and 11 for a length (64 GiB)."""
    def safe(part: str) -> str:
        return _UNSAFE.sub("-", part).strip("-.")[:78] or "disk"
    return file_name(f"{safe(disk)}-{safe(volume)}-{'runs-' if runs else ''}{offset}-{length}.bin")


def results_file_name(kind: str, disk: str, volume: str) -> str:
    """KIND-DISK-VOLUME.csv, in characters safe on any filesystem ("disk" for the whole disk)."""
    def safe(part: str) -> str:
        return _UNSAFE.sub("-", part).strip("-.")[:78] or "disk"
    return file_name(f"{safe(kind)[:30]}-{safe(disk)}-{safe(volume)}.csv")


def _parts(name: str) -> list[str]:
    parts = name.replace("\\", "/").split("/")
    if name.startswith("/") or any(p in ("", ".", "..") for p in parts):
        raise ExportError(f"folder must be a relative path inside the export root, without . or .. parts: {name!r}")
    if any(p.startswith(".") for p in parts):
        raise ExportError(f"folder parts may not start with a dot: {name!r}")
    if any(not p.isprintable() or len(p.encode()) > 255 for p in parts):
        raise ExportError(f"folder has an unprintable or over-long part: {name!r}")
    # A drive ("C:") or a colon would leave the root on Windows; macOS shows ":" as "/" in Finder.
    if any(":" in p or PureWindowsPath(p).anchor for p in parts):
        raise ExportError(f"folder parts may not hold a colon or a drive: {name!r}")
    if any(_RESERVED.fullmatch(p) or p.endswith((".", " ")) for p in parts):
        raise ExportError(f"folder parts may not be a name Windows reserves (CON, NUL, COM1, ...) or end in a dot or "
                          f"a space: {name!r}")
    if _win is not None and any(c in p for p in parts for c in '<>"|?*'):  # no file system there takes them
        raise ExportError(f"folder parts may not hold any of < > \" | ? * on Windows: {name!r}")
    return parts


def _resolved(path: Path) -> Path:
    """`path` with its links resolved, to compare with another path (_plain)."""
    return _plain(io_path(path).resolve())


def _own_name(path: Path, part: str) -> None:
    """Refuse, before anything is made in it, a folder named by another of its names: its short (8.3) name, or a letter
    Windows folds and Python does not. The records would name a path that no folder listing shows."""
    own = _resolved(path).name
    if Path(own) != Path(part):
        raise ExportError(f"folder part {part!r} is another name of the folder {own!r}: give its own name")


def folder(base: Path, name: str) -> Path:
    """`name` as a new folder, as `open_folder` makes it, by its path (cdexp_export hands cdexp a path)."""
    target, fd = open_folder(base, name)
    close_dir(fd)
    return target


def close_dir(folder: Any) -> None:
    """Close what open_folder returned: a descriptor on POSIX, a handle on Windows."""
    if _win is not None and isinstance(folder, _win.Dir):
        _win.close_dir(folder)
    else:
        os.close(folder)


def _open_dir(base: Path) -> Any:
    return _win.open_root(base) if _win is not None else os.open(base, _DIRECTORY)


def _mkdir_at(fd: Any, part: str) -> None:
    if _win is not None:
        _win.mkdir_at(fd, part)
    else:
        os.mkdir(part, 0o700, dir_fd=fd)


def _open_dir_at(fd: Any, part: str) -> Any:
    return _win.open_dir_at(fd, part) if _win is not None else os.open(part, _DIRECTORY, dir_fd=fd)


def open_folder(base: Path, name: str) -> tuple[Path, int]:
    """`name` (relative, for example "case42/usb") as a NEW, empty folder inside `base`, with its provenance log
    already created in it, and an open descriptor of it. Its parents may exist, but none may be an export's folder
    (one holding our log or a manifest). Creating the last part fails if it exists, also as another case or
    Unicode form on a filesystem that folds them, so two exports never share a folder, not even when they run at
    once. Each part is made and opened inside the one before it, never through a symbolic link, so a folder
    swapped for a link while this runs, or later, cannot send what is written through the descriptor elsewhere."""
    parts = _parts(name)
    if not _resolved(base.joinpath(*parts)).is_relative_to(_plain(base)):  # before anything is created
        raise ExportError(f"folder resolves outside the export root: {name!r}")
    fd = _open_dir(base)
    try:
        _held_filesystem(fd, base)
        for n, part in enumerate(parts, 1):
            try:
                _mkdir_at(fd, part)
                existed = False
            except FileExistsError:
                if n == len(parts):
                    raise ExportError(f"folder already exists: each export needs a new folder ({name!r})") from None
                existed = True
            try:
                inner = _open_dir_at(fd, part)
            except OSError as exc:  # ELOOP: a symbolic link (on Windows a junction too); ENOTDIR: a file
                if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.EMLINK):  # EMLINK: O_NOFOLLOW's on FreeBSD
                    raise ExportError(f"folder passes through a symbolic link or a file: {name!r}") from None
                raise ExportError(f"folder part {part!r} cannot be opened ({errno.errorcode.get(exc.errno or 0, 'error')}"
                                  f": {exc.strerror}): {name!r}") from None
            close_dir(fd)
            fd = inner
            _held_filesystem(fd, base.joinpath(*parts[:n]))
            if existed and _win is not None:
                _own_name(base.joinpath(*parts[:n]), part)
            if n < len(parts) and (_exists(fd, LOG_NAME) or _exists(fd, MANIFEST_NAME)):
                raise ExportError(f"folder is inside an earlier export's folder ({part}): choose a new folder")
        target = base.joinpath(*parts)
        if _resolved(target) != _plain(target):
            raise ExportError(f"folder resolves outside the export root: {name!r}")
        os.close(create_file_at(fd, LOG_NAME))
        return target, fd
    except BaseException:
        close_dir(fd)
        raise


def _exists(dir_fd: Any, name: str) -> bool:
    if _win is not None:
        return _win.exists_at(dir_fd, name)
    try:
        os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False


@dataclass(frozen=True)
class At:
    """A file named inside an open folder: reached through the folder's descriptor, never through its path."""
    dir_fd: Any  # a descriptor on POSIX, a winfs.Dir on Windows
    name: str
    path: Path

    def __str__(self) -> str:
        return str(self.path)


def root_log(base: Path) -> Path:
    """The log of every export, in the root's private folder (created if needed, never through a link)."""
    private = io_path(base / PRIVATE)
    if private.is_symlink() or private.is_junction():  # a junction: Windows' link to a folder
        raise ExportError(f"{base / PRIVATE} is a symbolic link")
    there = private.exists()
    private.mkdir(mode=0o700, exist_ok=True)
    log = base / PRIVATE / LOG_NAME
    opened = io_path(log)
    if opened.is_symlink() or (opened.exists() and not opened.is_file()):
        raise ExportError(f"{log} is not a regular file")
    # Security review H2/H3: an existing log folder is not made private by mkdir: checked, the log file too.
    _private(base, [PRIVATE, f"{PRIVATE}/{LOG_NAME}"])
    # Security review acf_cd5d8564, owner decision 2026-12-25: a log that was there already, and that other accounts could
    # read, is made private. The check above is of who can change it.
    from .privateroot import NotPrivate, make_private
    try:
        for path in (private, opened):
            # Noted as each is changed: where the next one fails, the export is refused, and the one after it says so (RTX).
            # A folder made here can take an access list from the root: nobody read a log in it.
            if (path is private or path.exists()) and make_private(path) and there:
                _log_was_shared.add(base)
    except NotPrivate as exc:
        raise _not_private(exc) from None
    return log


_log_was_shared: set[Path] = set()  # roots whose log others could read until this server made it private: said once each


def log_was_shared(base: Path) -> bool:
    """Whether this root's log was made private by an export since this was last asked."""
    if base not in _log_was_shared:
        return False
    _log_was_shared.discard(base)
    return True


def create_file(path: Path) -> int:
    """A new private file, open for writing: never an existing file, never through a symbolic link."""
    if _win is not None:
        # Windows' O_EXCL creates the target of a dangling symbolic link (RTX's run of 6e39d83), and there is no
        # O_NOFOLLOW: the file is made by handle in its folder instead, where a link of that name is "exists".
        folder = _win.open_root(Path(path).parent)
        try:
            return _win.create_file_at(folder, Path(path).name)
        finally:
            _win.close_dir(folder)
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600)


def create_file_at(dir_fd: Any, name: str) -> int:
    """`create_file`, for a name inside an open folder."""
    if _win is not None:
        return _win.create_file_at(dir_fd, name)
    return os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600, dir_fd=dir_fd)


def write_all(fd: int, data: bytes, progress: dict[str, int] | None = None) -> None:
    """All of data, counting in progress["written"] each part as it lands (a later part can fail)."""
    view = memoryview(data)
    while view:
        n = os.write(fd, view)
        if progress is not None:
            progress["written"] += n
        view = view[n:]


def free_space(where: Path | int) -> int | None:
    """Free bytes (for an unprivileged writer) on the filesystem of a path or an open file, None if unknown."""
    statvfs = getattr(os, "statvfs", None)
    try:
        if statvfs is None:  # Windows: a path by disk_usage, an open file by its handle's final path
            if isinstance(where, int):
                return _win.free_space_of_fd(where) if _win is not None else None
            return shutil.disk_usage(io_path(where)).free
        stats = statvfs(where)
    except OSError:
        return None
    return stats.f_bavail * stats.f_frsize


def room_for(where: Path, length: int) -> None:
    """Refuse, before anything is made, a range export that would leave less than FREE_RESERVE free."""
    free = free_space(where)
    if free is not None and free - FREE_RESERVE < length:
        raise ExportError(f"{length} bytes do not fit: {free} bytes are free where the export root is, and "
                          f"{FREE_RESERVE} are kept free. Export less, or free space")


def check_room(fd: int, length: int) -> None:
    """Before each block is written: stop with ENOSPC rather than leave less than FREE_RESERVE free."""
    free = free_space(fd)
    if free is not None and free - FREE_RESERVE < length:
        raise OSError(errno.ENOSPC, f"only {free} bytes are free where the file is written, and {FREE_RESERVE} "
                                    "are kept free")


class Manifest:
    """The rows cdexp appends to a new export folder's manifest. It is read from where the last read stopped.
    cdexp flushes after each row, so a read can end inside one: an incomplete row (no final newline, or open
    quotes around a name holding a newline) is left for the next read."""

    def __init__(self, path: Path):
        self.path = path
        self.offset = 0
        self.columns: list[str] | None = None

    def new_rows(self) -> list[dict[str, str]]:
        try:
            with open(io_path(self.path), "rb") as f:
                f.seek(self.offset)
                data = f.read()
        except FileNotFoundError:
            return []
        end = data.rfind(b"\n") + 1
        for _ in range(BACKOFF_LINES):
            if not end:
                return []
            try:
                rows = list(csv.reader(io.StringIO(data[:end].decode("utf-8"), newline=""), strict=True))
                break
            except (csv.Error, UnicodeDecodeError):  # a quoted field still open: try one line less
                end = data.rfind(b"\n", 0, end - 1) + 1
        else:
            return []
        self.offset += end
        if self.columns is None:
            if not rows:
                return []
            self.columns, rows = rows[0], rows[1:]
            missing = [c for c in MANIFEST_NEEDS if c not in self.columns]
            if missing:
                raise ValueError(f"the manifest lacks columns {missing}: not cdexp's")
        # A blank line (a \r\r\n row end, from a manifest written in text mode on Windows: Cloud Disk Explorer
        # (Windows x86), 2026-12-03) is no row; each had become a blank file record.
        # Every header column gets a value, blank where a row is shorter than the header: a cut row would otherwise lose
        # its sha384 key and pass as a manifest with no such column (the Codex review of 2aec959..ea914d2, item 3).
        return [{c: row[i] if i < len(row) else "" for i, c in enumerate(self.columns)} for row in rows if row]


def rehash(path: str) -> dict[str, Any]:
    """MD5, SHA-1, SHA-256 and SHA-384 of the file as it now is on the examiner's disk."""
    with open(path, "rb") as f:
        return _hash(f)


def rehash_at(dir_fd: Any, name: str, deadline: float | None = None,
              stop: threading.Event | None = None) -> dict[str, Any]:
    """`rehash` of a file inside an open folder (never through a symbolic link). TimeoutError once
    time.monotonic() passes deadline, or once stop is set."""
    fd = _win.open_read_at(dir_fd, name) if _win is not None else os.open(name, os.O_RDONLY | _NOFOLLOW,
                                                                           dir_fd=dir_fd)
    with open(fd, "rb") as f:
        return _hash(f, deadline, stop)


def _hash(f: Any, deadline: float | None = None, stop: threading.Event | None = None) -> dict[str, Any]:
    digests = [hashlib.md5(), hashlib.sha1(), hashlib.sha256(), hashlib.sha384()]
    size, zeros = 0, True
    while chunk := f.read(1 << 20):
        if (deadline is not None and time.monotonic() > deadline) or (stop is not None and stop.is_set()):
            raise TimeoutError(f"stopped after {size} bytes")
        size += len(chunk)
        zeros = zeros and chunk.count(0) == len(chunk)
        for digest in digests:
            digest.update(chunk)
    return {"bytes": size, "md5": digests[0].hexdigest(), "sha1": digests[1].hexdigest(),
            "sha256": digests[2].hexdigest(), "sha384": digests[3].hexdigest(),
            **({"only_zeros": True} if zeros and size else {})}


def verify(row: dict[str, str], inside: Path) -> dict[str, Any]:
    """Our own hashes of the written file against cdexp's manifest row. Only a file inside the export folder
    is read, whatever the row says."""
    output = Path(row.get("output", ""))
    opened = io_path(output)  # a deep evidence path passes 260 characters below an ordinary export folder
    if not output.is_absolute() or not _resolved(output).is_relative_to(_plain(inside)) or opened.is_symlink():
        return {"verified": False, "error": "the manifest names a file outside this export's folder: not read"}
    try:
        ours = rehash(str(opened))
    except OSError as exc:
        return {"verified": False, "error": f"cannot read the exported file ({type(exc).__name__})"}
    # cdexp 222e7290..0a147220 (feature manifest-sha384): a manifest whose header has the sha384 column gives every
    # copied row a sha384 (every cdexp writer since 222e7290; its case report reads a blank one as an edited row,
    # 2eb00603), so there it is compared, and a blank one fails. A manifest an older build began has no such column:
    # its rows keep MD5, SHA-1 and SHA-256 only. (The Codex review of 2aec959..ea914d2, item 3.)
    keys = ("md5", "sha1", "sha256", *(("sha384",) if "sha384" in row else ()))
    match = all(ours[k] == (row.get(k) or "").lower() for k in keys) and str(ours["bytes"]) == row.get("size")
    if not match:
        return {"verified": False, "found": ours}
    return {"verified": True, **({"only_zeros": True} if "only_zeros" in ours else {})}


class AppendError(OSError):
    """A record not written to one or more logs (each log was still tried). `failed`: (log, error) pairs."""

    def __init__(self, failed: list[tuple[Any, OSError]]):
        super().__init__(failed[0][1].errno, "; ".join(
            f"not written to {log}: {errno.errorcode.get(exc.errno or 0, 'error')} {exc.strerror or exc}"
            for log, exc in failed))
        self.failed = failed


def append(logs: list[Path | At], records: list[dict[str, Any]]) -> None:
    """Records as JSON lines, appended and flushed to disk, never through a symbolic link. ASCII only: names
    from the evidence keep their escapes, so reading the log in a terminal cannot run their control sequences.

    Each log is tried, whatever happened to the one before (AppendError names those that failed). Each log gets
    the records in one write() with O_APPEND: two exports appending to the root's log at once cannot mix their
    lines (POSIX makes the seek to the end and the write one step; a single write to a local APFS or Linux file
    is not interleaved with another). A write cut short (a full disk) is never continued, which could put another
    export's line inside ours: it is ended with a newline instead, so the cut line fails to parse as JSON, and the
    lines after it are whole."""
    if not records:
        return
    data = "".join(json.dumps(r, ensure_ascii=True, default=str) + "\n" for r in records).encode("ascii")
    failed: list[tuple[Any, OSError]] = []
    for log in logs:
        try:
            _append_one(log, data)
        except OSError as exc:
            failed.append((log, exc))
    if failed:
        raise AppendError(failed)


def _append_one(log: Path | At, data: bytes) -> None:
    if isinstance(log, Path):
        # Security review H2/H3: a log appended by path is checked again before each append (one held by its
        # folder's handle cannot be redirected). A failure is this log's error, so the export says custody is unproven.
        from .privateroot import NotPrivate, check
        try:
            check(log.parent, [log.name])
        except NotPrivate as exc:
            raise PermissionError(errno.EACCES, f"not private: {exc}") from None
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | _NOFOLLOW
    if _win is not None:  # appends only (FILE_APPEND_DATA), a link at the name refused, as O_NOFOLLOW does
        fd = _win.open_append_at(log.dir_fd, log.name) if isinstance(log, At) else _win.open_append(log)
    else:
        fd = os.open(log.name, flags, 0o600, dir_fd=log.dir_fd) if isinstance(log, At) else os.open(log, flags, 0o600)
    try:
        written = os.write(fd, data)
        if written != len(data):
            try:
                os.write(fd, b"\n")
            except OSError:
                pass
            raise OSError(errno.EIO, f"the record was cut after {written} of {len(data)} bytes (the cut line does "
                                     "not parse as JSON)")
        os.fsync(fd)
    finally:
        os.close(fd)
