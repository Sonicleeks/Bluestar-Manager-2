"""CSS & Character Swapper backend (CrossWorlds): works together with an installed
Crossworld Skin & CSS Manager by NaruBag (https://github.com/NaruBag/CrossWorld-Skin-CSS-manager).

That tool moves skin mods between racer slots (Regular, AI Skin, AI Skin 1-3) and edits the character select
(CSS) order. This module does not copy its code. Instead it:

  * runs its engine, SkinCSSEngine.exe (a fork of retoc, MIT), through the engine's own command line
    (gui-inspect, gui-classify, gui-mod-icons, gui-port, gui-css-tables, gui-css-retarget). Each command
    prints "@@{json}" lines, which we read;
  * reads the racer roster, icons and base CSS container from the copy of the tool you installed (its
    css/index.html), and the True CSSE table hashes from its main.js. Nothing of theirs is bundled here;
  * builds the "Custom CSS" mod itself: it writes each racer's slot number into the container at the offsets
    the roster gives, then re-hashes the changed chunks (BLAKE3, bluestar/blake3.py) into the .utoc.

The mods it looks at are the ones in a Bluestar Manager 2 instance, not BlueStar's settings.json. Enabled
items count as "on", and the order of the list is the priority, top first.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional

from .. import blake3
from ..error import BluestarError

RELEASES_URL = "https://github.com/NaruBag/CrossWorld-Skin-CSS-manager/releases/latest"
ENGINE_NAMES = ("SkinCSSEngine.exe", "skincssengine", "SkinCSSEngine")
CSSE_RE = re.compile(r"true css", re.I)
SEPARATE_RE = re.compile(r"separate.*ai.*skin", re.I)
COMBO_RE = re.compile(r"csse icons", re.I)
STAMPS_RE = re.compile(r"stamps? foundation", re.I)
NOT_SKINS_RE = re.compile(r"true css|csse 9 column|^custom css$|css order|csse icons", re.I)
CUSTOM_CSS = "Custom CSS"
CSS_FILE = "zzz_CSS_Order_P"
EVA = ("Extnd35_Character35001", "Extnd35_Character35002")     # Rei & Asuka (can show as locked if moved)

RACER_NAMES = {"Eggpawn": "Egg Pawn", "DrEggman": "Dr. Eggman", "MetalSonic": "Metal Sonic",
               "SuperSonic": "Super Sonic", "SageBlack": "Black Sage"}


class CssError(BluestarError):
    pass


# --------------------------------------------------------------------------- #
# finding the tool
# --------------------------------------------------------------------------- #
@dataclass
class Install:
    root: Path                       # the folder with "Crossworld Skin & CSS Manager.exe" (or resources/)
    engine: Optional[Path]
    css_html: Optional[Path]
    main_js: Optional[Path]

    @property
    def ok(self) -> bool:
        return self.engine is not None

    def describe(self) -> str:
        bits = [f"engine: {'found' if self.engine else 'missing'}",
                f"CSS data: {'found' if self.css_html else 'missing'}"]
        return f"{self.root} ({', '.join(bits)})"


def _first(paths: Iterable[Path]) -> Optional[Path]:
    for p in paths:
        try:
            if p.is_file():
                return p
        except OSError:
            pass
    return None


def install_at(path: Path) -> Optional[Install]:
    """Read an install from its folder, its resources folder, its exe, or the engine exe itself."""
    p = Path(path)
    if p.is_file():
        p = p.parent
    roots = [p, p.parent, p.parent.parent]
    for root in roots:
        res = [root / "resources", root]
        engine = _first(r / "backend" / n for r in res for n in ENGINE_NAMES) or \
            _first(root / n for n in ENGINE_NAMES)
        css = _first([r / "app" / "css" / "index.html" for r in res] + [root / "css" / "index.html"])
        main = _first([r / "app" / "main.js" for r in res] + [root / "main.js"])
        if engine or css:
            return Install(root, engine, css, main)
    return None


def candidate_dirs(extra: Iterable[Path] = ()) -> list[Path]:
    home = Path.home()
    out = [Path(x) for x in extra if x]
    for base in (home / "Downloads", home / "Desktop", home / "Documents", home,
                 Path(os.environ.get("ProgramFiles", "C:/Program Files")),
                 Path(os.environ.get("LOCALAPPDATA", str(home))) / "Programs"):
        out.append(base)
    return out


def find_install(saved: str = "", hints: Iterable[Path] = ()) -> Optional[Install]:
    """The saved folder, else a look one or two levels into the usual places for the tool's folder."""
    if saved:
        got = install_at(Path(saved))
        if got:
            return got
    pat = re.compile(r"(skin.*css|css.*manager|crossworld.*skin)", re.I)
    for base in candidate_dirs(hints):
        try:
            if not base.is_dir():
                continue
            got = install_at(base)
            if got and got.engine:
                return got
            for d in base.iterdir():
                if d.is_dir() and pat.search(d.name):
                    got = install_at(d)
                    if got:
                        return got
                    for d2 in d.iterdir():
                        if d2.is_dir():
                            got = install_at(d2)
                            if got:
                                return got
        except OSError:
            continue
    return None


