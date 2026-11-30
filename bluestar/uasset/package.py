"""Read, edit and write Unreal Engine cooked packages (.uasset + .uexp).

A Python port of the package-header half of UAssetAPI (https://github.com/atenfyr/UAssetAPI, MIT,
(c) atenfyr): UAsset.ReadHeader / Read / MakeHeader, Import, Export.ReadExportMapEntry and the
name-map hashes. Like UAssetGUI's "General Information", "Name Map", "Import Data" and
"Export Information" panes, every table in the header can be read and edited; export *data* is kept
as raw bytes (UAssetGUI's "raw data" view), so no .usmap mappings are needed even for unversioned
UE5 assets.

How writing works: everything we don't edit is copied byte for byte. When a name (or the package
name in the summary) changes length, the header grows or shrinks, so every absolute offset in the
summary and every export's SerialOffset are moved by the same amount - which is what UAssetAPI does
when it re-serialises. An unedited asset is written back byte-identical.

Unversioned assets (most cooked games, CrossWorlds included) don't say which engine they came from,
so the summary is parsed for each plausible engine layout and the one that is self-consistent
(name map exactly where the summary ends, sections in range, whole-sized table entries) is used.
"""
from __future__ import annotations

import base64
import json
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .crc import name_hash

MAGIC = 0x9E2A83C1

# UE4 object versions that change the header layout (values from UAssetAPI ObjectVersion.cs)
V_WORLD_LEVEL_INFO = 224
V_CHUNKID_IN_ASSETDATA = 278
V_CHUNKID_ARRAY = 326
V_ENGINE_VERSION_OBJECT = 336
V_STRING_ASSET_REFERENCES_MAP = 384
V_COMPATIBLE_ENGINE_VERSION = 444
V_SERIALIZE_TEXT_IN_PACKAGES = 459
V_NAME_HASHES_SERIALIZED = 504
V_PRELOAD_DEPENDENCIES = 507
V_TEMPLATEINDEX_IN_COOKED = 508
V_SEARCHABLE_NAMES = 510
V_64BIT_EXPORTMAP = 511
V_SUMMARY_LOCALIZATION_ID = 516
V_PACKAGE_OWNER = 518
V_NON_OUTER_PACKAGE_IMPORT = 520
UE4_LATEST = 522

# UE5 object versions (ObjectVersionUE5)
U5_NAMES_REFERENCED_FROM_EXPORT_DATA = 1001
U5_PAYLOAD_TOC = 1002
U5_OPTIONAL_RESOURCES = 1003
U5_REMOVE_EXPORT_GUID = 1005
U5_TRACK_INHERITED = 1006
U5_SOFTOBJECTPATH_LIST = 1008
U5_DATA_RESOURCES = 1009
U5_SCRIPT_SERIALIZATION_OFFSET = 1010
U5_METADATA_OFFSET = 1014
U5_VERSE_CELLS = 1015
U5_PACKAGE_SAVED_HASH = 1016
U5_IMPORT_TYPE_HIERARCHIES = 1018
UE5_LATEST = 1018

# engine release -> (UE4 object version, UE5 object version), from UAssetAPI UE4VersionToObjectVersion.cs
ENGINES = [
    ("UE4.12", 504, 0), ("UE4.13", 505, 0), ("UE4.14", 508, 0), ("UE4.15", 510, 0), ("UE4.16", 513, 0),
    ("UE4.18", 514, 0), ("UE4.19", 516, 0), ("UE4.21", 517, 0), ("UE4.24", 518, 0), ("UE4.26", 519, 0),
    ("UE4.27", 522, 0), ("UE5.0", 522, 1004), ("UE5.1", 522, 1008), ("UE5.2", 522, 1009), ("UE5.3", 522, 1009),
    ("UE5.4", 522, 1012), ("UE5.5", 522, 1013), ("UE5.6", 522, 1017), ("UE5.7", 522, 1018),
]

PKG_FILTER_EDITOR_ONLY = 0x80000000
PKG_UNVERSIONED_PROPERTIES = 0x00002000

PACKAGE_FLAGS = {
    0x00000001: "PKG_NewlyCreated", 0x00000002: "PKG_ClientOptional", 0x00000004: "PKG_ServerSideOnly",
    0x00000010: "PKG_CompiledIn", 0x00000020: "PKG_ForDiffing", 0x00000040: "PKG_EditorOnly",
    0x00000080: "PKG_Developer", 0x00000100: "PKG_UncookedOnly", 0x00000200: "PKG_Cooked",
    0x00000400: "PKG_ContainsNoAsset", 0x00000800: "PKG_NotExternallyReferenceable",
    0x00002000: "PKG_UnversionedProperties", 0x00004000: "PKG_ContainsMapData",
    0x00008000: "PKG_IsSaving", 0x00010000: "PKG_Compiling", 0x00020000: "PKG_ContainsMap",
    0x00040000: "PKG_RequiresLocalizationGather", 0x00100000: "PKG_PlayInEditor",
    0x00200000: "PKG_ContainsScript", 0x00400000: "PKG_DisallowExport", 0x10000000: "PKG_DynamicImports",
    0x20000000: "PKG_RuntimeGenerated", 0x40000000: "PKG_ReloadingForCooker",
    0x80000000: "PKG_FilterEditorOnly",
}


