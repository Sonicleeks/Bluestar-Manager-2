"""mod.ini, read the way Blue Star Manager reads it.

    ; comment            (also # comments; only whole-line comments)
    [Main]
    Name = My Mod        (values are trimmed, surrounding quotes removed)
    Author = …
    Version = …
    Description = …
    Type = LogicMod      (optional: install into Paks/LogicMods instead of ~mods)

    [GameBanana]         (optional: ItemId, ItemType, GBVersion)

    [Config:Character]   (one section per option group)
    Type = SelectOne     (SelectOne = radio buttons, SelectMultiple = check boxes; anything else = SelectOne)
    Description = Choose your character style:
    Options = Vanilla, Classic, Modern

    [Files]              (base path relative to the mod folder = Group.Option)
    Models/Classic = Character.Classic
    Text/ClassicName.json = Character.Classic

A [Files] entry covers every file in that folder whose name is the base name or starts with "base." -
so "Models/Classic" switches Classic.pak, Classic.ucas and Classic.utoc together, and "Text/X.json"
switches X.json. .ini/.txt/.md files are never switched. A listed file is on only when its Group.Option is
selected. Files not listed in [Files] are always on. A mod with no [Config:…] groups has all files on.

When nothing has been chosen yet, every group starts on its first option (Blue Star does this for both
group types). Saved choices are stored per mod as {group: "Option"} or {group: "A,B"} (SelectMultiple),
the same comma-joined form Blue Star keeps in its profiles.

desc.ini (older format): each option is a folder with a desc.ini ([Description] Name=…); the folder's parent
is the group ("Configuration" for top-level folders). It is converted to a mod.ini like Blue Star does.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

SELECT_ONE = "SelectOne"
SELECT_MULTIPLE = "SelectMultiple"
NEVER_SWITCHED = {".ini", ".txt", ".md"}
THUMB_NAMES = ("Thumb.png", "Thumb.jpg", "Thumb.jpeg", "thumb.png", "thumb.jpg")


def parse_ini(text: str) -> dict[str, dict[str, str]]:
    """Blue Star's INI rules: [Section] lines, key = value, whole-line ; or # comments, quotes trimmed.
    Keys before any section are ignored; a repeated section adds to the earlier one."""
    data: dict[str, dict[str, str]] = {}
    section = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(";") or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            data.setdefault(section, {})
        elif section and "=" in line:
            key, value = line.split("=", 1)
            data[section][key.strip()] = value.strip().strip('"')
    return data


def read_text(path: Path) -> str:
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


@dataclass
class ConfigGroup:
    name: str
    type: str = SELECT_ONE
    description: str = ""
    options: list[str] = field(default_factory=list)

    @property
    def multiple(self) -> bool:
        return self.type == SELECT_MULTIPLE


@dataclass
class ModIni:
    name: str = ""
    author: str = "Unknown"
    version: str = "-1"
    description: str = "No description provided."
    logic_mod: bool = False
    groups: list[ConfigGroup] = field(default_factory=list)
    files: dict[str, str] = field(default_factory=dict)   # base path -> "Group.Option"
    gamebanana: dict[str, str] = field(default_factory=dict)
    root: Optional[Path] = None
    has_ini: bool = True

    # ---- choices ------------------------------------------------------- #
    def group(self, name: str) -> Optional[ConfigGroup]:
        return next((g for g in self.groups if g.name == name), None)

    def defaults(self) -> dict[str, str]:
        """Blue Star picks each group's first option when a configurable mod has nothing saved."""
        return {g.name: g.options[0] for g in self.groups if g.options}

    def normalize(self, saved: Optional[dict]) -> dict[str, str]:
        """Saved choices with defaults filled in. Values are "Option" or "A,B" for SelectMultiple."""
        out = self.defaults()
        for g in self.groups:
            if saved and g.name in saved:
                v = saved[g.name]
                if isinstance(v, (list, tuple)):
                    v = ",".join(str(x) for x in v)
                out[g.name] = str(v)
        return out

    def selected_ids(self, saved: Optional[dict]) -> set[str]:
        """{"Group.Option", …} for the current choices (SelectMultiple values are split on commas)."""
        ids = set()
        for gname, value in self.normalize(saved).items():
            for opt in value.split(","):
                opt = opt.strip()
                if opt:
                    ids.add(f"{gname}.{opt}")
        return ids

    def summary(self, saved: Optional[dict]) -> str:
        sel = self.normalize(saved)
        return ", ".join(f"{g.name}: {sel.get(g.name) or 'none'}" for g in self.groups)

    # ---- files --------------------------------------------------------- #
    def _mapping_matches(self, rel: str) -> list[str]:
        """The [Files] pointers that cover the file at `rel` (relative to the mod folder, '/' separators)."""
        rel = rel.replace("\\", "/")
        folder, _, fname = rel.rpartition("/")
        out = []
        for base, pointer in self.files.items():
            b = base.replace("\\", "/").strip().lstrip("./")
            bfolder, _, bname = b.rpartition("/")
            if bfolder.lower() != folder.lower():
                continue
            low, bl = fname.lower(), bname.lower()
            if low == bl or low.startswith(bl + "."):
                out.append(pointer)
        return out

    def file_enabled(self, rel: str, saved: Optional[dict]) -> bool:
        """Whether a file of this mod is switched on for the given choices (Blue Star's rules)."""
        if Path(rel).suffix.lower() in NEVER_SWITCHED:
            return True
        if not self.files or not self.groups:
            return True   # non-configurable: everything on
        pointers = self._mapping_matches(rel)
        if not pointers:
            return True   # not listed in [Files]: always on
        ids = {p.lower() for p in self.selected_ids(saved)}
        return any(p.strip().lower() in ids for p in pointers)

    def thumbnail(self) -> Optional[Path]:
        if not self.root:
            return None
        for n in THUMB_NAMES:
            p = self.root / n
            if p.is_file():
                return p
        return None

    # ---- writing ------------------------------------------------------- #
    def to_ini(self) -> str:
        """Write back as a mod.ini Blue Star reads."""
        def q(v: str) -> str:
            return f'"{v}"' if any(c in v for c in " ;=") else v

        lines = ["[Main]", f"Name = {q(self.name)}", f"Author = {q(self.author)}", f"Version = {q(self.version)}",
                 f"Description = {q(self.description)}"]
        if self.logic_mod:
            lines.append("Type = LogicMod")
        lines.append("")
        if self.gamebanana:
            lines.append("[GameBanana]")
            lines += [f"{k} = {q(v)}" for k, v in self.gamebanana.items()]
            lines.append("")
        for g in self.groups:
            lines += [f"[Config:{g.name}]", f"Type = {g.type}", f"Description = {q(g.description)}",
                      f"Options = {q(','.join(g.options))}", ""]
        if self.files:
            lines.append("[Files]")
            lines += [f"{k} = {q(v)}" for k, v in self.files.items()]
            lines.append("")
        return "\n".join(lines)


