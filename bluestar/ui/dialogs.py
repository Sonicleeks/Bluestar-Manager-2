"""Dialogs."""
from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import QDialog, QVBoxLayout

from . import motion
from .controls import Button, SearchEdit, hbox, label
from .look import look


class EditInstanceDialog(QDialog):
    """Create/rename an instance and set its groups."""

    def __init__(self, parent, title: str, name: str = "", groups: Optional[list[str]] = None, ok_text: str = "Save"):
        super().__init__(parent)
        self.result_value: Optional[tuple[str, list[str]]] = None
        self.setWindowTitle(title)
        p = look().px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(p(22), p(20), p(22), p(18))
        lay.setSpacing(p(8))
        lay.addWidget(label(title, "h2"))
        lay.addWidget(label("Name"))
        self.name = SearchEdit("e.g. Race night", width=360)
        self.name.setText(name)
        lay.addWidget(self.name)
        lay.addWidget(label("Groups (comma separated, optional)"))
        self.groups = SearchEdit("e.g. Skins, Music", width=360)
        self.groups.setText(", ".join(groups or []))
        lay.addWidget(self.groups)
        ok = Button(ok_text, kind="brand")
        cancel = Button("Cancel", kind="ghost", icon="close")
        ok.clicked.connect(self._ok)
        cancel.clicked.connect(self.reject)
        lay.addSpacing(p(8))
        lay.addLayout(hbox(None, cancel, ok))
        self.name.returnPressed.connect(self._ok)
        self.name.setFocus()
        self.name.selectAll()

    def _ok(self) -> None:
        name = self.name.text().strip()
        if not name:
            motion.shake(self.name)
            return
        groups = [g.strip() for g in self.groups.text().split(",") if g.strip()]
        self.result_value = (name, groups)
        self.accept()


class LinksDialog(QDialog):
    """Paste GameBanana links (or ids) to install and update many mods in one go."""

    def __init__(self, parent, instance_name: str):
        super().__init__(parent)
        from PySide6.QtWidgets import QPlainTextEdit

        from ..api import gamebanana as gb
        from .controls import Switch

        self._parse = gb.parse_mod_refs
        self.setWindowTitle("Install / update from GameBanana links")
        p = look().px
        self.resize(p(640), p(460))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(p(22), p(20), p(22), p(18))
        lay.setSpacing(p(8))
        lay.addWidget(label("Install / update from links", "h2"))
        lay.addWidget(label(f"Paste GameBanana links (mods or sounds), one per line or mixed with other text - "
                            f"or bare ids. They go into '{instance_name}'. Mods already in it are updated to "
                            "their newest file; frozen mods are left alone.", "muted", wrap=True))
        self.text = QPlainTextEdit()
        self.text.setObjectName("plain")
        self.text.setPlaceholderText("https://gamebanana.com/mods/123456\nhttps://gamebanana.com/sounds/7890\n…")
        self.text.textChanged.connect(self._count)
        lay.addWidget(self.text, 1)
        self.install_new = Switch(checked=True)
        lay.addLayout(hbox(label("Also install mods that aren't in this instance yet"), None, self.install_new))
        self.count = label("No links yet", "muted")
        ok = Button("Install & update", kind="brand", icon="download")
        cancel = Button("Cancel", kind="ghost", icon="close")
        ok.clicked.connect(self._ok)
        cancel.clicked.connect(self.reject)
        self.ok_btn = ok
        lay.addLayout(hbox(self.count, None, cancel, ok))
        self.result_value: Optional[tuple[str, bool]] = None
        self._count()

    def _count(self) -> None:
        n = len(self._parse(self.text.toPlainText()))
        self.count.setText(f"{n} link(s) found" if n else "No links yet")
        self.ok_btn.setEnabled(n > 0)

    def _ok(self) -> None:
        self.result_value = (self.text.toPlainText(), self.install_new.isChecked())
        self.accept()


def show_links_report(parent, rep: dict) -> None:
    from PySide6.QtWidgets import QMessageBox

    parts = []
    for key, title in (("updated", "Updated"), ("installed", "Installed"), ("current", "Already up to date"),
                       ("skipped", "Skipped"), ("errors", "Problems")):
        items = rep.get(key) or []
        if items:
            shown = "\n".join(f"  • {x}" for x in items[:15]) + (f"\n  …and {len(items) - 15} more" if len(items) > 15 else "")
            parts.append(f"{title} ({len(items)}):\n{shown}")
    core = getattr(parent, "core", None)
    if core is not None and core.settings.hide_download_warnings:   # Settings -> Warnings: just a status line
        n_ok = len(rep.get("updated") or []) + len(rep.get("installed") or [])
        errs = rep.get("errors") or []
        parent.show_problems(errs, "From links", kind="download")
        parent.toast(f"From links: {n_ok} installed/updated" + (f", {len(errs)} problem(s)" if errs else ""),
                     "warn" if errs else "ok")
        if not errs and n_ok >= 2:
            motion.celebrate(parent)
        return
    box = QMessageBox(QMessageBox.Warning if rep.get("errors") else QMessageBox.Information,
                      "From links", "\n\n".join(parts) or "Nothing to do.", QMessageBox.Ok, parent)
    if not rep.get("errors") and len(rep.get("updated") or []) + len(rep.get("installed") or []) >= 2:
        motion.celebrate(parent)
    box.exec()
