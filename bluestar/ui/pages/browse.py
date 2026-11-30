"""Discover (port of browse-page.vue) with multi-select, batch install and a Sounds & voice section."""
from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import QComboBox, QInputDialog, QMessageBox

from ... import event
from ...api import gamebanana as gb
from ..app import Page
from ..controls import Button, Choice, OutlineButton, Scroll, SearchEdit, hbox, label
from ..images import prefetch
from .. import loaders, motion
from ..look import look
from .common import ProjectRow, TargetPicker, install_batch, quick_install

SECTION_BY_MODEL = {v: k for k, v in gb.SECTIONS.items()}
# GameBanana sorts the feed itself for these...
SERVER_SORTS = dict(gb.SUBFEED_SORTS)
# ...and these re-order whatever is loaded on the current page (GameBanana's API doesn't offer them).
PAGE_SORTS = {
    "Most liked (this page)": lambda m: -m.likes,
    "Most viewed (this page)": lambda m: -m.views,
    "Recently updated (this page)": lambda m: -m.date_updated,
    "Name A–Z (this page)": lambda m: m.name.lower(),
    "Name Z–A (this page)": lambda m: m.name.lower(),
}
REVERSED = {"Name Z–A (this page)"}


class BrowsePage(Page):
    title = "Discover"
    nav = "browse"
    _categories: dict[str, list] = {}  # cached per section

    def __init__(self, app, query: str = "", target_id: Optional[str] = None, section: str = "Mod", **kw):
        super().__init__(app, **kw)
        self.model = section if section in gb.SUPPORTED_MODELS else "Mod"
        self.mode: tuple = ("search", query) if len(query) >= 2 else ("feed",)
        self.page_no = 1
        self.token = 0
        self.cat_ids: dict[int, int] = {}
        self.selected: dict[str, gb.ModSummary] = {}   # key -> summary, kept across pages
        self.rows: dict[str, ProjectRow] = {}

        # ---- toolbar ---------------------------------------------------- #
        self.section = Choice(self, list(gb.SECTIONS), SECTION_BY_MODEL[self.model], width=200)
        self.section.changed.connect(self.change_section)
        self.q = SearchEdit("Search GameBanana…", width=280)
        self.q.setText(query)
        self.q.returnPressed.connect(self.search)
        search = Button("Search", kind="brand", icon="search")
        search.clicked.connect(self.search)
        self.sort = Choice(self, [*SERVER_SORTS, *PAGE_SORTS], width=230)
        self.sort.changed.connect(self.change_sort)
        self.last_page: Optional[gb.Page] = None
        self.cat = QComboBox()
        self.cat.setMinimumWidth(look().px(200))
        self.cat.addItem("All categories", 0)
        self.cat.activated.connect(lambda _i: self.category())
        url = Button("Open URL…", kind="ghost", icon="link")
        url.clicked.connect(self.open_url)
        links = OutlineButton("From links…", icon="link")
        links.clicked.connect(self.from_links)
        self.lay.addLayout(hbox(self.section, self.q, search, label("Sort", "muted"), self.sort,
                                self.cat, None, links, url))

        self.target = TargetPicker(app, target_id)
        self.target.changed.connect(lambda _t: self.load())

        # ---- selection bar ---------------------------------------------- #
        self.sel_lbl = label("", "brand")
        self.install_sel = Button("Install selected", kind="brand", icon="download")
        self.install_sel.clicked.connect(self.install_selected)
        self.select_page = OutlineButton("Select all on page", icon="select_all")
        self.select_page.clicked.connect(self.select_all_on_page)
        self.clear_sel = Button("Clear selection", kind="ghost", icon="deselect")
        self.clear_sel.clicked.connect(self.clear_selection)
        self.lay.addLayout(hbox(self.target, None, self.sel_lbl, self.select_page, self.clear_sel, self.install_sel))

        self.results = Scroll(spacing=8)
        self.lay.addWidget(self.results, 1)

        self.prev = OutlineButton("Previous", icon="arrow_back")
        self.prev.clicked.connect(lambda: self.turn(-1))
        self.next = OutlineButton("Next", icon="open_in_new")
        self.next.clicked.connect(lambda: self.turn(1))
        self.page_lbl = label("", "muted")
        self.lay.addLayout(hbox(self.prev, self.page_lbl, self.next, None))

        self._load_categories()
        self._update_selection_bar()
        self.load()
        self.q.setFocus()

    # ---- sections & categories ------------------------------------------ #
    def change_section(self, text: str) -> None:
        self.model = gb.SECTIONS.get(text, "Mod")
        self.q.setText("")
        self.mode, self.page_no = ("feed",), 1
        self._load_categories()
        self.load()

    def _load_categories(self) -> None:
        model = self.model
        if model in BrowsePage._categories:
            self._fill_categories(BrowsePage._categories[model])
        else:
            self.cat.clear()
            self.cat.addItem("All categories", 0)
            self.app.run_bg(lambda: gb.get_categories(model=model),
                            lambda cats: self._got_categories(model, cats), quiet=True, on_error=lambda e: None)

    def _got_categories(self, model: str, cats: list) -> None:
        BrowsePage._categories[model] = cats
        if model == self.model:
            self._fill_categories(cats)

    def _fill_categories(self, cats: list) -> None:
        self.cat.blockSignals(True)
        self.cat.clear()
        self.cat.addItem("All categories", 0)
        by_id = {c.id: c for c in cats}
        for c in sorted(cats, key=lambda c: ((by_id[c.parent_id].name if c.parent_id in by_id else c.name).lower(),
                                             c.parent_id in by_id, c.name.lower())):
            text = ("   › " if c.parent_id in by_id else "") + c.name + (f"  ({c.count})" if c.count else "")
            self.cat.addItem(text, c.id)
        self.cat.blockSignals(False)

    # ---- modes ----------------------------------------------------------- #
    def search(self) -> None:
        q = self.q.text().strip()
        if not q:
            return self.feed()
        if len(q) < 2:
            QMessageBox.information(self, "Search", "Type at least 2 characters.")
            return
        self.cat.setCurrentIndex(0)
        self.mode, self.page_no = ("search", q), 1
        self.load()

    def feed(self) -> None:
        self.q.setText("")
        self.cat.setCurrentIndex(0)
        self.mode, self.page_no = ("feed",), 1
        self.load()

    def category(self) -> None:
        cid = self.cat.currentData()
        if not cid:
            return self.feed()
        self.q.setText("")
        self.mode, self.page_no = ("cat", cid), 1
        self.load()

    def change_sort(self, text: str) -> None:
        if text in PAGE_SORTS:
            if self.last_page is not None:
                self.render(self.last_page)
        else:
            self.feed()

    def from_links(self) -> None:
        from ..dialogs import LinksDialog, show_links_report

        target = self.target.target_id
        if not target or not self.app.ensure_game():
            return
        dlg = LinksDialog(self.app, self.core.instances.get(target).name)
        if dlg.exec() and dlg.result_value:
            text, install_new = dlg.result_value
            self.app.mutate(lambda: self.core.instances.apply_links(target, text, install_new, self.app.step_cb()),
                            lambda rep: (show_links_report(self.app, rep), self.load()),
                            status="Installing & updating from links…")

    def turn(self, delta: int) -> None:
        self.page_no = max(1, self.page_no + delta)
        self.load()

    def open_url(self) -> None:
        text, ok = QInputDialog.getText(self, "Open", "Paste a GameBanana mod/sound URL or ID:")
        if not ok or not text:
            return
        ref = gb.parse_mod_ref(text)
        if not ref:
            QMessageBox.warning(self, "Open", "That doesn't look like a gamebanana.com/mods/… or /sounds/… link.")
            return
        self.app.navigate("project", model=ref[0], mod_id=ref[1], target_id=self.target.target_id)

    # ---- loading ---------------------------------------------------------- #
    def load(self) -> None:
        self.token += 1
        token, mode, page, model = self.token, self.mode, self.page_no, self.model
        sort = SERVER_SORTS.get(self.sort.value(), "default")

        flagged_ok = self.core.settings.show_flagged_previews
        cache = self.app.images

        def work():
            if mode[0] == "search":
                pg = gb.search(mode[1], page, model=model)
            elif mode[0] == "cat":
                pg = gb.list_category(mode[1], page, model=model)
            else:
                pg = gb.browse(page, sort, model=model)
            # load the page's previews too before showing it, so rows appear complete (no pictures popping
            # in and nothing re-laying out); any slow ones still arrive afterwards
            urls = [m.thumbnail for m in pg.items if m.thumbnail and (not m.flagged or flagged_ok)
                    and not cache.has(m.thumbnail)]
            return pg, prefetch(urls)

        self.results.clear()
        self.rows.clear()
        self.results.lay.addLayout(hbox(label("Loading from GameBanana", "muted"), loaders.Loader(), None))
        self.results.lay.addWidget(motion.Skeleton(kind="rows", count=6))
        self.results.lay.addStretch(1)
        self.app.run_bg(work, lambda res: token == self.token and self.render(*res), status="Loading from GameBanana…")

    def render(self, pg: gb.Page, images: Optional[dict] = None) -> None:
        self.app.images.prime(images or {})
        self.last_page = pg
        self.results.clear()
        self.rows.clear()
        target = self.target.target_id
        installed = self.core.instances.installed_project_keys(target) if target else set()
        if not pg.items:
            self.results.lay.addWidget(label("Nothing found.", "muted"))
        items = list(pg.items)
        if self.sort.value() in PAGE_SORTS:
            items.sort(key=PAGE_SORTS[self.sort.value()], reverse=self.sort.value() in REVERSED)
        for m in items:
            key = f"{m.model}:{m.id}"
            row = ProjectRow(self.app, m, key in installed, key in self.selected,
                             on_open=lambda m=m: self.app.navigate("project", model=m.model, mod_id=m.id,
                                                                   target_id=self.target.target_id),
                             on_install=lambda m=m: quick_install(self.app, self.target.target_id, m.model, m.id,
                                                                  done=lambda _i: self.load()))
            row.toggled.connect(lambda on, m=m: self.set_selected(m, on))
            self.rows[key] = row
            self.results.lay.addWidget(row)
        self.results.lay.addStretch(1)
        # size and lay out every row now, before the first frame, so names and pictures are never drawn at a
        # temporary size (and the fade-in snapshots are taken at the final size)
        from .. import transitions

        transitions.settle(self.results.viewport(), self.results.body)
        motion.cascade(self.rows.values(), stagger=30)
        self.page_lbl.setText(f"Page {pg.page}" + (f"  ·  {pg.total:,} results" if pg.total else ""))
        self.prev.setEnabled(pg.page > 1)
        self.next.setEnabled(not pg.is_last)
        self.app.set_status(f"{len(pg.items)} on this page")

    # ---- multi-select ---------------------------------------------------- #
    def set_selected(self, m: gb.ModSummary, on: bool) -> None:
        key = f"{m.model}:{m.id}"
        if on:
            self.selected[key] = m
        else:
            self.selected.pop(key, None)
        self._update_selection_bar()

    def select_all_on_page(self) -> None:
        for key, row in self.rows.items():
            row.check.set_checked(True)
            self.selected[key] = row.m
        self._update_selection_bar()

    def clear_selection(self) -> None:
        self.selected.clear()
        for row in self.rows.values():
            row.check.set_checked(False)
        self._update_selection_bar()

    def _update_selection_bar(self) -> None:
        n = len(self.selected)
        sounds = sum(1 for m in self.selected.values() if m.model == "Sound")
        if n:
            motion.count_to(self.sel_lbl, n, lambda k: f"{k} selected" + (f" ({sounds} sounds)" if sounds else ""),
                            ms=motion.DUR["fast"])
        else:
            self.sel_lbl._count_value = 0
            self.sel_lbl.setText("")
        self.install_sel.setEnabled(n > 0)
        self.install_sel.setText(f"Install {n} selected" if n else "Install selected")
        self.clear_sel.setVisible(n > 0)

    def install_selected(self) -> None:
        refs = [(m.model, m.id) for m in self.selected.values()]
        if not refs:
            return

        def done(_items):
            self.clear_selection()
            self.load()

        install_batch(self.app, self.target.target_id, refs, done)

    def on_event(self, kind, payload):
        if kind in (event.INSTANCE_CREATED, event.INSTANCE_REMOVED, event.INSTANCE_EDITED):
            self.target.reload(self.target.target_id)