# --------------------------------------------------------------------------- #
# the engine
# --------------------------------------------------------------------------- #
def parse_messages(text: str) -> list[dict]:
    """The engine's "@@{json}" lines."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("@@"):
            try:
                out.append(json.loads(line[2:]))
            except ValueError:
                pass
    return out


class Engine:
    def __init__(self, exe: Path):
        self.exe = Path(exe)

    def command(self, args: list[str]) -> list[str]:
        cmd = [str(self.exe), *[str(a) for a in args]]
        if self.exe.suffix.lower() == ".py":           # a stand-in engine (tests, or a script wrapper)
            cmd.insert(0, sys.executable)
        if sys.platform != "win32" and self.exe.suffix.lower() == ".exe":
            wine = shutil.which("wine")
            if wine:
                cmd.insert(0, wine)
        return cmd

    def run(self, args: list[str], tables: Optional[str] = None, on_msg: Optional[Callable[[dict], None]] = None,
            timeout: int = 900) -> list[dict]:
        """Run one command; `tables` = the racer-table .utoc to use (AISP_TABLES), "" = none on, "-" = any."""
        env = dict(os.environ)
        env.pop("AISP_TABLES", None)
        if tables is not None:
            env["AISP_TABLES"] = tables
        flags = 0x08000000 if sys.platform == "win32" else 0            # CREATE_NO_WINDOW
        msgs: list[dict] = []
        other: list[str] = []             # anything else it printed (stderr too): the tail explains a crash
        try:
            with subprocess.Popen(self.command(args), cwd=str(self.exe.parent), env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                                  errors="replace", creationflags=flags) as proc:
                assert proc.stdout is not None
                for line in proc.stdout:
                    got = parse_messages(line)
                    if not got and line.strip():
                        other = (other + [line.strip()])[-3:]
                    for m in got:
                        msgs.append(m)
                        if on_msg:
                            on_msg(m)
                try:
                    proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    other.append("timed out")
                code = proc.returncode
        except OSError as e:
            return [{"type": "error", "msg": f"Couldn't start the engine ({self.exe.name}): {e}"}]
        if not any(m.get("type") in ("done", "inspect", "env", "error") for m in msgs):
            msgs.append({"type": "error", "msg": " ".join(other) or f"the engine exited ({code})"})
        return msgs


def first(msgs: list[dict], kind: str) -> Optional[dict]:
    return next((m for m in msgs if m.get("type") == kind), None)


def error_of(msgs: list[dict]) -> str:
    m = first(msgs, "error")
    return (m or {}).get("msg") or "Unknown error"


# --------------------------------------------------------------------------- #
# mods: from a Bluestar Manager 2 instance
# --------------------------------------------------------------------------- #
@dataclass
class ModInfo:
    item_id: str
    name: str                      # title in the instance
    folders: list[str]             # mod.ini folder names (what BlueStar would key it by)
    utocs: list[Path]              # .utoc files its current options load
    enabled: bool
    rank: int                      # 0 = top of the list = highest priority
    thumb: Optional[Path] = None
    slots: list[str] = field(default_factory=list)
    icon_url: str = ""             # its GameBanana picture, when it came from there

    def matches(self, rx: re.Pattern) -> bool:
        return bool(rx.search(self.name) or any(rx.search(f) for f in self.folders))

    @property
    def table_kind(self) -> Optional[str]:
        if self.matches(COMBO_RE):
            return "combo"
        if self.matches(SEPARATE_RE):
            return "separate"
        if self.matches(CSSE_RE):
            return "csse"
        return None


def instance_mods(state, instance_id: str) -> list[ModInfo]:
    """Every content item of the instance with the .utoc files its chosen options load."""
    from . import modini

    im = state.instances
    out = []
    for rank, item in enumerate(im.content(instance_id)):
        stored = state.store.get(item.stored_file_id)
        if not stored:
            continue
        utocs: list[Path] = []
        folders: list[str] = []
        thumb = None
        for name in stored.entries:
            root = stored.entry_path(name)
            ini = im.mod_ini(stored, name)
            if ini is not None:
                folders.append(name)
                thumb = thumb or ini.thumbnail()
                for rel in modini.enabled_files(ini, item.mod_config.get(name) or {}):
                    if rel.lower().endswith((".utoc", ".utoc.disabled")):
                        utocs.append(root / rel)
            elif root.is_file() and root.suffix.lower() == ".utoc":
                utocs.append(root)
            elif root.is_dir():
                folders.append(name)
                utocs += sorted(root.rglob("*.utoc"))
        out.append(ModInfo(item.id, item.title, folders, utocs, bool(item.enabled), rank, thumb,
                           icon_url=item.icon_url or ""))
    return out


def tables_for(mods: list[ModInfo]) -> tuple[str, str]:
    """(kind, racer-table .utoc) the game will use: the highest enabled of True CSSE / Separate AI Skins /
    the combined mod. ("", "") when none is on."""
    found = [m for m in mods if m.enabled and m.table_kind and m.utocs]
    found.sort(key=lambda m: m.rank)
    if not found:
        return "", ""
    return found[0].table_kind or "", str(found[0].utocs[0])


def table_extras(mods: list[ModInfo], except_id: str = "") -> list[str]:
    """--extra args: every enabled racer-table mod, highest priority first."""
    out = []
    for m in sorted((m for m in mods if m.enabled and m.table_kind in ("csse", "separate", "combo")
                     and m.item_id != except_id), key=lambda m: m.rank):
        for u in m.utocs:
            out += ["--extra", str(u)]
    return out


PORTRAITS = {"Mod's own select icon, else its picture": "auto", "Mod's own select icon only": "icon",
             "Mod's picture (preview)": "preview", "Game's default pictures": "game"}


def portrait_source(mode: str, has_icon: bool, has_preview: bool) -> str:
    """Which picture a racer's tile shows when an enabled mod replaces it: icon | preview | game."""
    if mode == "game":
        return "game"
    if mode == "icon":
        return "icon" if has_icon else "game"
    if mode == "preview":
        return "preview" if has_preview else ("icon" if has_icon else "game")
    return "icon" if has_icon else ("preview" if has_preview else "game")


