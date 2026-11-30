"""Instances and their content (port of app-lib state/instances + api/instance).

Modrinth gives every Minecraft instance its own folder. CrossWorlds only has
one mods folder, so here an instance is a named set of mods and exactly one
instance is *applied* (deployed into the mods folder) at a time. Pressing Play
applies the instance and launches the game - the same flow as Modrinth's Play.
"""
from __future__ import annotations

import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional

from ..cw import modini, text
from .. import event, games, launcher
from ..api import gamebanana as gb
from ..error import ContentError, GameRunningError, InputError, BluestarError
from ..install.extract import safe_entry
from .cache import CacheBehaviour
from .content_store import StoredFile, _candidate, has_local_changes, link_tree, remove_path

if TYPE_CHECKING:
    from . import State

# ContentSourceKind
GAMEBANANA = "gamebanana"
LOCAL = "local"
ADOPTED = "adopted"

PACK_FORMAT = "bluestar-pack"

ProgressFn = Callable[[int, int], None]
StepFn = Callable[[int, int, str], None]


@dataclass
class Instance:
    id: str
    name: str
    icon_path: Optional[str]
    created: int
    modified: int
    last_played: Optional[int]
    groups: list[str]
    content_count: int = 0
    enabled_count: int = 0
    update_count: int = 0
    applied: bool = False


@dataclass
class ContentItem:
    id: str
    instance_id: str
    stored_file_id: str
    source_kind: str
    project_model: Optional[str]
    project_id: Optional[int]
    version_id: Optional[int]
    title: str
    owner: str
    category: str
    icon_url: str
    url: str
    version_name: str
    date_published: int
    enabled: bool
    frozen: bool
    modified_locally: bool
    has_update: bool
    update_version_id: Optional[int]
    added_at: int
    modified_at: int
    deployed_names: list[str] = field(default_factory=list)
    mod_config: dict = field(default_factory=dict)   # {entry name: {group: "Option" / "A,B"}} for mod.ini mods
    priority: int = 0                                # higher = loaded with more priority (wins conflicts)

    @property
    def project_key(self) -> Optional[str]:
        if self.source_kind == GAMEBANANA and self.project_id:
            return f"{self.project_model or 'Mod'}:{self.project_id}"
        return None

    @property
    def updatable(self) -> bool:
        return self.project_key is not None and not self.frozen


def sanitize_instance_name(name: str) -> str:
    name = " ".join((name or "").split())
    return name[:64] or "New instance"