def flag_names(value: int) -> str:
    names = [n for bit, n in PACKAGE_FLAGS.items() if value & bit]
    rest = value & ~sum(b for b in PACKAGE_FLAGS if value & b)
    if rest:
        names.append(hex(rest))
    return ", ".join(names) or "0"


class UAssetError(Exception):
    pass


# --------------------------------------------------------------------------- #
# binary helpers
# --------------------------------------------------------------------------- #
class _Reader:
    def __init__(self, data: bytes, pos: int = 0):
        self.d, self.p = data, pos

    def take(self, n: int) -> bytes:
        if n < 0 or self.p + n > len(self.d):
            raise UAssetError(f"unexpected end of file at {self.p} (+{n})")
        b = self.d[self.p:self.p + n]
        self.p += n
        return b

    def i32(self) -> int:
        return struct.unpack("<i", self.take(4))[0]

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def i64(self) -> int:
        return struct.unpack("<q", self.take(8))[0]

    def u16(self) -> int:
        return struct.unpack("<H", self.take(2))[0]

    def fstring(self) -> Optional[str]:
        n = self.i32()
        if n == 0:
            return None
        if n > 0:
            if n > 1 << 20:
                raise UAssetError(f"bad string length {n} at {self.p - 4}")
            raw = self.take(n)
            if raw[-1:] != b"\0":
                raise UAssetError(f"unterminated string at {self.p - n}")
            return raw[:-1].decode("utf-8", errors="replace")
        n = -n
        if n > 1 << 20:
            raise UAssetError(f"bad string length {-n} at {self.p - 4}")
        raw = self.take(n * 2)
        return raw[:-2].decode("utf-16-le", errors="replace")