def portrait_mods(mods: list[ModInfo]) -> list[ModInfo]:
    """Enabled mods that may change racers (everything but the racer-table and CSS mods), top first."""
    return sorted((m for m in mods if m.enabled and m.utocs and not NOT_SKINS_RE.search(m.name)
                   and not m.table_kind), key=lambda m: m.rank)


def skin_mods(mods: list[ModInfo]) -> list[ModInfo]:
    return [m for m in mods if m.utocs and not NOT_SKINS_RE.search(m.name) and not m.table_kind]


def slot_label(mesh: str) -> str:
    """'/…/Character/Skin02/AmySkin/Mesh/SK_…' -> 'Amy (AI Skin 2)'."""
    m = re.search(r"/Asset/Character/(?:(Skin)(\d*)/)?(\w+?)(?:Skin)?/Mesh/", mesh or "")
    if not m:
        return mesh or "?"
    name = RACER_NAMES.get(m.group(3)) or re.sub(r"([a-z])([A-Z])", r"\1 \2", m.group(3))
    slot = "Regular" if not m.group(1) else (f"AI Skin {int(m.group(2))}" if m.group(2) else "AI Skin")
    return f"{name} ({slot})"


def conflicts(mods: list[ModInfo]) -> dict[str, list[str]]:
    """slot label -> names of the enabled mods that replace it (two or more: only the top one shows)."""
    by: dict[str, list[str]] = {}
    for m in sorted((m for m in mods if m.enabled), key=lambda m: m.rank):
        for s in m.slots:
            by.setdefault(slot_label(s), []).append(m.name)
    return {k: v for k, v in by.items() if len(v) > 1}


