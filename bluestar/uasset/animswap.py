"""Animation Swapper for Sonic Racing: CrossWorlds.

Automates the guide "How to edit characters Animation Blueprints to reuse animations": an Animation
Blueprint (ABP) is reused for another character by renaming it *inside the package* (the package name,
its `ABP_…_C` / `Default__ABP_…_C` class names and the `/Game/…` path in the name map), moving it into
the base game's `/Game/01_Union/…` folder, and pointing its Skeleton import at the skeleton the target
character uses. Animation names are never touched.

The three ABPs a character has, and how the guide names them:
    driver  ABP_<Char>_Driver        (Metal Sonic is the exception: ABP_MetalSonic / ABP_AiMet)
    menu    ABP_MenuDriver_<Char>    (Animation/Menu/)
    scene   ABP_<Char>_SceneDriver   (Animation/Scene/)

Presets (JSON) remember a target character, its skeleton and optionally the source files, so a swap
can be repeated or shared. A preset can also be made from an existing ABP .uasset, or by typing a name.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from .package import UAsset, UAssetError

PRESET_FORMAT = "crossworlds-animswap-preset"

# The AI skin names from the guide ("If planning to use Separate Ai").
AI_ROSTER = [
    ("AiSon", "Ai Sonic"), ("AiTai", "Ai Tails"), ("AiKnu", "Ai Knuckles"), ("AiAmy", "Ai Amy"),
    ("AiBig", "Ai Big"), ("AiCre", "Ai Cream"), ("AiSil", "Ai Silver"), ("AiBla", "Ai Blaze"),
    ("AiSha", "Ai Shadow"), ("AiRou", "Ai Rouge"), ("AiOme", "Ai Omega"), ("AiVec", "Ai Vector"),
    ("AiEsp", "Ai Espio"), ("AiCha", "Ai Charmy"), ("AiZav", "Ai Zavok"), ("AiZaz", "Ai Zazz"),
    ("AiEgg", "Ai Eggman"), ("AiMet", "Ai Metal Sonic"), ("AiSag", "Ai Sage"), ("AiEgp", "Ai Eggpawn"),
    ("AiJet", "Ai Jet"), ("AiWav", "Ai Wave"), ("AiSto", "Ai Storm"),
]
ROSTER_NAMES = dict(AI_ROSTER)

# Metal Sonic's driver ABP has no "_Driver" suffix (his Menu and Scene ABPs are normal).
BARE_DRIVER = {"AiMet", "MetalSonic"}

SKELETONS = {
    "Normal_Skeleton (most characters)": "/Game/01_Union/Asset/Character/Common/Skeleton/Normal_Skeleton",
    "Large_Skeleton (large characters)": "/Game/01_Union/Asset/Character/Common/Skeleton/Large_Skeleton",
    "SK_Eggpawn_Skeleton (Eggpawn)": "/Game/01_Union/Asset/Character/Eggpawn/Mesh/SK_Eggpawn_Skeleton",
}

KINDS = ("driver", "menu", "scene")
KIND_LABEL = {"driver": "Driver", "menu": "Menu driver", "scene": "Scene driver"}
KIND_FOLDER = {"driver": "", "menu": "Menu", "scene": "Scene"}
BASE_FOLDER = "01_Union"
ANIM_DIR = "Blueprint/Character/Animation"


class SwapError(Exception):
    pass


# --------------------------------------------------------------------------- #
# naming
# --------------------------------------------------------------------------- #
def detect_kind(asset_name: str) -> tuple[str, str]:
    """('driver'|'menu'|'scene', character token) from an ABP name."""
    n = asset_name
    for suffix in (".uasset", ".uexp"):
        if n.lower().endswith(suffix):
            n = n[: -len(suffix)]
    m = re.fullmatch(r"ABP_MenuDriver_(.+)", n)
    if m:
        return "menu", m.group(1)
    m = re.fullmatch(r"ABP_(.+)_SceneDriver", n)
    if m:
        return "scene", m.group(1)
    m = re.fullmatch(r"ABP_(.+)_Driver", n)
    if m:
        return "driver", m.group(1)
    m = re.fullmatch(r"ABP_(.+)", n)
    if m and not m.group(1).startswith(("MenuDriver", "T_")):
        return "driver", m.group(1)  # Metal Sonic style
    raise SwapError(f"'{asset_name}' doesn't look like a character ABP "
                    "(ABP_<Char>_Driver, ABP_MenuDriver_<Char> or ABP_<Char>_SceneDriver)")


def asset_name_for(kind: str, token: str) -> str:
    if kind == "menu":
        return f"ABP_MenuDriver_{token}"
    if kind == "scene":
        return f"ABP_{token}_SceneDriver"
    return f"ABP_{token}" if token in BARE_DRIVER else f"ABP_{token}_Driver"


def default_package_path(kind: str, token: str, base_folder: str = BASE_FOLDER) -> str:
    sub = KIND_FOLDER[kind]
    return f"/Game/{base_folder}/{ANIM_DIR}/" + (f"{sub}/" if sub else "") + asset_name_for(kind, token)


def valid_token(token: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_]*", token or ""))


# --------------------------------------------------------------------------- #
# inspecting an ABP
# --------------------------------------------------------------------------- #
@dataclass
class AbpInfo:
    path: str
    asset_name: str
    kind: str
    token: str
    package_path: str
    skeleton: str = ""              # /Game/... path of the skeleton it uses
    base_folder: str = ""           # 01_Union / 02_Union ...
    engines: list = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"{KIND_LABEL[self.kind]} · {self.token}"


def _skeleton_imports(a: UAsset) -> list[tuple[int, Optional[int]]]:
    """(skeleton import, its package import) pairs."""
    out = []
    for i in a.find_import_by_class("Skeleton"):
        outer = a.imports[i].outer_index
        out.append((i, -outer - 1 if outer < 0 else None))
    return out


def skeleton_path(a: UAsset) -> str:
    for i, pkg in _skeleton_imports(a):
        if pkg is not None:
            return a.name_of(a.imports[pkg].object_name)
        return a.name_of(a.imports[i].object_name)
    for n in a.names:  # fall back to anything that looks like a skeleton path
        if n.startswith("/Game/") and n.lower().endswith("skeleton"):
            return n
    return ""


def inspect(path) -> AbpInfo:
    a = UAsset.load(path)
    return info_from_asset(a, str(path))


def info_from_asset(a: UAsset, path: str = "") -> AbpInfo:
    name = a.asset_name or Path(path).stem
    kind, token = detect_kind(name)
    pkg = a.folder_name or ""
    parts = pkg.split("/")
    base = parts[2] if len(parts) > 3 and parts[1] == "Game" else ""
    return AbpInfo(path=path, asset_name=name, kind=kind, token=token, package_path=pkg,
                   skeleton=skeleton_path(a), base_folder=base, engines=list(a.layout.engines))


# --------------------------------------------------------------------------- #
# the swap
# --------------------------------------------------------------------------- #
@dataclass
class Change:
    where: str
    old: str
    new: str


def _replace_asset_name(text: str, old: str, new: str) -> str:
    # whole ABP name only: followed by end, "_C", "." / ":" / "/" - so animation names are never touched
    return re.sub(r"(?<![A-Za-z0-9])" + re.escape(old) + r"(?=$|_C$|_C[^A-Za-z0-9]|[./:])", new, text)


MODEL_PREFIXES = ("SK_", "SKM_", "SKEL_", "PA_", "PHYS_", "MI_", "M_")


def is_model_name(text: str) -> bool:
    """Name-map entries that belong to the character's model: its mesh, skeleton, physics asset and materials
    (anything in a /Mesh/ or /Model/ folder, SK_… / SKM_… / PA_… assets, or a …_Skeleton)."""
    if not text:
        return False
    low = text.lower()
    if text.startswith("/") and ("/mesh/" in low or "/model/" in low or "/models/" in low):
        return True
    leaf = text.rsplit("/", 1)[-1].split(".")[0]
    return leaf.upper().startswith(MODEL_PREFIXES) or leaf.lower().endswith("_skeleton")


def model_refs(a: UAsset) -> list[str]:
    """The character-model paths a package references (e.g. …/Mesh/SK_Extnd35_Character35002_Skeleton)."""
    return [n for n in a.names if n.startswith("/Game/") and is_model_name(n)]


def _kept_model(a: UAsset, skeleton: Optional[str]) -> list[Change]:
    changes = [Change("Character model (kept)", ref, ref) for ref in model_refs(a)]
    if skeleton:
        changes.append(Change("Skeleton (not changed - Keep character model is on)", skeleton_path(a) or "?",
                              skeleton_path(a) or "?"))
    return changes


def _rebase(path: str, base_folder: str) -> str:
    parts = path.split("/")
    if base_folder and len(parts) > 3 and parts[1] == "Game" and parts[2] != base_folder:
        parts[2] = base_folder
    return "/".join(parts)


def swap(a: UAsset, target: Optional[str], skeleton: Optional[str] = None, base_folder: Optional[str] = BASE_FOLDER,
         anim_map: Optional[dict] = None, keep_model: bool = False) -> list[Change]:
    """Rename the ABP in `a` to the target character (in memory). Returns what changed.
    target=None keeps the ABP's own character (useful to only re-point animations or the skeleton).
    keep_model=True leaves every reference to the character's model (mesh, skeleton, physics asset,
    materials) exactly as it was, so the character keeps its own model .uasset."""
    info = info_from_asset(a)
    if target is None:
        target = info.token
    if not valid_token(target):
        raise SwapError(f"'{target}' isn't a usable character name (letters, numbers and _ only)")
    old_name = info.asset_name
    new_name = asset_name_for(info.kind, target)
    changes: list[Change] = []

    # package path + class names in the name map
    for i, text in enumerate(a.names):
        if keep_model and is_model_name(text):
            continue
        new = _replace_asset_name(text, old_name, new_name)
        if base_folder and new.startswith("/Game/") and new.rsplit("/", 1)[-1].split(".")[0] == new_name:
            new = _rebase(new, base_folder)
        if new != text:
            a.set_name(i, new)
            changes.append(Change(f"Name Map [{i}]", text, new))
    if a.folder_name:
        pkg = _replace_asset_name(a.folder_name, old_name, new_name)
        if base_folder:
            pkg = _rebase(pkg, base_folder)
        if pkg != a.folder_name:
            changes.append(Change("PackageName", a.folder_name, pkg))
            a.folder_name = pkg

    if keep_model:
        changes += _kept_model(a, skeleton)
    elif skeleton:
        changes += set_skeleton(a, skeleton)
    if anim_map:
        changes += rename_anim_refs(a, anim_map)
    return changes


def set_skeleton(a: UAsset, skeleton: str) -> list[Change]:
    """Point the package's Skeleton import (and its package import) at another skeleton."""
    skeleton = skeleton.strip().split(".")[0]
    if not skeleton.startswith("/Game/"):
        raise SwapError("The skeleton must be a /Game/… path, e.g. "
                        "/Game/01_Union/Asset/Character/Common/Skeleton/Normal_Skeleton")
    short = skeleton.rsplit("/", 1)[-1]
    pairs = _skeleton_imports(a)
    if not pairs:
        raise SwapError(f"{a.asset_name} has no Skeleton import to change")
    changes = []
    for imp_i, pkg_i in pairs:
        imp = a.imports[imp_i]
        old_short = a.name_of(imp.object_name)
        if old_short != short:
            changes.append(Change(f"Import [{-(imp_i + 1)}] ObjectName", old_short, short))
            _retarget_name(a, imp, "object_name", short)
        if pkg_i is not None:
            pimp = a.imports[pkg_i]
            old_path = a.name_of(pimp.object_name)
            if old_path != skeleton:
                changes.append(Change(f"Import [{-(pkg_i + 1)}] ObjectName", old_path, skeleton))
                _retarget_name(a, pimp, "object_name", skeleton)
    return changes


