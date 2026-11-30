"""Project page (Description / Files / Gallery). Files can be multi-selected, e.g. several voice packs."""
from __future__ import annotations

import webbrowser
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QTabWidget, QTextBrowser, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from ... import event, games
from ...api import gamebanana as gb
from ...util import fmt_ago, fmt_count, fmt_date, fmt_size
from ..app import Page
from ..controls import Button, Card, Gallery, OutlineButton, Scroll, Thumb, hbox, label
from ..icons import icon
from ..look import look
from .common import TargetPicker, install_files

COL_FILE, COL_SIZE, COL_DATE, COL_DL, COL_NOTES = range(5)


class ProjectPage(Page):
    title = "Mod"
    nav = "browse"

    def __init__(self, app, model: str = "Mod", mod_id: int = 0, target_id: Optional[str] = None, **kw):
        super().__init__(app, **kw)
        self.model, self.mod_id = model, mod_id
        self.d: Optional[gb.ModDetails] = None
        self._pixmaps: list = []

        head = Card(vertical=False, padding=16)
        self.thumb = Thumb(240, 135, text="")
        head.lay.addWidget(self.thumb)
        info = QVBoxLayout()
        self.name_lbl = label("Loading…", "h1", wrap=True)
        self.summary_lbl = label("", wrap=True)
        self.meta_lbl = label("", "muted", wrap=True)
        self.warn_lbl = label("", "orange", wrap=True)
        for w in (self.name_lbl, self.summary_lbl, self.meta_lbl, self.warn_lbl):
            info.addWidget(w)
        self.audio_slot = QVBoxLayout()          # the sound's preview player, once the details arrive
        info.addLayout(self.audio_slot)
        info.addStretch(1)
        head.lay.addLayout(info, 1)
        acts = QVBoxLayout()
        self.install_btn = Button("Install", kind="brand", icon="download")
        self.install_btn.setEnabled(False)
        self.install_btn.clicked.connect(self.install_latest)
        self.state_lbl = label("", "green")
        page_btn = Button("Open on GameBanana", kind="ghost", icon="open_in_new")
        page_btn.clicked.connect(lambda: self.d and webbrowser.open(self.d.url))
        for w in (self.install_btn, self.state_lbl, page_btn):
            acts.addWidget(w)
        acts.addStretch(1)
        head.lay.addLayout(acts)
        self.lay.addWidget(head)

        self.target = TargetPicker(app, target_id)
        self.target.changed.connect(lambda _t: self._update_state())
        self.lay.addWidget(self.target)

        self.tabs = QTabWidget()

        from .. import transitions

        transitions.attach_tabs(self.tabs)
        self.lay.addWidget(self.tabs, 1)
        self.desc = QTextBrowser()
        self.desc.setOpenExternalLinks(True)
        self.tabs.addTab(self.desc, icon("description"), "Description")

        files = QWidget()
        fl = QVBoxLayout(files)
        fl.setContentsMargins(0, look().px(8), 0, 0)
        fl.addWidget(label("Tick several files to install them all - handy for voice mods that have one file per "
                           "class. Double-click a file to install just that one.", "muted", wrap=True))
        self.files = QTreeWidget()
        self.files.setHeaderLabels(["File", "Size", "Published", "Downloads", "Notes"])
        self.files.setRootIsDecorated(False)
        self.files.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.files.itemDoubleClicked.connect(lambda item, _c: self._install_items([item]))
        self.files.itemChanged.connect(lambda *_: self._update_files_bar())
        fl.addWidget(self.files, 1)
        self.sel_all = OutlineButton("Select all", icon="select_all")
        self.sel_all.clicked.connect(lambda: self._check_all(True))
        self.sel_none = Button("Select none", kind="ghost", icon="deselect")
        self.sel_none.clicked.connect(lambda: self._check_all(False))
        self.install_checked = Button("Install checked files", kind="brand", icon="download")
        self.install_checked.clicked.connect(self.install_checked_files)
        fl.addLayout(hbox(self.sel_all, self.sel_none, None, self.install_checked))
        self.tabs.addTab(files, icon("inventory_2"), "Files")

        self.gallery = Scroll()
        self.tabs.addTab(self.gallery, icon("image"), "Gallery")

        app.run_bg(lambda: self.core.cache.details(mod_id, model), self.render, status="Loading…")

    def _add_videos(self, urls: list) -> None:
        """A Videos tab: YouTube links play right here (QtWebEngine), others open in the browser."""
        from ..audio import VideoCard

        tab = Scroll(spacing=12)
        self.video_cards = []
        for u in urls[:8]:
            card = VideoCard(self.app, u)
            self.video_cards.append(card)
            tab.lay.addWidget(card)
        tab.lay.addStretch(1)
        self._videos_tab = tab
        self.tabs.addTab(tab, icon("play_arrow"), f"Videos ({len(urls)})")

    def hideEvent(self, e) -> None:
        for c in getattr(self, "video_cards", []):
            c.stop()
        super().hideEvent(e)

    def render(self, d: gb.ModDetails) -> None:
        self.d = d
        self.app.title_lbl.setText(d.name)
        self.name_lbl.setText(d.name)
        self.summary_lbl.setText(d.summary)
        meta = [f"by {d.submitter}" if d.submitter else "", "Sound" if d.model == "Sound" else d.category,
                f"updated {fmt_ago(d.date_updated)}", f"{fmt_count(d.downloads)} downloads", f"{fmt_count(d.likes)} likes",
                f"v{d.version}" if d.version else "", f"{len(d.files)} file(s)"]
        self.meta_lbl.setText("  ·  ".join(x for x in meta if x))
        warn = []
        if d.obsolete:
            warn.append("⚠ Marked obsolete by its author.")
        if d.game_id and d.game_id != games.active().gb_game_id:
            warn.append(f"⚠ This isn't listed as a {games.active().name} mod.")
        if not d.files:
            warn.append("⚠ No downloadable files - it may be hosted elsewhere, see its page.")
        self.warn_lbl.setText("  ".join(warn))
        self.warn_lbl.setVisible(bool(warn))
        self.desc.setPlainText((d.summary + "\n\n" if d.summary else "") + (d.description or "(no description)"))
        if d.audio_url and not getattr(self, "_audio_bar", None):
            from ..audio import PreviewBar

            self._audio_bar = PreviewBar(d.audio_url)
            self.audio_slot.addWidget(self._audio_bar)
        if d.videos and not getattr(self, "_videos_tab", None):
            self._add_videos(d.videos)

        self.files.blockSignals(True)
        self.files.clear()
        latest = d.latest_file
        for f in sorted(d.files, key=lambda f: (-f.date_added, -f.id)):
            item = QTreeWidgetItem([f.filename, fmt_size(f.size), fmt_date(f.date_added), str(f.downloads),
                                    f.description[:100]])
            item.setData(COL_FILE, Qt.UserRole, f.id)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(COL_FILE, Qt.Checked if latest and f.id == latest.id else Qt.Unchecked)
            self.files.addTopLevelItem(item)
        for col, w in ((COL_FILE, 320), (COL_SIZE, 90), (COL_DATE, 110), (COL_DL, 100)):
            self.files.setColumnWidth(col, look().px(w))
        self.files.blockSignals(False)
        self._update_files_bar()
        if len(d.files) > 1:
            self.tabs.setTabText(1, f"Files ({len(d.files)})")

        show = not d.flagged or self.core.settings.show_flagged_previews
        if show and d.images:
            self.app.images.load(d.images[0], self.thumb.set_source)
            for url in d.images[:12]:
                self.app.images.load(url, self._add_gallery_image)
        elif d.flagged and not show:
            self.gallery.lay.addWidget(label("Previews are hidden for content with a warning (change this in "
                                             "Settings).", "muted"))
        self._update_state()

    def _add_gallery_image(self, pm) -> None:
        self._pixmaps.append(pm)
        want = min(len(self.d.images), 12) if self.d else 0
        if len(self._pixmaps) == want:
            if want >= 3:
                # the slideshow is laid out at one size: fit it to the space there is (up to 760 x 300)
                lk = look()
                room = max(320, int((self.gallery.viewport().width() - lk.px(24)) / max(0.1, lk.factor)))
                gw = min(760, room)
                self.gallery.lay.addWidget(Gallery(self._pixmaps, width=gw, height=int(300 * gw / 760)), 0,
                                           Qt.AlignHCenter)
            for p in self._pixmaps:
                t = Thumb(760, 428, fluid=True)
                t.set_source(p)
                self.gallery.lay.addWidget(t, 0, Qt.AlignHCenter)
            self.gallery.lay.addStretch(1)

    # ---- state & installing ---------------------------------------------- #
    def _update_state(self) -> None:
        if not self.d:
            return
        target = self.target.target_id
        key = f"{self.d.model}:{self.d.id}"
        items = [i for i in self.core.instances.content(target) if i.project_key == key] if target else []
        latest = self.d.latest_file
        if items:
            have = {i.version_id for i in items}
            if latest and latest.id not in have and len(items) == 1:
                self.install_btn.setText("Update")
                self.state_lbl.setText(f"Installed: {items[0].version_name}")
            else:
                self.install_btn.setText("Reinstall")
                self.state_lbl.setText(f"Installed ({len(items)} file{'s' if len(items) > 1 else ''})")
        else:
            self.install_btn.setText("Install")
            self.state_lbl.setText("")
        self.install_btn.setEnabled(bool(self.d.files))

    def _checked_items(self) -> list[QTreeWidgetItem]:
        return [self.files.topLevelItem(i) for i in range(self.files.topLevelItemCount())
                if self.files.topLevelItem(i).checkState(COL_FILE) == Qt.Checked]

    def _check_all(self, on: bool) -> None:
        for i in range(self.files.topLevelItemCount()):
            self.files.topLevelItem(i).setCheckState(COL_FILE, Qt.Checked if on else Qt.Unchecked)

    def _update_files_bar(self) -> None:
        n = len(self._checked_items())
        self.install_checked.setText(f"Install {n} checked file{'s' if n != 1 else ''}" if n else
                                     "Install checked files")
        self.install_checked.setEnabled(n > 0)

    def _files_for(self, items) -> list[gb.FileInfo]:
        ids = {it.data(COL_FILE, Qt.UserRole) for it in items}
        return [f for f in self.d.files if f.id in ids] if self.d else []

    def _install_items(self, items) -> None:
        files = self._files_for(items)
        if files and self.app.ensure_game():
            # several files of one mod are kept side by side; one file replaces the installed version
            install_files(self.app, self.target.target_id, self.d, files, lambda _i: self._update_state(),
                          keep_siblings=True)

    def install_checked_files(self) -> None:
        self._install_items(self._checked_items())

    def install_latest(self) -> None:
        if self.d and self.d.latest_file:
            install_files(self.app, self.target.target_id, self.d, [self.d.latest_file],
                          lambda _i: self._update_state())

    def on_event(self, kind, payload):
        if kind == event.CONTENT_CHANGED:
            self._update_state()
        elif kind in (event.INSTANCE_CREATED, event.INSTANCE_REMOVED, event.INSTANCE_EDITED):
            self.target.reload(self.target.target_id)
            self._update_state()