# --------------------------------------------------------------------------- #
# CSS order data (from the installed tool)
# --------------------------------------------------------------------------- #
@dataclass
class CssData:
    roster: list[dict]
    offsets: dict[str, list[int]]
    chunks: list[dict]
    popup: dict[str, dict]
    icons: dict[str, str]
    ucas: bytes
    utoc: bytes
    pak: bytes
    hashes: list[str]

    @property
    def keys(self) -> list[str]:
        return [r["key"] for r in self.roster]

    def by_key(self) -> dict[str, dict]:
        return {r["key"]: r for r in self.roster}

    def default_hidden(self) -> list[str]:
        return [r["key"] for r in self.roster if re.search(r"RacerColor0[23]$", r["key"])]


_DATA_CACHE: dict = {}


def load_css_data(inst: Install) -> CssData:
    if not inst.css_html:
        raise CssError("The CSS order data wasn't found in your Crossworld Skin & CSS Manager folder "
                       "(resources/app/css/index.html).")
    key = (str(inst.css_html), inst.css_html.stat().st_mtime)
    if key in _DATA_CACHE:
        return _DATA_CACHE[key]
    text = inst.css_html.read_text(encoding="utf-8", errors="replace")
    i = text.find("const DATA = ")
    if i < 0:
        raise CssError("This version of Crossworld Skin & CSS Manager stores its CSS data differently. "
                       "Please let us know.")
    i += len("const DATA = ")
    j = text.find("\n", i)
    raw = text[i:j].strip().rstrip(";")
    try:
        d = json.loads(raw)
    except ValueError as e:
        raise CssError(f"Couldn't read the CSS data: {e}") from e
    hashes: list[str] = []
    if inst.main_js:
        js = inst.main_js.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"CSSE_TABLE_HASHES\s*=\s*\[(.*?)\]", js, re.S)
        if m:
            hashes = re.findall(r"'([0-9a-f]{64})'", m.group(1))
    data = CssData(roster=d["roster"], offsets=d["offsets"], chunks=d["chunks"], popup=d.get("popup") or {},
                   icons=d.get("icons") or {}, ucas=base64.b64decode(d["ucas"]), utoc=base64.b64decode(d["utoc"]),
                   pak=base64.b64decode(d["pak"]), hashes=hashes)
    _DATA_CACHE.clear()
    _DATA_CACHE[key] = data
    return data


def build_css(data: CssData, order: list[str], hidden: Iterable[str] = (), pin_eva: bool = False) -> dict[str, bytes]:
    """The Custom CSS container: every racer's slot number (1-based) written at its offsets, the pop-up
    flags set, and the changed chunks re-hashed into the .utoc."""
    keys = set(data.keys)
    order = [k for k in order if k in keys] + [k for k in data.keys if k not in order]
    if pin_eva:
        order = [k for k in order if k not in EVA] + [k for k in EVA if k in keys]
    hidden = set(hidden)
    ucas = bytearray(data.ucas)
    utoc = bytearray(data.utoc)
    for i, k in enumerate(order):
        for off in data.offsets.get(k, []):
            ucas[off:off + 4] = int(i + 1).to_bytes(4, "little", signed=True)
    for k, f in data.popup.items():
        if k in hidden:
            ucas[f["own"]] = 0
            ucas[f["grp"]] = f["parent"]
        else:
            ucas[f["own"]] = 1
            ucas[f["grp"]] = f["self"]
    for c in data.chunks:
        h = blake3.digest(bytes(ucas[c["start"]:c["start"] + c["len"]]))
        utoc[c["hashAt"]:c["hashAt"] + 20] = h[:20]
    return {"pak": data.pak, "ucas": bytes(ucas), "utoc": bytes(utoc)}