# --------------------------------------------------------------------------- #
# animation names (AnimSequence files and the ABP's references to them)
# --------------------------------------------------------------------------- #
ANIM_CLASSES = {"AnimSequence", "AnimMontage", "AnimComposite", "BlendSpace", "BlendSpace1D", "AimOffsetBlendSpace",
                "AimOffsetBlendSpace1D", "PoseAsset", "AnimStreamable"}


@dataclass
class AnimRef:
    path: str          # /Game/.../AS_chr_X_select_left
    name: str          # AS_chr_X_select_left
    kind: str = "AnimSequence"

    @property
    def folder(self) -> str:
        return self.path.rsplit("/", 1)[0] if "/" in self.path else ""


def anim_refs(a: UAsset) -> list[AnimRef]:
    """Animations an ABP (or any package) imports."""
    out, seen = [], set()
    for i, imp in enumerate(a.imports):
        cls = a.name_of(imp.class_name)
        if cls not in ANIM_CLASSES or imp.outer_index >= 0:
            continue
        pkg = a.imports[-imp.outer_index - 1]
        path = a.name_of(pkg.object_name)
        if path not in seen:
            seen.add(path)
            out.append(AnimRef(path, a.name_of(imp.object_name), cls))
    return out


def anim_ref_of_file(a: UAsset) -> AnimRef:
    """The animation an AS_*.uasset itself is."""
    cls = a.resolve(a.exports[0].class_index) if a.exports else "AnimSequence"
    return AnimRef(a.folder_name or a.asset_name, a.asset_name, cls)


