"""filetypes: signatures on synthetic bytes (minimal valid headers built here), OLE2 and ZIP subtypes, extensions."""

from __future__ import annotations

import io
import struct
import zipfile

import pytest

from clouddiskexplorer_mcp import filetypes
from clouddiskexplorer_mcp.filetypes import compare, extension, identify, sniff

FREE, END, NONE = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFF


def _dir_entry(name: str, kind: int, left: int = NONE, right: int = NONE, child: int = NONE) -> bytes:
    raw = (name.encode("utf-16-le") + b"\x00\x00").ljust(64, b"\x00")
    return raw + struct.pack("<HBBIII", (len(name) + 1) * 2, kind, 1, left, right, child) + bytes(128 - 80)


def ole(children: list[str] | dict, pad_sectors: int = 0) -> bytes:
    """A minimal OLE2 compound file (512-byte sectors): sector 0 is the FAT, then pad_sectors of filler, then the
    directory, one or more sectors chained through the FAT. children: the root's entries (streams), or a dict
    {storage: [its streams]} for one level of storages."""
    entries = [b""]
    root_children = []
    items = children.items() if isinstance(children, dict) else [(n, None) for n in children]
    for name, inner in items:
        index = len(entries)
        root_children.append(index)
        entries.append(b"")
        if inner is None:
            entries[index] = _dir_entry(name, 2)
        else:
            first = len(entries)
            for j, sub in enumerate(inner):
                entries.append(_dir_entry(sub, 2, right=first + j + 1 if j + 1 < len(inner) else NONE))
            entries[index] = _dir_entry(name, 1, child=first)
    # The root's children as a chain of right siblings (a valid, if unbalanced, tree).
    for k, i in enumerate(root_children):
        nxt = root_children[k + 1] if k + 1 < len(root_children) else NONE
        e = bytearray(entries[i])
        struct.pack_into("<I", e, 0x48, nxt)
        entries[i] = bytes(e)
    entries[0] = _dir_entry("Root Entry", 5, child=root_children[0] if root_children else NONE)
    directory = b"".join(entries)
    directory += _dir_entry("", 0) * ((-len(entries)) % 4)
    dir_sectors = len(directory) // 512
    first_dir = 1 + pad_sectors
    fat = [0xFFFFFFFD] + [FREE] * pad_sectors
    fat += [first_dir + i + 1 for i in range(dir_sectors - 1)] + [END]
    fat_sector = struct.pack(f"<{len(fat)}I", *fat)[:512].ljust(512, b"\xff")  # one FAT sector
    header = bytearray(512)
    header[0:8] = bytes.fromhex("d0cf11e0a1b11ae1")
    struct.pack_into("<HHHHH", header, 0x18, 0x3E, 3, 0xFFFE, 9, 6)
    struct.pack_into("<II", header, 0x2C, 1, first_dir)
    struct.pack_into("<I", header, 0x38, 4096)
    struct.pack_into("<II", header, 0x3C, END, 0)
    struct.pack_into("<II", header, 0x44, END, 0)
    struct.pack_into("<109I", header, 0x4C, 0, *([FREE] * 108))
    return bytes(header) + fat_sector + bytes(512 * pad_sectors) + directory


CONTENT_TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                 '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                 '<Default Extension="xml" ContentType="application/xml"/>{extra}'
                 '<Override PartName="/{part}" ContentType="application/vnd.openxmlformats-officedocument.{main}"/>'
                 '</Types>')
MAINS = {"docx": ("word/document.xml", "wordprocessingml.document.main+xml"),
         "xlsx": ("xl/workbook.xml", "spreadsheetml.sheet.main+xml"),
         "pptx": ("ppt/presentation.xml", "presentationml.presentation.main+xml")}


def ooxml(kind: str, extra: str = "", seekable: bool = True, content_types: bool = True) -> bytes:
    part, main = MAINS[kind]
    out: io.BytesIO = io.BytesIO()
    target = out if seekable else _Unseekable(out)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        if content_types:
            z.writestr("[Content_Types].xml", CONTENT_TYPES.format(extra=extra, part=part, main=main))
        z.writestr("_rels/.rels", "<Relationships/>" * 20)
        z.writestr(part, "<x/>" * 100)
    return out.getvalue()


class _Unseekable(io.RawIOBase):
    """A stream zipfile cannot seek in, so it writes each member's sizes after its data (a data descriptor)."""

    def __init__(self, sink: io.BytesIO) -> None:
        self.sink = sink

    def writable(self) -> bool:
        return True

    def write(self, b) -> int:
        return self.sink.write(b)

    def flush(self) -> None:
        pass


