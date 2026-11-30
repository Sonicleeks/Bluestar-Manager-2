"""App settings (port of app-lib state/settings.rs)."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields

from .db import Database

THEMES = ("dark", "light", "oled")


@dataclass
class Settings:
    theme: str = "dark"
    game_path: str = ""
    launch_args: str = ""
    max_concurrent_downloads: int = 3
    show_flagged_previews: bool = False
    ui_scale: float = 1.0               # Ctrl +/- in the app
    auto_scale: bool = True             # grow/shrink buttons & text with the window size
    content_store_dir: str = ""
    applied_instance_id: str = ""      # the instance currently deployed to the mods folder
    install_target_id: str = ""        # default instance for "Install" in Discover
    mods_dir_override: str = ""         # use this folder instead of the game's default mods folder
    settings_collapsed: list = field(default_factory=list)   # Settings sections folded shut (by title)
    local_by_folder: bool = False       # Local files: list whole mod folders instead of .pak sets
    scan_dirs: list = field(default_factory=list)  # folders to read for local mod files (.pak sets / archives)
    boot_animation: bool = True         # play the boot animation when pressing Play
    boot_color: str = "phosphor"        # phosphor | amber | accent
    boot_speed: float = 1.0
    boot_tips: str = "both"            # tips on the boot screen: both | tails | eggman | off
    ui_font: str = "bundled"            # bundled (Inter) | Rubik | Nunito | Space Grotesk | Orbitron | system | custom
    custom_font_family: str = ""        # "Your own font…": an installed font family
    custom_font_file: str = ""          # ... or a .ttf / .otf / .ttc file
    reduce_motion: bool = False         # swap movement for instant changes / simple fades
    celebrations: bool = True           # confetti after big installs and updates
    page_transition: str = "slide"      # slide | fade | rise | scale | none  (transitions.dev styles)
    page_distance: int = 8              # how far pages travel, px
    transition_speed: float = 1.0       # multiplies every transition's duration
    button_feedback: str = "press"      # press | pop | none
    tab_transitions: bool = True
    tab_style: str = "crossfade"        # crossfade | fade | slide | push | rise | drop | zoom | flip | none
    dialog_fade: bool = True
    color_theme: str = "classic"        # one of the 20 themes (theme above = dark / light / oled mode)
    backdrop: str = "theme"             # animated background: theme (the theme's own) | none | hbc | waves | ...
    backdrop_fps: int = -1              # -1 = the app's frame rate, 0 = still picture
    smooth_scroll: bool = True          # the mouse wheel glides instead of jumping
    anim_fps: int = 60                  # frame rate of every frame-by-frame animation
    bubbles: int = 0                    # Homebrew bubbles: 0 = follow the time of day (4 to 20)
    bubble_pop: bool = True             # click a bubble to pop it
    backdrop_waves: bool = True
    fit_window: bool = False            # Home / Library fit the window: no scrolling, cards page instead
    loadout_card_width: int = 330       # loadout (instance) cards on Home / Library, px at 100% scale
    loadout_card_height: int = 0        # 0 = as tall as their content
    play_style: str = "glow"            # glow (rainbow ring) | solid | gradient
    play_gradient: str = "accent"       # preset name, or "custom" (play_color1 -> play_color2)
    play_color1: str = "#e5843f"
    play_color2: str = "#ff3d6e"
    play_gradient_dir: str = "horizontal"  # horizontal | diagonal | vertical
    play_animated: bool = True          # the gradient slides along
    play_size: str = "medium"           # small | medium | large | huge
    play_width: str = "auto"            # auto | wide | extra
    icon_set: str = "lucide"            # material | lucide | tabler | phosphor
    icon_anim: str = "semantic"         # icon animations on hover/click: semantic | pop | none
    icon_anim_hover: bool = True        # also play them on hover (always on click)
    nav_hover: bool = True              # rail buttons light up under the mouse
    nav_indicator: str = "bar"          # current page in the rail: bar | pill | none
    menu_anim: str = "morph"            # Collapse button: morph | spin | fade | none (X <-> three bars)
    menu_text_morph: bool = True        # "Collapse" <-> "Expand" morphs letter by letter
    feel: str = "smooth"                # spring preset for buttons, toggles, pop-ins (Motion springs)
    feel_stiffness: float = 170.0       # used when feel == "custom"
    feel_damping: float = 26.0
    feel_mass: float = 1.0
    entrance: str = "blurfade"          # how cards/rows appear: blurfade | fade | slideup | scale | pop | none
    entrance_stagger: int = 40          # ms between items
    click_effect: str = "ripple"        # ripple | sparkle | both | none
    card_hover: str = "spotlight"       # spotlight | glow | none  (Magic card)
    title_effect: str = "scramble"      # scramble | typing | blurfade | none
    banner_bg: str = "particles"        # particles | meteors | retrogrid | dots | ripple | flicker | none
    shimmer: bool = True                # shimmer on the Play button
    border_beam: bool = True            # border beam round the applied instance
    dock_rail: bool = True              # rail icons magnify on hover (dock)
    number_ticker: bool = True          # numbers count on a spring
    pulse_play: bool = False            # Play button pulses gently
    config_anim: bool = True            # animations in the Configure dialog and while saving options
    loader_style: str = "typing"        # loading animation (loaders.LOADERS): typing | spinner | device | liquid | ...
    loader_speed: float = 1.0           # 0.5 - 2x
    loader_size: float = 1.0            # 0.8 - 1.7x
    status_loader: bool = False         # the status bar shows the loading animation instead of the equaliser
    progress_style: str = "ring"        # progress while saving options: ring | bubble | roulette | glowdots | pencil
    check_style: str = "circle"         # the saved check: circle | pencil | roulette | glowdots
    beam_colors: str = "magic"          # beams' colours: magic | accent | aurora | fire | ice | rainbow
    beam_shimmer: bool = True           # a glint runs along the border beam and the mod -> game beam
    hover_glow: bool = True             # options (Configure) shimmer inside and glow outside under the mouse
    glow_intensity: float = 0.6
    glow_blur: float = 12.0             # px
    glow_range: float = 8.0             # px
    crt_overlay: bool = False           # scanlines + a rolling line over the whole window (HEROS terminal)
    shimmer_style: str = "glint"        # Play button shimmer: glint (Magic UI) | conic (simeydotme) | both
    notify_style: str = "toast"         # notifications: toast | xbox (internette) | achievement (djekl)
    notify_color: str = "accent"        # accent, or one of the Xbox pen's colours (#rrggbb)
    notify_media: str = "icon"          # the round logo: icon | picture | none
    notify_icon: str = "trophy"
    notify_picture: str = ""            # your own picture for the logo
    notify_seconds: float = 4.5         # how long it stays open
    notify_position: str = "bottom"     # bottom | top | topright
    notify_title: str = ""              # first line ("" = the app's name / "Achievement unlocked")
    notify_logo: bool = True            # show the trophy / icon / picture in the circle
    notify_ease: str = "smooth"         # how the pop-ups tween: smooth | bouncy | snappy | gentle | linear | feel
    notify_speed: float = 1.0
    hide_download_warnings: bool = False   # no "install anyway?" prompts or problem pop-ups when downloading
    hide_scan_warnings: bool = False       # also skip GameBanana's file-scan warning (installs flagged files)
    hide_launch_warnings: bool = False     # no warning pop-ups / confirmations when launching the game
    text_warnings: str = "show"            # text-change warnings: show | hide (status bar + list) | ignore
    sevenzip_path: str = ""             # 7z.exe ("" = find it automatically)
    rar_path: str = ""                  # UnRAR.exe / Rar.exe (WinRAR) / unrar / unar ("" = find it automatically)
    rar_prefer: str = "auto"            # which opens .rar first: auto (7-Zip, then RAR) | 7zip | rar
    load_order_prefix: bool = True      # name deployed mods 001-, 002-… so the game loads them in priority order
    text_merge: bool = True             # CrossWorlds: merge mods' text .json files into a text pak
    text_base_dir: str = ""             # where the game's base Game.locres files are ("" = look for Blue Star's)
    repak_path: str = ""                # optional repak.exe for the text pak (built-in writer otherwise)
    retoc_path: str = ""                # retoc.exe for packing .uasset edits into .utoc/.ucas/.pak
    retoc_version: str = ""             # e.g. UE5_4 ("" = guess from the assets)
    retoc_extra: str = ""               # extra retoc arguments, like UAssetGUI's setting
    animswap_out_dir: str = ""          # where the Animation Swapper writes its files
    # ---- CSS & Character Swapper (Crossworld Skin & CSS Manager by NaruBag) ----
    css_install_dir: str = ""           # its folder ("" = find it)
    css_instance_id: str = ""           # instance whose mods it reads ("" = the applied one)
    css_order: list = field(default_factory=list)      # character select order (roster keys)
    css_hidden: list = field(default_factory=list)     # AI racers kept in their character's pop-up
    css_hidden_set: bool = False        # css_hidden has been chosen (else the tool's default)
    css_labels: dict = field(default_factory=dict)     # your own names for racers in the editor
    css_cols: int = 15                  # grid layout: 15 (full view) | 9 (CSSE 9 column) | 8 (scrollbar)
    css_pin_eva: bool = False           # keep Rei & Asuka in the last two slots
    css_show_mod_chars: bool = True     # show your enabled mods' characters on the slots and the grid
    css_portraits: str = "auto"         # racer tiles your enabled mods replace: auto | icon | preview | game
    css_only_enabled: bool = True       # the swapper lists only enabled mods
    css_hover: str = "lift"             # tile hover: lift | glow | none
    css_drag: str = "lift"              # dragged tile: lift (grows, shadow) | ghost (see-through) | plain
    css_reorder: str = "spring"         # tiles making room: spring | glide | fade | none
    css_drop: str = "pop"               # when a tile lands / a slot takes a character: pop | ripple | none
    css_swap_fx: str = "beam"           # after a swap: beam | sparkle | both | none
    css_entrance: str = "cascade"       # tiles appearing: cascade | wave | none
    css_select_pulse: bool = True       # the selected tile's ring breathes
    css_anim_speed: float = 1.0

    @classmethod
    def load(cls, db: Database) -> "Settings":
        s = cls()
        known = {f.name: f for f in fields(cls)}
        for row in db.all("SELECT key, value FROM settings"):
            if row["key"] in known:
                try:
                    setattr(s, row["key"], json.loads(row["value"]))
                except ValueError:
                    pass
        if s.theme not in THEMES:
            s.theme = "dark"
        s.max_concurrent_downloads = max(1, min(10, int(s.max_concurrent_downloads or 3)))
        if not isinstance(s.scan_dirs, list):
            s.scan_dirs = []
        if s.boot_tips not in ("both", "tails", "eggman", "off"):
            s.boot_tips = "both"
        if s.boot_color not in ("phosphor", "amber", "accent"):
            s.boot_color = "phosphor"
        try:
            s.boot_speed = max(0.25, min(4.0, float(s.boot_speed)))
        except (TypeError, ValueError):
            s.boot_speed = 1.0
        try:
            s.ui_scale = max(0.6, min(2.5, float(s.ui_scale)))
        except (TypeError, ValueError):
            s.ui_scale = 1.0
        return s

    def save(self, db: Database) -> None:
        with db.transaction() as tx:
            for k, v in asdict(self).items():
                tx.execute("INSERT INTO settings(key, value) VALUES(?, ?) "
                           "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (k, json.dumps(v)))