def _norm_target(old: AnimRef, new: str) -> tuple[str, str]:
    """New (path, name) from what the user typed: a full /Game path, or just a name (folder kept)."""
    new = new.strip().split(".")[0]
    if not new:
        raise SwapError(f"No new name for {old.name}")
    if new.startswith("/"):
        if not new.startswith("/Game/"):
            raise SwapError(f"'{new}' must start with /Game/")
        return new, new.rsplit("/", 1)[-1]
    if "/" in new:
        raise SwapError(f"'{new}': give a name, or a full /Game/… path")
    if not valid_token(new):
        raise SwapError(f"'{new}' isn't a usable asset name (letters, numbers and _ only)")
    return (f"{old.folder}/{new}" if old.folder else new), new


def lookup(mapping: dict, ref: AnimRef):
    """A mapping can be keyed by full path or by short name."""
    return mapping.get(ref.path) or mapping.get(ref.name)


def rename_anim_refs(a: UAsset, mapping: dict) -> list[Change]:
    """Re-point an ABP's animation imports: {old path or name: new path or name}."""
    changes = []
    for i, imp in enumerate(a.imports):
        if a.name_of(imp.class_name) not in ANIM_CLASSES or imp.outer_index >= 0:
            continue
        pkg = a.imports[-imp.outer_index - 1]
        ref = AnimRef(a.name_of(pkg.object_name), a.name_of(imp.object_name))
        new = lookup(mapping, ref)
        if not new:
            continue
        path, name = _norm_target(ref, new)
        if path != ref.path:
            changes.append(Change(f"Import [{imp.outer_index}] ObjectName", ref.path, path))
            _retarget_name(a, pkg, "object_name", path)
        if name != ref.name:
            changes.append(Change(f"Import [{-(i + 1)}] ObjectName", ref.name, name))
            _retarget_name(a, imp, "object_name", name)
    return changes


