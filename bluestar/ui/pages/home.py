"""Home (port of pages/Index.vue): applied loadout, jump back in, what's new."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt

from ... import event, games
from ...api import gamebanana as gb
from ...util import fmt_ago
from ..app import Page
from ..controls import (Button, Card, HeroCard, IconLabel, IconTile, PlayButton, ResponsiveGrid, Scroll, hbox,
                        label, layout_opts)
from ..look import look
from .. import motion
from .common import ModTile
from ..images import prefetch


class HomePage(Page):
    title = "Home"
    nav = "home"

    def __init__(self, app, **kw):
        super().__init__(app, **kw)
        self.scroll = Scroll(fit_ok=True)
        fit = self.scroll.fit
        self.lay.addWidget(self.scroll)
        L = self.scroll.lay
        from .. import magic

        short = games.active().short
        L.addWidget(magic.WordRotate(["Welcome back", "Ready to play?", f"Your {short} loadouts",
                                      "Something new on GameBanana?"], "h1"))
        L.addWidget(label("Pick a loadout and press Play, or find something new on GameBanana.", "muted"))

        self.hero = HeroCard()
        self.hero_play = PlayButton()
        self.hero_play.clicked.connect(app.play_applied)
        L.addLayout(hbox(self.hero, self.hero_play, spacing=14))

        L.addLayout(self._section("Jump back in", "View library", lambda: app.navigate("library")))
        self.recent = ResponsiveGrid(min_col=layout_opts.card_width, max_cols=4, fit=fit)
        L.addWidget(self.recent)

        L.addLayout(self._section("New mods", "Discover", lambda: app.navigate("browse")))
        self.mods = ResponsiveGrid(min_col=250, max_cols=6, fit=fit)
        self.mods_msg = label("", "muted")
        self.mods_msg.setVisible(False)
        self.mods_skel = motion.Skeleton(kind="cards")
        L.addWidget(self.mods_msg)
        L.addWidget(self.mods_skel)
        L.addWidget(self.mods)

        L.addLayout(self._section("New sounds & voice lines", "Browse sounds",
                                  lambda: app.navigate("browse", section="Sound")))
        self.sounds = ResponsiveGrid(min_col=250, max_cols=6, fit=fit)
        self.sounds_skel = motion.Skeleton(kind="cards")
        L.addWidget(self.sounds_skel)
        L.addWidget(self.sounds)
        if not fit:
            L.addStretch(1)

        self.render_recent()
        flagged_ok = self.core.settings.show_flagged_previews

        def feed(model):        # the page of mods plus their previews, so the cards appear complete
            pg = gb.browse(1, "new", model=model)
            urls = [m.thumbnail for m in pg.items[:12] if m.thumbnail and (not m.flagged or flagged_ok)
                    and not app.images.has(m.thumbnail)]
            return pg, prefetch(urls)

        app.run_bg(lambda: feed("Mod"), lambda res: self._feed(self.mods, *res), quiet=True,
                   on_error=self._feed_failed)
        app.run_bg(lambda: feed("Sound"), lambda res: self._feed(self.sounds, *res), quiet=True,
                   on_error=lambda e: self.sounds_skel.setVisible(False))

    SECTION_ICONS = {"Jump back in": "history", "New mods": "new_releases", "New sounds & voice lines": "graphic_eq"}

    def _section(self, title, link, fn):
        b = Button(link, kind="ghost", height=32, icon={"View library": "grid_view", "Discover": "explore",
                                                        "Browse sounds": "graphic_eq"}.get(link))
        b.clicked.connect(fn)
        return hbox(IconLabel(self.SECTION_ICONS.get(title, "star"), title, "h2", color="brand", size=24), None, b)

    def render_recent(self) -> None:
        im = self.core.instances
        aid = im.applied_id
        if aid:
            inst = im.get(aid)
            self.hero.setText(f"<b style='font-size:15pt'>{inst.name}</b><br>"
                              f"Applied now · {inst.enabled_count} of {inst.content_count} mods on"
                              + (f" · <span style='color:#1bd96a'>{inst.update_count} update(s)</span>"
                                 if inst.update_count else ""))
        else:
            self.hero.setText("<b style='font-size:15pt'>Vanilla</b><br>No instance applied - press Play on one "
                              f"to put its mods in {games.active().mods_label}.")
        cards = []
        for inst in im.list()[:8]:
            card = Card(vertical=False, clickable=True)
            if layout_opts.card_height:
                card.setFixedHeight(look().px(layout_opts.card_height))
            card.lay.addWidget(IconTile(inst.name, 52))
            col = label(f"<b>{inst.name}</b><br><span style='font-size:9pt'>{inst.content_count} mods · "
                        f"{'played ' + fmt_ago(inst.last_played) if inst.last_played else 'never played'}"
                        f"{' · ● applied' if inst.applied else ''}</span>")
            col.setTextFormat(Qt.RichText)
            card.lay.addWidget(col, 1)
            play = Button("Play", kind="brand", icon="play_arrow", filled=True)
            play.clicked.connect(lambda _=False, i=inst.id: self.app.play(i))
            card.lay.addWidget(play)
            card.on_click = lambda i=inst.id: self.app.navigate("instance", instance_id=i)
            if inst.applied:
                from .. import magic

                if magic.fx.beam:
                    card._beam = magic.BorderBeam(card)
            cards.append(card)
        self.recent.set_widgets(cards)

    def _feed_failed(self, e: Exception) -> None:
        self.mods_skel.setVisible(False)
        self.mods_msg.setText(f"Couldn't load GameBanana: {e}")
        self.mods_msg.setVisible(True)

    def _feed(self, grid: ResponsiveGrid, page: gb.Page, images: Optional[dict] = None) -> None:
        self.app.images.prime(images or {})
        (self.mods_skel if grid is self.mods else self.sounds_skel).setVisible(False)
        tiles = [ModTile(self.app, m, lambda m=m: self.app.navigate("project", model=m.model, mod_id=m.id))
                 for m in page.items[:12]]
        grid.set_widgets(tiles)
        from .. import transitions

        transitions.settle(self.scroll.viewport(), self.scroll.body)   # final sizes before the first frame

    def on_event(self, kind, payload):
        if kind in (event.INSTANCE_CREATED, event.INSTANCE_EDITED, event.INSTANCE_REMOVED,
                    event.INSTANCE_APPLIED, event.CONTENT_CHANGED):
            self.render_recent()