class InstanceManager:
    def __init__(self, state: "State"):
        self.state = state
        self.db = state.db

    # ================================================================== #
    # queries
    # ================================================================== #
    @property
    def applied_id(self) -> str:
        aid = self.state.settings.applied_instance_id
        if aid and not self.db.one("SELECT 1 FROM instances WHERE id = ?", (aid,)):
            return ""
        return aid

    def _row_to_instance(self, r) -> Instance:
        return Instance(
            id=r["id"], name=r["name"], icon_path=r["icon_path"], created=r["created"], modified=r["modified"],
            last_played=r["last_played"], groups=json.loads(r["groups_json"] or "[]"),
            content_count=r["content_count"] or 0, enabled_count=r["enabled_count"] or 0,
            update_count=r["update_count"] or 0, applied=r["id"] == self.applied_id,
        )

    _INSTANCE_SQL = """
        SELECT i.*, COUNT(c.id) AS content_count,
               COALESCE(SUM(c.enabled), 0) AS enabled_count,
               COALESCE(SUM(CASE WHEN c.has_update = 1 AND c.frozen = 0 THEN 1 ELSE 0 END), 0) AS update_count
        FROM instances i LEFT JOIN content_entries c ON c.instance_id = i.id
    """

    def list(self) -> list[Instance]:
        rows = self.db.all(self._INSTANCE_SQL + " GROUP BY i.id ORDER BY COALESCE(i.last_played, i.modified) DESC")
        return [self._row_to_instance(r) for r in rows]

    def get(self, instance_id: str) -> Instance:
        r = self.db.one(self._INSTANCE_SQL + " WHERE i.id = ? GROUP BY i.id", (instance_id,))
        if not r:
            raise InputError("That instance doesn't exist any more.")
        return self._row_to_instance(r)

    def groups(self) -> list[str]:
        names: set[str] = set()
        for inst in self.list():
            names.update(inst.groups)
        return sorted(names, key=str.lower)

    def _row_to_item(self, r, deployed: Optional[dict] = None) -> ContentItem:
        return ContentItem(
            id=r["id"], instance_id=r["instance_id"], stored_file_id=r["stored_file_id"],
            source_kind=r["source_kind"], project_model=r["project_model"], project_id=r["project_id"],
            version_id=r["version_id"], title=r["title"], owner=r["owner"], category=r["category"],
            icon_url=r["icon_url"], url=r["url"], version_name=r["version_name"],
            date_published=r["date_published"], enabled=bool(r["enabled"]), frozen=bool(r["frozen"]),
            modified_locally=bool(r["modified_locally"]), has_update=bool(r["has_update"]),
            update_version_id=r["update_version_id"], added_at=r["added_at"], modified_at=r["modified_at"],
            deployed_names=(deployed or {}).get(r["id"], []),
            mod_config=modini.loads_config(r["mod_config"] if "mod_config" in r.keys() else ""),
            priority=r["priority"] if "priority" in r.keys() else 0,
        )

    def _deployed_map(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for d in self.db.all("SELECT content_entry_id, deployed_name FROM deployments ORDER BY deployed_name"):
            out.setdefault(d["content_entry_id"], []).append(d["deployed_name"])
        return out

    def content(self, instance_id: str) -> list[ContentItem]:
        deployed = self._deployed_map()
        rows = self.db.all("SELECT * FROM content_entries WHERE instance_id = ? "
                           "ORDER BY priority DESC, title COLLATE NOCASE", (instance_id,))
        return [self._row_to_item(r, deployed) for r in rows]

    def all_content(self) -> list[ContentItem]:
        deployed = self._deployed_map()
        return [self._row_to_item(r, deployed) for r in self.db.all("SELECT * FROM content_entries")]

    def entry(self, entry_id: str) -> ContentItem:
        r = self.db.one("SELECT * FROM content_entries WHERE id = ?", (entry_id,))
        if not r:
            raise InputError("That content item doesn't exist any more.")
        return self._row_to_item(r, self._deployed_map())

    def installed_project_keys(self, instance_id: str) -> set[str]:
        return {i.project_key for i in self.content(instance_id) if i.project_key}

    # ================================================================== #
    # lifecycle (create_instance / edit_instance / remove_instance)
    # ================================================================== #
    def create(self, name: str, groups: Optional[list[str]] = None) -> Instance:
        now = int(time.time())
        iid = f"local:{uuid.uuid4()}"
        self.db.execute(
            "INSERT INTO instances(id, name, icon_path, created, modified, last_played, groups_json) "
            "VALUES(?, ?, NULL, ?, ?, NULL, ?)",
            (iid, sanitize_instance_name(name), now, now, json.dumps(sorted(set(groups or [])))),
        )
        event.emit(event.INSTANCE_CREATED, instance_id=iid)
        return self.get(iid)

    def edit(self, instance_id: str, name: Optional[str] = None, groups: Optional[list[str]] = None,
             icon_path: Optional[str] = ...) -> Instance:  # type: ignore[assignment]
        inst = self.get(instance_id)
        new_name = sanitize_instance_name(name) if name is not None else inst.name
        new_groups = sorted({g.strip() for g in groups if g.strip()}) if groups is not None else inst.groups
        new_icon = inst.icon_path if icon_path is ... else icon_path
        self.db.execute("UPDATE instances SET name = ?, groups_json = ?, icon_path = ?, modified = ? WHERE id = ?",
                        (new_name, json.dumps(new_groups), new_icon, int(time.time()), instance_id))
        event.emit(event.INSTANCE_EDITED, instance_id=instance_id)
        return self.get(instance_id)

    def duplicate(self, instance_id: str, name: Optional[str] = None) -> Instance:
        src = self.get(instance_id)
        new = self.create(name or f"{src.name} (copy)", src.groups)
        now = int(time.time())
        with self.db.transaction() as tx:
            for r in tx.execute("SELECT * FROM content_entries WHERE instance_id = ?", (instance_id,)).fetchall():
                row = dict(r)
                row.update(id=f"content:{uuid.uuid4()}", instance_id=new.id, added_at=now, modified_at=now)
                cols = ", ".join(row)
                tx.execute(f"INSERT INTO content_entries({cols}) VALUES({', '.join('?' * len(row))})",
                           tuple(row.values()))
        event.emit(event.INSTANCE_EDITED, instance_id=new.id)
        return self.get(new.id)

    def remove(self, instance_id: str, force: bool = False) -> None:
        with self.state.lock:
            self.get(instance_id)
            if instance_id == self.applied_id:
                self._guard_game(force)
                for item in self.content(instance_id):
                    if item.deployed_names:
                        self._undeploy(item.id, capture_changes=False)
                self.state.settings.applied_instance_id = ""
            if self.state.settings.install_target_id == instance_id:
                self.state.settings.install_target_id = ""
            self.state.save_settings()
            self.db.execute("DELETE FROM instances WHERE id = ?", (instance_id,))
        event.emit(event.INSTANCE_REMOVED, instance_id=instance_id)

    # ================================================================== #
    # deployment
    # ================================================================== #
    def _guard_game(self, force: bool = False) -> None:
        if not force and launcher.is_game_running():
            g = games.active()
            raise GameRunningError(f"{g.short} is running. Close the game before changing what's in {g.mods_label}.")

    def _deploy(self, item: ContentItem) -> None:
        if self.db.one("SELECT 1 FROM deployments WHERE content_entry_id = ?", (item.id,)):
            return
        stored = self.state.store.get(item.stored_file_id)
        if not stored:
            raise ContentError(f"'{item.title}' is missing from the content store. Reinstall it.")
        custom = self.state.mods_dir()
        custom.mkdir(parents=True, exist_ok=True)
        taken = {p.name.lower() for p in custom.iterdir()}

        prefix = self.load_prefix(item)
        groups: dict[str, list[str]] = {}
        for name in list(stored.entries):
            ini = self.mod_ini(stored, name)
            if ini is not None:  # a Blue Star style mod folder: deploy only the chosen options' files
                self._deploy_modini(item, stored, name, ini, prefix)
                continue
            is_file = stored.entry_path(name).is_file()
            key = games.active().group_key(name) if is_file else "dir:" + name.lower()
            groups.setdefault(key, []).append(name)

        placed: list[str] = []
        try:
            for names in groups.values():
                n = 1
                while True:
                    cands = [prefix + _candidate(nm, n, stored.entry_path(nm).is_file()) for nm in names]
                    if not any(c.lower() in taken for c in cands):
                        break
                    n += 1
                for entry_name, deployed_name in zip(names, cands):
                    kind = link_tree(stored.entry_path(entry_name), custom / deployed_name)
                    taken.add(deployed_name.lower())
                    placed.append(deployed_name)
                    self.db.execute(
                        "INSERT INTO deployments(deployed_name, content_entry_id, stored_file_id, entry_name, "
                        "storage_kind, deployed_at) VALUES(?, ?, ?, ?, ?, ?)",
                        (deployed_name, item.id, stored.id, entry_name, kind, int(time.time())),
                    )
        except Exception:
            for deployed_name in placed:
                remove_path(custom / deployed_name)
                self.db.execute("DELETE FROM deployments WHERE deployed_name = ?", (deployed_name,))
            raise

    # ---- load order (priority) --------------------------------------------- #
    def load_prefix(self, item: ContentItem, items: Optional[list] = None) -> str:
        """'001-'… so the game loads mods in priority order ('' when that setting is off)."""
        if not self.state.settings.load_order_prefix:
            return ""
        items = items if items is not None else self.content(item.instance_id)
        ids = [i.id for i in items]
        if item.id not in ids:
            return ""
        rank = ids.index(item.id)               # 0 = top = highest priority
        num = len(ids) - rank if games.active().later_wins else rank + 1
        return f"{num:03d}-"

    def _prefix_ok(self, item: ContentItem, items: list) -> bool:
        want = self.load_prefix(item, items)
        for name in item.deployed_names:
            base = name[len(self.LOGIC):] if name.startswith(self.LOGIC) else name
            has = base[:4] if len(base) > 4 and base[:3].isdigit() and base[3] == "-" else ""
            if has != want:
                return False
        return True

    def _fix_prefixes(self, instance_id: str) -> None:
        """Adding or removing a mod shifts everyone's place: rename the deployed ones that moved."""
        if not self.state.settings.load_order_prefix:
            return
        items = self.content(instance_id)
        for item in items:
            if item.enabled and item.deployed_names and not self._prefix_ok(item, items):
                self._undeploy(item.id)
                self._deploy(self.entry(item.id))

    def set_order(self, instance_id: str, ordered_ids: list[str]) -> list[str]:
        """Top of the list = highest priority. Re-deploys (renames) if this instance is in the mods folder."""
        with self.state.lock:
            current = [i.id for i in self.content(instance_id)]
            order = [i for i in ordered_ids if i in current] + [i for i in current if i not in ordered_ids]
            n = len(order)
            for rank, eid in enumerate(order):
                self.db.execute("UPDATE content_entries SET priority = ? WHERE id = ?", (n - rank, eid))
        problems = self.apply(instance_id) if instance_id == self.applied_id else []
        event.emit(event.CONTENT_CHANGED, instance_id=instance_id)
        return problems

    def move(self, entry_ids: list[str], where) -> list[str]:
        """Move entries up (-1) / down (+1) one place, or to 'top' / 'bottom'."""
        if not entry_ids:
            return []
        instance_id = self.entry(entry_ids[0]).instance_id
        order = [i.id for i in self.content(instance_id)]
        moving = [e for e in order if e in entry_ids]
        rest = [e for e in order if e not in entry_ids]
        if where == "top":
            new = moving + rest
        elif where == "bottom":
            new = rest + moving
        else:
            new = list(order)
            seq = moving if where < 0 else list(reversed(moving))
            for eid in seq:
                i = new.index(eid)
                j = i + (-1 if where < 0 else 1)
                if 0 <= j < len(new) and new[j] not in entry_ids:
                    new[i], new[j] = new[j], new[i]
        if new == order:
            return []
        return self.set_order(instance_id, new)

    # ---- mod.ini (Blue Star) mods ----------------------------------------- #
    LOGIC = "LogicMods|"

    def _deployed_path(self, deployed_name: str) -> Path:
        if deployed_name.startswith(self.LOGIC):
            return self.state.mods_dir().parent / "LogicMods" / safe_entry(deployed_name[len(self.LOGIC):])
        return self.state.mods_dir() / safe_entry(deployed_name)

    @staticmethod
    def mod_ini(stored, entry_name: str) -> Optional[modini.ModIni]:
        p = stored.entry_path(entry_name)
        if not p.is_dir():
            return None
        return modini.load(p)

    def mod_inis(self, item: ContentItem) -> list[tuple[str, modini.ModIni]]:
        """(entry name, mod.ini) for every Blue Star style folder in this content item."""
        stored = self.state.store.get(item.stored_file_id)
        if not stored:
            return []
        out = []
        for name in stored.entries:
            ini = self.mod_ini(stored, name)
            if ini is not None:
                out.append((name, ini))
        return out

    def _deploy_modini(self, item: ContentItem, stored, entry_name: str, ini: modini.ModIni,
                       prefix: str = "") -> None:
        saved = item.mod_config.get(entry_name) or {}
        logic = ini.logic_mod
        base = (self.state.mods_dir().parent / "LogicMods") if logic else self.state.mods_dir()
        base.mkdir(parents=True, exist_ok=True)
        taken = {p.name.lower() for p in base.iterdir()}
        n, name = 1, prefix + entry_name
        while name.lower() in taken:
            n += 1
            name = f"{prefix}{entry_name}_{n}"
        dest = base / safe_entry(name)
        src = stored.entry_path(entry_name)
        try:
            dest.mkdir(parents=True)
            for rel in modini.enabled_files(ini, saved):
                target = rel[: -len(".disabled")] if rel.lower().endswith(".disabled") else rel
                link_tree(src / rel, dest / target)
        except Exception:
            remove_path(dest)
            raise
        self.db.execute(
            "INSERT INTO deployments(deployed_name, content_entry_id, stored_file_id, entry_name, "
            "storage_kind, deployed_at) VALUES(?, ?, ?, ?, ?, ?)",
            ((self.LOGIC if logic else "") + name, item.id, stored.id, entry_name, "modini", int(time.time())),
        )

    def set_mod_config(self, entry_id: str, entry_name: str, selection: dict) -> ContentItem:
        """Save a mod.ini mod's chosen options and, if it's in the mods folder now, re-deploy it."""
        with self.state.lock:
            item = self.entry(entry_id)
            cfg = dict(item.mod_config)
            cfg[entry_name] = {str(k): (",".join(v) if isinstance(v, (list, tuple)) else str(v))
                               for k, v in selection.items()}
            self.db.execute("UPDATE content_entries SET mod_config = ?, modified_at = ? WHERE id = ?",
                            (modini.dumps_config(cfg), int(time.time()), entry_id))
            if item.deployed_names:
                self._guard_game()
                self._undeploy(entry_id, capture_changes=False)
                self._deploy(self.entry(entry_id))
                if self.applied_id == item.instance_id:
                    self._text_refresh(item.instance_id)
        event.emit(event.CONTENT_CHANGED, instance_id=item.instance_id)
        return self.entry(entry_id)

    # ---- text (.json -> !LocresMod_P.pak) -------------------------------- #
    last_text_problems: list = []
    last_text_result = None

    def _text_refresh(self, instance_id: str) -> None:
        if games.active().ue_project:
            self.last_text_problems = self.rebuild_text(instance_id)

    def text_base(self) -> Optional[Path]:
        s = self.state.settings
        if s.text_base_dir:
            return Path(s.text_base_dir)
        for d in text.blue_star_dirs():
            if text.available_languages(d):
                return d
        return None

    def text_files(self, item: ContentItem) -> list[Path]:
        """The enabled text-change .json files of one content item (mod.ini / mod.json folders)."""
        stored = self.state.store.get(item.stored_file_id)
        out = []
        for name, ini in self.mod_inis(item):
            for rel in modini.enabled_files(ini, item.mod_config.get(name) or {}):
                low = rel.lower()
                if low.endswith(".json") or low.endswith(".json.disabled"):
                    out.append(stored.entry_path(name) / rel)
        return out

    def rebuild_text(self, instance_id: str, items: Optional[list] = None) -> list[str]:
        """Merge the enabled mods' text changes into the text pak in the mods folder. Returns problems."""
        if not games.active().ue_project:
            return []
        items = items if items is not None else self.content(instance_id)
        mods = [self.text_files(i) for i in items if i.enabled]
        mods = [m for m in mods if m]
        changes = text.merge(mods) if (mods and self.state.settings.text_merge) else {}
        try:
            mods_dir = self.state.mods_dir()
        except BluestarError:
            return []
        if not changes:
            text.install(mods_dir, None)
            self.last_text_result = None
            return []
        out = self.state.dirs.settings_dir / "text" / text.PAK_NAME
        repak = Path(self.state.settings.repak_path) if self.state.settings.repak_path else None
        try:
            res = text.build(changes, self.text_base(), out, repak)
        except text.TextError as e:
            return self._text_filter([f"Text changes: {e}"])
        text.install(mods_dir, res.pak)
        self.last_text_result = res
        problems = []
        if res.no_base:
            problems.append(f"Text changes for {', '.join(res.no_base)} weren't applied: the game's base text "
                            "wasn't found. Set it in Settings → Text changes.")
        if res.missing:
            problems.append(f"Text changes: {len(res.missing)} change(s) name keys that aren't in the game's text, "
                            "e.g. " + " / ".join(res.missing[0]))
        return self._text_filter(problems)

    def _text_filter(self, problems: list[str]) -> list[str]:
        """Settings -> Warnings -> Text change warnings = Ignore drops them entirely (the pak is still built
        from whatever could be applied)."""
        return [] if self.state.settings.text_warnings == "ignore" else problems

    def _undeploy(self, entry_id: str, capture_changes: bool = True) -> bool:
        """Remove an entry from the mods folder. Edited files are kept as an instance-local fork."""
        rows = self.db.all("SELECT * FROM deployments WHERE content_entry_id = ?", (entry_id,))
        if not rows:
            return False
        custom = self.state.mods_dir()
        item_row = self.db.one("SELECT stored_file_id FROM content_entries WHERE id = ?", (entry_id,))
        stored = self.state.store.get(item_row["stored_file_id"]) if item_row else None
        changed: dict[str, Path] = {}
        if capture_changes and stored:
            for r in rows:
                if r["storage_kind"] == "modini":
                    continue  # only chosen files are deployed there; nothing to compare
                deployed = custom / safe_entry(r["deployed_name"])
                if r["entry_name"] in stored.entries and has_local_changes(stored.entry_path(r["entry_name"]), deployed):
                    changed[r["entry_name"]] = deployed
        if changed and stored:
            fork = self.state.store.fork(stored, changed)
            self.db.execute("UPDATE content_entries SET stored_file_id = ?, modified_locally = 1, modified_at = ? "
                            "WHERE id = ?", (fork.id, int(time.time()), entry_id))
        for r in rows:
            remove_path(self._deployed_path(r["deployed_name"]))
        self.db.execute("DELETE FROM deployments WHERE content_entry_id = ?", (entry_id,))
        return bool(changed)

    def apply(self, instance_id: str, force: bool = False) -> list[str]:
        """Make the mods folder match this instance. Returns non-fatal problems."""
        with self.state.lock:
            self.get(instance_id)
            self._guard_game(force)
            self.state.mods_dir()  # raises early if the game folder isn't set
            # forget deployments whose files the user deleted by hand; a pak set missing one of its files
            # (.pak / .ucas / .utoc) is taken out whole so it gets deployed again complete
            broken = {r["content_entry_id"] for r in self.db.all("SELECT deployed_name, content_entry_id FROM deployments")
                      if not self._deployed_path(r["deployed_name"]).exists()}
            for entry_id in broken:
                for r in self.db.all("SELECT deployed_name FROM deployments WHERE content_entry_id = ?", (entry_id,)):
                    remove_path(self._deployed_path(r["deployed_name"]))
                self.db.execute("DELETE FROM deployments WHERE content_entry_id = ?", (entry_id,))
            items = self.content(instance_id)
            wanted = {i.id for i in items if i.enabled}
            current = {r["content_entry_id"] for r in self.db.all("SELECT DISTINCT content_entry_id FROM deployments")}
            for entry_id in current - wanted:
                self._undeploy(entry_id)
            for item in items:  # load order changed (or prefixes turned on/off): rename by re-deploying
                if item.enabled and item.deployed_names and not self._prefix_ok(item, items):
                    self._undeploy(item.id)
            items = self.content(instance_id)
            problems = []
            for item in items:
                if item.enabled:
                    try:
                        self._deploy(item)
                    except (BluestarError, OSError) as e:
                        problems.append(f"{item.title}: {e}")
            problems += self.rebuild_text(instance_id, items)
            self.state.settings.applied_instance_id = instance_id
            self.state.save_settings()
        event.emit(event.INSTANCE_APPLIED, instance_id=instance_id)
        return problems

    def unapply(self, force: bool = False) -> None:
        """Remove every managed mod from the mods folder (play vanilla)."""
        with self.state.lock:
            self._guard_game(force)
            for r in self.db.all("SELECT DISTINCT content_entry_id FROM deployments"):
                self._undeploy(r["content_entry_id"])
            if games.active().ue_project:
                text.install(self.state.mods_dir(), None)
            self.state.settings.applied_instance_id = ""
            self.state.save_settings()
        event.emit(event.INSTANCE_APPLIED, instance_id="")

    def play(self, instance_id: str) -> list[str]:
        if launcher.is_game_running():
            raise GameRunningError(f"{games.active().short} is already running.")
        problems = self.apply(instance_id, force=True)
        launcher.launch_game(self.state.settings.launch_args)
        self.db.execute("UPDATE instances SET last_played = ? WHERE id = ?", (int(time.time()), instance_id))
        event.emit(event.INSTANCE_EDITED, instance_id=instance_id)
        return problems

    # ================================================================== #
    # content (add_project / toggle_disable_project / remove_project)
    # ================================================================== #
    def install_gamebanana(self, instance_id: str, details: gb.ModDetails, file: gb.FileInfo,
                           progress: Optional[ProgressFn] = None, keep_siblings: bool = False) -> ContentItem:
        """Install one file. keep_siblings=True keeps other files of the same mod
        (e.g. one voice pack per class) instead of replacing them."""
        self.get(instance_id)
        stored, _reused = self.state.store.acquire_gamebanana(details, file, progress)
        return self._add_gamebanana(instance_id, details, file, stored, keep_siblings)

    def _siblings(self, instance_id: str, model: str, project_id: int) -> list:
        return self.db.all(
            "SELECT id, version_id, version_name FROM content_entries WHERE instance_id = ? AND source_kind = ? "
            "AND project_model = ? AND project_id = ?", (instance_id, GAMEBANANA, model, project_id))

    def _add_gamebanana(self, instance_id: str, details: gb.ModDetails, file: gb.FileInfo,
                        stored: StoredFile, keep_siblings: bool = False) -> ContentItem:
        siblings = self._siblings(instance_id, details.model, details.id)
        key = gb.file_key(file.filename)
        same_file = [r for r in siblings if r["version_id"] == file.id or gb.file_key(r["version_name"]) == key]
        if keep_siblings or len(siblings) > 1:
            existing_id = same_file[0]["id"] if same_file else None
            multi = len(siblings) + (0 if existing_id else 1) > 1
        else:
            existing_id = siblings[0]["id"] if siblings else None
            multi = False
        upd = self._pick_update(details, file.id, file.filename, file.date_added, multi)
        meta = dict(
            source_kind=GAMEBANANA, project_model=details.model, project_id=details.id, version_id=file.id,
            title=details.name, owner=details.submitter, category=details.category, icon_url=details.thumbnail,
            url=details.url, version_name=file.filename, date_published=file.date_added,
            has_update=int(upd is not None), update_version_id=upd.id if upd else None,
        )
        return self._add_or_replace(instance_id, stored, meta, existing_id)

    @staticmethod
    def _pick_update(details: gb.ModDetails, version_id: Optional[int], filename: str, date: int,
                     multi: bool) -> Optional[gb.FileInfo]:
        """The file that would update this entry, if any.

        Normal mods follow the newest file. When an instance holds several files of
        one mod, each entry only follows newer versions of *its own* file.
        """
        if multi:
            key = gb.file_key(filename)
            newer = [f for f in details.files if gb.file_key(f.filename) == key and f.id != version_id
                     and f.date_added > (date or 0)]
            return max(newer, key=lambda f: (f.date_added, f.id)) if newer else None
        latest = details.latest_file
        if latest and latest.id != version_id and latest.date_added > (date or 0):
            return latest
        return None

    def resolve_many(self, refs: list[tuple[str, int]], on_step: Optional[StepFn] = None,
                     behaviour: CacheBehaviour = CacheBehaviour.DEFAULT
                     ) -> tuple[list[gb.ModDetails], list[str]]:
        """Fetch details for several mods in parallel (keeps the order given)."""
        out: dict[int, gb.ModDetails] = {}
        errors: list[str] = []
        workers = max(1, self.state.settings.max_concurrent_downloads)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(self.state.cache.details, mid, model, behaviour): (n, model, mid)
                       for n, (model, mid) in enumerate(refs)}
            for done, fut in enumerate(as_completed(futures), 1):
                n, model, mid = futures[fut]
                try:
                    out[n] = fut.result()
                    if on_step:
                        on_step(done, len(refs), f"Looked up {out[n].name}")
                except BluestarError as e:
                    errors.append(f"{model} {mid}: {e}")
        return [out[n] for n in sorted(out)], errors

    def install_many(self, instance_id: str, requests: list[tuple[gb.ModDetails, gb.FileInfo]],
                     on_step: Optional[StepFn] = None, progress: Optional[ProgressFn] = None
                     ) -> tuple[list[ContentItem], list[str]]:
        """Install several mods/files at once: parallel downloads, then installed one by one.

        Selecting more than one file of the same mod (e.g. several racer voice packs)
        installs all of them side by side.
        """
        self.get(instance_id)
        per_project: dict[str, int] = {}
        seen: set[int] = set()
        unique = []
        for d, f in requests:
            if f.id in seen:
                continue
            seen.add(f.id)
            unique.append((d, f))
            per_project[f"{d.model}:{d.id}"] = per_project.get(f"{d.model}:{d.id}", 0) + 1
        errors: list[str] = []
        downloaded: list[tuple[gb.ModDetails, gb.FileInfo, StoredFile]] = []
        workers = max(1, self.state.settings.max_concurrent_downloads)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(self.state.store.acquire_gamebanana, d, f): (d, f) for d, f in unique}
            for n, fut in enumerate(as_completed(futures), 1):
                d, f = futures[fut]
                try:
                    downloaded.append((d, f, fut.result()[0]))
                    if on_step:
                        on_step(n, len(unique), f"Downloaded {d.name}")
                except BluestarError as e:
                    errors.append(f"{d.name} ({f.filename}): {e}")
        order = {f.id: i for i, (_d, f) in enumerate(unique)}
        downloaded.sort(key=lambda t: order[t[1].id])
        items: list[ContentItem] = []
        for n, (d, f, stored) in enumerate(downloaded, 1):
            if on_step:
                on_step(n, len(downloaded), f"Installing {d.name}")
            try:
                keep = per_project[f"{d.model}:{d.id}"] > 1
                items.append(self._add_gamebanana(instance_id, d, f, stored, keep_siblings=keep))
            except (BluestarError, OSError) as e:
                errors.append(f"{d.name}: {e}")
        return items, errors

    def install_local_files(self, instance_id: str, files: list[Path], name: str) -> ContentItem:
        """Add mod files found on disk (a .pak set, an archive...) to an instance."""
        self.get(instance_id)
        files = [Path(f) for f in files]
        name = (name or "").strip() or files[0].stem
        stored, _ = self.state.store.acquire_files(files, name)
        newest = max(int(f.stat().st_mtime) for f in files)
        meta = dict(source_kind=LOCAL, project_model=None, project_id=None, version_id=None, title=name,
                    owner="", category="", icon_url="", url="", version_name=", ".join(f.name for f in files),
                    date_published=newest, has_update=0, update_version_id=None)
        existing = self.db.one("SELECT id FROM content_entries WHERE instance_id = ? AND stored_file_id = ?",
                               (instance_id, stored.id))
        return self._add_or_replace(instance_id, stored, meta, existing["id"] if existing else None)

    def install_local_folder(self, instance_id: str, folder: Path, name: str = "") -> ContentItem:
        """Add a whole mod folder found on disk (everything in it, mod.ini included) to an instance."""
        self.get(instance_id)
        folder = Path(folder)
        name = (name or "").strip() or folder.name
        stored, _ = self.state.store.acquire_folder(folder, name)
        newest = max((int(p.stat().st_mtime) for p in folder.rglob("*") if p.is_file()), default=0)
        meta = dict(source_kind=LOCAL, project_model=None, project_id=None, version_id=None, title=name,
                    owner="", category="", icon_url="", url="", version_name=f"{folder.name}/ (folder)",
                    date_published=newest, has_update=0, update_version_id=None)
        existing = self.db.one("SELECT id FROM content_entries WHERE instance_id = ? AND stored_file_id = ?",
                               (instance_id, stored.id))
        return self._add_or_replace(instance_id, stored, meta, existing["id"] if existing else None)

    def apply_links(self, instance_id: str, text: str, install_new: bool = True,
                    on_step: Optional[StepFn] = None) -> dict:
        """Batch install/update from pasted GameBanana links.

        Mods already in the instance are updated to their newest file (frozen ones are left
        alone); the rest are installed if install_new. Downloads run in parallel.
        Returns {"installed": [...], "updated": [...], "current": [...], "skipped": [...], "errors": [...]}.
        """
        self.get(instance_id)
        refs = gb.parse_mod_refs(text)
        report: dict = {"installed": [], "updated": [], "current": [], "skipped": [], "errors": []}
        if not refs:
            report["errors"].append("No GameBanana links or ids found.")
            return report
        details, errors = self.resolve_many(refs, on_step, CacheBehaviour.MUST_REVALIDATE)
        report["errors"] += errors
        content = self.content(instance_id)
        by_project: dict[str, list[ContentItem]] = {}
        for it in content:
            if it.project_key:
                by_project.setdefault(it.project_key, []).append(it)
        planned: list[tuple[gb.ModDetails, gb.FileInfo, bool, str]] = []   # details, file, keep_siblings, kind
        for d in details:
            have = by_project.get(f"{d.model}:{d.id}", [])
            if have:
                multi = len(have) > 1
                for it in have:
                    if it.frozen:
                        report["skipped"].append(f"{it.title}: frozen")
                        continue
                    f = self._pick_update(d, it.version_id, it.version_name, it.date_published, multi)
                    if f:
                        planned.append((d, f, multi, "updated"))
                    else:
                        report["current"].append(it.title)
            elif not install_new:
                report["skipped"].append(f"{d.name}: not in this instance")
            elif not d.latest_file:
                report["errors"].append(f"{d.name}: no downloadable files")
            elif d.latest_file.looks_unsafe:
                report["skipped"].append(f"{d.name}: GameBanana's scan reported '{d.latest_file.analysis}'")
            else:
                planned.append((d, d.latest_file, False, "installed"))
        workers = max(1, self.state.settings.max_concurrent_downloads)
        stored: dict[int, StoredFile] = {}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(self.state.store.acquire_gamebanana, d, f): (d, f) for d, f, _k, _w in planned}
            for n, fut in enumerate(as_completed(futures), 1):
                d, f = futures[fut]
                try:
                    stored[f.id] = fut.result()[0]
                    if on_step:
                        on_step(n, len(planned), f"Downloaded {d.name}")
                except BluestarError as e:
                    report["errors"].append(f"{d.name}: {e}")
        for n, (d, f, keep, what) in enumerate(planned, 1):
            if f.id not in stored:
                continue
            if on_step:
                on_step(n, len(planned), f"Installing {d.name}")
            try:
                self._add_gamebanana(instance_id, d, f, stored[f.id], keep_siblings=keep)
                report[what].append(d.name)
            except (BluestarError, OSError) as e:
                report["errors"].append(f"{d.name}: {e}")
        return report

    def install_local(self, instance_id: str, path: Path, name: str) -> ContentItem:
        self.get(instance_id)
        name = (name or "").strip() or Path(path).stem
        stored, _ = self.state.store.acquire_local(Path(path), name)
        meta = dict(source_kind=LOCAL, project_model=None, project_id=None, version_id=None, title=name,
                    owner="", category="", icon_url="", url="", version_name=Path(path).name,
                    date_published=int(Path(path).stat().st_mtime), has_update=0, update_version_id=None)
        existing = self.db.one("SELECT id FROM content_entries WHERE instance_id = ? AND stored_file_id = ?",
                               (instance_id, stored.id))
        return self._add_or_replace(instance_id, stored, meta, existing["id"] if existing else None)

    def _add_or_replace(self, instance_id: str, stored: StoredFile, meta: dict,
                        existing_id: Optional[str]) -> ContentItem:
        with self.state.lock:
            applied = instance_id == self.applied_id
            if applied:
                self._guard_game()
            now = int(time.time())
            if existing_id:
                old = self.entry(existing_id)
                if old.deployed_names:
                    self._undeploy(old.id)
                    old = self.entry(old.id)
                if old.modified_locally and old.stored_file_id != stored.id:
                    # keep the user's edited copy around (disabled) instead of throwing it away
                    self._insert_entry(instance_id, old.stored_file_id, dict(
                        source_kind=LOCAL, project_model=None, project_id=None, version_id=None,
                        title=f"{old.title} (your edits)", owner=old.owner, category=old.category,
                        icon_url=old.icon_url, url=old.url, version_name=old.version_name,
                        date_published=old.date_published, has_update=0, update_version_id=None,
                    ), enabled=False, modified_locally=True)
                sets = ", ".join(f"{k} = ?" for k in meta)
                self.db.execute(
                    f"UPDATE content_entries SET {sets}, stored_file_id = ?, modified_locally = 0, modified_at = ? "
                    "WHERE id = ?", (*meta.values(), stored.id, now, existing_id))
                entry_id = existing_id
            else:
                entry_id = self._insert_entry(instance_id, stored.id, meta, enabled=True)
            item = self.entry(entry_id)
            if applied and item.enabled:
                try:
                    self._deploy(item)
                except Exception:
                    if not existing_id:
                        self.db.execute("DELETE FROM content_entries WHERE id = ?", (entry_id,))
                    raise
            if applied:
                self._fix_prefixes(instance_id)
                self._text_refresh(instance_id)
            self.db.execute("UPDATE instances SET modified = ? WHERE id = ?", (now, instance_id))
        event.emit(event.CONTENT_CHANGED, instance_id=instance_id)
        return self.entry(entry_id)

    def _insert_entry(self, instance_id: str, stored_id: str, meta: dict, enabled: bool,
                      modified_locally: bool = False) -> str:
        entry_id = f"content:{uuid.uuid4()}"
        now = int(time.time())
        top = self.db.scalar("SELECT MAX(priority) FROM content_entries WHERE instance_id = ?", (instance_id,))
        row = dict(id=entry_id, instance_id=instance_id, stored_file_id=stored_id, **meta,
                   enabled=int(enabled), frozen=0, modified_locally=int(modified_locally),
                   added_at=now, modified_at=now, priority=(top or 0) + 1)   # new mods go on top
        self.db.execute(f"INSERT INTO content_entries({', '.join(row)}) VALUES({', '.join('?' * len(row))})",
                        tuple(row.values()))
        return entry_id

    def set_enabled(self, entry_id: str, enabled: bool) -> ContentItem:
        with self.state.lock:
            item = self.entry(entry_id)
            if item.enabled == enabled:
                return item
            if item.instance_id == self.applied_id:
                self._guard_game()
                if enabled:
                    self._deploy(item)
                else:
                    self._undeploy(item.id)
            self.db.execute("UPDATE content_entries SET enabled = ?, modified_at = ? WHERE id = ?",
                            (int(enabled), int(time.time()), entry_id))
            if item.instance_id == self.applied_id:
                self._text_refresh(item.instance_id)
        event.emit(event.CONTENT_CHANGED, instance_id=item.instance_id)
        return self.entry(entry_id)

    def set_frozen(self, entry_id: str, frozen: bool) -> ContentItem:
        item = self.entry(entry_id)
        self.db.execute("UPDATE content_entries SET frozen = ?, modified_at = ? WHERE id = ?",
                        (int(frozen), int(time.time()), entry_id))
        event.emit(event.CONTENT_CHANGED, instance_id=item.instance_id)
        return self.entry(entry_id)

    def remove_content(self, entry_id: str) -> None:
        with self.state.lock:
            item = self.entry(entry_id)
            if item.deployed_names:
                self._guard_game()
                self._undeploy(item.id, capture_changes=False)
            self.db.execute("DELETE FROM content_entries WHERE id = ?", (entry_id,))
            if item.instance_id == self.applied_id:
                self._fix_prefixes(item.instance_id)
            if item.deployed_names:
                self._text_refresh(item.instance_id)
        event.emit(event.CONTENT_CHANGED, instance_id=item.instance_id)

    # ================================================================== #
    # updates (check_content_updates / update_project / apply_bulk_update)
    # ================================================================== #
    def check_updates(self, instance_id: Optional[str] = None,
                      behaviour: CacheBehaviour = CacheBehaviour.MUST_REVALIDATE,
                      on_step: Optional[StepFn] = None) -> tuple[list[ContentItem], list[str]]:
        items = self.content(instance_id) if instance_id else self.all_content()
        by_project: dict[str, list[ContentItem]] = {}
        for it in items:
            if it.project_key:
                by_project.setdefault(it.project_key, []).append(it)
        errors: list[str] = []
        sibling_count: dict[tuple, int] = {}
        for it in items:
            if it.project_key:
                k = (it.instance_id, it.project_key)
                sibling_count[k] = sibling_count.get(k, 0) + 1
        for n, (_key, its) in enumerate(by_project.items(), 1):
            if on_step:
                on_step(n, len(by_project), its[0].title)
            try:
                details = self.state.cache.details(its[0].project_id, its[0].project_model or "Mod", behaviour)
            except gb.GameBananaError as e:
                errors.append(f"{its[0].title}: {e}")
                continue
            for it in its:
                multi = sibling_count.get((it.instance_id, it.project_key), 0) > 1
                upd = self._pick_update(details, it.version_id, it.version_name, it.date_published, multi)
                self.db.execute("UPDATE content_entries SET has_update = ?, update_version_id = ? WHERE id = ?",
                                (int(upd is not None), upd.id if upd else None, it.id))
        event.emit(event.CONTENT_CHANGED, instance_id=instance_id or "")
        fresh = self.content(instance_id) if instance_id else self.all_content()
        return [i for i in fresh if i.has_update and not i.frozen], errors

    def update(self, entry_id: str, progress: Optional[ProgressFn] = None) -> ContentItem:
        item = self.entry(entry_id)
        if item.frozen:
            raise InputError(f"'{item.title}' is frozen. Unfreeze it to update.")
        if not item.project_key:
            raise InputError(f"'{item.title}' wasn't installed from GameBanana, so it can't be updated.")
        details = self.state.cache.details(item.project_id, item.project_model or "Mod",
                                           CacheBehaviour.MUST_REVALIDATE)
        if not details.files:
            raise ContentError(f"'{item.title}' no longer has any files on GameBanana.")
        multi = len(self._siblings(item.instance_id, item.project_model or "Mod", item.project_id)) > 1
        target = self._pick_update(details, item.version_id, item.version_name, item.date_published, multi)
        if target is None:
            self.db.execute("UPDATE content_entries SET has_update = 0, update_version_id = NULL WHERE id = ?",
                            (entry_id,))
            return self.entry(entry_id)
        return self.install_gamebanana(item.instance_id, details, target, progress, keep_siblings=multi)

    def update_all(self, instance_id: str, on_step: Optional[StepFn] = None,
                   progress: Optional[ProgressFn] = None) -> list[str]:
        """Download every update in parallel, then swap them in one by one."""
        targets = [i for i in self.content(instance_id) if i.has_update and i.updatable]
        errors: list[str] = []
        planned: list[tuple[ContentItem, gb.ModDetails, gb.FileInfo]] = []
        counts: dict[str, int] = {}
        for it in self.content(instance_id):
            if it.project_key:
                counts[it.project_key] = counts.get(it.project_key, 0) + 1
        for it in targets:
            try:
                d = self.state.cache.details(it.project_id, it.project_model or "Mod", CacheBehaviour.MUST_REVALIDATE)
                f = self._pick_update(d, it.version_id, it.version_name, it.date_published, counts[it.project_key] > 1)
                if f:
                    planned.append((it, d, f))
            except gb.GameBananaError as e:
                errors.append(f"{it.title}: {e}")
        downloaded: list[tuple[ContentItem, gb.ModDetails, gb.FileInfo, StoredFile]] = []
        workers = max(1, self.state.settings.max_concurrent_downloads)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(self.state.store.acquire_gamebanana, d, f): (it, d, f) for it, d, f in planned}
            for n, fut in enumerate(as_completed(futures), 1):
                it, d, f = futures[fut]
                if on_step:
                    on_step(n, len(planned), f"Downloaded {it.title}")
                try:
                    downloaded.append((it, d, f, fut.result()[0]))
                except BluestarError as e:
                    errors.append(f"{it.title}: {e}")
        for n, (it, d, f, stored) in enumerate(downloaded, 1):
            if on_step:
                on_step(n, len(downloaded), f"Installing {it.title}")
            try:
                self._add_gamebanana(instance_id, d, f, stored, keep_siblings=counts[it.project_key] > 1)
            except (BluestarError, OSError) as e:
                errors.append(f"{it.title}: {e}")
        return errors

    # ================================================================== #
    # things in the mods folder we didn't put there (sync_content_files / adopt)
    # ================================================================== #
    def unmanaged(self) -> list[dict]:
        try:
            custom = self.state.mods_dir()
        except BluestarError:
            return []
        if not custom.is_dir():
            return []
        deployed = {r["deployed_name"].lower() for r in self.db.all("SELECT deployed_name FROM deployments")}
        out = []
        for p in sorted(custom.iterdir(), key=lambda p: p.name.lower()):
            low = p.name.lower()
            if low in games.active().ignored or low.startswith(".") or low in deployed or low == "zzzlocresmod":
                continue
            out.append({"name": p.name, "is_dir": p.is_dir()})
        return out

    def adopt(self, name: str, instance_id: str) -> ContentItem:
        """Move an unmanaged the mods folder item into an instance so it can be toggled/switched."""
        with self.state.lock:
            self.get(instance_id)
            self._guard_game()
            path = self.state.mods_dir() / safe_entry(name)
            if not path.exists():
                raise InputError(f"'{name}' isn't in {games.active().mods_label} any more.")
            stored = self.state.store.adopt(path)
            meta = dict(source_kind=ADOPTED, project_model=None, project_id=None, version_id=None, title=name,
                        owner="", category="", icon_url="", url="", version_name=name,
                        date_published=int(time.time()), has_update=0, update_version_id=None)
            return self._add_or_replace(instance_id, stored, meta, None)

    def adopt_many(self, names: list[str], instance_id: str) -> list[ContentItem]:
        """Adopt several mods-folder items, keeping file sets together
        (Foo_P.pak + .ucas + .utoc become one mod)."""
        groups: dict[str, list[str]] = {}
        for n in names:
            path = self.state.mods_dir() / safe_entry(n)
            key = games.active().group_key(n) if path.is_file() else "dir:" + n.lower()
            groups.setdefault(key, []).append(n)
        out = []
        with self.state.lock:
            self.get(instance_id)
            self._guard_game()
            for members in groups.values():
                paths = [self.state.mods_dir() / safe_entry(n) for n in members]
                for p in paths:
                    if not p.exists():
                        raise InputError(f"'{p.name}' isn't in {games.active().mods_label} any more.")
                if len(paths) == 1:
                    stored = self.state.store.adopt(paths[0])
                else:
                    from .content_store import tree_size
                    stored = self.state.store.publish_plan(f"adopt:{uuid.uuid4()}", [(p, p.name) for p in paths], "",
                                                           sum(tree_size(p) for p in paths), paths[0].name)
                title = members[0] if len(members) == 1 else games.active().group_key(members[0])
                meta = dict(source_kind=ADOPTED, project_model=None, project_id=None, version_id=None, title=title,
                            owner="", category="", icon_url="", url="", version_name=", ".join(sorted(members)),
                            date_published=int(time.time()), has_update=0, update_version_id=None)
                out.append(self._add_or_replace(instance_id, stored, meta, None))
        return out

    def delete_unmanaged(self, name: str) -> None:
        with self.state.lock:
            self._guard_game()
            remove_path(self.state.mods_dir() / safe_entry(name))

    # ================================================================== #
    # packs (export_mrpack / install_from)
    # ================================================================== #
    def export_pack(self, instance_id: str, path: Path) -> int:
        inst = self.get(instance_id)
        items = self.content(instance_id)
        data = {
            "format": PACK_FORMAT, "format_version": 1, "game": games.active().key, "name": inst.name,
            "exported": int(time.time()),
            "content": [
                {"model": i.project_model or "Mod", "project_id": i.project_id, "file_id": i.version_id,
                 "title": i.title, "enabled": i.enabled, "frozen": i.frozen,
                 **({"mod_config": i.mod_config} if i.mod_config else {})}
                for i in items if i.project_key
            ],
        }
        Path(path).write_text(json.dumps(data, indent=2), "utf-8")
        return sum(1 for i in items if not i.project_key)

    def import_pack(self, path: Path, name: Optional[str] = None,
                    on_step: Optional[StepFn] = None, progress: Optional[ProgressFn] = None
                    ) -> tuple[Instance, list[str]]:
        try:
            data = json.loads(Path(path).read_text("utf-8"))
        except (OSError, ValueError) as e:
            raise InputError(f"Couldn't read that pack: {e}") from e
        # packs saved by earlier versions used another "...-pack" format name: they still open
        if not isinstance(data, dict) or not str(data.get("format", "")).endswith("-pack"):
            raise InputError("That isn't a mod manager pack.")
        game = games.active()
        if data.get("game") != game.key:
            raise InputError(f"That pack is for another game, not {game.name}.")
        inst = self.create(name or data.get("name") or Path(path).stem)
        content = [c for c in data.get("content") or [] if isinstance(c, dict) and c.get("project_id")]
        errors: list[str] = []
        for n, c in enumerate(content, 1):
            title = c.get("title") or str(c["project_id"])
            if on_step:
                on_step(n, len(content), title)
            try:
                d = self.state.cache.details(int(c["project_id"]), c.get("model") or "Mod")
                f = next((x for x in d.files if x.id == c.get("file_id")), None)
                if f is None:
                    f = d.latest_file
                    if f is None:
                        raise ContentError("no downloadable files")
                    errors.append(f"{title}: the exact file is gone, installed the newest one instead")
                item = self.install_gamebanana(inst.id, d, f, progress)
                if not c.get("enabled", True):
                    self.set_enabled(item.id, False)
                if c.get("frozen"):
                    self.set_frozen(item.id, True)
                for entry_name, sel in (c.get("mod_config") or {}).items():
                    if isinstance(sel, dict):
                        self.set_mod_config(item.id, entry_name, sel)
            except (BluestarError, OSError, ValueError) as e:
                errors.append(f"{title}: {e}")
        return self.get(inst.id), errors
