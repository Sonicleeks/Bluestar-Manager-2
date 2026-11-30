"""Builds small synthetic UE5.4-style cooked, unversioned packages (like CrossWorlds' ABPs) for tests."""
import struct


def fstr(s: str) -> bytes:
    b = s.encode("ascii") + b"\0"
    return struct.pack("<i", len(b)) + b


def make_abp(asset: str = "ABP_Extnd12_Character12001_Driver",
             package: str = "/Game/02_Union/Blueprint/Character/Animation/ABP_Extnd12_Character12001_Driver",
             skeleton: str = "/Game/02_Union/Asset/Character/Extnd12_Character12001/Mesh/SK_Extnd12_Character12001_Skeleton",
             anims=("AS_Extnd12_Character12001_Idle", "AS_Extnd12_Character12001_Boost")) -> tuple[bytes, bytes]:
    from bluestar.uasset.crc import name_hash

    short_skel = skeleton.rsplit("/", 1)[-1]
    names = ["/Game/01_Union/Blueprint/Character/Animation/ABPT_Driver", skeleton, package,
             "/Script/CoreUObject", "/Script/Engine", "Package", "Skeleton", short_skel, "AnimSequence",
             "AnimBlueprintGeneratedClass", "AnimBlueprintGeneratedConstantData",
             f"Default__{asset}_C", f"{asset}_C", "None"]
    for a in anims:
        names += [f"/Game/02_Union/Asset/Character/Extnd12/Anim/{a}", a]
    idx = {n: i for i, n in enumerate(names)}

    name_bytes = b"".join(fstr(n) + struct.pack("<I", name_hash(n)) for n in names)

    def fn(n):
        return struct.pack("<ii", idx[n], 0)

    imports = [  # (class package, class, outer, object)
        ("/Script/CoreUObject", "Package", 0, skeleton),
        ("/Script/Engine", "Skeleton", -1, short_skel),
    ]
    for a in anims:
        imports.append(("/Script/CoreUObject", "Package", 0, f"/Game/02_Union/Asset/Character/Extnd12/Anim/{a}"))
        imports.append(("/Script/Engine", "AnimSequence", -len(imports), a))
    imp_bytes = b"".join(fn(cp) + fn(c) + struct.pack("<i", o) + fn(obj) + struct.pack("<i", 0)
                         for cp, c, o, obj in imports)

    blobs = [struct.pack("<iiii", idx[f"{asset}_C"], 0, idx["Skeleton"], 0) + b"\x11" * 40,
             struct.pack("<ii", idx[anims[0]], 0) + b"\x22" * 24]

    # summary (UE5.4 cooked layout: ue5 1012, editor-only data filtered)
    def summary(name_off, total, exp_off, imp_off, dep_off, prel_off, ar_off, bulk):
        out = struct.pack("<Iiiiii", 0x9E2A83C1, -8, 0, 0, 0, 0)
        out += struct.pack("<i", 0)          # custom versions
        out += struct.pack("<i", total)      # TotalHeaderSize
        out += fstr(package)
        out += struct.pack("<I", 0x80000000 | 0x200 | 0x2000)
        out += struct.pack("<ii", len(names), name_off)
        out += struct.pack("<ii", 0, 0)      # soft object paths
        out += struct.pack("<ii", 0, 0)      # gatherable text
        out += struct.pack("<ii", 2, exp_off)
        out += struct.pack("<ii", len(imports), imp_off)
        out += struct.pack("<i", dep_off)
        out += struct.pack("<ii", 0, 0)      # soft package refs
        out += struct.pack("<i", 0)          # searchable names
        out += struct.pack("<i", 0)          # thumbnails
        out += b"\0" * 16                    # package guid
        out += struct.pack("<iii", 1, 2, len(names))
        out += struct.pack("<HHHI", 5, 4, 4, 0) + fstr("++UE5+Release-5.4")
        out += struct.pack("<HHHI", 5, 4, 0, 0) + fstr("++UE5+Release-5.4")
        out += struct.pack("<Iii", 0, 0, 0)  # compression, chunks, package source
        out += struct.pack("<i", 0)          # additional packages
        out += struct.pack("<i", ar_off)
        out += struct.pack("<q", bulk)
        out += struct.pack("<i", 0)          # world tile
        out += struct.pack("<i", 0)          # chunk ids
        out += struct.pack("<ii", 0, prel_off)
        out += struct.pack("<i", len(names))
        out += struct.pack("<q", -1)         # payload toc
        out += struct.pack("<i", -1)         # data resources
        return out

    probe = summary(0, 0, 0, 0, 0, 0, 0, 0)
    name_off = len(probe)
    imp_off = name_off + len(name_bytes)
    exp_off = imp_off + len(imp_bytes)
    exp_size = 96
    dep_off = exp_off + 2 * exp_size
    prel_off = dep_off + 2 * 4
    ar_off = prel_off
    total = ar_off + 4

    def export(class_idx, name, off, size):
        e = struct.pack("<iiii", class_idx, 0, 0, 0) + fn(name) + struct.pack("<I", 0)
        e += struct.pack("<qq", size, off) + struct.pack("<iii", 0, 0, 0)
        e += struct.pack("<i", 0) + struct.pack("<I", 0) + struct.pack("<ii", 0, 1) + struct.pack("<i", 0)
        e += struct.pack("<iiiii", -1, 0, 0, 0, 0)
        assert len(e) == exp_size
        return e

    off0 = total
    off1 = off0 + len(blobs[0])
    uexp = blobs[0] + blobs[1] + struct.pack("<I", 0x9E2A83C1)
    bulk = total + len(uexp) - 4
    head = summary(name_off, total, exp_off, imp_off, dep_off, prel_off, ar_off, bulk)
    assert len(head) == name_off
    exports = export(0, f"{asset}_C", off0, len(blobs[0])) + export(0, f"Default__{asset}_C", off1, len(blobs[1]))
    header = head + name_bytes + imp_bytes + exports + struct.pack("<ii", 0, 0) + struct.pack("<i", 0)
    assert len(header) == total
    return header, uexp


def write_abp(folder, file_stem=None, **kw):
    from pathlib import Path

    header, uexp = make_abp(**kw)
    asset = kw.get("asset", "ABP_Extnd12_Character12001_Driver")
    p = Path(folder) / f"{file_stem or asset}.uasset"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(header)
    p.with_suffix(".uexp").write_bytes(uexp)
    return p