def mod_ini_text(order: list[str], labels: dict[str, str], hidden: Iterable[str], names: dict[str, str]) -> str:
    hidden = set(hidden)
    lines = ["[Main]", f'Name = "{CUSTOM_CSS}"', "Version = 1.0", 'Author = "Bluestar Manager 2"',
             'Description = "Your own character select order, made in Bluestar Manager 2 (CSS tab) with '
             'Crossworld Skin & CSS Manager data. Keep it at the top of the list."', "",
             "; Order used for this build (slot: character)"]
    for i, k in enumerate(order):
        lines.append(f"; {i + 1:>3}: {labels.get(k) or names.get(k, k)}{'  (in pop-up)' if k in hidden else ''}")
    return "\r\n".join(lines + [""])


def write_css_mod(folder: Path, files: dict[str, bytes], ini: str) -> Path:
    """Write the Custom CSS mod folder (…/Custom CSS/{mod.ini, zzz_CSS_Order_P.*})."""
    mod = Path(folder) / CUSTOM_CSS
    if mod.exists():
        shutil.rmtree(mod)
    mod.mkdir(parents=True)
    for ext, b in files.items():
        (mod / f"{CSS_FILE}.{ext}").write_bytes(b)
    (mod / "mod.ini").write_text(ini, encoding="utf-8")
    return mod


# --------------------------------------------------------------------------- #
# arrangements (the tool's "Quick arrangements", as plain list functions)
# --------------------------------------------------------------------------- #
def ai_after_character(order: list[str], by: dict[str, dict]) -> list[str]:
    mains = [k for k in order if by[k]["kind"] != "ai"]
    ai = [k for k in order if by[k]["kind"] == "ai"]
    out = []
    for m in mains:
        out.append(m)
        out += [a for a in ai if by[a].get("base") == m]
    return out + [a for a in ai if a not in out]


def ai_to_end(order: list[str], by: dict[str, dict]) -> list[str]:
    return [k for k in order if by[k]["kind"] != "ai"] + [k for k in order if by[k]["kind"] == "ai"]


def color3_to_end(order: list[str]) -> list[str]:
    c3 = [k for k in order if re.search(r"RacerColor03$", k)]
    return [k for k in order if k not in c3] + c3


def order_from_text(text: str, order: list[str], names: dict[str, str]) -> tuple[list[str], list[str]]:
    """One racer per line (key or name, anything after ';' ignored). Unlisted racers keep their order after
    the listed ones. Returns (new order, lines not recognised)."""
    by_name = {}
    for k in order:
        by_name[k.lower()] = k
        by_name[names.get(k, k).lower()] = k
    seen: list[str] = []
    bad = []
    for line in text.splitlines():
        t = line.split(";")[0].strip()
        if not t:
            continue
        k = by_name.get(t.lower())
        if k is None:
            bad.append(t)
        elif k not in seen:
            seen.append(k)
    return seen + [k for k in order if k not in seen], bad


def order_to_text(order: list[str], names: dict[str, str]) -> str:
    w = max((len(k) for k in order), default=0) + 2
    return "\n".join(f"{k.ljust(w)}; {names.get(k, k)}" for k in order)


def data_url_bytes(url: Optional[str]) -> Optional[bytes]:
    if not url or not url.startswith("data:"):
        return None
    try:
        return base64.b64decode(url.split(",", 1)[1])
    except (ValueError, IndexError):
        return None


def temp_dir(prefix: str) -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))
