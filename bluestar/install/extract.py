"""Archive extraction (zip / 7z / rar) for downloads and local archives.

Which files of an extracted download get installed is decided by the game profile (games.plan_paks).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Optional

from ..error import ContentError

NESTED_ARCHIVE_EXTS = {".zip", ".7z", ".rar"}


def slugify(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", name or "").strip("._-")
    return s[:60] or "mod"


def clean_entry_name(name: str, fallback: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name).strip(" .")
    return name if name and name not in (".", "..") else fallback


def safe_entry(name: str) -> str:
    if not name or name in (".", "..") or "/" in name or "\\" in name or ":" in name:
        raise ContentError(f"Refusing to touch suspicious path: {name!r}")
    return name


# --------------------------------------------------------------------------- #
# extraction
# --------------------------------------------------------------------------- #
def detect_archive(path: Path) -> Optional[str]:
    try:
        with open(path, "rb") as f:
            head = f.read(8)
    except OSError:
        return None
    if head[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
        return "zip"
    if head[:6] == b"7z\xbc\xaf\x27\x1c":
        return "7z"
    if head[:6] == b"Rar!\x1a\x07":
        return "rar"
    return None


# --------------------------------------------------------------------------- #
# archive tools: 7-Zip (.7z, .rar, .zip) and RAR (UnRAR / WinRAR / unar / bsdtar)
# --------------------------------------------------------------------------- #
class Tools:
    """Set from Settings -> Archives (State.apply_tool_settings). Empty paths mean "find it myself"."""
    sevenzip = ""
    rar = ""
    rar_prefer = "auto"          # auto | 7zip | rar  - which tool opens .rar files first


tools = Tools()


def configure_tools(sevenzip: str = "", rar: str = "", rar_prefer: str = "auto") -> None:
    tools.sevenzip = (sevenzip or "").strip().strip('"')
    tools.rar = (rar or "").strip().strip('"')
    tools.rar_prefer = rar_prefer if rar_prefer in ("auto", "7zip", "rar") else "auto"


def _which(*names) -> Optional[str]:
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return None


def _first_file(paths) -> Optional[str]:
    for p in paths:
        try:
            if p and Path(p).is_file():
                return str(p)
        except OSError:
            continue
    return None


def _win_registry(keys: list[tuple[str, str]]) -> list[str]:
    """Values from HKLM/HKCU (64- and 32-bit views); [] off Windows."""
    if os.name != "nt":
        return []
    try:
        import winreg
    except ImportError:
        return []
    out = []
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for key, value in keys:
            for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
                try:
                    with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as k:
                        v, _t = winreg.QueryValueEx(k, value)
                        if v:
                            out.append(str(v))
                except OSError:
                    continue
    return out


def _program_dirs() -> list[Path]:
    out = []
    for env in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            out.append(Path(base))
            out.append(Path(base) / "Programs")
    return out


def _home() -> Path:
    try:
        return Path.home()
    except RuntimeError:
        return Path(".")


def auto_find_7zip() -> Optional[str]:
    """Look for 7-Zip everywhere it's usually installed (ignores the path set in Settings)."""
    found = _which("7z", "7za", "7zz", "7zr")
    if found:
        return found
    cands = []
    if os.name == "nt":
        for reg in _win_registry([(r"SOFTWARE\7-Zip", "Path64"), (r"SOFTWARE\7-Zip", "Path")]):
            cands.append(Path(reg) / "7z.exe")
        for base in _program_dirs():
            cands += [base / "7-Zip" / "7z.exe", base / "7-Zip-Zstandard" / "7z.exe", base / "NanaZip" / "7z.exe"]
        home = _home()
        cands += [home / "scoop" / "apps" / "7zip" / "current" / "7z.exe",
                  Path(os.environ.get("ChocolateyInstall", r"C:\ProgramData\chocolatey")) / "bin" / "7z.exe",
                  Path(os.environ.get("ChocolateyInstall", r"C:\ProgramData\chocolatey")) / "tools" / "7z.exe"]
    else:
        cands += [Path(p) / n for p in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/usr/lib/p7zip")
                  for n in ("7zz", "7z", "7za")]
    return _first_file(cands)


