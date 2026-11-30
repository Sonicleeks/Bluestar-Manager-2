"""Tips shown on the boot screen while Play gets the mods ready.

Two voices: an upbeat young inventor who built this launcher ("Tails" style) and a
grumbling evil genius who'd rather you used *his* (an "Eggman" style). Every line is
original and each one is a real tip about the app.
"""
from __future__ import annotations

import random

TAILS = "MILES 'TAILS' PROWER"
EGGMAN = "DR. EGGMAN"

TAILS_TIPS = [
    "Tip! Click or press any key and I'll skip the animation. I can't skip the real work though, that part's important!",
    "You can keep different loadouts as instances. One for racing, one for messing around. Switching is instant!",
    "Every download is stored once and hard-linked into ~mods, so two instances sharing a mod don't use twice the space.",
    "Mods at the top of the load order win. I name them 001-, 002-... so the game sees them in the right order.",
    "Got a mod with options? Hit Configure on the instance page and pick them, just like in Blue Star.",
    "Paste a whole list of GameBanana links into From links... and I'll install or update every one of them at once.",
    "Freeze a mod and update-all will leave it alone. Handy when a newer version breaks your favourite skin!",
    "Can't find a mod you put in by hand? Check the Not managed tab. Adopt it and it switches with your instances.",
    "Ctrl + and Ctrl - make the whole interface bigger or smaller. Ctrl 0 puts it back.",
    "The CSS order page shows your enabled mods' portraits on the character select. Drag them into any order you like!",
    "Export an instance as a .cwpack and a friend can import your exact setup. Way easier than sending ten links.",
    "Text changes from every enabled mod get merged into one pak, so mods that rename things don't fight each other.",
    "Settings has a search box at the top. Type 'font' or 'beam' and it'll jump right there.",
    "Voice packs can be installed side by side, and each one updates on its own. Pick as many as you want on the Files tab.",
    "If the game's running, I won't touch ~mods. Close it first and I'll swap everything in a flash.",
    "The Animation gallery lets you try every effect live before you use it. I spent way too long on those...",
    "Something broken after an update? Turn mods off one at a time with the switches. Process of elimination!",
    "Clean up unused files in Settings deletes downloads no instance uses anymore. Free space, zero effort!",
]

EGGMAN_TIPS = [
    "Hmph! That fox's launcher keeps every download in ONE store. Efficient. Annoyingly efficient.",
    "Fool! Don't edit mod.ini files by hand. Right-click, Edit mod.ini... it checks your work. Even I use it. Occasionally.",
    "You there! Two mods replacing the same racer? The one higher in the load order wins. Choose your champion wisely!",
    "Bah! Your mods won't install while the game is running. Close it, or my... I mean THEIR... files stay locked.",
    "A .cwpack holds your entire loadout. Share it with your minions. Er, friends.",
    "Frozen mods ignore Update all. A brilliant strategy! I'm stealing it for my robot army's firmware.",
    "Ohhh, you installed a mod with no .pak in it? It won't work. Read the mod page, genius. I always read the manual.",
    "Instances! Separate setups, switched in an instant. I'd have called it the Eggman Loadout Matrix, but nobody asks me.",
    "Downloads run in parallel! Turn it up in Settings. MORE THREADS! MORE POWER!",
    "That Not managed tab lists everything in ~mods the launcher didn't put there. Adopt them. Leave no file unconquered!",
    "Reduce motion turns off the fancy animations. Not that I'd ever skip MY dramatic entrances.",
    "Grr... the content store uses hard links, so switching instances costs no extra space. Why didn't I think of that?!",
    "Load order prefixes rename deployed mods 001-, 002-... Turn them off in Settings if you prefer chaos. I approve of chaos.",
    "Text changes need the game's base text. Point Settings at it or the launcher will complain. Loudly. Like me.",
    "Pick your own font in Settings. Might I suggest something bold? Something... imperial?",
    "The CSS order page needs True CSSE turned on in the instance. Do it, or the character select stays boring forever!",
]

STYLES = {"both": "Tails and Eggman", "tails": "Tails only", "eggman": "Eggman only", "off": "Off"}


def deck(style: str = "both", rng: random.Random | None = None) -> list[tuple[str, str]]:
    """A shuffled list of (speaker, line) for the chosen style; alternates voices when both are on."""
    rng = rng or random.Random()
    tails = [(TAILS, t) for t in TAILS_TIPS]
    egg = [(EGGMAN, t) for t in EGGMAN_TIPS]
    rng.shuffle(tails)
    rng.shuffle(egg)
    if style == "tails":
        return tails
    if style == "eggman":
        return egg
    if style == "off":
        return []
    first, second = (tails, egg) if rng.random() < 0.5 else (egg, tails)
    out: list[tuple[str, str]] = []
    for a, b in zip(first, second):
        out += [a, b]
    return out + first[len(second):] + second[len(first):]