def encode_fstring(s: Optional[str]) -> bytes:
    if s is None:
        return struct.pack("<i", 0)
    if all(ord(c) < 128 for c in s):
        b = s.encode("ascii") + b"\0"
        return struct.pack("<i", len(b)) + b
    b = s.encode("utf-16-le") + b"\0\0"
    return struct.pack("<i", -(len(b) // 2)) + b


@dataclass
class FName:
    index: int
    number: int = 0

    def text(self, names: list[str]) -> str:
        base = names[self.index] if 0 <= self.index < len(names) else f"<bad name {self.index}>"
        return base if self.number == 0 else f"{base}_{self.number - 1}"


@dataclass
class ImportEntry:
    class_package: FName
    class_name: FName
    outer_index: int
    object_name: FName
    package_name: Optional[FName] = None
    optional: Optional[bool] = None
    raw: bytes = b""


@dataclass
class ExportEntry:
    class_index: int
    super_index: int
    template_index: int
    outer_index: int
    object_name: FName
    object_flags: int
    serial_size: int
    serial_offset: int
    raw: bytes = b""
    data: Optional[bytes] = None    # replacement export data (None = unchanged)


@dataclass
class _NameEntry:
    text: str
    hash: Optional[int]
    raw: Optional[bytes]            # original bytes, reused while the text is unchanged


@dataclass
class Layout:
    ue4: int
    ue5: int
    engines: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- #
# the package
# --------------------------------------------------------------------------- #
class UAsset:
    """One package. Edit `names`, `imports`, `exports`, `folder_name`, then `save()`."""

    def __init__(self):
        self.path: Optional[Path] = None
        self.split = True
        self.summary: dict = {}
        self._fields: dict[str, tuple[int, str]] = {}   # field -> (absolute position, struct fmt)
        self._folder_pos = 0
        self._summary_end = 0
        self._name_entries: list[_NameEntry] = []
        self.imports: list[ImportEntry] = []
        self.exports: list[ExportEntry] = []
        self.import_size = 0
        self.export_size = 0
        self._header = b""
        self._data = b""          # everything after the header (the .uexp contents for split assets)
        self.layout = Layout(UE4_LATEST, 0)
        self.folder_name: Optional[str] = None
        self._orig_folder: Optional[str] = None
        self.missing_uexp = False   # header found, but its .uexp wasn't next to it

    # ------------------------------------------------------------------ names
    @property
    def names(self) -> list[str]:
        return [e.text for e in self._name_entries]

    def set_name(self, index: int, text: str) -> None:
        e = self._name_entries[index]
        if text != e.text:
            e.text, e.raw = text, None

    def add_name(self, text: str) -> int:
        """Index of `text` in the name map, appending it if missing."""
        for i, e in enumerate(self._name_entries):
            if e.text == text:
                return i
        cp = not self._name_entries or any((e.hash or 0) >> 16 for e in self._name_entries)
        self._name_entries.append(_NameEntry(text, name_hash(text, cp) if self._hashes else None, None))
        return len(self._name_entries) - 1

    def fname(self, text: str) -> FName:
        """FName for a display string like 'Foo' or 'Foo_2' (number suffix kept as in UE)."""
        idx = next((i for i, e in enumerate(self._name_entries) if e.text == text), None)
        if idx is not None:
            return FName(idx, 0)
        base, _, num = text.rpartition("_")
        if base and num.isdigit() and not (len(num) > 1 and num.startswith("0")):
            bidx = next((i for i, e in enumerate(self._name_entries) if e.text == base), None)
            if bidx is not None:
                return FName(bidx, int(num) + 1)
        return FName(self.add_name(text), 0)

    def name_of(self, fn: FName) -> str:
        return fn.text(self.names)

    def resolve(self, index: int) -> str:
        """Package index -> readable object name (negative = import, positive = export)."""
        if index < 0 and -index - 1 < len(self.imports):
            return self.name_of(self.imports[-index - 1].object_name)
        if index > 0 and index - 1 < len(self.exports):
            return self.name_of(self.exports[index - 1].object_name)
        return "null" if index == 0 else f"<bad index {index}>"

    def import_path(self, i: int) -> str:
        """Full outer chain of an import, e.g. /Game/Foo/Bar.Bar."""
        parts, idx, guard = [], -(i + 1), 0
        while idx < 0 and guard < 64:
            imp = self.imports[-idx - 1]
            parts.append(self.name_of(imp.object_name))
            idx, guard = imp.outer_index, guard + 1
        return ".".join(reversed(parts))

    def find_import_by_class(self, class_name: str) -> list[int]:
        return [i for i, imp in enumerate(self.imports) if self.name_of(imp.class_name) == class_name]

    # ------------------------------------------------------------------ reading
    @classmethod
    def load(cls, path, layout: Optional[Layout] = None) -> "UAsset":
        path = Path(path)
        header = path.read_bytes()
        uexp = path.with_suffix(".uexp")
        data = uexp.read_bytes() if uexp.exists() else None
        a = cls.from_bytes(header, data, layout)
        a.path = path
        return a

    @classmethod
    def from_bytes(cls, header: bytes, uexp: Optional[bytes] = None, layout: Optional[Layout] = None) -> "UAsset":
        if len(header) < 32 or struct.unpack_from("<I", header, 0)[0] != MAGIC:
            raise UAssetError("Not an Unreal package (.uasset signature missing)")
        legacy = struct.unpack_from("<i", header, 4)[0]
        if legacy == -4:
            raise UAssetError("UE3-era packages aren't supported")
        file_ue4 = struct.unpack_from("<i", header, 12)[0]
        file_ue5 = struct.unpack_from("<i", header, 16)[0] if legacy <= -8 else 0
        if layout is not None:
            candidates = [layout]
        elif file_ue4 > 0:  # versioned: the file says exactly what it is
            candidates = [Layout(file_ue4, file_ue5 if file_ue5 > 0 else 0)]
        elif legacy <= -8:
            candidates = [Layout(UE4_LATEST, v) for v in range(UE5_LATEST, 999, -1)]
        else:
            candidates = [Layout(v, 0) for v in (522, 519, 518, 517, 516, 514, 513, 510, 508, 505, 504)]
        errors, good = [], []
        for lay in candidates:
            a = cls()
            try:
                a._parse(header, uexp, lay)
                good.append(a)
            except UAssetError as e:
                errors.append(f"{lay.ue4}/{lay.ue5}: {e}")
        if not good:
            raise UAssetError("Couldn't read this package with any known engine layout:\n" + "\n".join(errors[:4]))
        best = good[0]
        best.layout.engines = _engines_for([g.layout for g in good])
        return best

    def _parse(self, header: bytes, uexp: Optional[bytes], lay: Layout) -> None:
        self.layout = Layout(lay.ue4, lay.ue5)
        ue4, ue5 = lay.ue4, lay.ue5
        r = _Reader(header)
        s, f = self.summary, self._fields

        def rec(name: str, fmt: str):
            f[name] = (r.p, fmt)
            v = struct.unpack("<" + fmt, r.take(struct.calcsize(fmt)))[0]
            s[name] = v
            return v

        rec("Tag", "I")
        legacy = rec("LegacyFileVersion", "i")
        if legacy != -4:
            rec("LegacyUE3Version", "i")
        rec("FileVersionUE4", "i")
        if legacy <= -8:
            rec("FileVersionUE5", "i")
        rec("FileVersionLicenseeUE", "i")
        if ue5 >= U5_PACKAGE_SAVED_HASH:
            s["SavedHash"] = r.take(20).hex()
            rec("TotalHeaderSize", "i")
        if legacy <= -2:
            n = r.i32()
            if not 0 <= n < 1000:
                raise UAssetError("bad custom version count")
            if legacy > -6:  # Guids format
                for _ in range(n):
                    r.take(20)
                    r.fstring()
            else:
                r.take(20 * n)
            s["CustomVersionCount"] = n
        if ue5 < U5_PACKAGE_SAVED_HASH:
            rec("TotalHeaderSize", "i")
        self._folder_pos = r.p
        self.folder_name = self._orig_folder = r.fstring()
        flags = rec("PackageFlags", "I")
        editor_only_filtered = bool(flags & PKG_FILTER_EDITOR_ONLY)
        rec("NameCount", "i")
        rec("NameOffset", "i")
        if ue5 >= U5_SOFTOBJECTPATH_LIST:
            rec("SoftObjectPathsCount", "i")
            rec("SoftObjectPathsOffset", "i")
        if not editor_only_filtered and ue4 >= V_SUMMARY_LOCALIZATION_ID:
            s["LocalizationId"] = r.fstring()
        if ue4 >= V_SERIALIZE_TEXT_IN_PACKAGES:
            rec("GatherableTextDataCount", "i")
            rec("GatherableTextDataOffset", "i")
        rec("ExportCount", "i")
        rec("ExportOffset", "i")
        rec("ImportCount", "i")
        rec("ImportOffset", "i")
        if ue5 >= U5_VERSE_CELLS:
            rec("CellExportCount", "i")
            rec("CellExportOffset", "i")
            rec("CellImportCount", "i")
            rec("CellImportOffset", "i")
        if ue5 >= U5_METADATA_OFFSET:
            rec("MetaDataOffset", "i")
        rec("DependsOffset", "i")
        if ue4 >= V_STRING_ASSET_REFERENCES_MAP:
            rec("SoftPackageReferencesCount", "i")
            rec("SoftPackageReferencesOffset", "i")
        if ue4 >= V_SEARCHABLE_NAMES:
            rec("SearchableNamesOffset", "i")
        rec("ThumbnailTableOffset", "i")
        if ue5 >= U5_IMPORT_TYPE_HIERARCHIES:
            rec("ImportTypeHierarchiesCount", "i")
            rec("ImportTypeHierarchiesOffset", "i")
        if ue5 < U5_PACKAGE_SAVED_HASH:
            s["PackageGuid"] = _guid(r.take(16))
        if not editor_only_filtered:
            if ue4 >= V_PACKAGE_OWNER:
                s["PersistentGuid"] = _guid(r.take(16))
                if ue4 < V_NON_OUTER_PACKAGE_IMPORT:
                    r.take(16)
        gens = r.i32()
        if not 0 <= gens < 10000:
            raise UAssetError("bad generation count")
        self._gen_pos = r.p
        s["Generations"] = [(r.i32(), r.i32()) for _ in range(gens)]
        if ue4 >= V_ENGINE_VERSION_OBJECT:
            s["EngineVersion"] = _engine_version(r)
        else:
            s["EngineVersion"] = str(r.u32())
        if ue4 >= V_COMPATIBLE_ENGINE_VERSION:
            s["CompatibleEngineVersion"] = _engine_version(r)
        rec("CompressionFlags", "I")
        if r.i32() != 0:
            raise UAssetError("package-level compression isn't supported")
        rec("PackageSource", "I")
        extra = r.i32()
        if not 0 <= extra < 10000:
            raise UAssetError("bad additional-packages count")
        s["AdditionalPackagesToCook"] = [r.fstring() for _ in range(extra)]
        if legacy > -7 and r.i32() != 0:
            raise UAssetError("texture allocation info isn't supported")
        rec("AssetRegistryDataOffset", "i")
        rec("BulkDataStartOffset", "q")
        if ue4 >= V_WORLD_LEVEL_INFO:
            rec("WorldTileInfoDataOffset", "i")
        if ue4 >= V_CHUNKID_ARRAY:
            n = r.i32()
            if not 0 <= n < 10000:
                raise UAssetError("bad chunk id count")
            s["ChunkIDs"] = [r.i32() for _ in range(n)]
        elif ue4 >= V_CHUNKID_IN_ASSETDATA:
            s["ChunkIDs"] = [r.i32()]
        if ue4 >= V_PRELOAD_DEPENDENCIES:
            rec("PreloadDependencyCount", "i")
            rec("PreloadDependencyOffset", "i")
        if ue5 >= U5_NAMES_REFERENCED_FROM_EXPORT_DATA:
            rec("NamesReferencedFromExportDataCount", "i")
        if ue5 >= U5_PAYLOAD_TOC:
            rec("PayloadTocOffset", "q")
        if ue5 >= U5_DATA_RESOURCES:
            rec("DataResourceOffset", "i")
        self._summary_end = r.p

        # ---- consistency checks that pick the right layout for unversioned files
        total = s["TotalHeaderSize"]
        if s["NameOffset"] != r.p:
            raise UAssetError(f"name map expected at {r.p}, summary says {s['NameOffset']}")
        if not r.p <= total <= len(header):
            raise UAssetError("header size out of range")
        if uexp is not None and total != len(header):
            raise UAssetError("header size doesn't match the .uasset size")
        for k in ("ImportOffset", "ExportOffset", "DependsOffset", "SoftPackageReferencesOffset",
                  "SearchableNamesOffset", "PreloadDependencyOffset", "SoftObjectPathsOffset",
                  "GatherableTextDataOffset", "MetaDataOffset", "ImportTypeHierarchiesOffset",
                  "CellExportOffset", "CellImportOffset", "WorldTileInfoDataOffset"):
            v = s.get(k, 0)
            if v and not (s["NameOffset"] <= v <= total):
                raise UAssetError(f"{k} out of range")
        if not 0 <= s["NameCount"] < 1_000_000 or not 0 <= s["ImportCount"] < 1_000_000 or \
                not 0 <= s["ExportCount"] < 1_000_000:
            raise UAssetError("bad table counts")

        # ---- name map
        self._hashes = ue4 >= V_NAME_HASHES_SERIALIZED
        r.p = s["NameOffset"]
        self._name_entries = []
        for _ in range(s["NameCount"]):
            start = r.p
            text = r.fstring() or ""
            h = r.u32() if self._hashes and text else None
            self._name_entries.append(_NameEntry(text, h, header[start:r.p]))
        self._name_end = r.p
        nxt = self._next_section(s["NameOffset"], total)
        if self._name_end > nxt:
            raise UAssetError("name map runs into the next section")

        # ---- imports / exports (entry sizes come from the gap to the next section)
        self.imports, self.exports = [], []
        if s["ImportCount"]:
            gap = self._next_section(s["ImportOffset"], total) - s["ImportOffset"]
            size = gap // s["ImportCount"]
            if size not in (28, 32, 36, 40) or size * s["ImportCount"] > gap:
                raise UAssetError("import table size doesn't fit this layout")
            self.import_size = size
            for i in range(s["ImportCount"]):
                pos = s["ImportOffset"] + i * size
                self.imports.append(_read_import(header[pos:pos + size], size, ue4, editor_only_filtered))
        if s["ExportCount"]:
            gap = self._next_section(s["ExportOffset"], total) - s["ExportOffset"]
            size = self._export_entry_size(ue4, ue5, flags)
            if size * s["ExportCount"] > gap:
                raise UAssetError("export table size doesn't fit this layout")
            self.export_size = size
            for i in range(s["ExportCount"]):
                pos = s["ExportOffset"] + i * size
                self.exports.append(_read_export(header[pos:pos + size], ue4))
        self._header = header[:total]
        self._data = header[total:] if uexp is None else uexp
        self.split = uexp is not None
        if uexp is None and total == len(header) and any(e.serial_size for e in self.exports):
            # a split package whose .uexp is missing: the header tables can still be read and edited
            self.split, self.missing_uexp = True, True
            return
        for e in self.exports:
            rel = e.serial_offset - total
            if e.serial_size < 0 or rel < 0 or rel + e.serial_size > len(self._data):
                raise UAssetError("export data out of range")

    def _export_entry_size(self, ue4: int, ue5: int, flags: int) -> int:
        n = 4 * 3 + 8 + 4  # class, super, outer, name, flags
        if ue4 >= V_TEMPLATEINDEX_IN_COOKED:
            n += 4
        n += 16 if ue4 >= V_64BIT_EXPORTMAP else 8
        n += 12  # forced export, not for client, not for server
        if ue5 < U5_REMOVE_EXPORT_GUID:
            n += 16
        if ue5 >= U5_TRACK_INHERITED:
            n += 4
        n += 4  # package flags
        if ue4 >= 365:
            n += 4
        if ue4 >= 485:
            n += 4
        if ue5 >= U5_OPTIONAL_RESOURCES:
            n += 4
        if ue4 >= V_PRELOAD_DEPENDENCIES:
            n += 20
        if not flags & PKG_UNVERSIONED_PROPERTIES and ue5 >= U5_SCRIPT_SERIALIZATION_OFFSET:
            n += 16
        return n

    def _section_offsets(self) -> list[int]:
        s = self.summary
        keys = ("NameOffset", "SoftObjectPathsOffset", "GatherableTextDataOffset", "ImportOffset", "ExportOffset",
                "CellExportOffset", "CellImportOffset", "MetaDataOffset", "DependsOffset",
                "SoftPackageReferencesOffset", "SearchableNamesOffset", "ThumbnailTableOffset",
                "ImportTypeHierarchiesOffset", "AssetRegistryDataOffset", "WorldTileInfoDataOffset",
                "PreloadDependencyOffset", "DataResourceOffset")
        return [s[k] for k in keys if s.get(k, 0) and s[k] > 0]

    def _next_section(self, start: int, total: int) -> int:
        after = [v for v in self._section_offsets() if v > start]
        return min(after + [total])

    # ------------------------------------------------------------------ info
    @property
    def asset_name(self) -> str:
        base = (self.folder_name or "").rstrip("/").rsplit("/", 1)[-1]
        if base:
            return base
        return self.path.stem if self.path else ""

    @property
    def unversioned(self) -> bool:
        return self.summary.get("FileVersionUE4", 0) <= 0

    @property
    def unversioned_properties(self) -> bool:
        return bool(self.summary.get("PackageFlags", 0) & PKG_UNVERSIONED_PROPERTIES)

    def general_info(self) -> list[tuple[str, str]]:
        s = self.summary
        rows = [("PackageName", self.folder_name or ""),
                ("LegacyFileVersion", str(s.get("LegacyFileVersion"))),
                ("IsUnversioned", str(self.unversioned)),
                ("FileVersionUE4", str(s.get("FileVersionUE4")) + ("" if not self.unversioned else
                                                                     f" (read as {self.layout.ue4})")),
                ("FileVersionUE5", str(s.get("FileVersionUE5", 0)) + ("" if not self.unversioned or
                                                                       not self.layout.ue5 else
                                                                       f" (read as {self.layout.ue5})")),
                ("Engine (guessed)", ", ".join(self.layout.engines) or "?"),
                ("FileVersionLicenseeUE", str(s.get("FileVersionLicenseeUE"))),
                ("PackageGuid", s.get("PackageGuid", "")),
                ("PackageFlags", flag_names(s.get("PackageFlags", 0))),
                ("PackageSource", str(s.get("PackageSource"))),
                ("EngineVersion", s.get("EngineVersion", "")),
                ("Names / Imports / Exports", f"{len(self._name_entries)} / {len(self.imports)} / {len(self.exports)}"),
                ("Header size", f"{len(self._header):,} bytes"),
                ("Export data", "missing - the .uexp wasn't found next to this file" if self.missing_uexp else
                 f"{len(self._data):,} bytes" + (" (.uexp)" if self.split else ""))]
        return rows

    def export_data(self, i: int) -> bytes:
        e = self.exports[i]
        if e.data is not None:
            return e.data
        if self.missing_uexp:
            return b""
        rel = e.serial_offset - len(self._header)
        return self._data[rel:rel + e.serial_size]

    # ------------------------------------------------------------------ writing
    def to_bytes(self) -> tuple[bytes, Optional[bytes]]:
        """(uasset, uexp) - uexp is None for packages that keep everything in one file."""
        old_total = len(self._header)
        s = self.summary
        hdr = self._header

        # 1. summary with the (possibly renamed) package name
        old_folder = hdr[self._folder_pos:self._folder_pos + _fstring_len(hdr, self._folder_pos)]
        new_folder = encode_fstring(self.folder_name) if self.folder_name != self._orig_folder else old_folder
        d1 = len(new_folder) - len(old_folder)
        summary = bytearray(hdr[:self._folder_pos] + new_folder + hdr[self._folder_pos + len(old_folder):self._summary_end])

        # 2. name map
        out_names = bytearray()
        for e in self._name_entries:
            if e.raw is not None:
                out_names += e.raw
            else:
                out_names += encode_fstring(e.text)
                if self._hashes and e.text:
                    cp = e.hash is None or (e.hash >> 16) != 0
                    out_names += struct.pack("<I", 0 if e.hash == 0 else name_hash(e.text, cp))
        old_names_len = self._name_end - s["NameOffset"]
        d2 = len(out_names) - old_names_len
        shift = d1 + d2

        # 3. rest of the header, with edited import/export entries
        rest = bytearray(hdr[self._name_end:old_total])
        base = self._name_end
        for i, imp in enumerate(self.imports):
            pos = s["ImportOffset"] + i * self.import_size - base
            rest[pos:pos + self.import_size] = _write_import(imp, self.import_size)
        # export data (may be replaced) -> new data blob and offsets
        new_data, offsets = self._rebuild_data(old_total + shift)
        for i, ex in enumerate(self.exports):
            pos = s["ExportOffset"] + i * self.export_size - base
            rest[pos:pos + self.export_size] = _write_export(ex, self.export_size, self.layout.ue4, *offsets[i])

        # 4. move every absolute offset
        def fix(name: str, extra: int = 0):
            if name not in self._fields:
                return
            pos, fmt = self._fields[name]
            pos = pos + (d1 if pos >= self._folder_pos + len(old_folder) else 0)
            v = s[name]
            if v > 0:
                v += d1 if v < self._name_end else shift
                v += extra
            struct.pack_into("<" + fmt, summary, pos, v)

        for name in ("NameOffset", "SoftObjectPathsOffset", "GatherableTextDataOffset", "ExportOffset",
                     "ImportOffset", "CellExportOffset", "CellImportOffset", "MetaDataOffset", "DependsOffset",
                     "SoftPackageReferencesOffset", "SearchableNamesOffset", "ThumbnailTableOffset",
                     "ImportTypeHierarchiesOffset", "AssetRegistryDataOffset", "WorldTileInfoDataOffset",
                     "PreloadDependencyOffset", "DataResourceOffset", "TotalHeaderSize"):
            fix(name)
        growth = len(new_data) - len(self._data)
        for name in ("BulkDataStartOffset", "PayloadTocOffset"):
            if name in self._fields and s[name] > 0:
                v = s[name]
                last_export_end = max((e.serial_offset + e.serial_size for e in self.exports), default=0)
                fix(name, growth if v >= last_export_end else 0)
        pos, fmt = self._fields["NameCount"]
        struct.pack_into("<i", summary, pos + d1, len(self._name_entries))
        # keep the last generation's name count in step
        gens = s.get("Generations") or []
        if gens and gens[-1][1] == s["NameCount"]:
            struct.pack_into("<i", summary, self._gen_pos + d1 + (len(gens) - 1) * 8 + 4, len(self._name_entries))

        header = bytes(summary) + bytes(out_names) + bytes(rest)
        if self.split:
            return header, new_data
        return header + new_data, None

    def _rebuild_data(self, new_total: int) -> tuple[bytes, list[tuple[int, int]]]:
        """Export data with any replaced blobs, plus each export's (serial_offset, serial_size)."""
        old_total = len(self._header)
        if self.missing_uexp and any(e.data is not None for e in self.exports):
            raise UAssetError("Export data can't be replaced while the .uexp file is missing")
        if all(e.data is None for e in self.exports):
            return self._data, [(e.serial_offset - old_total + new_total, e.serial_size) for e in self.exports]
        order = sorted(range(len(self.exports)), key=lambda i: self.exports[i].serial_offset)
        out = bytearray()
        cursor = 0
        result: dict[int, tuple[int, int]] = {}
        for i in order:
            e = self.exports[i]
            rel = e.serial_offset - old_total
            if rel > cursor:
                out += self._data[cursor:rel]  # keep any gap as-is
            blob = self.export_data(i)
            result[i] = (new_total + len(out), len(blob))
            out += blob
            cursor = max(cursor, rel + e.serial_size)
        out += self._data[cursor:]
        return bytes(out), [result[i] for i in range(len(self.exports))]

    def save(self, path=None) -> Path:
        path = Path(path or self.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        head, uexp = self.to_bytes()
        path.write_bytes(head)
        if self.missing_uexp:
            pass  # only the header can be written; the caller is told to copy the original .uexp
        elif uexp is not None:
            path.with_suffix(".uexp").write_bytes(uexp)
        else:
            stale = path.with_suffix(".uexp")
            if stale.exists() and self.path and path.resolve() == Path(self.path).resolve():
                stale.unlink()
        return path

    # ------------------------------------------------------------------ JSON (this app's own format)
    def to_json(self) -> dict:
        """Readable tables plus the original files, so the JSON can be turned back into a package.

        This is the mod manager's own format, not UAssetGUI's (UAssetAPI's JSON stores fully parsed
        properties, which needs the game's mappings)."""
        names = self.names
        return {
            "format": "bluestar-uasset", "version": 1,
            "package_name": self.folder_name,
            "layout": {"ue4": self.layout.ue4, "ue5": self.layout.ue5},
            "general": dict(self.general_info()),
            "names": names,
            "imports": [{"class_package": self.name_of(i.class_package), "class_name": self.name_of(i.class_name),
                         "outer_index": i.outer_index, "object_name": self.name_of(i.object_name)}
                        for i in self.imports],
            "exports": [{"class_index": e.class_index, "class": self.resolve(e.class_index),
                         "super_index": e.super_index, "template_index": e.template_index,
                         "outer_index": e.outer_index, "object_name": self.name_of(e.object_name),
                         "object_flags": e.object_flags, "serial_size": e.serial_size}
                        for e in self.exports],
            "original": {"uasset": base64.b64encode(self._header + (b"" if self.split else self._data)).decode(),
                         "uexp": base64.b64encode(self._data).decode() if self.split else None},
        }

    @classmethod
    def from_json(cls, obj) -> "UAsset":
        if isinstance(obj, (str, bytes)):
            obj = json.loads(obj)
        if not str(obj.get("format", "")).endswith("-uasset"):       # earlier versions' name works too
            raise UAssetError("This JSON wasn't saved by the mod manager's .uasset editor "
                              "(UAssetGUI's JSON can't be converted without the game's mappings).")
        orig = obj["original"]
        lay = obj.get("layout")
        a = cls.from_bytes(base64.b64decode(orig["uasset"]),
                           base64.b64decode(orig["uexp"]) if orig.get("uexp") else None,
                           Layout(lay["ue4"], lay["ue5"]) if lay else None)
        names = obj.get("names") or []
        for i, t in enumerate(names[:len(a._name_entries)]):
            a.set_name(i, t)
        for t in names[len(a._name_entries):]:
            a.add_name(t)
        a.folder_name = obj.get("package_name", a.folder_name)
        for imp, j in zip(a.imports, obj.get("imports") or []):
            imp.class_package = a.fname(j["class_package"])
            imp.class_name = a.fname(j["class_name"])
            imp.outer_index = int(j["outer_index"])
            imp.object_name = a.fname(j["object_name"])
        for ex, j in zip(a.exports, obj.get("exports") or []):
            ex.object_name = a.fname(j["object_name"])
            for k in ("class_index", "super_index", "template_index", "outer_index", "object_flags"):
                if k in j:
                    setattr(ex, k, int(j[k]))
        return a


# --------------------------------------------------------------------------- #
# entries
# --------------------------------------------------------------------------- #
def _fname(b: bytes, off: int) -> FName:
    i, n = struct.unpack_from("<ii", b, off)
    return FName(i, n)


def _read_import(raw: bytes, size: int, ue4: int, filtered: bool) -> ImportEntry:
    imp = ImportEntry(_fname(raw, 0), _fname(raw, 8), struct.unpack_from("<i", raw, 16)[0], _fname(raw, 20),
                      raw=raw)
    off = 28
    if size - off >= 8 and ue4 >= V_NON_OUTER_PACKAGE_IMPORT and not filtered:
        imp.package_name = _fname(raw, off)
        off += 8
    if size - off >= 4:
        imp.optional = struct.unpack_from("<i", raw, off)[0] == 1
    return imp


def _write_import(imp: ImportEntry, size: int) -> bytes:
    b = bytearray(imp.raw or bytes(size))
    struct.pack_into("<iiiiiii", b, 0, imp.class_package.index, imp.class_package.number, imp.class_name.index,
                     imp.class_name.number, imp.outer_index, imp.object_name.index, imp.object_name.number)
    if imp.package_name is not None and size >= 36:
        struct.pack_into("<ii", b, 28, imp.package_name.index, imp.package_name.number)
    return bytes(b)


def _read_export(raw: bytes, ue4: int) -> ExportEntry:
    cls, sup = struct.unpack_from("<ii", raw, 0)
    off = 8
    tmpl = 0
    if ue4 >= V_TEMPLATEINDEX_IN_COOKED:
        tmpl = struct.unpack_from("<i", raw, off)[0]
        off += 4
    outer = struct.unpack_from("<i", raw, off)[0]
    name = _fname(raw, off + 4)
    flags = struct.unpack_from("<I", raw, off + 12)[0]
    off += 16
    if ue4 >= V_64BIT_EXPORTMAP:
        size, offset = struct.unpack_from("<qq", raw, off)
    else:
        size, offset = struct.unpack_from("<ii", raw, off)
    return ExportEntry(cls, sup, tmpl, outer, name, flags, size, offset, raw=raw)


def _write_export(ex: ExportEntry, size: int, ue4: int, serial_offset: int, serial_size: int) -> bytes:
    b = bytearray(ex.raw or bytes(size))
    struct.pack_into("<ii", b, 0, ex.class_index, ex.super_index)
    off = 8
    if ue4 >= V_TEMPLATEINDEX_IN_COOKED:
        struct.pack_into("<i", b, off, ex.template_index)
        off += 4
    struct.pack_into("<iiiI", b, off, ex.outer_index, ex.object_name.index, ex.object_name.number, ex.object_flags)
    off += 16
    if ue4 >= V_64BIT_EXPORTMAP:
        struct.pack_into("<qq", b, off, serial_size, serial_offset)
    else:
        struct.pack_into("<ii", b, off, serial_size, serial_offset)
    return bytes(b)


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def _guid(b: bytes) -> str:
    a, b2, c, d = struct.unpack("<IIII", b)
    return f"{{{a:08X}-{b2 >> 16:04X}-{b2 & 0xFFFF:04X}-{c >> 16:04X}-{c & 0xFFFF:04X}{d:08X}}}"


def _engine_version(r: _Reader) -> str:
    major, minor, patch = r.u16(), r.u16(), r.u16()
    cl = r.u32()
    branch = r.fstring() or ""
    return f"{major}.{minor}.{patch}-{cl}" + (f"+{branch}" if branch else "")


def _fstring_len(b: bytes, pos: int) -> int:
    n = struct.unpack_from("<i", b, pos)[0]
    return 4 + (n if n >= 0 else -n * 2)


def _engines_for(layouts: list[Layout]) -> list[str]:
    ok = {(lay.ue4, lay.ue5) for lay in layouts}
    found = []
    for name, ue4, ue5 in ENGINES:
        if (ue4, ue5) in ok or any(u4 == ue4 and u5 == ue5 for u4, u5 in ok):
            found.append(name)
    if not found and layouts:
        ue5s = sorted({lay.ue5 for lay in layouts})
        for name, ue4, ue5 in ENGINES:
            if ue5 and ue5s and ue5s[0] <= ue5 <= ue5s[-1]:
                found.append(name)
    return found