def auto_find_rar() -> Optional[str]:
    """Look for a RAR extractor: UnRAR / WinRAR's Rar, then The Unarchiver's unar (ignores Settings)."""
    found = _which("unrar", "UnRAR", "rar")
    if found:
        return found
    cands = []
    if os.name == "nt":
        for reg in _win_registry([(r"SOFTWARE\WinRAR", "exe64"), (r"SOFTWARE\WinRAR", "exe32"),
                                  (r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\WinRAR.exe", "Path")]):
            base = Path(reg).parent if reg.lower().endswith(".exe") else Path(reg)
            cands += [base / "UnRAR.exe", base / "Rar.exe"]
        for base in _program_dirs():
            cands += [base / "WinRAR" / "UnRAR.exe", base / "WinRAR" / "Rar.exe"]
        home = _home()
        cands += [home / "scoop" / "apps" / "winrar" / "current" / "UnRAR.exe",
                  home / "scoop" / "apps" / "unrar" / "current" / "UnRAR.exe"]
    else:
        cands += [Path(p) / n for p in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin")
                  for n in ("unrar", "rar", "unar")]
    return _first_file(cands) or _which("unar")


def find_7zip() -> Optional[str]:
    """7-Zip to use: the one set in Settings if it exists, otherwise auto-found."""
    if tools.sevenzip and Path(tools.sevenzip).is_file():
        return tools.sevenzip
    return auto_find_7zip()


def find_rar() -> Optional[str]:
    if tools.rar and Path(tools.rar).is_file():
        return tools.rar
    return auto_find_rar()


def find_bsdtar() -> Optional[str]:
    """libarchive's tar (bsdtar) reads .rar and .7z too - Windows 10+ ships one as tar.exe."""
    for name in ("bsdtar", "tar"):
        exe = shutil.which(name)
        if not exe:
            continue
        try:
            r = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=5,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            continue
        if "bsdtar" in (r.stdout + r.stderr) or "libarchive" in (r.stdout + r.stderr):
            return exe
    return None


def tool_report() -> dict:
    """What each archive type will be opened with (for Settings)."""
    seven, rar = find_7zip(), find_rar()
    try:
        import py7zr  # noqa: F401
        py7 = True
    except ImportError:
        py7 = False
    rar_order = _rar_order(seven, rar)
    return {"7zip": seven, "rar": rar, "py7zr": py7,
            "7z_with": "7-Zip" if seven else ("py7zr" if py7 else ""),
            "rar_with": rar_order[0][0] if rar_order else ""}


def _rar_order(seven: Optional[str], rar: Optional[str]) -> list[tuple[str, str]]:
    order = []
    if rar:
        order.append(("unar" if Path(rar).stem.lower() == "unar" else "UnRAR/WinRAR", rar))
    if seven:
        order.insert(0 if tools.rar_prefer in ("auto", "7zip") else len(order), ("7-Zip", seven))
    return order


def _check_member(dest: Path, name: str) -> None:
    root = os.path.realpath(dest)
    target = os.path.realpath(os.path.join(root, name))
    if os.path.commonpath([root, target]) != root:
        raise ContentError(f"Archive contains an unsafe path and was not extracted: {name}")


def _run(cmd: list, what: str) -> None:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, creationflags=flags)
    except OSError as e:
        raise ContentError(f"Couldn't run {what} ({cmd[0]}): {e}") from e
    if r.returncode not in (0, 1):  # 1 = warnings for 7-Zip and UnRAR
        tail = (r.stderr or r.stdout or "").strip().splitlines()[-3:]
        raise ContentError(f"{what} couldn't extract the archive:\n" + "\n".join(tail))


def _extract_with_7zip(src: Path, dest: Path, exe: Optional[str] = None) -> None:
    exe = exe or find_7zip()
    if not exe:
        raise ContentError(
            f"'{src.name}' is a .7z/.rar archive, which needs 7-Zip (or WinRAR/UnRAR for .rar).\n"
            "Install 7-Zip from https://www.7-zip.org, or set its path in Settings → Archives, and try again."
        )
    _run([exe, "x", "-y", "-bd", f"-o{dest}", str(src)], "7-Zip")


def _extract_with_rar(src: Path, dest: Path, exe: str) -> None:
    if Path(exe).stem.lower() == "unar":            # The Unarchiver (macOS / Linux)
        _run([exe, "-q", "-f", "-D", "-o", str(dest), str(src)], "unar")
    else:                                           # UnRAR.exe / Rar.exe / unrar: same switches
        _run([exe, "x", "-y", "-o+", "-idq", str(src), str(dest) + os.sep], "UnRAR")


def _check_tree(dest: Path) -> None:
    """External tools extract themselves: make sure nothing landed outside dest."""
    root = os.path.realpath(dest)
    for dirpath, dirnames, filenames in os.walk(dest):
        for n in dirnames + filenames:
            real = os.path.realpath(os.path.join(dirpath, n))
            if os.path.commonpath([root, real]) != root:
                raise ContentError(f"Archive contains an unsafe path and was not used: {n}")


def _extract_rar(src: Path, dest: Path) -> None:
    errors = []
    for name, exe in _rar_order(find_7zip(), find_rar()):
        try:
            if name == "7-Zip":
                _extract_with_7zip(src, dest, exe)
            else:
                _extract_with_rar(src, dest, exe)
            return
        except ContentError as e:   # e.g. old 7-Zip without RAR5 - try the next tool
            errors.append(f"{name}: {e}")
    try:
        import rarfile  # optional, needs unrar on PATH
    except ImportError:
        rarfile = None
    if rarfile is not None:
        try:
            with rarfile.RarFile(src) as z:
                for n in z.namelist():
                    _check_member(dest, n)
                z.extractall(dest)
            return
        except Exception as e:  # noqa: BLE001
            errors.append(f"rarfile: {e}")
    tar = find_bsdtar()
    if tar:
        try:
            _run([tar, "-xf", str(src), "-C", str(dest)], "tar")
            return
        except ContentError as e:
            errors.append(f"tar: {e}")
    if errors:
        raise ContentError(f"Couldn't extract '{src.name}':\n" + "\n".join(errors[-3:]))
    raise ContentError(f"'{src.name}' is a .rar archive, which needs 7-Zip or WinRAR/UnRAR.\n"
                       "Install one (https://www.7-zip.org or https://www.rarlab.com), or set its path in "
                       "Settings → Archives, and try again.")


def _strip_links(root: Path) -> None:
    for dirpath, dirnames, filenames in os.walk(root):
        for n in dirnames + filenames:
            p = Path(dirpath) / n
            if p.is_symlink():
                p.unlink()


def extract_archive(src: Path, dest: Path) -> None:
    """Extract zip/7z/rar into dest. Other files are copied as-is."""
    dest.mkdir(parents=True, exist_ok=True)
    kind = detect_archive(src)
    if kind is None:
        shutil.copy2(src, dest / src.name)
        return
    if kind == "zip":
        try:
            with zipfile.ZipFile(src) as z:
                for n in z.namelist():
                    _check_member(dest, n)
                z.extractall(dest)
        except zipfile.BadZipFile as e:
            raise ContentError(f"'{src.name}' is a damaged zip file") from e
    elif kind == "7z":
        try:
            import py7zr  # optional
        except ImportError:
            py7zr = None
        seven = find_7zip()
        if seven:
            _extract_with_7zip(src, dest, seven)
        elif py7zr is not None:
            with py7zr.SevenZipFile(src, "r") as z:
                for n in z.getnames():
                    _check_member(dest, n)
                z.extractall(dest)
        else:
            tar = find_bsdtar()
            if not tar:
                _extract_with_7zip(src, dest)   # raises the "install 7-Zip" message
            _run([tar, "-xf", str(src), "-C", str(dest)], "tar")
    elif kind == "rar":
        _extract_rar(src, dest)
    _strip_links(dest)
    if kind in ("7z", "rar"):
        _check_tree(dest)
