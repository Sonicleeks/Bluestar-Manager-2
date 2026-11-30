"""Pieces shared by several pages: install target picker, result rows, (batch) installs."""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QMessageBox, QSizePolicy, QVBoxLayout, QWidget

from ... import games
from ...api import gamebanana as gb
from ...util import fmt_ago, fmt_count, fmt_date
from ..controls import Button, Card, Check, ElideLabel, IconLabel, OutlineButton, Thumb, hbox, label
from .. import motion
from ..look import look

if TYPE_CHECKING:
    from ..app import MainWindow


class TargetPicker(QWidget):
    """'Installing to <instance>' - which instance Install buttons put mods in."""

    changed = Signal(str)

    def __init__(self, app: "MainWindow", target_id: Optional[str] = None):
        super().__init__()
        self.app = app
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(look().px(8))
        lay.addWidget(label("Installing to", "muted"))
        self.box = QComboBox()
        self.box.setMinimumWidth(look().px(240))
        self.box.currentIndexChanged.connect(self._changed)
        lay.addWidget(self.box)
        lay.addStretch(1)
        self._loading = False
        self.reload(target_id)

    def reload(self, target_id: Optional[str] = None) -> None:
        self._loading = True
        want = target_id or self.app.core.settings.install_target_id or self.app.core.instances.applied_id
        self.box.clear()
        for i in self.app.core.instances.list():
            self.box.addItem(i.name + ("  (applied)" if i.applied else ""), i.id)
        idx = self.box.findData(want)
        self.box.setCurrentIndex(idx if idx >= 0 else 0)
        self._loading = False

    @property
    def target_id(self) -> str:
        return self.box.currentData() or ""

    def _changed(self, _i: int) -> None:
        if self._loading:
            return
        if self.target_id:
            self.app.core.settings.install_target_id = self.target_id
            self.app.core.save_settings()
        self.changed.emit(self.target_id)


# --------------------------------------------------------------------------- #
# installs
# --------------------------------------------------------------------------- #
def _check_target(app: "MainWindow", instance_id: str) -> bool:
    if not instance_id:
        QMessageBox.information(app, "Install", "Create an instance first (+ New instance on the left).")
        return False
    return app.ensure_game()


def confirm_install(app: "MainWindow", d: gb.ModDetails, files: list[gb.FileInfo]) -> bool:
    g = games.active()
    s = app.core.settings
    hide = s.hide_download_warnings
    if d.game_id and d.game_id != g.gb_game_id and not hide and not app.confirm(
            f"Not a {g.short} mod?", f"'{d.name}' isn't listed under {g.name}. Install anyway?"):
        return False
    bad = [f for f in files if f.looks_unsafe]
    if bad and hide and s.hide_scan_warnings:
        return True
    if bad and not app.confirm("Warning", "GameBanana's file scan reported a problem with:\n\n" +
                               "\n".join(f"  • {f.filename}: {f.analysis}" for f in bad) +
                               "\n\nInstall anyway?", danger=True):
        return False
    return True


def install_files(app: "MainWindow", instance_id: str, d: gb.ModDetails, files: list[gb.FileInfo],
                  done: Optional[Callable] = None, keep_siblings: bool = False) -> None:
    """Install one or more files of a single mod.

    Several files are kept side by side (e.g. one voice pack per class). A single file
    replaces the installed version, unless keep_siblings (picked from the Files tab), in
    which case it only replaces an older version of that same file.
    """
    if not files or not _check_target(app, instance_id) or not confirm_install(app, d, files):
        return
    if len(files) == 1:
        def ok(item):
            where = ", ".join(item.deployed_names) if item.deployed_names else "the instance"
            app.toast(f"Installed {item.title} → {where}")
            if done:
                done([item])

        app.mutate(lambda: app.core.instances.install_gamebanana(instance_id, d, files[0], app.progress_cb(),
                                                                    keep_siblings=keep_siblings),
                   ok, status=f"Installing {d.name}…")
        return

    def ok_many(res):
        items, errors = res
        app.toast(f"Installed {len(items)} file(s) from {d.name}", "warn" if errors else "ok")
        if not errors and len(items) >= 2:
            motion.celebrate(app)
        app.show_problems(errors, kind="download")
        if done:
            done(items)

    app.mutate(lambda: app.core.instances.install_many(instance_id, [(d, f) for f in files], app.step_cb()),
               ok_many, status=f"Installing {len(files)} files from {d.name}…")


