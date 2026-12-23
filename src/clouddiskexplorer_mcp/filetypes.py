"""A file's type from its first bytes, and whether its name's extension agrees.

Every string this module returns as server text (a type id, a description, a detail) is fixed text from the
tables below, never evidence: names, stream names and archive member names are read only to be compared.

How much is read: HEAD bytes for every signature; a ZIP's local headers up to ZIP_LIMIT (Office writes
[Content_Types].xml first, a few hundred bytes compressed, so the subtype is in the first KB; the central
directory, at the end, would cost the whole file through cdexp's sequential download); an OLE2 compound file's
FAT and directory sectors up to OLE_LIMIT (Office often writes the directory after the streams, so it can lie far
into the file; past the limit the subtype stays undetermined, never guessed).
"""

from __future__ import annotations

import re
import struct
import zlib
from typing import Any

from . import textutil

HEAD = 4096
ZIP_LIMIT = 64 * 1024
OLE_LIMIT = 1024 * 1024

TYPES: dict[str, str] = {
    "empty": "no bytes",
    "zeros": "only zero bytes in what was read (wiped, sparse or never written)",
    "unknown": "no known signature, and not text",
    "text": "plain text",
    "xml": "XML document",
    "html": "HTML document",
    "rtf": "Rich Text Format document",
    "script": "script with a #! interpreter line",
    "ole": "OLE2 compound file (Thumbs.db, older Office, MSI and others)",
    "doc": "Microsoft Word 97-2003 document (OLE2)",
    "xls": "Microsoft Excel 97-2003 workbook (OLE2)",
    "ppt": "Microsoft PowerPoint 97-2003 presentation (OLE2)",
    "msg": "Microsoft Outlook message (OLE2)",
    "zip": "ZIP archive",
    "docx": "Microsoft Word document (Office Open XML, ZIP)",
    "xlsx": "Microsoft Excel workbook (Office Open XML, ZIP)",
    "pptx": "Microsoft PowerPoint presentation (Office Open XML, ZIP)",
    "odt": "OpenDocument text (ZIP)",
    "ods": "OpenDocument spreadsheet (ZIP)",
    "odp": "OpenDocument presentation (ZIP)",
    "epub": "EPUB e-book (ZIP)",
    "jar": "Java archive (ZIP)",
    "pdf": "PDF document",
    "png": "PNG image",
    "jpeg": "JPEG image",
    "gif": "GIF image",
    "bmp": "BMP image",
    "tiff": "TIFF image",
    "webp": "WebP image (RIFF)",
    "avi": "AVI video (RIFF)",
    "wav": "WAV audio (RIFF)",
    "riff": "RIFF container of another form",
    "mp3": "MP3 audio",
    "mp4": "MPEG-4 media (ISO base media file)",
    "m4a": "MPEG-4 audio",
    "mov": "QuickTime movie",
    "heic": "HEIF/HEIC image",
    "ogg": "Ogg media",
    "flac": "FLAC audio",
    "amr": "AMR audio",
    "asf": "Windows Media (ASF: WMV, WMA)",
    "matroska": "Matroska or WebM video",
    "7z": "7-Zip archive",
    "rar": "RAR archive",
    "gzip": "gzip compressed data",
    "bzip2": "bzip2 compressed data",
    "xz": "xz compressed data",
    "tar": "tar archive",
    "sqlite": "SQLite 3 database",
    "evtx": "Windows event log (EVTX)",
    "evt": "Windows event log (EVT, before Vista)",
    "regf": "Windows registry hive",
    "lnk": "Windows shortcut (LNK)",
    "pe": "Windows executable or DLL (PE)",
    "mz": "DOS executable (MZ, no PE header found)",
    "elf": "ELF executable or library",
    "macho": "Mach-O executable or library",
    "java-class": "Java class file",
    "pcap": "packet capture (pcap)",
    "pcapng": "packet capture (pcapng)",
    "fat-boot-sector": "FAT boot sector (the start of a FAT file system)",
    "exfat-boot-sector": "exFAT boot sector (the start of an exFAT file system)",
    "ntfs-boot-sector": "NTFS boot sector (the start of an NTFS file system)",
    "vmdk": "VMware virtual disk (sparse extent)",
    "vmdk-descriptor": "VMware virtual disk descriptor (text)",
    "vhd": "Microsoft virtual hard disk (VHD, dynamic or differencing)",
    "vhdx": "Microsoft virtual hard disk (VHDX)",
    "qcow": "QEMU disk image (QCOW)",
    "e01": "EnCase evidence file (EWF/E01)",
    "aff": "Advanced Forensic Format image (AFF)",
    "vdi": "VirtualBox disk image (VDI)",
}

