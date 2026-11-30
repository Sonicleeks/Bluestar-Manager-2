"""Library (port of components/ui/library): instance cards, groups, search, packs."""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QComboBox, QFileDialog, QMenu, QMessageBox, QVBoxLayout

from ... import event, games, launcher
from ...util import fmt_ago
from ..app import Page
from ..controls import (Button, Card, Choice, IconLabel, IconTile, OutlineButton, ResponsiveGrid, Scroll, SearchEdit,
                        hbox, label, layout_opts)
from ..icons import icon
from ..dialogs import EditInstanceDialog
from ..look import look

SORTS = ("Last played", "Name", "Date created", "Most mods")


class LibraryPage(Page):
    title = "Library"
    nav = "library"

    def __init__(self, app, **kw):
        super().__init__(app, **kw)
        self.q = SearchEdit("Search instances…", width=240)
        self.q.textChanged.connect(lambda _t: self.render())
        self.group = QComboBox()
        self.group.setMinimumWidth(look().px(170))
        self.group.activated.connect(lambda _i: self.render())
        self.sort = Choice(self, SORTS, width=160)
        self.sort.changed.connect(lambda _t: self.render())
        new = Button("New instance", kind="brand", icon="add_circle")
        new.clicked.connect(app.new_instance)
        imp = OutlineButton("Import pack…", icon="upload_file")
        imp.clicked.connect(self.import_pack)
        van = Button("Play vanilla", kind="ghost", icon="sports_esports")
        van.clicked.connect(self.vanilla)
        self.lay.addLayout(hbox(self.q, label("Group", "muted"), self.group, label("Sort", "muted"), self.sort,
                                None, van, imp, new))
        self.banner_holder = QVBoxLayout()
        self.lay.addLayout(self.banner_holder)
        self.scroll = Scroll(fit_ok=True)
        self.grid = ResponsiveGrid(min_col=layout_opts.card_width, max_cols=5, fit=self.scroll.fit)
        self.scroll.lay.addWidget(self.grid)
        self.empty = label("", "muted")
        self.scroll.lay.addWidget(self.empty)
        if not self.scroll.fit:
            self.scroll.lay.addStretch(1)
        self.lay.addWidget(self.scroll, 1)
        self.render()

    def render(self) -> None:
        im = self.core.instances
        insts = im.list()
        groups = ["All instances"] + im.groups() + ["Ungrouped"]
        current = self.group.currentText() or "All instances"
        self.group.blockSignals(True)
        self.group.clear()
        self.group.addItems(groups)
        self.group.setCurrentText(current if current in groups else "All instances")
        self.group.blockSignals(False)

        q = self.q.text().strip().lower()
        g = self.group.currentText()
        if q:
            insts = [i for i in insts if q in i.name.lower()]
        if g == "Ungrouped":
            insts = [i for i in insts if not i.groups]
        elif g and g != "All instances":
            insts = [i for i in insts if g in i.groups]
        sort = self.sort.value()
        if sort == "Name":
            insts.sort(key=lambda i: i.name.lower())
        elif sort == "Date created":
            insts.sort(key=lambda i: -i.created)
        elif sort == "Most mods":
            insts.sort(key=lambda i: -i.content_count)

        while self.banner_holder.count():
            w = self.banner_holder.takeAt(0).widget()
            if w:
                w.deleteLater()
        loose = im.unmanaged()
        if loose and im.applied_id:
            banner = Card(vertical=False)
            banner.setObjectName("banner")
            banner.lay.addWidget(label(f"{len(loose)} item(s) in {games.active().mods_label} aren't managed by any instance, so they "
                                       "load in every loadout.", wrap=True), 1)
            review = OutlineButton("Review", icon="visibility")
            review.clicked.connect(lambda: self.app.navigate("instance", instance_id=im.applied_id, tab="unmanaged"))
            banner.lay.addWidget(review)
            self.banner_holder.addWidget(banner)

        self.empty.setText("" if insts else ("No instances match your search." if q else "No instances yet."))
        self.grid.set_widgets([self._card(i) for i in insts])

    def _card(self, inst) -> Card:
        card = Card(clickable=True)
        if layout_opts.card_height:
            card.setFixedHeight(look().px(layout_opts.card_height))
        top = hbox(IconTile(inst.name, 64))
        info = QVBoxLayout()
        info.addWidget(label(inst.name, "title"))
        bits = [f"{inst.content_count} mods", f"{inst.enabled_count} on"]
        if inst.update_count:
            bits.append(f"{inst.update_count} update(s)")
        info.addWidget(label("  ·  ".join(bits), "muted"))
        info.addWidget(label(f"Played {fmt_ago(inst.last_played)}" if inst.last_played else "Never played", "muted"))
        if inst.groups:
            info.addWidget(label(", ".join(inst.groups), "muted"))
        top.addLayout(info, 1)
        card.lay.addLayout(top)
        play = Button("Play", kind="brand", icon="play_arrow", filled=True)
        play.clicked.connect(lambda: self.app.play(inst.id))
        more = Button("", kind="neutral", icon="more_horiz")
        more.clicked.connect(lambda: self._menu(inst, more.mapToGlobal(QPoint(0, more.height()))))
        row = hbox(play, IconLabel("check_circle", "Applied", "brand", filled=True) if inst.applied else None, None,
                   more)
        card.lay.addLayout(row)
        if inst.applied:
            from .. import magic

            if magic.fx.beam:
                card._beam = magic.BorderBeam(card)   # Magic UI border beam marks the applied loadout
        card.on_click = lambda: self.app.navigate("instance", instance_id=inst.id)
        card.setContextMenuPolicy(Qt.CustomContextMenu)
        card.customContextMenuRequested.connect(lambda pos: self._menu(inst, card.mapToGlobal(pos)))
        return card

    def _menu(self, inst, pos) -> None:
        m = QMenu(self)
        m.addAction(icon("play_arrow", filled=True), "Play", lambda: self.app.play(inst.id))
        m.addAction(icon("check_circle"), "Apply without launching", lambda: self.app.apply_instance(inst.id))
        m.addAction(icon("open_in_new"), "Open", lambda: self.app.navigate("instance", instance_id=inst.id))
        m.addSeparator()
        m.addAction(icon("edit"), "Edit…", lambda: edit_instance(self.app, inst.id))
        m.addAction(icon("content_copy"), "Duplicate", lambda: self.core.instances.duplicate(inst.id))
        m.addAction(icon("upload"), "Export pack…", lambda: export_pack(self.app, inst.id))
        m.addSeparator()
        m.addAction(icon("delete", "red"), "Delete", lambda: delete_instance(self.app, inst.id))
        m.exec(pos)

    def import_pack(self) -> None:
        ext = games.active().pack_ext
        path, _ = QFileDialog.getOpenFileName(self, "Import a pack", "", f"Mod pack (*{ext});;All files (*)")
        if not path:
            return

        def done(res):
            inst, errors = res
            self.app.show_problems(errors, "Imported with some problems")
            self.app.navigate("instance", instance_id=inst.id)

        self.app.mutate(lambda: self.core.instances.import_pack(path, on_step=self.app.step_cb(),
                                                                progress=self.app.progress_cb()),
                        done, status="Importing pack…")

    def vanilla(self) -> None:
        if not self.app.ensure_game():
            return
        g = games.active()
        if self.core.settings.hide_launch_warnings or self.app.confirm("Play vanilla", f"Remove every managed mod from {g.mods_label} and launch {g.short}?\n"
                                            "Your instances are kept - press Play on one to bring it back."):
            self.app.mutate(lambda: (self.core.instances.unapply(), launcher.launch_game(self.core.settings.launch_args)),
                            lambda _r: self.app.toast(f"Launching {g.short} without mods…"),
                            status=f"Clearing {g.mods_label}…")

    def on_event(self, kind, payload):
        if kind != event.INSTALL_PROGRESS:
            self.render()