def rename_animation(a: UAsset, new: str, skeleton: Optional[str] = None, keep_model: bool = False) -> list[Change]:
    """Rename an animation file itself (package path + asset name), optionally re-targeting its skeleton.
    keep_model=True keeps its skeleton / mesh references (the character model) untouched."""
    old = anim_ref_of_file(a)
    path, name = _norm_target(old, new)
    changes = []
    for i, text in enumerate(a.names):
        if keep_model and text != old.path and is_model_name(text):
            continue
        nt = path if text == old.path else _replace_asset_name(text, old.name, name)
        if nt != text:
            a.set_name(i, nt)
            changes.append(Change(f"Name Map [{i}]", text, nt))
    if a.folder_name != path:
        changes.append(Change("PackageName", a.folder_name or "", path))
        a.folder_name = path
    if keep_model:
        changes += _kept_model(a, skeleton)
    elif skeleton:
        changes += set_skeleton(a, skeleton)
    return changes


def common_part(names: list[str]) -> str:
    """The shared character part of animation names, e.g. 'chr_Extnd35_character35002' (for the rename rule)."""
    if not names:
        return ""
    stems = [n[3:] if n.startswith("AS_") else n for n in names]
    pre = stems[0]
    for s in stems[1:]:
        while pre and not s.startswith(pre):
            pre = pre[:-1]
    if len(names) == 1:  # single name: guess everything up to the last two words
        parts = stems[0].split("_")
        pre = "_".join(parts[:-2]) + "_" if len(parts) > 3 else ""
    return pre.rstrip("_")