def _zip(members: dict[str, bytes], stored_first: bool = False) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for i, (name, data) in enumerate(members.items()):
            z.writestr(zipfile.ZipInfo(name), data, zipfile.ZIP_STORED if stored_first and i == 0 else None)
    return out.getvalue()


def _boot(at: int, label: bytes, jump: bytes = b"\xeb\x3c\x90") -> bytes:
    sector = bytearray(512)
    sector[0:3] = jump
    sector[at:at + len(label)] = label
    sector[510:512] = b"\x55\xaa"
    return bytes(sector)


def _mz(pe: bool) -> bytes:
    data = bytearray(256)
    data[0:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 0x80)
    if pe:
        data[0x80:0x84] = b"PE\x00\x00"
    return bytes(data)


SAMPLES = {
    "pdf": b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj",
    "png": b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR",
    "jpeg": b"\xff\xd8\xff\xe0\x00\x10JFIF\x00",
    "gif": b"GIF89a\x01\x00\x01\x00",
    "bmp": b"BM" + struct.pack("<IHHII", 70, 0, 0, 54, 40) + bytes(40),
    "tiff": b"II*\x00\x08\x00\x00\x00",
    "avi": b"RIFF\x00\x10\x00\x00AVI LIST",
    "wav": b"RIFF\x24\x00\x00\x00WAVEfmt ",
    "webp": b"RIFF\x24\x00\x00\x00WEBPVP8 ",
    "riff": b"RIFF\x24\x00\x00\x00CDXAfmt ",
    "7z": b"7z\xbc\xaf\x27\x1c\x00\x04",
    "rar": b"Rar!\x1a\x07\x01\x00\x33\x92",
    "gzip": b"\x1f\x8b\x08\x00\x00\x00\x00\x00",
    "bzip2": b"BZh91AY&SY",
    "xz": b"\xfd7zXZ\x00\x00\x04",
    "sqlite": b"SQLite format 3\x00\x10\x00",
    "evtx": b"ElfFile\x00" + bytes(24),
    "evt": struct.pack("<I", 0x30) + b"LfLe" + bytes(40),
    "regf": b"regf" + bytes(60),
    "lnk": bytes.fromhex("4c0000000114020000000000c000000000000046") + bytes(56),
    "pe": _mz(True),
    "mz": _mz(False),
    "elf": b"\x7fELF\x02\x01\x01\x00",
    "macho": b"\xcf\xfa\xed\xfe\x07\x00\x00\x01",
    "java-class": b"\xca\xfe\xba\xbe\x00\x00\x00\x34",
    "pcap": b"\xd4\xc3\xb2\xa1\x02\x00\x04\x00",
    "pcapng": b"\x0a\x0d\x0d\x0a\x1c\x00\x00\x00",
    "mp3": b"ID3\x04\x00\x00\x00\x00\x00\x00",
    "mp4": b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00",
    "m4a": b"\x00\x00\x00\x18ftypM4A \x00\x00\x02\x00",
    "mov": b"\x00\x00\x00\x14ftypqt  \x00\x00\x00\x00",
    "heic": b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00",
    "ogg": b"OggS\x00\x02" + bytes(20),
    "flac": b"fLaC\x00\x00\x00\x22",
    "amr": b"#!AMR\n<\x91",
    "asf": bytes.fromhex("3026b2758e66cf11a6d900aa0062ce6c"),
    "matroska": b"\x1aE\xdf\xa3\x01\x00\x00\x00\x00\x00\x00\x23B\x86\x81\x01",
    "tar": bytes(257) + b"ustar\x0000" + bytes(250),
    "vmdk": b"KDMV\x01\x00\x00\x00\x03\x00\x00\x00" + bytes(500),
    "vmdk-descriptor": b"# Disk DescriptorFile\nversion=1\nCID=fffffffe\n",
    "vhd": b"conectix\x00\x00\x00\x02\x00\x01\x00\x00" + bytes(500),
    "vhdx": b"vhdxfile" + "Microsoft Windows".encode("utf-16-le") + bytes(400),
    "qcow": b"QFI\xfb\x00\x00\x00\x03" + bytes(100),
    "e01": b"EVF\x09\x0d\x0a\xff\x00\x01\x01\x00\x00\x00" + bytes(100),
    "aff": b"AFF10\r\n\x00" + bytes(100),
    "vdi": b"<<< Oracle VM VirtualBox Disk Image >>>\n".ljust(64, b"\x00") + b"\x7f\x10\xda\xbe" + bytes(100),
    "rtf": b"{\\rtf1\\ansi\\deff0 Hello}",
    "xml": b'<?xml version="1.0"?><a/>',
    "html": b"<!DOCTYPE html><html><body>hi</body></html>",
    "script": b"#!/bin/sh\necho hi\n",
    "text": b"Just some plain text.\nTwo lines.\n",
    "zip": _zip({"a.txt": b"hello", "b.bin": b"\x00" * 10}),
    "odt": _zip({"mimetype": b"application/vnd.oasis.opendocument.text", "content.xml": b"<x/>"}, True),
    "ods": _zip({"mimetype": b"application/vnd.oasis.opendocument.spreadsheet", "content.xml": b"<x/>"}, True),
    "odp": _zip({"mimetype": b"application/vnd.oasis.opendocument.presentation", "content.xml": b"<x/>"}, True),
    "epub": _zip({"mimetype": b"application/epub+zip", "META-INF/container.xml": b"<x/>"}, True),
    "jar": _zip({"META-INF/MANIFEST.MF": b"Manifest-Version: 1.0\n", "A.class": b"\xca\xfe\xba\xbe"}),
    "docx": ooxml("docx"),
    "xlsx": ooxml("xlsx"),
    "pptx": ooxml("pptx"),
    "doc": ole(["WordDocument", "1Table", "\x05SummaryInformation"]),
    "xls": ole(["Workbook", "\x05SummaryInformation"]),
    "ppt": ole(["Current User", "PowerPoint Document"]),
    "msg": ole(["__properties_version1.0", "__substg1.0_0037001F"]),
    "ole": ole(["Catalog", "256_1", "256_2"]),
    "fat-boot-sector": _boot(54, b"FAT12   "),
    "exfat-boot-sector": _boot(3, b"EXFAT   ", b"\xeb\x76\x90"),
    "ntfs-boot-sector": _boot(3, b"NTFS    ", b"\xeb\x52\x90"),
    "zeros": bytes(4096),
    "empty": b"",
    "unknown": bytes(range(256)) * 4,
}


