"""7-Zip / RAR tools: finding them, the settings, and extracting through them (with stand-in tools)."""
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bluestar.error import ContentError  # noqa: E402
from bluestar.install import extract  # noqa: E402

FAKE_7Z = """#!/bin/sh
# stand-in 7z: "7z x -y -bd -o<dest> <src>" -> writes mod/info.vdf into dest
for a in "$@"; do case "$a" in -o*) d="${a#-o}";; esac; done
mkdir -p "$d/mod" && echo 7zip > "$d/mod/info.vdf"
"""
FAKE_UNRAR = """#!/bin/sh
# stand-in unrar: "unrar x -y -o+ -idq <src> <dest>/"
for a in "$@"; do d="$a"; done
mkdir -p "$d/mod" && echo unrar > "$d/mod/info.vdf"
"""
FAILING = "#!/bin/sh\necho 'Unsupported method' >&2\nexit 2\n"


@unittest.skipIf(os.name == "nt", "uses shell-script stand-ins for the tools")
class ArchiveToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.addCleanup(extract.configure_tools)
        p = mock.patch.dict(os.environ, {"PATH": f"{self.bin}{os.pathsep}/usr/bin{os.pathsep}/bin"})
        p.start()
        self.addCleanup(p.stop)
        self.rar = self.tmp / "mod.rar"
        self.rar.write_bytes(b"Rar!\x1a\x07\x01\x00" + b"\0" * 32)
        self.sz = self.tmp / "mod.7z"
        self.sz.write_bytes(b"7z\xbc\xaf\x27\x1c" + b"\0" * 32)

    def tool(self, name: str, body: str, where=None) -> Path:
        p = (where or self.bin) / name
        p.write_text(body)
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
        return p

    def test_nothing_installed(self):
        with mock.patch.object(extract, "_first_file", lambda c: None), \
                mock.patch.object(extract, "find_bsdtar", lambda: None):
            self.assertIsNone(extract.find_7zip())
            self.assertIsNone(extract.find_rar())
            with self.assertRaises(ContentError) as e:
                extract.extract_archive(self.rar, self.tmp / "out")
            self.assertIn("Settings → Archives", str(e.exception))
            self.assertEqual(extract.tool_report()["rar_with"], "")

    def test_auto_find_on_path(self):
        seven = self.tool("7z", FAKE_7Z)
        unrar = self.tool("unrar", FAKE_UNRAR)
        self.assertEqual(extract.auto_find_7zip(), str(seven))
        self.assertEqual(extract.auto_find_rar(), str(unrar))

    def test_settings_path_wins(self):
        self.tool("7z", FAKE_7Z)
        own = self.tool("my7z", FAKE_7Z, self.tmp)
        extract.configure_tools(sevenzip=f'"{own}"')
        self.assertEqual(extract.find_7zip(), str(own))
        extract.configure_tools(sevenzip=str(self.tmp / "gone.exe"))   # missing -> falls back to auto
        self.assertEqual(extract.find_7zip(), str(self.bin / "7z"))

    def test_extract_7z_and_rar(self):
        self.tool("7z", FAKE_7Z)
        extract.extract_archive(self.sz, self.tmp / "a")
        self.assertEqual((self.tmp / "a" / "mod" / "info.vdf").read_text().strip(), "7zip")
        extract.extract_archive(self.rar, self.tmp / "b")                 # .rar through 7-Zip
        self.assertEqual((self.tmp / "b" / "mod" / "info.vdf").read_text().strip(), "7zip")

    def test_rar_preference_and_fallback(self):
        self.tool("7z", FAKE_7Z)
        self.tool("unrar", FAKE_UNRAR)
        extract.configure_tools(rar_prefer="rar")
        self.assertEqual(extract.tool_report()["rar_with"], "UnRAR/WinRAR")
        extract.extract_archive(self.rar, self.tmp / "c")
        self.assertEqual((self.tmp / "c" / "mod" / "info.vdf").read_text().strip(), "unrar")
        # 7-Zip first, but it can't open this one (old 7-Zip, RAR5) -> UnRAR takes over
        self.tool("7z", FAILING)
        extract.configure_tools(rar_prefer="7zip")
        extract.extract_archive(self.rar, self.tmp / "d")
        self.assertEqual((self.tmp / "d" / "mod" / "info.vdf").read_text().strip(), "unrar")

    def test_every_tool_fails(self):
        self.tool("7z", FAILING)
        self.tool("unrar", FAILING)
        with mock.patch.object(extract, "find_bsdtar", lambda: None):
            with self.assertRaises(ContentError) as e:
                extract.extract_archive(self.rar, self.tmp / "e")
        self.assertIn("Unsupported method", str(e.exception))


class StateToolTests(unittest.TestCase):
    def test_auto_find_fills_settings(self):
        import shutil

        from bluestar.state import State

        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)          # Windows: ignore a still-locked database file
        st = State(Path(d))
        self.addCleanup(st.db.close)
        self.addCleanup(extract.configure_tools)
        with mock.patch.object(extract, "auto_find_7zip", lambda: __file__), \
                mock.patch.object(extract, "auto_find_rar", lambda: None):
            found = st.auto_find_tools(force=True)
        self.assertEqual(found["sevenzip_path"], __file__)
        self.assertEqual(st.settings.sevenzip_path, __file__)
        self.assertEqual(extract.tools.sevenzip, __file__)            # applied right away
        st.settings.rar_prefer = "rar"
        st.save_settings()
        self.assertEqual(extract.tools.rar_prefer, "rar")


if __name__ == "__main__":
    unittest.main()
