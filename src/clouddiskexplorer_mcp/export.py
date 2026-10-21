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
import hashlib
import io
import json
import os
import re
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


class ExportError(Exception):
    pass


def root() -> Path:
    """The export root a person configured, resolved; an error saying how to configure it if not."""
    value = os.environ.get(ROOT_ENV, "")
    if not value:
        raise ExportError(f"export is off: a person turns it on by setting {ROOT_ENV} to a folder for exports "
                          "in this MCP server's configuration")
    path = Path(value).expanduser()
    if not path.is_absolute() or not path.is_dir():
        raise ExportError(f"{ROOT_ENV} must name an existing folder by its absolute path")
    return path.resolve()


def default_name(disk: str, volume: str, when: str) -> str:
    """A new folder per export: disk, volume and the UTC time, in characters safe on any filesystem."""
    return "_".join(_UNSAFE.sub("-", part).strip("-.") or "-" for part in (disk, volume, when))


# A range export's one file: a plain name, never a path, never hidden, never one of the export's own files.
_FILE_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._ -]{0,199}")
RESERVED = frozenset({LOG_NAME.casefold(), MANIFEST_NAME.casefold()})  # casefold: APFS folds case


def file_name(name: str) -> str:
    """An agent's name for a range export's file, refused unless it is plainly safe (never altered silently)."""
    if not _FILE_NAME.fullmatch(name) or name.endswith((".", " ")):
        raise ExportError("name must be a plain file name: letters, digits, '.', '_', '-' and spaces, not starting "
                          f"with a dot or ending in a dot or space, at most 200 characters: {name!r}")
    if name.casefold() in RESERVED:
        raise ExportError(f"name {name!r} is the export's own provenance log or manifest: choose another")
    return name


def range_file_name(disk: str, volume: str, offset: int, length: int) -> str:
    """DISK-VOLUME-OFFSET-LENGTH.bin, in characters safe on any filesystem ("disk" for the whole disk)."""
    def safe(part: str) -> str:
        return _UNSAFE.sub("-", part).strip("-.")[:80] or "disk"
    return file_name(f"{safe(disk)}-{safe(volume)}-{offset}-{length}.bin")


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
    return parts


def folder(base: Path, name: str) -> Path:
    """`name` (relative, for example "case42/usb") as a NEW, empty folder inside `base`, with its provenance log
    already created in it. Its parents may exist, but none may be an export's folder (one holding our log or a
    manifest). Creating the last part fails if it exists, also as another case or Unicode form on a
    filesystem that folds them, so two exports never share a folder, not even when they run at once."""
    parts = _parts(name)
    if not base.joinpath(*parts).resolve().is_relative_to(base):  # before anything is created
        raise ExportError(f"folder resolves outside the export root: {name!r}")
    target = base
    for part in parts[:-1]:  # one level at a time, so that a symbolic link is refused before anything is created
        target = target / part
        if target.is_symlink():
            raise ExportError(f"folder passes through a symbolic link: {name!r}")
        target.mkdir(mode=0o700, exist_ok=True)
        if (target / LOG_NAME).exists() or (target / MANIFEST_NAME).exists():
            raise ExportError(f"folder is inside an earlier export's folder ({target.name}): choose a new folder")
    target = target / parts[-1]
    try:
        target.mkdir(mode=0o700)
    except FileExistsError:
        raise ExportError(f"folder already exists: each export needs a new folder ({name!r})") from None
    resolved = target.resolve()
    if not resolved.is_relative_to(base) or resolved == base:
        raise ExportError(f"folder resolves outside the export root: {name!r}")
    create_log(resolved / LOG_NAME)
    return resolved


def root_log(base: Path) -> Path:
    """The log of every export, in the root's private folder (created if needed, never through a link)."""
    private = base / PRIVATE
    if private.is_symlink():
        raise ExportError(f"{private} is a symbolic link")
    private.mkdir(mode=0o700, exist_ok=True)
    log = private / LOG_NAME
    if log.is_symlink() or (log.exists() and not log.is_file()):
        raise ExportError(f"{log} is not a regular file")
    return log


def create_log(path: Path) -> None:
    os.close(create_file(path))


def create_file(path: Path) -> int:
    """A new private file, open for writing: never an existing file, never through a symbolic link."""
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600)


def write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]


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
            with open(self.path, "rb") as f:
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
        return [dict(zip(self.columns, row)) for row in rows]


def rehash(path: str) -> dict[str, Any]:
    """MD5, SHA-1 and SHA-256 of the file as it now is on the examiner's disk."""
    digests = [hashlib.md5(), hashlib.sha1(), hashlib.sha256()]
    size = 0
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            size += len(chunk)
            for digest in digests:
                digest.update(chunk)
    return {"bytes": size, "md5": digests[0].hexdigest(), "sha1": digests[1].hexdigest(),
            "sha256": digests[2].hexdigest()}


def verify(row: dict[str, str], inside: Path) -> dict[str, Any]:
    """Our own hashes of the written file against cdexp's manifest row. Only a file inside the export folder
    is read, whatever the row says."""
    output = Path(row.get("output", ""))
    if not output.is_absolute() or not output.resolve().is_relative_to(inside) or output.is_symlink():
        return {"verified": False, "error": "the manifest names a file outside this export's folder: not read"}
    try:
        ours = rehash(str(output))
    except OSError as exc:
        return {"verified": False, "error": f"cannot read the exported file ({type(exc).__name__})"}
    match = all(ours[k] == (row.get(k) or "").lower() for k in ("md5", "sha1", "sha256")) and \
        str(ours["bytes"]) == row.get("size")
    return {"verified": match, **({} if match else {"found": ours})}


def append(logs: list[Path], records: list[dict[str, Any]]) -> None:
    """Records as JSON lines, appended and flushed to disk, never through a symbolic link. ASCII only: names
    from the evidence keep their escapes, so reading the log in a terminal cannot run their control sequences."""
    if not records:
        return
    data = "".join(json.dumps(r, ensure_ascii=True, default=str) + "\n" for r in records).encode("ascii")
    for log in logs:
        fd = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT | _NOFOLLOW, 0o600)
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view):]
            os.fsync(fd)
        finally:
            os.close(fd)