def from_text(text: str, root: Optional[Path] = None, folder_name: str = "") -> ModIni:
    data = parse_ini(text)
    main = data.get("Main")
    mi = ModIni(root=root)
    if main is None:
        # Blue Star skips a mod whose mod.ini has no [Main]; here it still shows up, named after its folder.
        mi.name = folder_name or (root.name if root else "Mod")
        mi.has_ini = False
    else:
        mi.name = main.get("Name", folder_name or (root.name if root else "Mod"))
        mi.author = main.get("Author", "Unknown")
        mi.version = main.get("Version", "-1")
        mi.description = main.get("Description", "No description provided.")
        mi.logic_mod = main.get("Type", "").lower() == "logicmod"
    mi.gamebanana = dict(data.get("GameBanana", {}))
    for section, values in data.items():
        if section.lower().startswith("config:"):
            gname = section.split(":")[-1].strip()
            t = values.get("Type", SELECT_ONE)
            t = {"selectone": SELECT_ONE, "selectmultiple": SELECT_MULTIPLE}.get(t.lower(), SELECT_ONE)
            opts = [o.strip() for o in values.get("Options", "").split(",")]
            mi.groups.append(ConfigGroup(gname, t, values.get("Description", f"Select an option for {gname}:"),
                                         [o for o in opts if o]))
    files = next((v for k, v in data.items() if k.lower() == "files"), None)
    if files:
        mi.files = dict(files)
    return mi