def install_batch(app: "MainWindow", instance_id: str, refs: list[tuple[str, int]],
                  done: Optional[Callable] = None) -> None:
    """Install the newest file of every selected mod/sound, downloading in parallel."""
    if not refs or not _check_target(app, instance_id):
        return

    def work():
        details, errors = app.core.instances.resolve_many(refs, app.step_cb())
        requests, skipped = [], []
        for d in details:
            if not d.latest_file:
                skipped.append(f"{d.name}: no downloadable files")
            elif d.latest_file.looks_unsafe and not (app.core.settings.hide_download_warnings
                                                     and app.core.settings.hide_scan_warnings):
                skipped.append(f"{d.name}: skipped, GameBanana's scan reported '{d.latest_file.analysis}'")
            else:
                requests.append((d, d.latest_file))
        items, install_errors = app.core.instances.install_many(instance_id, requests, app.step_cb())
        return items, errors + skipped + install_errors

    def ok(res):
        items, errors = res
        app.toast(f"Installed {len(items)} of {len(refs)} selected", "warn" if errors else "ok")
        if not errors and len(items) >= 2:
            motion.celebrate(app)
        app.show_problems(errors, "Some selected items weren't installed", kind="download")
        if done:
            done(items)

    app.mutate(work, ok, status=f"Installing {len(refs)} selected…")


def quick_install(app: "MainWindow", instance_id: str, model: str, mod_id: int,
                  done: Optional[Callable] = None) -> None:
    if not _check_target(app, instance_id):
        return

    def got(d: gb.ModDetails):
        if not d.latest_file:
            QMessageBox.information(app, "Install", f"'{d.name}' has no downloadable files. Open its page for details.")
            return
        install_files(app, instance_id, d, [d.latest_file], done)

    app.run_bg(lambda: app.core.cache.details(mod_id, model), got, status="Fetching details…")


# --------------------------------------------------------------------------- #
# cards
# --------------------------------------------------------------------------- #
class ProjectRow(Card):
    """A search result with a multi-select checkbox (rrd CheckboxWidget)."""

    toggled = Signal(bool)

    def __init__(self, app: "MainWindow", m: gb.ModSummary, installed: bool, selected: bool,
                 on_open: Callable[[], None], on_install: Callable[[], None]):
        super().__init__(padding=10, vertical=False, clickable=True)
        self.m = m
        self.check = Check("")
        self.check.set_checked(selected)
        self.check.clicked.connect(lambda: self.toggled.emit(self.check.checked()))
        self.lay.addWidget(self.check)
        if m.audio_url and not m.thumbnail:          # a sound: play its clip instead of "no preview"
            from ..audio import AudioThumb

            thumb = AudioThumb(128, 72, m.audio_url)
        else:
            thumb = Thumb(128, 72, text="no preview" if not m.flagged else "hidden")
        self.lay.addWidget(thumb)
        mid = QVBoxLayout()
        mid.setSpacing(look().px(2))
        mid.addWidget(ElideLabel(m.name, "title"))       # long names end in "…" instead of stretching the row
        if m.submitter:
            mid.addWidget(ElideLabel(f"by {m.submitter}", "muted"))
        stats = [("graphic_eq" if m.model == "Sound" else "category", "Sound" if m.model == "Sound" else m.category),
                 ("schedule", f"updated {fmt_ago(m.date_updated)}"), ("favorite", fmt_count(m.likes)),
                 ("visibility", fmt_count(m.views))]
        stat_row = QWidget()
        stat_row.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)   # clipped, never widening the row
        sl = hbox(*[IconLabel(ic, t, "muted", size=15) for ic, t in stats if t], None, spacing=14)
        sl.setContentsMargins(0, 0, 0, 0)
        stat_row.setLayout(sl)
        mid.addWidget(stat_row)
        self.lay.addLayout(mid, 1)
        if installed:
            self.lay.addWidget(IconLabel("check_circle", "Installed", "green", filled=True))
        else:
            btn = OutlineButton("Install", icon="download")
            btn.clicked.connect(on_install)
            self.lay.addWidget(btn)
        self.on_click = on_open
        if m.thumbnail and hasattr(thumb, "set_source") and (not m.flagged or app.core.settings.show_flagged_previews):
            app.images.load(m.thumbnail, thumb.set_source)


class ModTile(Card):
    def __init__(self, app: "MainWindow", m: gb.ModSummary, on_open: Callable[[], None]):
        super().__init__(padding=10, clickable=True)
        if m.audio_url and not m.thumbnail:
            from ..audio import AudioThumb

            thumb = AudioThumb(220, 124, m.audio_url)
        else:
            thumb = Thumb(220, 124, text="no preview")
        self.lay.addWidget(thumb, 0, Qt.AlignHCenter)
        # elided one-liners: a long name can't widen the card and make the grid jump while images load
        self.lay.addWidget(ElideLabel(m.name, "title"))
        self.lay.addWidget(ElideLabel(f"by {m.submitter} · {fmt_date(m.date_updated)}", "muted"))
        self.on_click = on_open
        if m.thumbnail and hasattr(thumb, "set_source") and (not m.flagged or app.core.settings.show_flagged_previews):
            app.images.load(m.thumbnail, thumb.set_source)


def make_button(text: str, fn: Callable, kind: str = "neutral", outline: bool = False):
    b = OutlineButton(text, danger=(kind == "danger")) if outline else Button(text, kind=kind)
    b.clicked.connect(fn)
    return b