def test_every_type_has_a_sample_and_a_description():
    assert set(SAMPLES) == set(filetypes.TYPES)
    assert all(filetypes.TYPES.values())
    assert set().union(*filetypes.EXTENSIONS.values()) <= set(filetypes.TYPES)


@pytest.mark.parametrize("kind", sorted(SAMPLES))
def test_each_signature_is_recognised(kind):
    out = identify(SAMPLES[kind])
    assert out["type"] == kind, out
    assert out["description"] == filetypes.TYPES[kind]
    if out["matched"] is not None:
        sig = out["matched"]
        assert SAMPLES[kind][sig["offset"]:].startswith(bytes.fromhex(sig["hex"]))


def test_signature_evidence_is_the_bytes_matched():
    assert identify(SAMPLES["evt"])["matched"] == {"offset": 4, "hex": "4c664c65"}
    assert identify(SAMPLES["pe"])["matched"] == {"offset": 0x80, "hex": "50450000"}
    assert identify(SAMPLES["fat-boot-sector"])["matched"] == {"offset": 54, "hex": b"FAT12".hex()}
    assert identify(b"junk\n" + SAMPLES["pdf"])["matched"]["offset"] == 5  # a header within the first KB


def test_text_reports_its_encoding():
    assert identify("Grüße aus Köln\r\n".encode("utf-16-le"))["encoding"] == "utf-16le"
    assert identify('<?xml version="1.0"?><a/>'.encode("utf-16"))["type"] == "xml"  # after a BOM
    assert identify(b"\xef\xbb\xbf<HTML><BODY>")["type"] == "html"


def test_ole_kind_comes_from_the_root_storage_only():
    # A presentation with an embedded Word document holds WordDocument one storage down: still a ppt.
    assert identify(ole({"PowerPoint Document": None, "ObjectPool": ["WordDocument"]}))["type"] == "ppt"
    assert identify(ole({"Pictures": None, "Embedded": ["WordDocument", "1Table"]}))["type"] == "ole"


