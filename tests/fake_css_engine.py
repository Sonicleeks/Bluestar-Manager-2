"""A stand-in for Crossworld Skin & CSS Manager's engine: answers the gui-* commands the CSS page uses,
in the engine's "@@{json}" format, so the page can be tested without the real SkinCSSEngine.exe."""
import json
import os
import sys
from pathlib import Path


def emit(**kw):
    print("@@" + json.dumps(kw), flush=True)


def opt(args, name, default=None):
    return args[args.index(name) + 1] if name in args else default


ICON = "data:image/png;base64,iVBORw0KGgo="
TARGETS = [{"index": 0, "id": "AmyRacerColor01", "label": "Amy (AI Skin 1)", "slot": "ai1", "color": "red",
            "icon": ICON, "mesh": "/Game/01_Union/Asset/Character/Skin01/AmySkin/Mesh/SK_Amy", "name_key": "amy_a1"},
           {"index": 1, "id": "Shadow", "label": "Shadow (Regular)", "slot": "regular", "color": None,
            "icon": None, "mesh": "/Game/01_Union/Asset/Character/Shadow/Mesh/SK_Shadow", "name_key": "shadow"}]


def main():
    args = sys.argv[1:]
    cmd = args[0]
    if not os.environ.get("AISP_TABLES") and cmd in ("gui-inspect", "gui-port"):
        emit(type="error", msg="Turn on True CSSE or Separate, Ai Skins! in BlueStar")
        return
    utocs = [a for a in args[1:] if a.endswith((".utoc", ".utoc.disabled"))
             and args[args.index(a) - 1] not in ("--extra", "--custom", "--out")]
    if cmd == "gui-classify":
        for u in utocs:
            skin = "Shadow" in u
            emit(type="classify", file=u, skin=skin,
                 slots=["/Game/01_Union/Asset/Character/Shadow/Mesh/SK_Shadow"] if skin else [])
        emit(type="done")
    elif cmd == "gui-mod-icons":
        if "--mods-dir" not in args:
            emit(type="error", msg="Couldn't find your BlueStar Mods folder.")
            return
        emit(type="done", icons={"Amy": {"icon": ICON, "src": 0, "model": True},
                                 "Sonic": {"icon": None, "src": 0, "model": True}})
    elif cmd == "gui-inspect":
        emit(type="inspect", data={"ok": True, "sources": [
            {"index": 0, "id": "Shadow", "racer": "Shadow", "label": "Shadow (Regular)", "slot": "regular",
             "icon": ICON, "game_icon": ICON, "mod_has_icon": True, "name_key": "shadow",
             "mesh": TARGETS[1]["mesh"], "targets": TARGETS[:1]},
            {"index": 1, "id": "AmyRacerColor01", "racer": "Amy", "label": "Amy (AI Skin 1)", "slot": "ai1",
             "icon": None, "game_icon": None, "mod_has_icon": False, "name_key": "amy_a1",
             "mesh": TARGETS[0]["mesh"], "targets": TARGETS[1:]}]})
    elif cmd == "gui-port":
        name = opt(args, "--out-name") or "Ported"
        out = Path(opt(args, "--mods-dir")) / name / name
        out.mkdir(parents=True, exist_ok=True)
        (out / "mod.ini").write_text(f'[Main]\nName = "{name}"\n')
        for ext in ("utoc", "ucas", "pak"):
            (out / f"z_Ported_P.{ext}").write_text("p")
        emit(type="log", msg="Copied SK_Amy")
        emit(type="done", out_dir=str(out), out_name=name, had_icons=True, copied=[], skipped=[])
    elif cmd == "gui-css-tables":
        emit(type="done", hashes=["ab" * 32])
    elif cmd == "gui-css-retarget":
        out = Path(opt(args, "--out"))
        for ext in ("utoc", "ucas"):
            out.with_suffix("." + ext).write_bytes(b"retargeted")
        emit(type="done")
    else:
        emit(type="error", msg="unknown command " + cmd)


main()
