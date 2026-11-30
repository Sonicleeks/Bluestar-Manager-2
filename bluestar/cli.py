"""Command line:  python -m bluestar <command> ...   (run without a command for the app)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, games
from .api import gamebanana as gb
from .error import BluestarError
from .util import fmt_date, fmt_size


def _progress(done: int, total: int) -> None:
    if total:
        sys.stdout.write(f"\r  downloading… {done * 100 // total:3d}%  ({fmt_size(done)} / {fmt_size(total)})")
    else:
        sys.stdout.write(f"\r  downloading… {fmt_size(done)}")
    sys.stdout.flush()


def _step(n: int, total: int, text: str) -> None:
    print(f"  [{n}/{total}] {text}")


def _instance(state, token: str | None) -> str:
    im = state.instances
    if not token:
        if im.applied_id:
            return im.applied_id
        raise BluestarError("No instance is applied. Use --instance NAME.")
    insts = im.list()
    for i in insts:
        if i.id == token or i.name.lower() == token.lower():
            return i.id
    hits = [i for i in insts if token.lower() in i.name.lower()]
    if len(hits) == 1:
        return hits[0].id
    raise BluestarError(f"No single instance matches '{token}'. Try: bluestar instances")


def _content(state, instance_id: str, token: str):
    items = state.instances.content(instance_id)
    ref = gb.parse_mod_ref(token)
    for it in items:
        if it.id == token or (ref and it.project_id == ref[1]):
            return it
    hits = [it for it in items if token.lower() in it.title.lower()]
    if len(hits) == 1:
        return hits[0]
    raise BluestarError(f"No single mod matches '{token}'" + (f": {', '.join(h.title for h in hits)}" if hits else ""))


def _print_page(page: gb.Page) -> None:
    if not page.items:
        print("No results.")
    for m in page.items:
        print(f"{m.id:>8}  {m.name[:48]:<48}  {m.category[:18]:<18}  by {m.submitter}")
    print(f"-- page {page.page}{' (last)' if page.is_last else ''}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="bluestar", description="Bluestar Manager 2 - mod manager for Sonic Racing: CrossWorlds, "
                                                         "powered by GameBanana")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("--game", choices=sorted(games.PROFILES), default=games.active().key,
                    help="which game to manage (default: %(default)s)")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("gui", help="open the app")

    s = sub.add_parser("search", help="search GameBanana (no query = newest)")
    s.add_argument("query", nargs="*")
    s.add_argument("--page", type=int, default=1)
    s.add_argument("--sounds", action="store_true", help="search the Sounds & voice lines section")
    i = sub.add_parser("info", help="show a mod and its files")
    i.add_argument("mod")

    sub.add_parser("instances", help="list instances")
    c = sub.add_parser("create", help="create an instance")
    c.add_argument("name")
    for name, hlp in (("apply", "put an instance's mods in the game's mods folder"),
                      ("play", "apply an instance and launch the game"),
                      ("delete", "delete an instance")):
        p = sub.add_parser(name, help=hlp)
        p.add_argument("instance")
    sub.add_parser("vanilla", help="remove all managed mods from the mods folder")

    ls = sub.add_parser("list", help="list mods in an instance")
    ls.add_argument("--instance", "-i")
    ins = sub.add_parser("install", help="install GameBanana ids/URLs (several at once) or a local archive")
    ins.add_argument("mod", nargs="+")
    ins.add_argument("--file", type=int, help="file id (default: newest)")
    ins.add_argument("--name", help="name for a local archive")
    ins.add_argument("--instance", "-i")
    od = sub.add_parser("order", help="show or change mod priority (load order); the top mod wins conflicts")
    od.add_argument("mods", nargs="*", help="mods to move")
    od.add_argument("--instance", "-i")
    grp = od.add_mutually_exclusive_group()
    for flag in ("top", "bottom", "up", "down"):
        grp.add_argument(f"--{flag}", action="store_true")
    for name in ("enable", "disable", "remove", "freeze", "unfreeze", "update"):
        p = sub.add_parser(name, help=f"{name} mods in an instance")
        p.add_argument("mods", nargs="*")
        p.add_argument("--instance", "-i")
        if name == "update":
            p.add_argument("--all", action="store_true")
    lk = sub.add_parser("links", help="install/update every GameBanana link in a text file (- = paste/stdin)")
    lk.add_argument("file")
    lk.add_argument("--update-only", action="store_true", help="don't install mods that aren't in the instance yet")
    lk.add_argument("--instance", "-i")
    sc = sub.add_parser("scan", help="read folders for local mod files (.pak sets / archives)")
    sc.add_argument("folders", nargs="*", help="default: the folders set in Settings")
    sc.add_argument("--add", action="store_true", help="add everything found to the instance")
    sc.add_argument("--instance", "-i")
    md = sub.add_parser("modsdir", help="show or change the mods folder")
    md.add_argument("--set", dest="set_dir", help="folder to use ('' = game default)")
    ck = sub.add_parser("check", help="check for updates")
    ck.add_argument("--instance", "-i")
    ex = sub.add_parser("export", help="export an instance as a pack file")
    ex.add_argument("instance")
    ex.add_argument("path")
    im = sub.add_parser("import", help="import a pack file as a new instance")
    im.add_argument("path")
    im.add_argument("--name")
    sub.add_parser("unmanaged", help="list things in the mods folder no instance owns")
    ad = sub.add_parser("adopt", help="add an unmanaged mods-folder item to an instance")
    ad.add_argument("names", nargs="+")
    ad.add_argument("--instance", "-i")
    sub.add_parser("gc", help="delete stored downloads no instance uses")
    pa = sub.add_parser("path", help="show or set the game folder")
    pa.add_argument("--set", dest="set_path")

    ua = sub.add_parser("uasset", help="read or edit an Unreal .uasset (names, imports, exports) - like UAssetGUI")
    ua.add_argument("file")
    ua.add_argument("--names", action="store_true", help="print the name map")
    ua.add_argument("--imports", action="store_true", help="print the imports")
    ua.add_argument("--exports", action="store_true", help="print the exports")
    ua.add_argument("--find", help="only names containing this text")
    ua.add_argument("--replace", nargs=2, metavar=("OLD", "NEW"), action="append",
                    help="replace text in names (and the package name); repeatable")
    ua.add_argument("--json", metavar="OUT", help="save as the app's JSON")
    ua.add_argument("-o", "--out", help="where to save the edited .uasset (default: overwrite)")
    sw = sub.add_parser("animswap", help="CrossWorlds: reuse character Animation Blueprints for other characters")
    sw.add_argument("files", nargs="*", help="ABP .uasset files or folders to search")
    sw.add_argument("-t", "--target", action="append", default=[],
                    help="character to swap to, e.g. AiEgp or 'Ai Eggpawn' (repeatable)")
    sw.add_argument("--preset", action="append", default=[], help="preset .json (repeatable)")
    sw.add_argument("--skeleton", help="skeleton /Game/... path, or normal / large / eggpawn")
    sw.add_argument("--keep-model", action="store_true",
                    help="keep the character model: leave mesh / skeleton references unchanged")
    sw.add_argument("--keep-folder", action="store_true", help="don't move into /Game/01_Union")
    sw.add_argument("-o", "--out", default="animswap_out", help="output folder")
    sw.add_argument("--save-preset", metavar="JSON", help="also save the target/skeleton as a preset")
    sw.add_argument("--list", action="store_true", help="list the ABPs found and the AI roster, then stop")

    ar = sub.add_parser("animrename", help="CrossWorlds: rename animation files (AS_*.uasset)")
    ar.add_argument("files", nargs="+", help="AS_*.uasset files or folders")
    ar.add_argument("--find", help="text to replace in every name (default: the shared character part)")
    ar.add_argument("--replace", help="replacement text, e.g. chr_Asuka")
    ar.add_argument("--rename", nargs=2, action="append", default=[], metavar=("OLD", "NEW"),
                    help="rename one animation (name or /Game path); repeatable")
    ar.add_argument("--folder", help="move them all to this /Game/... folder")
    ar.add_argument("--skeleton", help="point them at this skeleton (/Game/... path)")
    ar.add_argument("--keep-model", action="store_true",
                    help="keep the character model: leave mesh / skeleton references unchanged")
    ar.add_argument("-o", "--out", default="animrename_out")

    args = ap.parse_args(argv)
    games.set_active(args.game)
    if args.cmd == "uasset":
        return _cmd_uasset(args)
    if args.cmd == "animswap":
        return _cmd_animswap(args)
    if args.cmd == "animrename":
        return _cmd_animrename(args)
    if args.cmd in (None, "gui"):
        try:
            from .ui.app import main as gui_main
        except ImportError:
            print(f"The app needs PySide6 (pip install PySide6), or run {games.active().app_name}.exe.\n"
                  "Command-line use works without it:  bluestar --help", file=sys.stderr)
            return 1
        gui_main()
        return 0

    try:
        if args.cmd == "search":
            q = " ".join(args.query).strip()
            model = "Sound" if args.sounds else "Mod"
            _print_page(gb.search(q, args.page, model=model) if q else gb.browse(args.page, "new", model=model))
            return 0
        if args.cmd == "info":
            ref = gb.parse_mod_ref(args.mod)
            if not ref:
                raise BluestarError("Give a mod id or a gamebanana.com/mods/... URL")
            d = gb.get_details(ref[1], ref[0])
            print(f"{d.name}  (id {d.id})  by {d.submitter}\n{d.category} · updated {fmt_date(d.date_updated)} · "
                  f"{d.downloads} downloads · {d.url}")
            if d.summary:
                print(d.summary)
            print("\nFiles:")
            for f in sorted(d.files, key=lambda f: -f.date_added):
                print(f"  {f.id:>8}  {f.filename:<40} {fmt_size(f.size):>9}  {fmt_date(f.date_added)}")
            return 0

        from .state import State

        state = State.get()
        mgr = state.instances
        if args.cmd == "path":
            print(state.set_game_path(args.set_path) if args.set_path else (state.game_root() or "Not set"))
        elif args.cmd == "instances":
            for inst in mgr.list():
                mark = "*" if inst.applied else " "
                print(f"{mark} {inst.name:<30} {inst.content_count:>3} mods   {inst.update_count} updates")
        elif args.cmd == "create":
            print(f"Created {mgr.create(args.name).name}")
        elif args.cmd == "apply":
            for p in mgr.apply(_instance(state, args.instance)):
                print("  !", p)
            print("Applied.")
        elif args.cmd == "play":
            for p in mgr.play(_instance(state, args.instance)):
                print("  !", p)
            print(f"Launching {games.active().short}…")
        elif args.cmd == "delete":
            iid = _instance(state, args.instance)
            name = mgr.get(iid).name
            mgr.remove(iid)
            print(f"Deleted {name}")
        elif args.cmd == "vanilla":
            mgr.unapply()
            print(f"Removed all managed mods from {games.active().mods_label}.")
        elif args.cmd == "list":
            iid = _instance(state, args.instance)
            for it in mgr.content(iid):
                flags = [x for x, on in (("update", it.has_update and it.updatable), ("frozen", it.frozen),
                                         ("edited", it.modified_locally)) if on]
                print(f"[{'on ' if it.enabled else 'off'}] {it.title}  ({it.version_name})"
                      + (f"  [{', '.join(flags)}]" if flags else ""))
        elif args.cmd == "install":
            iid = _instance(state, args.instance)
            local = Path(args.mod[0])
            if len(args.mod) == 1 and local.is_file():
                it = mgr.install_local(iid, local, args.name or local.stem)
                print(f"Installed {it.title} -> {', '.join(it.deployed_names) or '(instance not applied)'}")
                return 0
            refs = []
            for token in args.mod:
                ref = gb.parse_mod_ref(token)
                if not ref:
                    raise BluestarError(f"'{token}' isn't a GameBanana id or URL")
                refs.append(ref)
            if len(refs) == 1:
                d = state.cache.details(refs[0][1], refs[0][0])
                f = next((x for x in d.files if x.id == args.file), None) if args.file else d.latest_file
                if not f:
                    raise BluestarError("That file doesn't exist" if args.file else f"{d.name} has no files")
                if f.looks_unsafe:
                    print(f"WARNING: GameBanana's scan says: {f.analysis}")
                print(f"Installing {d.name} ({f.filename})")
                it = mgr.install_gamebanana(iid, d, f, _progress)
                print(f"\nInstalled {it.title} -> {', '.join(it.deployed_names) or '(instance not applied)'}")
            else:
                details, errors = mgr.resolve_many(refs, _step)
                reqs = [(d, d.latest_file) for d in details if d.latest_file and not d.latest_file.looks_unsafe]
                items, more = mgr.install_many(iid, reqs, _step)
                for e in errors + more:
                    print("  !", e)
                print(f"Installed {len(items)} of {len(refs)}")
        elif args.cmd == "order":
            iid = _instance(state, args.instance)
            where = "top" if args.top else "bottom" if args.bottom else -1 if args.up else +1 if args.down else None
            if args.mods and where is not None:
                for e in mgr.move([_content(state, iid, t).id for t in args.mods], where):
                    print("  !", e)
            items = mgr.content(iid)
            for n, it in enumerate(items, 1):
                pre = mgr.load_prefix(it, items)
                print(f"  {n:>3}. {'on ' if it.enabled else 'off'} {it.title}" + (f"   ({pre}…)" if pre else ""))
            return 0
        elif args.cmd in ("enable", "disable", "remove", "freeze", "unfreeze", "update"):
            iid = _instance(state, args.instance)
            if args.cmd == "update" and args.all:
                for e in mgr.update_all(iid, _step):
                    print("  !", e)
                return 0
            if not args.mods:
                raise BluestarError("Name at least one mod.")
            for t in args.mods:
                it = _content(state, iid, t)
                if args.cmd == "enable":
                    mgr.set_enabled(it.id, True)
                elif args.cmd == "disable":
                    mgr.set_enabled(it.id, False)
                elif args.cmd == "remove":
                    mgr.remove_content(it.id)
                elif args.cmd == "freeze":
                    mgr.set_frozen(it.id, True)
                elif args.cmd == "unfreeze":
                    mgr.set_frozen(it.id, False)
                else:
                    mgr.update(it.id, _progress)
                    print()
                print(f"{args.cmd}: {it.title}")
        elif args.cmd == "links":
            text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text("utf-8", "replace")
            rep = mgr.apply_links(_instance(state, args.instance), text, not args.update_only, _step)
            for key in ("updated", "installed", "current", "skipped", "errors"):
                if rep[key]:
                    print(f"{key.title()} ({len(rep[key])}): " + ", ".join(rep[key]))
        elif args.cmd == "scan":
            from . import scanner
            folders = [Path(f) for f in (args.folders or state.settings.scan_dirs)]
            found = scanner.scan(folders, state.mods_dir(), skip=[state.store.root])
            for m in found:
                tag = " (in mods folder)" if m.in_mods_dir else ("" if m.complete else " (incomplete set)")
                print(f"[{m.kind:7}] {m.name:<40} {fmt_size(m.size):>9}  {m.folder}{tag}")
            print(f"{len(found)} found")
            if args.add:
                iid = _instance(state, args.instance)
                for m in found:
                    if m.in_mods_dir:
                        continue
                    if m.kind == "archive":
                        mgr.install_local(iid, m.files[0], m.name)
                    else:
                        mgr.install_local_files(iid, m.files, m.name)
                    print(f"  added {m.name}")
        elif args.cmd == "modsdir":
            if args.set_dir is not None:
                print(state.set_mods_dir(args.set_dir))
            else:
                print(state.mods_dir())
        elif args.cmd == "check":
            iid = _instance(state, args.instance) if args.instance else None
            updates, errors = mgr.check_updates(iid, on_step=_step)
            for e in errors:
                print("  !", e)
            print(f"{len(updates)} update(s) available" + (": " + ", ".join(u.title for u in updates) if updates else ""))
        elif args.cmd == "export":
            skipped = mgr.export_pack(_instance(state, args.instance), Path(args.path))
            print(f"Exported to {args.path}" + (f" ({skipped} local item(s) skipped)" if skipped else ""))
        elif args.cmd == "import":
            inst, errors = mgr.import_pack(Path(args.path), args.name, _step, _progress)
            for e in errors:
                print("  !", e)
            print(f"\nCreated instance '{inst.name}' with {inst.content_count} mods")
        elif args.cmd == "unmanaged":
            for u in mgr.unmanaged():
                print(("[dir]  " if u["is_dir"] else "[file] ") + u["name"])
        elif args.cmd == "adopt":
            iid = _instance(state, args.instance)
            for n in args.names:
                print(f"Added {mgr.adopt(n, iid).title}")
        elif args.cmd == "gc":
            count, freed = state.store.collect_garbage()
            print(f"Removed {count} unused download(s), freed {fmt_size(freed) if freed else '0 B'}")
    except BluestarError as e:
        print(f"\nError: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())


# --------------------------------------------------------------------------- #
# .uasset tools
# --------------------------------------------------------------------------- #
def _cmd_uasset(args) -> int:
    from .uasset.package import UAsset, UAssetError

    try:
        src = Path(args.file)
        a = UAsset.from_json(src.read_text("utf-8")) if src.suffix.lower() == ".json" else UAsset.load(src)
    except (OSError, UAssetError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if not (args.names or args.imports or args.exports or args.replace or args.json or args.find):
        for k, v in a.general_info():
            print(f"{k:<26} {v}")
        return 0
    if args.names or args.find:
        for i, n in enumerate(a.names):
            if not args.find or args.find.lower() in n.lower():
                print(f"{i:>5}  {n}")
    if args.imports:
        for i, imp in enumerate(a.imports):
            print(f"{-(i + 1):>5}  {a.name_of(imp.class_name):<28} {a.import_path(i)}")
    if args.exports:
        for i, e in enumerate(a.exports):
            print(f"{i + 1:>5}  {a.resolve(e.class_index):<34} {a.name_of(e.object_name):<40} {e.serial_size:>9} bytes")
    if args.replace:
        n = 0
        for old, new in args.replace:
            for i, t in enumerate(a.names):
                if old in t:
                    a.set_name(i, t.replace(old, new))
                    n += 1
            if a.folder_name and old in a.folder_name:
                a.folder_name = a.folder_name.replace(old, new)
        out = a.save(args.out or a.path)
        print(f"{n} name(s) changed - saved {out}")
    if args.json:
        import json

        Path(args.json).write_text(json.dumps(a.to_json(), indent=1), "utf-8")
        print(f"saved {args.json}")
    return 0


def _cmd_animswap(args) -> int:
    from .uasset import animswap as aw

    def skeleton_arg(text):
        if not text:
            return None
        key = text.lower()
        for label, path in aw.SKELETONS.items():
            if label.lower().startswith(key) or key in label.lower().split(" (")[0].lower():
                return path
        return text

    files = []
    for f in args.files:
        p = Path(f)
        files += aw.find_abps([p]) if p.is_dir() else [p]
    if args.list:
        for p in files:
            try:
                info = aw.inspect(p)
                print(f"{info.label:<34} {p}\n{'':<34} skeleton: {info.skeleton or '?'}")
            except Exception as e:  # noqa: BLE001
                print(f"{p.name}: {e}")
        print("\nAI roster:", ", ".join(f"{k} ({v})" for k, v in aw.AI_ROSTER))
        return 0
    try:
        targets = [aw.preset_from_name(t).target for t in args.target]
        skeleton = skeleton_arg(args.skeleton)
        keep_model = args.keep_model
        for pf in args.preset:
            pr = aw.load_preset(pf)
            keep_model = keep_model or pr.keep_model
            targets.append(pr.target)
            skeleton = skeleton or pr.skeleton or None
            files += [Path(v) for v in pr.sources.values()]
        if not files or not targets:
            print("Give ABP files (or folders) and at least one --target or --preset.", file=sys.stderr)
            return 1
        res = aw.build(files, targets, args.out, skeleton=skeleton,
                       base_folder=None if args.keep_folder else aw.BASE_FOLDER,
                       project=games.CROSSWORLDS.ue_project, keep_model=keep_model)
        if args.save_preset and targets:
            aw.Preset(name=aw.ROSTER_NAMES.get(targets[0], targets[0]), target=targets[0], skeleton=skeleton or "",
                      keep_model=keep_model, sources={aw.inspect(f).kind: str(f) for f in files}).save(args.save_preset)
    except aw.SwapError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    bad = 0
    for r in res:
        if r.error:
            bad += 1
            print(f"  ✗ {Path(r.source).name} → {r.target}: {r.error}")
        else:
            print(f"  ✓ {Path(r.source).name} → {r.written}  ({len(r.changes)} change(s))")
    return 1 if bad else 0


def _cmd_animrename(args) -> int:
    from .uasset import animswap as aw
    from .uasset.package import UAsset, UAssetError

    files = []
    for f in args.files:
        p = Path(f)
        files += aw.find_anims([p]) if p.is_dir() else [p.with_suffix(".uasset")]
    refs = {}
    for f in files:
        try:
            refs[f] = aw.anim_ref_of_file(UAsset.load(f))
        except (UAssetError, OSError) as e:
            print(f"  ✗ {f.name}: {e}", file=sys.stderr)
    find = args.find if args.find is not None else aw.common_part([r.name for r in refs.values()])
    one = {old: new for old, new in args.rename}
    jobs = []
    for f, ref in refs.items():
        new = aw.lookup(one, ref)
        if not new:
            name = ref.name.replace(find, args.replace) if (find and args.replace is not None) else ref.name
            new = f"{args.folder.rstrip('/')}/{name}" if args.folder else name
        if new != ref.name and new != ref.path:
            jobs.append((f, new))
    if not jobs:
        print(f"Nothing to rename. Shared part found: '{find}'. Use --replace NEW (or --rename OLD NEW).")
        return 1
    bad = 0
    for r in aw.build_animations(jobs, args.out, args.skeleton, games.CROSSWORLDS.ue_project,
                                 keep_model=args.keep_model):
        if r.error:
            bad += 1
            print(f"  ✗ {Path(r.source).name}: {r.error}")
        else:
            print(f"  ✓ {Path(r.source).name} → {r.written}" + (f"\n    ⚠ {r.warning}" if r.warning else ""))
    return 1 if bad else 0