# The subtypes of a container: where the subtype could not be decided, the extension is compared with the family.
FAMILY: dict[str, str] = {
    **dict.fromkeys(("doc", "xls", "ppt", "msg"), "ole"),
    **dict.fromkeys(("docx", "xlsx", "pptx", "odt", "ods", "odp", "epub", "jar"), "zip"),
}
_TEXTLIKE = frozenset({"text", "xml", "html"})


def _ext(names: str, types: frozenset[str] | set[str]) -> dict[str, frozenset[str]]:
    return dict.fromkeys(names.split(), frozenset(types))


# What each extension's content is expected to be. An extension not listed has no expectation (mismatch null).
EXTENSIONS: dict[str, frozenset[str]] = {
    **_ext("doc dot wbk", {"doc", "rtf"}),  # Word saves RTF under .doc on request, and opens it without a word
    **_ext("xls xlt", {"xls"}), **_ext("ppt pps pot", {"ppt"}), **_ext("msg", {"msg"}),
    **_ext("docx docm dotx dotm", {"docx"}), **_ext("xlsx xlsm xltx xltm", {"xlsx"}),
    **_ext("pptx pptm ppsx ppsm potx", {"pptx"}),
    **_ext("odt", {"odt"}), **_ext("ods", {"ods"}), **_ext("odp", {"odp"}), **_ext("epub", {"epub"}),
    **_ext("jar", {"jar", "zip"}),
    # .zip names only the container: an Office, OpenDocument, EPUB or Java package under it is a disguise in
    # practice (cdexp's type_mismatch says so too). An undetermined subtype is still compared by its family.
    **_ext("zip", {"zip"}),
    **_ext("pdf", {"pdf"}), **_ext("png", {"png"}), **_ext("jpg jpeg jpe jfif", {"jpeg"}), **_ext("gif", {"gif"}),
    **_ext("bmp dib", {"bmp"}), **_ext("tif tiff", {"tiff"}), **_ext("webp", {"webp"}), **_ext("avi", {"avi"}),
    **_ext("wav", {"wav"}), **_ext("mp3", {"mp3"}), **_ext("mp4 m4v", {"mp4"}), **_ext("m4a", {"m4a", "mp4"}),
    **_ext("mov qt", {"mov"}), **_ext("heic heif", {"heic"}), **_ext("ogg oga ogv opus", {"ogg"}),
    **_ext("flac", {"flac"}), **_ext("amr", {"amr"}),
    **_ext("wmv wma asf", {"asf"}), **_ext("mkv mka webm", {"matroska"}),
    **_ext("7z", {"7z"}), **_ext("rar", {"rar"}), **_ext("gz tgz", {"gzip"}), **_ext("bz2 tbz2", {"bzip2"}),
    **_ext("xz txz", {"xz"}), **_ext("tar", {"tar"}),
    **_ext("db", {"sqlite", "ole"}),  # Thumbs.db is OLE2
    **_ext("sqlite sqlite3 db3", {"sqlite"}),
    **_ext("evtx", {"evtx"}), **_ext("evt", {"evt"}), **_ext("lnk", {"lnk"}),
    **_ext("exe", {"pe", "mz"}), **_ext("dll sys scr ocx cpl drv efi mui", {"pe"}),
    **_ext("so", {"elf"}), **_ext("dylib", {"macho"}), **_ext("class", {"java-class"}),
    **_ext("pcap cap", {"pcap"}), **_ext("pcapng", {"pcapng"}),
    **_ext("vmdk", {"vmdk", "vmdk-descriptor"}), **_ext("vhd", {"vhd"}), **_ext("vhdx avhdx", {"vhdx"}),
    **_ext("qcow qcow2", {"qcow"}), **_ext("e01 ex01 s01 l01", {"e01"}), **_ext("aff", {"aff"}),
    **_ext("vdi", {"vdi"}),
    **_ext("rtf", {"rtf"}), **_ext("xml svg", {"xml"}), **_ext("html htm xhtml", {"html", "xml"}),
    **_ext("txt log csv tsv ini inf md json cfg conf", _TEXTLIKE),
    **_ext("sh bash py pl rb", {"script", "text"}),
}