# ---- shared instance actions ------------------------------------------------ #
def edit_instance(app, instance_id: str) -> None:
    inst = app.core.instances.get(instance_id)
    dlg = EditInstanceDialog(app, "Edit instance", inst.name, inst.groups)
    if dlg.exec() and dlg.result_value:
        app.core.instances.edit(instance_id, name=dlg.result_value[0], groups=dlg.result_value[1])


def export_pack(app, instance_id: str) -> None:
    inst = app.core.instances.get(instance_id)
    ext = games.active().pack_ext
    path, _ = QFileDialog.getSaveFileName(app, "Export pack", f"{inst.name}{ext}", f"Mod pack (*{ext})")
    if not path:
        return
    try:
        skipped = app.core.instances.export_pack(instance_id, path)
    except Exception as e:  # noqa: BLE001
        app.show_error(e)
        return
    msg = f"Exported '{inst.name}'."
    if skipped:
        msg += f"\n\n{skipped} item(s) that didn't come from GameBanana weren't included."
    QMessageBox.information(app, "Export pack", msg)


def delete_instance(app, instance_id: str) -> None:
    inst = app.core.instances.get(instance_id)
    extra = (f"\n\nIt's applied right now, so its mods will be removed from {games.active().mods_label}."
             if inst.applied else "")
    if app.confirm("Delete instance", f"Delete '{inst.name}' and its list of {inst.content_count} mods?{extra}\n\n"
                                      "This can't be undone.", danger=True):
        app.mutate(lambda: app.core.instances.remove(instance_id), lambda _r: app.toast(f"Deleted {inst.name}"),
                   status="Deleting instance…")