@dataclass
class AnimFileResult:
    source: str
    written: Optional[Path]
    changes: list
    error: str = ""
    warning: str = ""


def build_animations(jobs: Iterable[tuple], out_root, skeleton: Optional[str] = None,
                     project: str = "UNION", keep_model: bool = False) -> list[AnimFileResult]:
    """jobs: (file, new name or /Game path). Writes renamed copies (with their .uexp) under out_root."""
    results = []
    for src, new in jobs:
        try:
            a = UAsset.load(src)
            ch = rename_animation(a, new, skeleton, keep_model)
            dest = output_path(Path(out_root), a.folder_name, project)
            a.save(dest)
            warn = ""
            if a.missing_uexp:
                warn = (f"{Path(src).with_suffix('.uexp').name} wasn't next to the file - copy it next to "
                        f"{dest.name} as {dest.with_suffix('.uexp').name}")
            results.append(AnimFileResult(str(src), dest, ch, warning=warn))
        except (UAssetError, SwapError, OSError) as e:
            results.append(AnimFileResult(str(src), None, [], str(e)))
    return results


def find_anims(folders: Iterable, limit: int = 5000) -> list[Path]:
    out, seen = [], set()
    for folder in folders:
        folder = Path(folder)
        if folder.is_dir():
            for p in folder.rglob("*.uasset"):
                if p.name.upper().startswith(("AS_", "AM_", "BS_", "A_")) and str(p).lower() not in seen:
                    seen.add(str(p).lower())
                    out.append(p)
                    if len(out) >= limit:
                        break
    return sorted(out, key=lambda p: p.name.lower())


def _retarget_name(a: UAsset, entry, attr: str, text: str) -> None:
    """Point an import at `text`: rename its name entry in place unless that text already exists."""
    fn = getattr(entry, attr)
    existing = next((i for i, n in enumerate(a.names) if n == text), None)
    if existing is not None:
        setattr(entry, attr, type(fn)(existing, 0))
    elif fn.number == 0:
        a.set_name(fn.index, text)
    else:
        setattr(entry, attr, type(fn)(a.add_name(text), 0))


def output_path(out_root: Path, package_path: str, project: str = "UNION") -> Path:
    if package_path.startswith("/Game/"):
        rel = package_path[len("/Game/"):]
        return Path(out_root) / project / "Content" / (rel + ".uasset")
    return Path(out_root) / (package_path.rsplit("/", 1)[-1] + ".uasset")


@dataclass
class SwapResult:
    source: str
    target: str
    written: Optional[Path]
    changes: list[Change]
    error: str = ""


def build(sources: Iterable, targets: Iterable[Optional[str]], out_root, skeleton: Optional[str] = None,
          base_folder: Optional[str] = BASE_FOLDER, project: str = "UNION",
          anim_map: Optional[dict] = None, keep_model: bool = False) -> list[SwapResult]:
    """Write a renamed copy of every source ABP for every target. Sources are never modified."""
    results = []
    for src in sources:
        for target in targets:
            try:
                a = UAsset.load(src)
                ch = swap(a, target, skeleton, base_folder, anim_map, keep_model)
                dest = output_path(Path(out_root), a.folder_name or asset_name_for(*detect_kind(a.asset_name)),
                                   project)
                a.save(dest)
                results.append(SwapResult(str(src), target or "same character", dest, ch))
            except (UAssetError, SwapError, OSError) as e:
                results.append(SwapResult(str(src), target or "same character", None, [], str(e)))
    return results