def find_mod_root(folder: Path) -> Optional[Path]:
    """The folder that holds the mod.ini (Blue Star prefers a nested one over the folder itself)."""
    folder = Path(folder)
    inis = sorted((p for p in folder.rglob("*") if p.is_file() and p.name.lower() == "mod.ini"
                   and "__MACOSX" not in p.parts), key=lambda p: len(p.parts))
    if not inis:
        return None
    nested = [p for p in inis if p.parent != folder]
    return (nested or inis)[0].parent


def load(root: Path) -> Optional[ModIni]:
    """Read root/mod.ini (converting a legacy desc.ini layout first if there's no mod.ini)."""
    root = Path(root)
    ini = next((p for p in root.iterdir() if p.is_file() and p.name.lower() == "mod.ini"), None) \
        if root.is_dir() else None
    if ini is None:
        text = convert_desc_ini(root)
        if text is not None:
            return from_text(text, root, root.name)
        if root.is_dir() and any(p.is_file() and p.name.lower() == "mod.json" for p in root.iterdir()):
            # no mod.ini, but a text-change mod.json: a plain mod whose text still gets merged (as in Blue Star)
            return ModIni(name=root.name, root=root, has_ini=False)
        return None
    return from_text(read_text(ini), root, root.name)


def convert_desc_ini(mod_dir: Path) -> Optional[str]:
    """Build mod.ini text from the older desc.ini-per-option-folder layout (None if there are no desc.ini)."""
    mod_dir = Path(mod_dir)
    if not mod_dir.is_dir():
        return None
    descs = sorted(p for p in mod_dir.rglob("*") if p.is_file() and p.name.lower() == "desc.ini")
    if not descs:
        return None
    mi = ModIni(name=mod_dir.name, author="Unknown", version="1.0",
                description="Auto-generated from legacy configuration.", root=mod_dir)
    groups: dict[str, ConfigGroup] = {}
    for d in descs:
        opt_dir = d.parent
        rel = opt_dir.relative_to(mod_dir)
        if not rel.parts:
            continue
        gname = " ".join(rel.parts[:-1]) if len(rel.parts) > 1 else "Configuration"
        gname = gname.replace("[", "(").replace("]", ")")
        name = parse_ini(read_text(d)).get("Description", {}).get("Name", "") or opt_dir.name
        name = name.replace(",", "")
        g = groups.setdefault(gname, ConfigGroup(gname, SELECT_ONE, f"Select {gname}:"))
        unique, i = name, 2
        while unique in g.options:
            unique = f"{name} {i}"
            i += 1
        g.options.append(unique)
        for f in sorted(opt_dir.iterdir()):
            if f.is_file() and f.name.lower() != "desc.ini":
                mi.files[f.relative_to(mod_dir).as_posix()] = f"{gname}.{unique}"
    mi.groups = list(groups.values())
    return mi.to_ini()


def mod_files(root: Path) -> Iterable[Path]:
    for p in sorted(Path(root).rglob("*")):
        if p.is_file():
            yield p


def enabled_files(mi: ModIni, saved: Optional[dict]) -> list[str]:
    """Relative paths ('/' separators) of the mod's files that are on for these choices."""
    out = []
    for p in mod_files(mi.root):
        rel = p.relative_to(mi.root).as_posix()
        if rel.lower().endswith(".disabled"):
            # a Blue Star folder copied mid-way: "X.pak.disabled" stands for X.pak
            base = rel[: -len(".disabled")]
            if mi.file_enabled(base, saved):
                out.append(rel)
            continue
        if mi.file_enabled(rel, saved):
            out.append(rel)
    return out


def dumps_config(sel: dict) -> str:
    return json.dumps(sel, ensure_ascii=False, sort_keys=True)


def loads_config(text: Optional[str]) -> dict:
    if not text:
        return {}
    try:
        v = json.loads(text)
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9 _.()-]+", "_", text).strip(" ._") or "Mod"