def test_ole_directory_over_several_sectors_and_far_into_the_file():
    many = [f"s{i}" for i in range(9)] + ["Workbook"]  # 11 entries: three directory sectors, chained by the FAT
    assert identify(ole(many))["type"] == "xls"
    far = ole(["WordDocument"], pad_sectors=100)  # the directory 51 KB in, as Office often writes it
    first, want = sniff(far[:filetypes.HEAD], False)
    assert first == {} and want == len(far)  # asks for the bytes up to the end of the directory sector
    assert sniff(far, False)[0]["type"] == "doc"
    cut = sniff(far[:filetypes.HEAD], True)[0]
    assert cut["type"] == "ole" and "past the end" in cut["undetermined"]


def test_ole_directory_past_the_limit_is_undetermined_not_guessed():
    huge = ole(["WordDocument"], pad_sectors=filetypes.OLE_LIMIT // 512)
    out, want = sniff(huge[:filetypes.OLE_LIMIT], False)
    assert want is None and out["type"] == "ole" and "1024 KiB" in out["undetermined"]


def test_damaged_ole_header_is_ole_undetermined():
    bad = bytearray(SAMPLES["doc"])
    struct.pack_into("<H", bad, 0x1E, 7)
    out = identify(bytes(bad))
    assert out["type"] == "ole" and "damaged" in out["undetermined"]


def test_ooxml_by_its_main_part_not_by_embedded_content_types():
    # A Word document with an embedded chart declares the xlsx content type as a Default: still a docx.
    embedded = '<Default Extension="xlsx" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"/>'
    assert identify(ooxml("docx", extra=embedded))["type"] == "docx"
    assert identify(ooxml("pptx", extra=embedded))["type"] == "pptx"


def test_ooxml_with_data_descriptors_and_without_content_types():
    assert identify(ooxml("pptx", seekable=False))["type"] == "pptx"
    out = identify(ooxml("xlsx", content_types=False))
    assert out["type"] == "xlsx" and "part names" in out["detail"]
    assert identify(ooxml("xlsx", seekable=False, content_types=False))["type"] == "xlsx"  # walked past descriptors


def test_zip_reads_on_only_while_undecided():
    first, want = sniff(SAMPLES["docx"], False)
    assert first["type"] == "docx" and want is None
    padded = _zip({"big.bin": bytes(range(256)) * 64, "word/document.xml": b"<x/>"})
    assert sniff(padded[:filetypes.HEAD], False) == ({}, filetypes.ZIP_LIMIT)
    assert identify(padded)["type"] == "docx"
    big = _zip({"a.bin": bytes(range(256)) * 400})  # stored: the next header is 100 KB in
    undecided = sniff(big[:filetypes.ZIP_LIMIT], False)[0]
    assert undecided["type"] == "zip" and "64 KiB" in undecided["undetermined"]
    assert "64 KiB" in sniff(big[:filetypes.ZIP_LIMIT], True)[0]["undetermined"]  # cut at the limit, not the end
    assert "undetermined" not in identify(big)  # read to the central directory: a plain zip


@pytest.mark.parametrize("name, ext", [("a/b/report.DOCX", "DOCX"), ("C:\\x\\notes.txt", "txt"), (".bashrc", None),
                                       ("noext", None), ("dir.d/noext", None), ("archive.tar.gz", "gz"),
                                       ("trailing.", None)])
def test_extension_of_the_last_part(name, ext):
    assert extension(name) == ext


def test_mismatch_is_true_false_or_no_claim():
    docx = identify(SAMPLES["docx"])
    assert compare(docx, "/Users/x/song.amr") == {"extension": "amr", "expected_types": ["amr"], "mismatch": True}
    assert compare(docx, "Report.DocX")["mismatch"] is False  # without case
    assert compare(docx, "file.weird") == {"extension": "weird", "expected_types": None, "mismatch": None,
                                           "extension_unknown": True}  # null here is "not judged"
    assert "extension_unknown" not in compare(identify(SAMPLES["zeros"]), "a.docx")
    assert compare(docx, "noext") == {} and compare(docx, None) == {}
    assert compare(identify(SAMPLES["text"]), "notes.TXT")["mismatch"] is False
    assert compare(identify(SAMPLES["zeros"]), "a.docx")["mismatch"] is None  # content gone: no claim
    assert compare(identify(SAMPLES["unknown"]), "a.docx")["mismatch"] is None
    assert compare(identify(SAMPLES["ole"]), "Thumbs.db")["mismatch"] is False
    assert compare(identify(SAMPLES["zip"]), "x.zip")["mismatch"] is False
    assert compare(identify(SAMPLES["xlsx"]), "x.xlsx")["mismatch"] is False


@pytest.mark.parametrize("kind", ["docx", "xlsx", "pptx", "odt", "ods", "odp", "epub", "jar"])
def test_a_package_under_zip_is_a_disguise(kind):
    # winter_whether_advisory.zip held a PowerPoint: .zip names only the container, as cdexp's type_mismatch says.
    found = identify(SAMPLES[kind])
    assert found["type"] == kind and not found.get("undetermined")
    assert compare(found, "winter_whether_advisory.zip")["mismatch"] is True
    assert compare(found, "winter_whether_advisory.zip")["expected_types"] == ["zip"]


def test_an_undetermined_zip_under_zip_is_no_mismatch():
    big = _zip({"a.bin": bytes(range(256)) * 400, "word/document.xml": b"<x/>"})  # its second header 100 KB in
    cut = sniff(big[:filetypes.ZIP_LIMIT], False)[0]  # it may well be a package: the kind is not known
    assert cut["type"] == "zip" and cut.get("undetermined")
    assert compare(cut, "a.zip")["mismatch"] is False and compare(cut, "a.pdf")["mismatch"] is True


def test_an_undetermined_subtype_is_compared_by_its_family():
    cut = sniff(ole(["WordDocument"], pad_sectors=100)[:filetypes.HEAD], True)[0]
    assert compare(cut, "a.doc")["mismatch"] is False and compare(cut, "a.xls")["mismatch"] is False
    assert compare(cut, "a.pdf")["mismatch"] is True
    decided = identify(SAMPLES["ole"])
    assert compare(decided, "a.doc")["mismatch"] is True  # a directory read in full that names no Word stream


def test_server_text_is_fixed_never_evidence():
    hostile = ole(["\x1b[31mWordDocument"]) + b""
    out = identify(hostile)
    allowed = set(filetypes.TYPES.values())
    assert out["description"] in allowed and "\x1b" not in repr(out)
    for kind, sample in SAMPLES.items():
        result = identify(sample)
        for key in ("description", "detail", "undetermined"):
            if key in result:
                assert "\x1b" not in result[key] and len(result[key]) < 120



def test_a_vm_disk_named_as_one_is_no_mismatch_and_one_named_otherwise_is():
    from clouddiskexplorer_mcp import filetypes
    vmdk = filetypes.identify(SAMPLES["vmdk"])
    assert vmdk["type"] == "vmdk" and filetypes.compare(vmdk, "VM.vmdk")["mismatch"] is False
    assert filetypes.compare(vmdk, "holiday.jpg")["mismatch"] is True


def test_ooxml_content_types_are_read_in_linear_time():
    # Security scan F1: 64 KiB of "wordprocessingml." with no main+xml made the unanchored [A-Za-z.]* backtrack
    # quadratically (minutes a member); a ZIP of 200 such members held the server's event loop for hours.
    import time
    import warnings
    hostile = b"wordprocessingml." * (65536 // 17)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # zipfile warns of the duplicate names, which are the attack
        data = _zip({"[Content_Types].xml": hostile, **{f"x{i}": b"" for i in range(3)}})
        many = io.BytesIO()
        with zipfile.ZipFile(many, "w", zipfile.ZIP_DEFLATED) as z:
            for _ in range(200):
                z.writestr("[Content_Types].xml", hostile + b"main+xml" * 100)
    began = time.monotonic()
    assert sniff(data, True)[0]["type"] == "zip"
    assert sniff(many.getvalue(), True)[0]["type"] == "zip"  # "...ml.main+xml": 128 bytes back holds no "word."
    assert time.monotonic() - began < 2


def test_ooxml_main_finds_what_the_unanchored_patterns_found():
    import random
    import re
    old = (("docx", re.compile(rb"(?:wordprocessingml|ms-word)\.[A-Za-z.]*main\+xml")),
           ("xlsx", re.compile(rb"(?:spreadsheetml|ms-excel)\.[A-Za-z.]*main\+xml")),
           ("pptx", re.compile(rb"(?:presentationml|ms-powerpoint)\.[A-Za-z.]*main\+xml")))
    tokens = [b"wordprocessingml.", b"ms-word.", b"spreadsheetml.", b"ms-excel.", b"presentationml.",
              b"ms-powerpoint.", b"document.", b"sheet.", b"main+xml", b'"/>', b" ", b"x", b".", b"-"]
    rng = random.Random(1022)
    for _ in range(3000):
        xml = b"".join(rng.choice(tokens) for _ in range(rng.randint(0, 12)))
        expected = next((kind for kind, pattern in old if pattern.search(xml)), None)
        assert filetypes._ooxml_main(xml) == expected, xml
