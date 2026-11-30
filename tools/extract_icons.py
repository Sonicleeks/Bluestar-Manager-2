"""Pull SVGs for chosen icon names out of a qt-material-icons compiled resource module
(Qt rcc format v3) without needing Qt. Usage: rcc_extract.py RESOURCE.py OUTDIR name1 name2 ..."""
import ast
import struct
import sys
import zlib
from pathlib import Path


def literals(py_path):
    tree = ast.parse(Path(py_path).read_text("utf-8"))
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, bytes):
            out[node.targets[0].id] = node.value.value
    return out["qt_resource_data"], out["qt_resource_name"], out["qt_resource_struct"]


def walk(data, names, tree, version=3):
    entry = 22 if version >= 2 else 14

    def name_at(off):
        (length,) = struct.unpack_from(">H", names, off)
        return names[off + 6: off + 6 + length * 2].decode("utf-16-be")

    def visit(index, prefix):
        base = index * entry
        name_off, flags = struct.unpack_from(">IH", tree, base)
        name = name_at(name_off) if index else ""
        path = f"{prefix}/{name}" if name else prefix
        if flags & 0x02:
            count, first = struct.unpack_from(">II", tree, base + 6)
            for child in range(first, first + count):
                yield from visit(child, path)
        else:
            _terr, _lang, data_off = struct.unpack_from(">HHI", tree, base + 6)
            (length,) = struct.unpack_from(">I", data, data_off)
            blob = data[data_off + 4: data_off + 4 + length]
            if flags & 0x01:
                blob = zlib.decompress(blob[4:])
            elif flags & 0x04:
                raise SystemExit("zstd-compressed resource; not supported")
            yield path, blob

    yield from visit(0, "")


def main():
    res, out_dir, *wanted = sys.argv[1:]
    data, names, tree = literals(res)
    out_dir = Path(out_dir)
    found = set()
    for path, blob in walk(data, names, tree):
        # /material-design-icons/symbols/web/<name>/materialsymbolsrounded/<name>[_fill1]_24px.svg
        parts = path.strip("/").split("/")
        if len(parts) >= 6 and parts[3] in wanted:
            fname = parts[-1]
            (out_dir / fname).parent.mkdir(parents=True, exist_ok=True)
            (out_dir / fname).write_bytes(blob)
            found.add(parts[3])
    missing = sorted(set(wanted) - found)
    print(f"extracted {len(found)} icons; missing: {missing}")


main()