# --------------------------------------------------------------------------- #
# finding ABPs on disk
# --------------------------------------------------------------------------- #
def find_abps(folders: Iterable, limit: int = 2000) -> list[Path]:
    """ABP_*.uasset files under the given folders (character ABPs only)."""
    out: list[Path] = []
    seen = set()
    for folder in folders:
        folder = Path(folder)
        if not folder.is_dir():
            continue
        for p in folder.rglob("ABP_*.uasset"):
            key = str(p).lower()
            if key in seen:
                continue
            seen.add(key)
            try:
                detect_kind(p.stem)
            except SwapError:
                continue
            out.append(p)
            if len(out) >= limit:
                return out
    return sorted(out, key=lambda p: p.name.lower())


# --------------------------------------------------------------------------- #
# presets
# --------------------------------------------------------------------------- #
@dataclass
class Preset:
    name: str
    target: str
    skeleton: str = ""
    base_folder: str = BASE_FOLDER
    sources: dict = field(default_factory=dict)   # kind -> path of the ABP to reuse (optional)
    animations: list = field(default_factory=list)  # [{"from": old path/name, "to": new name/path, "file": opt.}]
    keep_model: bool = False                      # leave the character model's mesh / skeleton references alone
    notes: str = ""
    path: str = ""                                # where it was loaded from (not saved)

    def to_json(self) -> dict:
        d = asdict(self)
        d.pop("path", None)
        return {"format": PRESET_FORMAT, "version": 1, **d}

    @classmethod
    def from_json(cls, obj: dict, path: str = "") -> "Preset":
        if obj.get("format") != PRESET_FORMAT:
            raise SwapError("Not an Animation Swapper preset")
        target = str(obj.get("target", "")).strip()
        if not valid_token(target):
            raise SwapError(f"Preset has an invalid target '{target}'")
        sources = {k: str(v) for k, v in (obj.get("sources") or {}).items() if k in KINDS and v}
        anims = []
        for row in obj.get("animations") or []:
            if isinstance(row, dict) and row.get("from") and row.get("to"):
                anims.append({"from": str(row["from"]), "to": str(row["to"]),
                              **({"file": str(row["file"])} if row.get("file") else {})})
        return cls(name=str(obj.get("name") or target), target=target, skeleton=str(obj.get("skeleton") or ""),
                   base_folder=str(obj.get("base_folder") if obj.get("base_folder") is not None else BASE_FOLDER),
                   sources=sources, animations=anims, keep_model=bool(obj.get("keep_model", False)),
                   notes=str(obj.get("notes") or ""), path=path)

    def save(self, path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_json(), indent=2), encoding="utf-8")
        self.path = str(path)
        return path


def load_preset(path) -> Preset:
    path = Path(path)
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SwapError(f"Couldn't read {path.name}: {e}") from e
    return Preset.from_json(obj, str(path))


def preset_from_uasset(path) -> Preset:
    """A preset whose target, skeleton and folder are read from an existing ABP (e.g. the character
    whose slot you want to fill)."""
    info = inspect(path)
    return Preset(name=ROSTER_NAMES.get(info.token, info.token), target=info.token, skeleton=info.skeleton,
                  base_folder=info.base_folder or BASE_FOLDER, sources={}, notes=f"Made from {Path(path).name}")


def preset_from_name(text: str, skeleton: str = "") -> Preset:
    """A preset from a typed name: a roster code (AiEgp), a display name (Ai Eggpawn) or any token."""
    t = (text or "").strip()
    by_display = {v.lower(): k for k, v in AI_ROSTER}
    token = by_display.get(t.lower(), t.replace(" ", ""))
    if not valid_token(token):
        raise SwapError(f"'{text}' isn't a usable character name")
    return Preset(name=ROSTER_NAMES.get(token, t), target=token, skeleton=skeleton)


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", text).strip("_") or "preset"


def list_presets(folders: Iterable) -> tuple[list[Preset], list[str]]:
    presets, problems, seen = [], [], set()
    for folder in folders:
        folder = Path(folder)
        if not folder.is_dir():
            continue
        for p in sorted(folder.glob("*.json")):
            if str(p).lower() in seen:
                continue
            seen.add(str(p).lower())
            try:
                presets.append(load_preset(p))
            except SwapError as e:
                if "Not an Animation Swapper preset" not in str(e):
                    problems.append(f"{p.name}: {e}")
    return presets, problems