# Results that say nothing about what the file was meant to be: no mismatch is claimed for them.
_NO_CLAIM = frozenset({"empty", "zeros", "unknown"})

_LNK = bytes.fromhex("4c000000" "0114020000000000c000000000000046")
# Each pattern is matched only against the 128 bytes before a "main+xml", anchored there: unanchored over a whole
# member, a run of "wordprocessingml." with no main+xml made [A-Za-z.]* backtrack quadratically (security scan F1).
_OOXML = (("docx", re.compile(rb"(?:wordprocessingml|ms-word)\.[A-Za-z.]*\Z")),
          ("xlsx", re.compile(rb"(?:spreadsheetml|ms-excel)\.[A-Za-z.]*\Z")),
          ("pptx", re.compile(rb"(?:presentationml|ms-powerpoint)\.[A-Za-z.]*\Z")))
_OOXML_MAIN = b"main+xml"
_OOXML_BEFORE = 128  # a content type's name before main+xml, at most (the longest real one is under 80)
_OOXML_MAINS = 64  # main+xml occurrences looked at in one [Content_Types].xml
_OD_MIME = {b"application/vnd.oasis.opendocument.text": "odt",
            b"application/vnd.oasis.opendocument.spreadsheet": "ods",
            b"application/vnd.oasis.opendocument.presentation": "odp", b"application/epub+zip": "epub"}
_PART_PREFIX = ((b"word/", "docx"), (b"xl/", "xlsx"), (b"ppt/", "pptx"))
# OLE2 stream names of the root storage that name the application, in order of precedence.
_OLE_STREAMS = (("WordDocument", "doc"), ("PowerPoint Document", "ppt"), ("Workbook", "xls"), ("Book", "xls"),
                ("__properties_version1.0", "msg"))


def _hit(type_: str, data: bytes, at: int, length: int, detail: str | None = None,
         undetermined: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"type": type_, "description": TYPES[type_],
                           "matched": {"offset": at, "hex": data[at:at + length].hex()}}
    if detail:
        out["detail"] = detail
    if undetermined:
        out["undetermined"] = undetermined
    return out


def _plain(type_: str, **extra: Any) -> dict[str, Any]:
    return {"type": type_, "description": TYPES[type_], "matched": None, **extra}


class _Need(Exception):
    def __init__(self, end: int) -> None:
        self.end = end


class _Bad(Exception):
    pass


