"""A small FAT16 image writer for the H1 fixtures: fixed volume serial and times, so the same files always give the
same bytes (a reproducible digest, which hdiutil's random serial and AppleDouble files did not allow). Folders and
files only; long names as VFAT entries; one partition-less volume (a superfloppy) of 16 MiB, 2 KiB clusters."""
from __future__ import annotations

import struct

SECTOR, PER_CLUSTER, RESERVED, FATS, ROOT_ENTRIES = 512, 4, 4, 2, 512
TOTAL = 32768  # sectors: 16 MiB
CLUSTER = SECTOR * PER_CLUSTER


def _dos_time(epoch: int) -> tuple[int, int]:
    import time
    t = time.gmtime(epoch)
    return ((t.tm_year - 1980) << 9) | (t.tm_mon << 5) | t.tm_mday, (t.tm_hour << 11) | (t.tm_min << 5) | (t.tm_sec // 2)


class Image:
    def __init__(self, label: str, serial: int, when: int):
        self.fat_sectors = 32  # 8192 entries of 2 bytes: more than the ~8,170 clusters
        self.root_sectors = ROOT_ENTRIES * 32 // SECTOR
        self.data_start = RESERVED + FATS * self.fat_sectors + self.root_sectors
        self.clusters = (TOTAL - self.data_start) // PER_CLUSTER
        self.fat = [0xFFF8, 0xFFFF] + [0] * self.clusters
        self.data = bytearray((TOTAL - self.data_start) * SECTOR)
        self.next = 2
        self.label, self.serial, self.when = label, serial, when
        self.root: list[bytes] = [self._entry(label.upper().ljust(11)[:11].encode(), 0x08, 0, 0)]
        self.used_short: dict[int, set] = {}

    def _alloc(self, data: bytes) -> int:
        count = max(1, -(-len(data) // CLUSTER))
        first = self.next
        for i in range(count):
            n = first + i
            self.fat[n] = n + 1 if i < count - 1 else 0xFFFF
            at = (n - 2) * CLUSTER
            self.data[at:at + CLUSTER] = data[i * CLUSTER:(i + 1) * CLUSTER].ljust(CLUSTER, b"\0")
        self.next += count
        return first

    def _entry(self, name11: bytes, attr: int, cluster: int, size: int) -> bytes:
        day, tod = _dos_time(self.when)
        return struct.pack("<11sBBBHHHHHHHI", name11, attr, 0, 0, tod, day, day, 0, tod, day, cluster, size)

    def _short(self, name: str, taken: set) -> bytes:
        base, _, ext = name.upper().rpartition(".") if "." in name else (name.upper(), "", "")
        clean = lambda s: "".join(c for c in s if c.isalnum())[:8]  # noqa: E731
        base, ext = clean(base) or "X", clean(ext)[:3]
        if name.upper() == (base + ("." + ext if ext else "")) and len(base) <= 8:
            short = base.ljust(8) + ext.ljust(3)
        else:
            for n in range(1, 100):
                tail = f"~{n}"
                short = (base[:8 - len(tail)] + tail).ljust(8) + ext.ljust(3)
                if short not in taken:
                    break
        taken.add(short)
        return short.encode()

    def _named(self, name: str, attr: int, cluster: int, size: int, taken: set) -> list[bytes]:
        short = self._short(name, taken)
        entries = []
        plain = short[:8].rstrip().decode() + ("." + short[8:].rstrip().decode() if short[8:].strip() else "")
        if plain != name:
            checksum = 0
            for b in short:
                checksum = ((checksum >> 1) | ((checksum & 1) << 7)) + b & 0xFF
            units = name.encode("utf-16-le") + b"\0\0"
            units += b"\xff" * (-len(units) % 26)
            parts = [units[i:i + 26] for i in range(0, len(units), 26)]
            for i, part in reversed(list(enumerate(parts))):
                order = (i + 1) | (0x40 if i == len(parts) - 1 else 0)
                entries.append(struct.pack("<B10sBBB12sH4s", order, part[:10], 0x0F, 0, checksum, part[10:22], 0,
                                           part[22:26]))
        entries.append(self._entry(short, attr, cluster, size))
        return entries

    def add_tree(self, tree: dict[str, bytes]) -> None:
        """tree: relative paths ("a/b.txt") to bytes; folders made as needed."""
        folders: dict[str, list] = {"": []}
        for rel in sorted(tree):
            parts = rel.split("/")
            for i in range(1, len(parts)):
                folders.setdefault("/".join(parts[:i]), [])
        children: dict[str, list] = {k: [] for k in folders}
        for path in folders:
            if path:
                children["/".join(path.split("/")[:-1])].append(("dir", path))
        for rel in tree:
            children["/".join(rel.split("/")[:-1])].append(("file", rel))
        self._write_dir("", children, tree, parent_cluster=0)

    def _write_dir(self, path: str, children: dict, tree: dict, parent_cluster: int) -> int:
        taken: set = set()
        entries: list[bytes] = []
        sub = []
        for kind, child in sorted(children[path], key=lambda c: c[1]):
            name = child.split("/")[-1]
            if kind == "file":
                data = tree[child]
                cluster = self._alloc(data) if data else 0
                entries += self._named(name, 0x20, cluster, len(data), taken)
            else:
                sub.append((name, child, len(entries)))
                entries += self._named(name, 0x10, 0, 0, taken)  # cluster filled in below
        if path:  # a folder's own cluster: ".", "..", then its entries
            size = (2 + len(entries)) * 32
            mine = self._alloc(b"\0" * size)
        else:
            mine = 0
        for name, child, index in sub:
            cluster = self._write_dir(child, children, tree, mine)
            short_at = index + len(self._named(name, 0x10, 0, 0, set())) - 1
            entry = bytearray(entries[short_at])
            struct.pack_into("<H", entry, 26, cluster)
            entries[short_at] = bytes(entry)
        if path:
            dot = self._entry(b".          ", 0x10, mine, 0)
            dotdot = self._entry(b"..         ", 0x10, parent_cluster, 0)
            blob = b"".join([dot, dotdot] + entries)
            at = (mine - 2) * CLUSTER
            self.data[at:at + len(blob)] = blob
        else:
            self.root += entries
        return mine

    def bytes(self) -> bytes:
        boot = bytearray(SECTOR)
        boot[0:3] = b"\xeb\x3c\x90"
        boot[3:11] = b"CDEXPMCP"
        struct.pack_into("<HBHBHHBHHHII", boot, 11, SECTOR, PER_CLUSTER, RESERVED, FATS, ROOT_ENTRIES, TOTAL, 0xF8,
                         self.fat_sectors, 32, 2, 0, 0)
        struct.pack_into("<BBBI11s8s", boot, 36, 0x80, 0, 0x29, self.serial,
                         self.label.upper().ljust(11)[:11].encode(), b"FAT16   ")
        boot[510:512] = b"\x55\xaa"
        fat = struct.pack(f"<{len(self.fat)}H", *self.fat).ljust(self.fat_sectors * SECTOR, b"\0")
        root = b"".join(self.root).ljust(self.root_sectors * SECTOR, b"\0")
        out = bytes(boot) + b"\0" * (RESERVED - 1) * SECTOR + fat * FATS + root + bytes(self.data)
        assert len(out) == TOTAL * SECTOR
        return out
