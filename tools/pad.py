"""Miles Electric style front end for build.bat.

build.bat hands every step to this script, which draws a Tails-style handheld
in the console, runs the real command with a spinner, chatters while it works
and keeps the full log in build\\pad.log.

    python tools/pad.py boot
    python tools/pad.py scan "Python 3.12"
    python tools/pad.py run STAGE "Title" -- command args...
    python tools/pad.py say STAGE
    python tools/pad.py done "dist\\BluestarManager2.exe"
    python tools/pad.py fail

Set PAD=plain (or pass `plain` to build.bat) for plain output; it's automatic
when the output isn't a console. Only the standard library is used, so it runs
before the build environment exists.

The device is the fan-favourite gadget from the Sonic series; the drawing and
all the lines here are original (no game text is used).
"""
from __future__ import annotations

import datetime
import os
import random
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "build" / "pad.log"
STATE = ROOT / "build" / "pad.state"

PLAIN = os.environ.get("PAD", "").lower() == "plain" or not sys.stdout.isatty()

# --------------------------------------------------------------------------- #
# console
# --------------------------------------------------------------------------- #
def _enable_vt() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if k.GetConsoleMode(h, ctypes.byref(mode)):
            k.SetConsoleMode(h, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:  # noqa: BLE001
        pass


try:
    sys.stdout.reconfigure(errors="replace")
except Exception:  # noqa: BLE001
    pass
_enable_vt()


def c(code: str, text: str) -> str:
    return text if PLAIN else f"\x1b[{code}m{text}\x1b[0m"


YEL, CYA, DIM, GRN, RED, WHT, MAG = "93", "96", "90", "92", "91", "97", "95"


def out(text: str = "", end: str = "\n") -> None:
    sys.stdout.write(text + end)
    sys.stdout.flush()


def pause(sec: float) -> None:
    if not PLAIN:
        time.sleep(sec)


def typed(text: str, color: str = WHT, speed: float = 0.012, prefix: str = "") -> None:
    if PLAIN:
        out(prefix + text)
        return
    sys.stdout.write(prefix)
    for ch in text:
        sys.stdout.write(c(color, ch))
        sys.stdout.flush()
        time.sleep(speed)
    out()


# --------------------------------------------------------------------------- #
# memory between steps (battery, start time)
# --------------------------------------------------------------------------- #
def load_state() -> dict:
    try:
        k, v = zip(*(line.split("=", 1) for line in STATE.read_text().splitlines() if "=" in line))
        return dict(zip(k, v))
    except Exception:  # noqa: BLE001
        return {}


def save_state(**kw) -> None:
    s = load_state()
    s.update({k: str(v) for k, v in kw.items()})
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text("\n".join(f"{k}={v}" for k, v in s.items()))


def battery(drain: int = 0) -> int:
    s = load_state()
    b = max(3, int(s.get("battery", "100")) - drain)
    save_state(battery=b)
    return b


def battery_icon(b: int) -> str:
    bars = max(0, min(5, round(b / 20)))
    col = GRN if b > 50 else YEL if b > 20 else RED
    return c(col, "[" + "|" * bars + " " * (5 - bars) + "]") + c(DIM, f" {b}%")


# --------------------------------------------------------------------------- #
# the device
# --------------------------------------------------------------------------- #
SCREEN_W = 34


def device(screen: list[str], antenna: bool = True) -> list[str]:
    """A wide yellow handheld: two glowing antennas, a d-pad left, buttons right, the screen in the middle."""
    inner = 6 + 1 + SCREEN_W + 1 + 7           # d-pad | screen | buttons
    ant = (9, inner - 11)                      # antenna columns inside the frame
    tip, rod = c(CYA if antenna else DIM, "()"), c(YEL, "||")
    body = lambda s: c(YEL, s)  # noqa: E731

    def at_antennas(fill: str, mark: str) -> str:
        row = ""
        for col in range(inner):
            if col in ant:
                row += mark
            elif col - 1 in ant:
                continue
            else:
                row += fill
        return row

    top = "".join(ch if ch != "#" else "" for ch in at_antennas(" ", "#"))
    lines = [
        "   " + at_antennas(" ", "##").replace("##", tip),
        "   " + at_antennas(" ", "##").replace("##", rod),
        "  " + body("." + at_antennas("-", "##").replace("##", "||") + "."),
    ]
    del top
    pad_l = [r" .--. ", r" |/\| ", r"<|  |>", r" |\/| ", r" '--' "]
    pad_r = ["  (Y)  ", "(X) (B)", "  (A)  ", "       ", " [===] "]
    rows = (screen + [""] * 5)[:5]
    for i, row in enumerate(rows):
        visible = re.sub(r"\x1b\[[0-9;]*m", "", row)
        fill = " " * max(0, SCREEN_W - len(visible))
        lines.append("  " + body("|") + c(DIM, pad_l[i]) + c(DIM, "|") + row + fill + c(DIM, "|")
                     + c(DIM, pad_r[i]) + body("|"))
    label = "MILES ELECTRIC  //  PAD-OS"
    lines += [
        "  " + body("|") + c(DIM, label.center(inner)) + body("|"),
        "  " + body("'" + "-" * inner + "'"),
    ]
    return lines


def draw(screen: list[str], antenna: bool = True, redraw: bool = False) -> None:
    lines = device(screen, antenna)
    if redraw and not PLAIN:
        sys.stdout.write(f"\x1b[{len(lines)}F")
    out("\n".join(lines))


def greeting() -> str:
    h = datetime.datetime.now().hour
    if h < 5:
        return "Burning the midnight oil again?"
    if h < 12:
        return "Morning! Workshop's open."
    if h < 18:
        return "Afternoon! Perfect flying weather."
    return "Evening shift in the hangar, huh?"


# --------------------------------------------------------------------------- #
# lines: what the PAD says at each stage (original lines)
# --------------------------------------------------------------------------- #
QUIPS = {
    "boot": [
        "Antennas up. Let's build something fast.",
        "Running diagnostics... all two tails accounted for.",
        "If this goes well, nobody has to know how many tries it took.",
        "Booting faster than a certain blue someone can say 'too slow'.",
    ],
    "scan": [
        "Radar ping! Found a Python in the area. The friendly kind.",
        "Scanning... target acquired. It's code, not a robot. Phew.",
        "Signal's strong. Somebody installed Python properly!",
    ],
    "venv": [
        "Clearing a spot on the workbench...",
        "A fresh hangar, just for this build. No borrowed parts.",
        "Laying out the toolbox. Wrenches left, screwdrivers right.",
    ],
    "deps": [
        "Ordering parts. Qt's the big crate, give it a sec.",
        "PySide6 is heavy. Like, Big-the-Cat's-fishing-gear heavy.",
        "Downloading over universal Wi-Fi. Every network's a friend.",
        "Tightening bolts on PyInstaller...",
        "Spare rings make great washers. Don't tell anyone.",
    ],
    "tests": [
        "Pre-flight checklist! Flaps, rudder, unit tests...",
        "Running the wind tunnel on every module.",
        "If something's broken, better we find it here than at 30,000 feet.",
        "Testing the load order. Top mod wins, as it should.",
    ],
    "build": [
        "Welding it all into one shiny .exe!",
        "Packing the Tornado's cargo hold. Fonts, icons, the works.",
        "Linking to the Tornado... control panel online.",
        "Folding a whole app into one file. Origami for engineers.",
        "Don't unplug me! I'm doing something really cool right now.",
        "Hologram projector says this looks great.",
    ],
    "cli": [
        "Building the command-line sidekick too.",
        "A tiny terminal buddy, coming right up.",
    ],
    "done": [
        "Built it. Ready to race!",
        "Another successful launch from the workshop!",
        "Flight log: zero crashes. Okay, zero *today*.",
        "Go on, open it! I wanna see the CSS order.",
    ],
    "fail": [
        "Uh oh. That's not supposed to smoke like that.",
        "Okay, small setback. Every inventor gets one... or ten.",
        "Hold on, I've seen this before. Let's check the log.",
    ],
    "wait": [
        "Still going... good engineering takes a moment.",
        "Calibrating... calibrating... yep, still calibrating.",
        "Reticulating rings.",
        "Polishing the antennas while we wait.",
        "Fun fact: two tails make an excellent propeller.",
        "Checking the radar. Nope, no badniks. We're good.",
        "Recharging. Who left the flashlight on?",
        "This would go faster with a Chaos Emerald, honestly.",
    ],
}


def quip(stage: str) -> str:
    return random.choice(QUIPS.get(stage, QUIPS["wait"]))


def say(stage: str) -> None:
    typed(quip(stage), CYA, prefix="  " + c(YEL, "PAD") + c(DIM, " > "))


# --------------------------------------------------------------------------- #
# commands
# --------------------------------------------------------------------------- #
def cmd_boot(_args) -> int:
    STATE.parent.mkdir(exist_ok=True)
    LOG.write_text("")
    save_state(battery=random.randint(88, 100), start=time.time())
    out()
    screen = ["", c(WHT, "     M I L E S   E L E C T R I C"), "", c(DIM, "        booting PAD-OS ..."), ""]
    draw(screen, antenna=True)
    if not PLAIN:
        for i in range(6):            # antennas blink while it powers up
            time.sleep(0.18)
            draw(screen, antenna=i % 2 == 1, redraw=True)
        for pct in range(0, 101, 10):
            bar = "#" * (pct // 10) + "." * (10 - pct // 10)
            screen[3] = c(DIM, "   booting PAD-OS ") + c(CYA, f"[{bar}]") + c(DIM, f" {pct:3d}%")
            draw(screen, redraw=True)
            time.sleep(0.05)
        screen[3] = c(GRN, "      * systems online *")
        screen[4] = c(DIM, "  ") + battery_icon(battery())
        draw(screen, redraw=True)
    out()
    typed(greeting(), WHT, prefix="  " + c(YEL, "PAD") + c(DIM, " > "))
    say("boot")
    out()
    return 0


def cmd_scan(args) -> int:
    found = " ".join(args) or "Python"
    if not PLAIN:
        sweep = "|/-\\"
        for i in range(16):
            sys.stdout.write("\r  " + c(CYA, f"(( {sweep[i % 4]} ))") + c(DIM, " radar sweep for Python") + "." * (i % 4) + "   ")
            sys.stdout.flush()
            time.sleep(0.07)
        sys.stdout.write("\r" + " " * 60 + "\r")
    out("  " + c(GRN, "[+]") + " Target locked: " + c(WHT, found))
    say("scan")
    out()
    return 0


def _stage_header(num: str, title: str) -> None:
    b = battery(random.randint(2, 6))
    out("  " + c(YEL, f"[{num}]") + " " + c(WHT, title) + "   " + battery_icon(b))


def cmd_run(args) -> int:
    if "--" not in args:
        out("usage: pad.py run STAGE NUM TITLE -- command...")
        return 2
    i = args.index("--")
    head, cmd = args[:i], args[i + 1:]
    stage, num, title = (head + ["", "", ""])[:3]
    _stage_header(num, title)
    say(stage)
    with LOG.open("a", encoding="utf-8", errors="replace") as log:
        log.write(f"\n===== [{num}] {title}: {' '.join(cmd)}\n")
        log.flush()
        t0 = time.time()
        if PLAIN:
            proc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT)
            code = proc.returncode
        else:
            proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
            code = _spin(proc, t0, title)
        took = time.time() - t0
    tail = _log_tail(40)
    if code == 0:
        extra = ""
        m = re.search(r"Ran (\d+) tests?", tail)
        if m:
            extra = c(DIM, "  ") + _wisp(f"{m.group(1)} tests passed")
        out("  " + c(GRN, "[OK]") + c(DIM, f" {title} ({took:.0f}s)") + extra)
        out()
    else:
        out("  " + c(RED, "[!!]") + f" {title} failed (exit {code}). Last lines of the log:")
        out(c(DIM, "\n".join("     " + ln for ln in tail.splitlines()[-25:])))
        out("  " + c(DIM, f"Full log: {LOG}"))
    return code


def _spin(proc: subprocess.Popen, t0: float, title: str) -> int:
    frames = ["(o    )", "( o   )", "(  o  )", "(   o )", "(    o)", "(   o )", "(  o  )", "( o   )"]
    msg = quip("wait")
    next_msg = time.time() + 6
    i = 0
    while proc.poll() is None:
        if time.time() > next_msg:
            msg, next_msg = quip("wait"), time.time() + random.uniform(5, 9)
        el = int(time.time() - t0)
        line = ("  " + c(CYA, frames[i % len(frames)]) + c(DIM, f" {el // 60:02d}:{el % 60:02d} ")
                + c(WHT, msg))
        sys.stdout.write("\r\x1b[2K" + line)
        sys.stdout.flush()
        i += 1
        time.sleep(0.09)
    sys.stdout.write("\r\x1b[2K")
    sys.stdout.flush()
    return proc.returncode


def _wisp(text: str) -> str:
    return c(MAG, text)


def _wisp_anim(text: str) -> None:
    """Text resolving out of binary, like the PAD's Wisp translator."""
    if PLAIN:
        out("  " + text)
        return
    scrambled = [random.choice("01") for _ in text]
    order = list(range(len(text)))
    random.shuffle(order)
    for n, idx in enumerate(order):
        scrambled[idx] = text[idx]
        if n % 2 == 0:
            sys.stdout.write("\r  " + c(MAG, "".join(scrambled)))
            sys.stdout.flush()
            time.sleep(0.015)
    out("\r  " + c(MAG, text))


def _log_tail(n: int) -> str:
    try:
        return "\n".join(LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-n:])
    except OSError:
        return ""


def cmd_say(args) -> int:
    say(args[0] if args else "wait")
    return 0


def cmd_done(args) -> int:
    s = load_state()
    took = time.time() - float(s.get("start", time.time()))
    out()
    screen = ["", c(GRN, "        BUILD COMPLETE!"), "",
              c(DIM, f"   flight {int(took) // 60}m {int(took) % 60:02d}s   ") + battery_icon(battery()), ""]
    draw(screen)
    out()
    _wisp_anim("  +  ".join(args) or "done")
    out()
    say("done")
    out()
    return 0


def cmd_fail(_args) -> int:
    out()
    screen = ["", c(RED, "        ! SYSTEM FAULT !"), "",
              c(DIM, "  check build\\pad.log for details"), ""]
    draw(screen, antenna=False)
    out()
    say("fail")
    out()
    return 0


COMMANDS = {"boot": cmd_boot, "scan": cmd_scan, "run": cmd_run, "say": cmd_say, "done": cmd_done, "fail": cmd_fail}

if __name__ == "__main__":
    a = sys.argv[1:]
    if not a or a[0] not in COMMANDS:
        print(__doc__)
        sys.exit(2)
    sys.exit(COMMANDS[a[0]](a[1:]))