def _ole_names(data: bytes) -> list[str]:
    """The names of the entries directly in an OLE2 file's root storage. _Need(n): bytes up to n are needed;
    _Bad: the header, FAT or directory is damaged or out of reach of the header's 109 FAT sectors."""
    if len(data) < 512:
        raise _Need(512)
    shift = struct.unpack_from("<H", data, 0x1E)[0]
    if shift not in (9, 12):
        raise _Bad
    size = 1 << shift
    difat = struct.unpack_from("<109I", data, 0x4C)
    per_fat, per_dir = size // 4, size // 128

    def sector(n: int) -> bytes:
        if n >= 0xFFFFFFFA:
            raise _Bad
        at = (n + 1) * size
        if at + size > len(data):
            raise _Need(at + size)
        return data[at:at + size]

    def fat(n: int) -> int:
        if n // per_fat >= len(difat):
            raise _Bad
        return struct.unpack_from("<I", sector(difat[n // per_fat]), (n % per_fat) * 4)[0]

    chain = [struct.unpack_from("<I", data, 0x30)[0]]

    def entry(i: int) -> bytes:
        while len(chain) <= i // per_dir:
            if len(chain) >= 4096 or (nxt := fat(chain[-1])) >= 0xFFFFFFFA:
                raise _Bad
            chain.append(nxt)
        return sector(chain[i // per_dir])[(i % per_dir) * 128:(i % per_dir + 1) * 128]

    def name(raw: bytes) -> str:
        length = struct.unpack_from("<H", raw, 0x40)[0]
        return raw[:max(0, min(length, 64) - 2)].decode("utf-16-le", errors="replace")

    root = entry(0)
    if root[0x42] != 5:
        raise _Bad
    names, todo, seen = [], [struct.unpack_from("<I", root, 0x4C)[0]], set()
    while todo:  # the root's children: a red-black tree by left and right sibling ids
        i = todo.pop()
        if i >= 0xFFFFFFFA or i in seen:
            continue
        if len(seen) >= 1024:
            raise _Bad
        seen.add(i)
        raw = entry(i)
        names.append(name(raw))
        todo += struct.unpack_from("<II", raw, 0x44)
    return names


def _ole(data: bytes, complete: bool) -> tuple[dict[str, Any], int | None]:
    try:
        names = _ole_names(data)
    except _Need as need:
        if not complete and need.end <= OLE_LIMIT:
            return {}, need.end
        why = (f"the directory lies past the first {OLE_LIMIT // 1024} KiB: not read" if need.end > OLE_LIMIT
               else "the directory lies past the end of the bytes read")
        return _hit("ole", data, 0, 8, undetermined=why), None
    except (_Bad, struct.error, IndexError):
        return _hit("ole", data, 0, 8, undetermined="the header or directory is damaged"), None
    for stream, kind in _OLE_STREAMS:
        if stream in names:
            return _hit(kind, data, 0, 8, detail=f"the root storage holds a {stream} stream"), None
    if any(n.startswith("__substg1.0_") for n in names):
        return _hit("msg", data, 0, 8, detail="the root storage holds __substg1.0_ streams"), None
    return _hit("ole", data, 0, 8, detail="the root storage names no Word, Excel, PowerPoint or Outlook stream"), None


def _inflate(data: bytes, method: int) -> bytes:
    if method == 0:
        return data[:ZIP_LIMIT]
    if method != 8:
        return b""
    try:
        return zlib.decompressobj(-15).decompress(data, ZIP_LIMIT)
    except zlib.error:
        return b""


def _ooxml_main(xml: bytes) -> str | None:
    """The OOXML kind whose main part [Content_Types].xml declares: the first kind, in _OOXML's order, named just
    before one of the first _OOXML_MAINS "main+xml"s, as the unanchored patterns would find it; linear in xml."""
    ends, at = [], xml.find(_OOXML_MAIN)
    while at >= 0 and len(ends) < _OOXML_MAINS:
        ends.append(at)
        at = xml.find(_OOXML_MAIN, at + 1)
    for kind, pattern in _OOXML:
        if any(pattern.search(xml, max(0, end - _OOXML_BEFORE), end) for end in ends):
            return kind
    return None


def _zip(data: bytes, complete: bool) -> tuple[dict[str, Any], int | None]:
    """A ZIP's subtype from its local headers: [Content_Types].xml (OOXML), mimetype (OpenDocument, EPUB), then
    part names."""
    pos, parts, ended, typed = 0, [], False, False
    while len(parts) < 256:
        if data[pos:pos + 4] in (b"PK\x01\x02", b"PK\x05\x06"):
            ended = True  # the central directory: every member has been seen
            break
        if pos + 30 > len(data) or data[pos:pos + 4] != b"PK\x03\x04":
            break
        flags, method = struct.unpack_from("<HH", data, pos + 6)
        csize = struct.unpack_from("<I", data, pos + 18)[0]
        nlen, xlen = struct.unpack_from("<HH", data, pos + 26)
        body = pos + 30 + nlen + xlen
        if body > len(data):
            break
        member = data[pos + 30:pos + 30 + nlen]
        parts.append(member)
        sized = not (flags & 8) and (csize or method == 0)
        content = data[body:body + csize] if sized else data[body:]
        if member == b"[Content_Types].xml" and not typed:
            typed = True  # one is all a package has: a ZIP of hundreds of them is read for the first only
            kind = _ooxml_main(_inflate(content, method))
            if kind:
                return _hit(kind, data, 0, 4, detail="[Content_Types].xml declares its main part"), None
        elif member == b"mimetype" and method == 0:
            kind = _OD_MIME.get(content.strip())
            if kind:
                return _hit(kind, data, 0, 4, detail="its mimetype member names the format"), None
        if sized:
            pos = body + csize
        else:  # the sizes follow the data (a data descriptor): the next header is found by its signature
            nxt = data.find(b"PK\x03\x04", body)
            pos = nxt if nxt >= 0 else len(data)
    for prefix, kind in _PART_PREFIX:
        if any(p.startswith(prefix) for p in parts):
            return _hit(kind, data, 0, 4, detail="its part names are those of Office Open XML"), None
    if parts and parts[0] == b"META-INF/MANIFEST.MF":
        return _hit("jar", data, 0, 4, detail="its first member is META-INF/MANIFEST.MF"), None
    if ended or (complete and len(data) < ZIP_LIMIT):
        return _hit("zip", data, 0, 4), None
    if len(data) < ZIP_LIMIT:
        return {}, ZIP_LIMIT
    return _hit("zip", data, 0, 4, undetermined=f"no member in the first {ZIP_LIMIT // 1024} KiB names a format"), None


def _riff(data: bytes) -> dict[str, Any]:
    form = {b"WEBP": "webp", b"AVI ": "avi", b"WAVE": "wav"}.get(data[8:12], "riff")
    return _hit(form, data, 0, 12)


def _ftyp(data: bytes) -> dict[str, Any]:
    brand = data[8:12]
    kind = ("mov" if brand == b"qt  " else "heic" if brand in (b"heic", b"heix", b"mif1", b"msf1", b"heis")
            else "m4a" if brand == b"M4A " else "mp4")
    return _hit(kind, data, 4, 8)


def _cafebabe(data: bytes) -> dict[str, Any]:
    count = struct.unpack_from(">I", data, 4)[0] if len(data) >= 8 else 0
    return _hit("macho" if 0 < count < 32 else "java-class", data, 0, 8)


def _mz(data: bytes) -> dict[str, Any]:
    if len(data) >= 0x40:
        pe = struct.unpack_from("<I", data, 0x3C)[0]
        if data[pe:pe + 4] == b"PE\x00\x00":
            return _hit("pe", data, pe, 4, detail="MZ header at offset 0; the PE header is at the signature offset")
    return _hit("mz", data, 0, 2)


def _boot(data: bytes) -> dict[str, Any] | None:
    if len(data) < 512 or data[510:512] != b"\x55\xaa":
        return None
    if data[3:11] == b"NTFS    ":
        return _hit("ntfs-boot-sector", data, 3, 8)
    if data[3:11] == b"EXFAT   ":
        return _hit("exfat-boot-sector", data, 3, 8)
    if data[0] in (0xEB, 0xE9):
        for at, label in ((54, b"FAT12"), (54, b"FAT16"), (54, b"FAT  "), (82, b"FAT32")):
            if data[at:at + 5] == label:
                return _hit("fat-boot-sector", data, at, 5)
    return None


def _mp3(data: bytes) -> bool:
    """An MPEG audio frame header: the sync bits, layer III, and a bitrate and sample rate that exist."""
    return (len(data) >= 4 and data[0] == 0xFF and data[1] & 0xE6 == 0xE2 and data[2] >> 4 not in (0, 15)
            and (data[2] >> 2) & 3 != 3)


# Fixed signatures at fixed offsets: (offset, bytes, type).
_MAGIC: tuple[tuple[int, bytes, str], ...] = (
    (0, b"\x89PNG\r\n\x1a\n", "png"), (0, b"\xff\xd8\xff", "jpeg"), (0, b"GIF87a", "gif"), (0, b"GIF89a", "gif"),
    (0, b"II*\x00", "tiff"), (0, b"MM\x00*", "tiff"), (0, b"7z\xbc\xaf\x27\x1c", "7z"),
    (0, b"Rar!\x1a\x07\x00", "rar"), (0, b"Rar!\x1a\x07\x01\x00", "rar"), (0, b"\x1f\x8b\x08", "gzip"),
    (0, b"\xfd7zXZ\x00", "xz"), (0, b"SQLite format 3\x00", "sqlite"), (0, b"ElfFile\x00", "evtx"),
    (4, b"LfLe", "evt"), (0, b"regf", "regf"), (0, _LNK, "lnk"), (0, b"\x7fELF", "elf"),
    (0, b"\xfe\xed\xfa\xce", "macho"), (0, b"\xfe\xed\xfa\xcf", "macho"), (0, b"\xce\xfa\xed\xfe", "macho"),
    (0, b"\xcf\xfa\xed\xfe", "macho"), (0, b"\xd4\xc3\xb2\xa1", "pcap"), (0, b"\xa1\xb2\xc3\xd4", "pcap"),
    (0, b"\x4d\x3c\xb2\xa1", "pcap"), (0, b"\xa1\xb2\x3c\x4d", "pcap"), (0, b"\x0a\x0d\x0d\x0a", "pcapng"),
    (0, b"ID3", "mp3"), (0, b"OggS", "ogg"), (0, b"fLaC", "flac"), (0, b"#!AMR", "amr"),
    (0, bytes.fromhex("3026b2758e66cf11"), "asf"), (0, b"\x1a\x45\xdf\xa3", "matroska"), (0, b"{\\rtf", "rtf"),
    (257, b"ustar", "tar"),
    # Disk images: a sparse VMDK extent, a dynamic VHD (its footer copy at the start), VHDX, QCOW, EWF, AFF, VDI.
    (0, b"KDMV", "vmdk"), (0, b"COWD", "vmdk"), (0, b"# Disk DescriptorFile", "vmdk-descriptor"),
    (0, b"conectix", "vhd"), (0, b"vhdxfile", "vhdx"), (0, b"QFI\xfb", "qcow"),
    (0, b"EVF\x09\x0d\x0a\xff\x00", "e01"), (0, b"EVF2\r\n\x81\x00", "e01"), (0, b"AFF10\r\n\x00", "aff"),
    (64, b"\x7f\x10\xda\xbe", "vdi"),
)


def sniff(data: bytes, complete: bool) -> tuple[dict[str, Any], int | None]:
    """The type of a file that starts with `data`, or ({}, n): read on to n bytes and ask again (OLE2 and ZIP
    only, never past their limits). complete: `data` is all there is."""
    if not data:
        return _plain("empty"), None
    if data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return _ole(data, complete)
    if data.startswith(b"PK\x03\x04"):
        return _zip(data, complete)
    if data.startswith((b"PK\x05\x06", b"PK\x07\x08")):
        return _hit("zip", data, 0, 4), None
    head = data[:HEAD]
    for at, magic, kind in _MAGIC:
        if head.startswith(magic, at):
            return _hit(kind, head, at, len(magic)), None
    if head.startswith(b"RIFF") and len(head) >= 12:
        return _riff(head), None
    if head[4:8] == b"ftyp":
        return _ftyp(head), None
    if head.startswith(b"\xca\xfe\xba\xbe"):
        return _cafebabe(head), None
    if head.startswith(b"BM") and len(head) >= 18 and struct.unpack_from("<I", head, 14)[0] in (12, 40, 52, 56, 64,
                                                                                               108, 124):
        return _hit("bmp", head, 0, 2), None
    if (at := _pdf_header(head)) is not None:
        return _hit("pdf", head, at, 5), None
    boot = _boot(head)
    if boot:
        return boot, None
    if head.startswith(b"MZ"):
        return _mz(head), None
    if head.startswith(b"BZh") and head[3:4].isdigit() and head[3:4] != b"0":
        return _hit("bzip2", head, 0, 4), None
    if _mp3(head):
        return _hit("mp3", head, 0, 2), None
    if not head.strip(b"\x00"):
        return _plain("zeros"), None
    return _text(head), None


# Readers accept a PDF header anywhere in the first 1 KB. Engineering review D-902: a mention in a line of text (a .txt
# saying "%PDF-1.4 here") is no PDF. Security reviews of da2767a, 2e0d8f5 and ca39de9: but a real PDF must never pass as
# text by words in front of its header, so every %PDF- in the first 1 KB is looked at, and the file is a PDF where any
# one is at offset 0; is a header (a version, then PDF whitespace and a line end, the data's end, or %); follows only
# non-text bytes on its line (a binary or zero lead-in); or where the head holds PDF structure at all (an indirect
# object "N G obj", xref, startxref or trailer). Only mentions in text, with no PDF structure, are text.
_PDF_HEADER = re.compile(rb"%PDF-\d{1,3}\.\d{1,3}(?:[\x00\t\x0c ]{0,64}(?:[\r\n]|\Z)|%)")
_PDF_STRUCTURE = re.compile(rb"\d{1,10}[\x00\t\n\x0c\r ]{1,64}\d{1,5}[\x00\t\n\x0c\r ]{1,64}obj\b"
                            rb"|\bstartxref\b|\btrailer\b|\bxref\b")


def _pdf_header(head: bytes) -> int | None:
    """The offset of the PDF header the file is read by, or None (see above)."""
    found = [m.start() for m in re.finditer(rb"%PDF-", head[:1024 + 4])]
    for at in found:
        line = max(head.rfind(b"\n", 0, at), head.rfind(b"\r", 0, at)) + 1
        if _PDF_HEADER.match(head, at) or not _text_before(head[line:at]):  # at offset 0: no text before it
            return at
    if found and _PDF_STRUCTURE.search(head):
        return found[0]
    return None


def _text_before(prefix: bytes) -> bool:
    """Whether bytes before a signature on its line are text (words), not a binary, zero or blank lead-in."""
    if not prefix:
        return False
    decoded = textutil.decode(prefix)
    return decoded["encoding"] != "base64" and bool(str(decoded.get("data") or "").strip())


def _text(head: bytes) -> dict[str, Any]:
    decoded = textutil.decode(head)
    if decoded["encoding"] == "base64":
        return _plain("unknown")
    start = decoded["data"].lstrip("\ufeff \t\r\n").lower()
    # Engineering review D-902: an SVG need not start with an XML declaration.
    kind = ("xml" if start.startswith(("<?xml", "<svg")) else "html" if start.startswith(("<!doctype html", "<html"))
            else "rtf" if start.startswith("{\\rtf") else "script" if start.startswith("#!") else "text")
    return _plain(kind, encoding=decoded["encoding"])


def identify(data: bytes) -> dict[str, Any]:
    """The type of a whole file's bytes (or of as much as there is)."""
    return sniff(data, True)[0]


def extension(name: str) -> str | None:
    """The extension of a path's last part, as written (evidence), or None."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    if "." not in base.lstrip("."):
        return None
    ext = base.rsplit(".", 1)[1]
    return ext if 0 < len(ext) <= 16 else None


def compare(result: dict[str, Any], name: str | None) -> dict[str, Any]:
    """extension, expected_types and mismatch for a result and the name it was found under. mismatch is null
    where there is no claim to test: no extension, one not in the table (then extension_unknown: true, so that
    null reads as "not judged"), or content that says nothing (empty, zeros, unknown). An undetermined subtype
    is compared by its family (ole, zip)."""
    ext = extension(name) if name else None
    if ext is None:
        return {}
    expected = EXTENSIONS.get(ext.casefold())
    out: dict[str, Any] = {"extension": ext, "expected_types": sorted(expected) if expected else None,
                           "mismatch": None}
    if expected is None:
        out["extension_unknown"] = True
    type_ = result.get("type")
    if expected is None or type_ in _NO_CLAIM or type_ is None:
        return out
    if result.get("undetermined"):
        family = FAMILY.get(type_, type_)
        out["mismatch"] = not any(FAMILY.get(e, e) == family for e in expected)
    else:
        out["mismatch"] = type_ not in expected
    return out
