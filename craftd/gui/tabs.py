"""The Mods, Packs & Shaders, Carry Over and Crash Help tabs shown for the selected instance."""

from __future__ import annotations

import subprocess
import sys

from PySide6.QtCore import QEvent, QObject, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QMenu,
    QMessageBox, QPushButton, QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..core import Craftd
from ..installer import NeedsManualDownload
from ..instances import Instance
from ..mods import LocalMod
from .. import packs as packlib
from ..extras import human_size
from ..sync import STATUS_LABELS, Candidate, Status
from .browser import BrowseModsDialog
from . import pixelart, theme
from .modlist import FILE_ROLE, NAME, SORTS, SOURCE, SWITCH, UPDATE_ROLE, VERSION, ModList
from .widgets import SwapRow, fills_table, flow_row
from .workers import Runner


def _table(headers: list[str], stretch_cols: tuple[int, ...]) -> QTableWidget:
    """Columns in stretch_cols share the free space (long names elide); the rest fit their contents."""
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.verticalHeader().hide()
    t.setShowGrid(False)
    t.setAlternatingRowColors(False)
    t.setWordWrap(False)  # one line per mod; long names end in "…"
    t.setTextElideMode(Qt.TextElideMode.ElideRight)
    header = t.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    for col in range(len(headers)):
        mode = QHeaderView.ResizeMode.Stretch if col in stretch_cols else QHeaderView.ResizeMode.ResizeToContents
        header.setSectionResizeMode(col, mode)
    return t


def _check_item(checked: bool, enabled: bool = True) -> QTableWidgetItem:
    item = QTableWidgetItem()
    flags = Qt.ItemFlag.ItemIsSelectable
    if enabled:
        flags |= Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
    item.setFlags(flags)
    item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
    return item


def _text_item(text: str, role: str | None = None, tooltip: str | None = None, mono: bool = False,
               bold: bool = False) -> QTableWidgetItem:
    """A table cell. `role` is a theme color name (muted, faint, available...)."""
    item = QTableWidgetItem(text)
    if role:
        item.setForeground(QColor(theme.color(role)))
    if mono:
        item.setFont(theme.mono_font())
    elif bold:
        f = item.font()
        f.setWeight(theme.weight("demibold"))
        item.setFont(f)
    item.setToolTip(tooltip or text)  # hovering a cell shortened with "…" shows all of it
    return item


def show_in_folder(path) -> None:
    """Open the folder with the file highlighted (Explorer / Finder), or just the folder elsewhere."""
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen(f'explorer /select,"{path}"')  # one string: Explorer parses this switch itself
            return
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(path)])
            return
    except OSError:
        pass
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))


def _offer_manual(self, items) -> None:
    """Files whose author only lets people download them from CurseForge's website (a tab's method)."""
    from .manualdl import offer

    def added(_item):
        if hasattr(self, "reload"):
            self.reload()
        self.mods_changed.emit()
    offer(self, items, on_added=added)


class _JarDrop(QObject):
    """Accept .jar files dropped onto the mods list."""

    def __init__(self, tab: "ModsTab"):
        super().__init__(tab)
        self.tab = tab

    @staticmethod
    def _jars(event) -> list[str]:
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        return [u.toLocalFile() for u in urls if u.isLocalFile() and u.toLocalFile().lower().endswith(".jar")]

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if kind in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
            if self.tab.inst and self.tab.add_btn.isEnabled() and self._jars(event):
                event.acceptProposedAction()
                return True
        elif kind == QEvent.Type.Drop:
            jars = self._jars(event)
            if jars:
                event.acceptProposedAction()
                self.tab.add_files(jars)
                return True
        return False


# =======================================================================================
class ModsTab(QWidget):
    mods_changed = Signal()
    packs_changed = Signal()  # resource packs or shaders added from the Add from Modrinth window
    updates_changed = Signal(str)  # this instance's updates were looked up or installed (1.9.0: its badge)

    def __init__(self, app: Craftd, runner: Runner):
        super().__init__()
        self.app, self.runner = app, runner
        self.inst: Instance | None = None
        self.mods: list[LocalMod] = []
        self.updates: dict[str, dict] = {}
        self._scanning = self._scan_again = False
        self._hold = False  # a mod was just turned on or off: rows stay where they are, so nothing jumps

        self.table = ModList()
        self.table.toggled.connect(self._toggled)
        self.table.set_sort(*SORTS[app.settings.mods_sort])
        self.table.sort_changed.connect(self._sort_changed)
        self.table.remove_requested.connect(self.remove_mods)
        self.table.checks_changed.connect(self._update_selection_bar)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._mod_menu)
        self.table.viewport().setAcceptDrops(True)
        self._drop = _JarDrop(self)
        self.table.viewport().installEventFilter(self._drop)

        both = getattr(app.client, "has_curseforge", False)
        self.add_btn = QPushButton("Add Mods…" if both else "Add from Modrinth…")
        if both:
            self.add_btn.setToolTip("Find mods on Modrinth or CurseForge")
        self.add_btn.setProperty("primary", True)
        self.add_btn.clicked.connect(self._browse)
        self.file_btn = QPushButton("Add File…")
        self.file_btn.setToolTip("Add .jar files from your computer. You can also drag them onto the list.")
        self.file_btn.clicked.connect(self._add_file)
        self.check_btn = QPushButton("Check for Updates")
        self.check_btn.clicked.connect(self._check_updates)
        self.update_btn = QPushButton("Update All")
        self.update_btn.clicked.connect(self._update_all)
        self.update_btn.hide()
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self._refresh)
        self.export_btn = QPushButton("Export List…")
        self.export_btn.setToolTip("The mod list as text, Markdown, HTML or CSV, to paste or save")
        self.export_btn.clicked.connect(self.export_list)
        self.count = QLabel()
        self.count.setObjectName("Muted")

        buttons_page = QWidget()
        buttons = QHBoxLayout(buttons_page)
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.addWidget(flow_row(self.add_btn, self.file_btn, self.check_btn, self.update_btn, self.refresh_btn,
                                   self.export_btn), 1)
        self.quiet_btn = QPushButton()  # "36 problems ignored": see them, or stop ignoring them
        self.quiet_btn.setFlat(True)  # no stone behind it
        self.quiet_btn.setObjectName("TextLink")
        self.quiet_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.quiet_btn.clicked.connect(self._show_quiet)
        self.quiet_btn.hide()
        counts = QVBoxLayout()
        counts.setSpacing(0)
        counts.addWidget(self.count, 0, Qt.AlignmentFlag.AlignRight)
        counts.addWidget(self.quiet_btn, 0, Qt.AlignmentFlag.AlignRight)
        buttons.addLayout(counts)
        buttons.setAlignment(counts, Qt.AlignmentFlag.AlignTop)

        # While mods are checked, the buttons give way to what you can do with them (same spot: nothing jumps)
        self.selection_bar = QFrame()
        self.selection_bar.setObjectName("QueueBar")
        self.selection_label = QLabel()
        self.sel_enable_btn = QPushButton("Enable")
        self.sel_enable_btn.clicked.connect(lambda: self.set_enabled(self.table.checked_mods(), True))
        self.sel_disable_btn = QPushButton("Disable")
        self.sel_disable_btn.clicked.connect(lambda: self.set_enabled(self.table.checked_mods(), False))
        self.sel_update_btn = QPushButton("Update")
        self.sel_update_btn.clicked.connect(
            lambda: self.update_mods([m for m in self.table.checked_mods() if m.sha1 in self.updates]))
        self.sel_remove_btn = QPushButton(" Remove")
        self.sel_remove_btn.clicked.connect(lambda: self.remove_mods(self.table.checked_mods()))
        self.sel_clear_btn = QPushButton("Clear")
        self.sel_clear_btn.setToolTip("Unselect everything (Esc)")
        self.sel_clear_btn.clicked.connect(self.table.clear_checks)
        bar = QHBoxLayout(self.selection_bar)
        bar.setContentsMargins(12, 4, 8, 4)
        bar.addWidget(self.selection_label)
        bar.addSpacing(8)
        bar.addWidget(flow_row(self.sel_enable_btn, self.sel_disable_btn, self.sel_update_btn, self.sel_remove_btn), 1,
                      Qt.AlignmentFlag.AlignVCenter)
        bar.addWidget(self.sel_clear_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self.top = SwapRow()
        self.top.addWidget(buttons_page)
        self.top.addWidget(self.selection_bar)

        self.issues: list = []  # to warn about
        self.quiet: list = []  # ones you ignored, or that the game ran fine with (1.9.1)
        self.ran_fine = False
        self.problems = QFrame()
        self.problems.setObjectName("WarnBanner")
        self.problems_label = QLabel()
        self.problems_label.setWordWrap(True)
        self.problems_btn = QPushButton("Show Problems")
        self.problems_btn.clicked.connect(self._show_problems)
        self.ignore_btn = QPushButton("Ignore")
        self.ignore_btn.setToolTip("Stop warning about these problems in this instance. New ones still show up.")
        self.ignore_btn.clicked.connect(self.ignore_problems)
        pl = QVBoxLayout(self.problems)  # the buttons go under the text: beside it, Large text gets squeezed
        pl.setContentsMargins(10, 6, 10, 6)
        pl.addWidget(self.problems_label)
        under = QHBoxLayout()
        under.addWidget(self.problems_btn)
        under.addWidget(self.ignore_btn)
        under.addStretch(1)
        pl.addLayout(under)
        self.problems.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.addWidget(self.top)
        layout.addWidget(self.problems)
        layout.addWidget(self.table, 1)

    def set_instance(self, inst: Instance | None) -> None:
        self.inst = inst
        self._hold = False
        self.issues, self.quiet = [], []
        self.problems.hide()
        self.quiet_btn.hide()
        self.updates = self.app.updates.mods(inst.id) if inst else {}  # found in the background (1.9.0)
        self.update_btn.hide()
        self.table.clear_checks()
        self.table.set_mods([])
        self.mods = []
        enabled = bool(inst and inst.loader != "vanilla")
        for b in (self.add_btn, self.file_btn, self.check_btn, self.refresh_btn):
            b.setEnabled(enabled)
        self.export_btn.setEnabled(False)  # once the mods are in
        if inst:
            self.reload()

    def use_updates(self) -> None:
        """The background check found (or lost) updates for this instance."""
        found = self.app.updates.mods(self.inst.id) if self.inst else {}
        if found != self.updates and not (self.inst and self._from_a_modpack() and self.updates):
            self.updates = found
            if self.mods:
                self._fill(self.inst, self.mods)

    def _from_a_modpack(self) -> bool:
        """Its badge is about the modpack, not about its mods one by one."""
        from ..packupdate import load_record
        return load_record(self.inst) is not None

    def retheme(self) -> None:
        if self.inst and self.mods:
            self._fill(self.inst, self.mods)

    def export_list(self) -> None:
        """Export List…: the mods as text to copy or save (1.6.4)."""
        from .exportlist import ExportModListDialog
        if self.inst and self.mods:
            ExportModListDialog(self.app, self.inst, sorted(self.mods, key=lambda m: m.title.lower()), self).exec()

    # ---- sorting (1.9.1) -------------------------------------------------------------------------------
    def _sorted(self, mods: list[LocalMod]) -> list[LocalMod]:
        """In the order of the column that was clicked, then A to Z. After a mod is turned on or off, the mods that
        were listed keep their places (the row under the mouse stays the same mod) until the list is opened again."""
        column, backwards = self.table.sort
        by_name = sorted(mods, key=lambda m: m.title.lower(), reverse=column == NAME and backwards)
        if column == SWITCH:
            by_name.sort(key=lambda m: m.enabled != backwards)
        elif column == VERSION:  # version numbers of different mods don't compare: the ones with an update go first
            by_name.sort(key=lambda m: (m.sha1 in self.updates) == backwards)
        elif column == SOURCE:
            by_name.sort(key=lambda m: m.source.lower(), reverse=backwards)
        if not self._hold:
            return by_name
        place = {m.base_name: n for n, m in enumerate(self.mods)}
        kept = iter(sorted((m for m in by_name if m.base_name in place), key=lambda m: place[m.base_name]))
        return [next(kept) if m.base_name in place else m for m in by_name]

    def _sort_changed(self, column: int, backwards: bool) -> None:
        self._hold = False
        self.app.settings.mods_sort = next(k for k, v in SORTS.items() if v == (column, backwards))
        self.app.settings.save(self.app.home)
        if self.inst and self.mods:
            self._fill(self.inst, self.mods)
            self.table.scrollToTop()

    def _refresh(self) -> None:
        self._hold = False
        self.reload()

    def reload(self) -> None:
        """Rescan the mods folder. One scan at a time: asking again mid-scan runs one more scan afterwards,
        so quick switch flips can't race each other or show an older scan last."""
        inst = self.inst
        if not inst:
            return
        if self._scanning:
            self._scan_again = True
            return
        self._scanning, self._scan_again = True, False

        def work(progress):
            mods = self.app.scanner.scan(inst)
            progress("Checking mod compatibility…")
            issues = self.app.installer.check_instance(inst, mods)
            return mods, issues, bool(issues) and self.app.launch_checks.ran_fine(inst)

        def done(result):
            mods, issues, ran_fine = result
            if self.inst and inst.id == self.inst.id:
                self.ran_fine = ran_fine  # the game disagrees with the mods' own rules: it's right
                self.issues, self.quiet = ([], issues) if ran_fine else self.app.launch_checks.split(inst, issues)
            self._fill(inst, mods)
            self._show_issue_bar()
            finished()

        def failed(message):
            finished()
            self.runner.default_error(message)

        def finished():
            self._scanning = False
            if self._scan_again:
                self.reload()

        self.runner.run(work, on_done=done, on_error=failed)

    def ignore_problems(self) -> None:
        """Ignore: these don't matter here."""
        if not self.inst or not self.issues:
            return
        n = len(self.issues)
        self.app.launch_checks.ignore(self.inst, self.issues)
        self.quiet, self.issues = self.quiet + self.issues, []
        self._fill(self.inst, self.mods)
        self._show_issue_bar()
        self.runner.status(f"Ignoring {n} problem{'s' if n != 1 else ''} in {self.inst.name}")

    def _show_quiet(self) -> None:
        from .dialogs import IssuesDialog
        dlg = IssuesDialog(self.quiet, self.inst, self, action="" if self.ran_fine else "Stop Ignoring",
                           note="The game already ran fine with these mods, so Craftd doesn't warn about them." if self.ran_fine
                           else "You chose to ignore these.")
        if dlg.exec() and dlg.acted:
            self.app.launch_checks.ignore(self.inst, [])
            self.issues, self.quiet = self.issues + self.quiet, []
            self._fill(self.inst, self.mods)
            self._show_issue_bar()

    def _show_issue_bar(self) -> None:
        n = len(self.quiet)
        what = "problem" if any(i.severity == "error" for i in self.quiet) else "warning"
        self.quiet_btn.setText(f"{n} {what}{'s' if n != 1 else ''} {'hidden' if self.ran_fine else 'ignored'}")
        self.quiet_btn.setVisible(bool(n))
        errors = [i for i in self.issues if i.severity == "error"]
        warnings = [i for i in self.issues if i.severity != "error"]
        if not self.issues:
            self.problems.hide()
            return
        parts = []
        if errors:
            parts.append(f"{len(errors)} problem{'s' if len(errors) != 1 else ''} that can stop the game from starting")
        if warnings:
            parts.append(f"{len(warnings)} warning{'s' if len(warnings) != 1 else ''}")
        first = (errors or warnings)[0]
        self.problems_label.setText(f"⚠ Compatibility check: {' and '.join(parts)}. "
                                    f"First: {first.mod}: {first.message}")
        self.problems.show()

    def _show_problems(self) -> None:
        from .dialogs import IssuesDialog
        dlg = IssuesDialog(self.issues, self.inst, self, action="Ignore All")
        if dlg.exec() and dlg.acted:
            self.ignore_problems()

    @fills_table
    def _fill(self, inst: Instance, mods: list[LocalMod]) -> None:
        if not self.inst or inst.id != self.inst.id:
            return  # the user switched instances while we were scanning
        here = {m.sha1 for m in mods}
        self.updates = {sha1: v for sha1, v in self.updates.items() if sha1 in here}
        self.update_btn.setText(f"Update All ({len(self.updates)})")
        self.update_btn.setVisible(bool(self.updates))
        if self.app.updates.keep_only(inst, here):  # updated or removed since
            self.updates_changed.emit(inst.id)
        self.export_btn.setEnabled(bool(mods))
        self.mods = mods = self._sorted(mods)
        self.table.set_mods(mods)
        bad_files = {}
        for issue in self.issues:
            bad_files.setdefault(issue.file, issue)
        for row, mod in enumerate(mods):
            issue = bad_files.get(mod.filename) if mod.enabled else None
            title_role = ("wrong_loader" if issue.severity == "error" else "unavailable") if issue else None
            self.table.setItem(row, NAME, _text_item(("⚠ " if issue else "") + mod.title, title_role,
                                                     issue.message if issue else None, bold=True))
            version = mod.version_number or "—"
            update = self.updates.get(mod.sha1)
            tip = f"{version}  →  {update.get('version_number')} available" if update else version
            item = _text_item(version, None, f"{tip}\n{mod.filename}")
            item.setData(FILE_ROLE, mod.filename)
            if update:
                item.setData(UPDATE_ROLE, update.get("version_number"))
            self.table.setItem(row, VERSION, item)
            self.table.setItem(row, SOURCE, _text_item(mod.source, "muted" if mod.project_id else "faint"))
        offline = "  (offline — showing names from the jars)" if self.app.scanner.offline else ""
        self.count.setText(f"{len(mods)} mods{offline}")
        self._update_selection_bar()

    def _toggled(self, mod: LocalMod, on: bool) -> None:
        """A row's switch was flipped (the list is already sliding it)."""
        try:
            self.app.installer.set_enabled(mod, on)
        except OSError as exc:
            QMessageBox.warning(self, "Craftd", f"Couldn't rename {mod.filename}: {exc}")
        self._hold = True
        self.reload()
        self.mods_changed.emit()

    def _update_selection_bar(self) -> None:
        chosen = self.table.checked_mods()
        if not chosen:
            self.top.setCurrentIndex(0)
            return
        self.selection_label.setText(f"{len(chosen)} selected")
        self.sel_enable_btn.setEnabled(any(not m.enabled for m in chosen))
        self.sel_disable_btn.setEnabled(any(m.enabled for m in chosen))
        updatable = [m for m in chosen if m.sha1 in self.updates]
        self.sel_update_btn.setText(f"Update ({len(updatable)})")
        self.sel_update_btn.setVisible(bool(updatable))
        self.sel_remove_btn.setIcon(QIcon(pixelart.trash(theme.color("danger"), 1, self.devicePixelRatioF())))
        self.top.setCurrentIndex(1)

    def _selected(self) -> list[LocalMod]:
        return self.table.checked_mods()

    def _browse(self) -> None:
        if not self.inst:
            return
        dialog = BrowseModsDialog(self.app, self.runner, self.inst, self)
        dialog.exec()
        if dialog.changed:
            self.reload()
            self.mods_changed.emit()
        if dialog.packs_changed:
            self.packs_changed.emit()

    # ---- Add File / drag and drop ---------------------------------------------------------------
    def _add_file(self) -> None:
        if not self.inst:
            return
        from pathlib import Path
        paths, _ = QFileDialog.getOpenFileNames(self, f"Add mods to {self.inst.name}", str(Path.home() / "Downloads"),
                                                "Minecraft mods (*.jar)")
        if paths:
            self.add_files(paths)

    def add_files(self, paths) -> None:
        if not self.inst:
            return
        try:
            added, skipped = self.app.installer.add_files(self.inst, paths)
        except OSError as exc:
            QMessageBox.warning(self, "Craftd", f"Couldn't add the files: {exc}")
            return
        if skipped:
            QMessageBox.information(self, "Craftd", ("Added: " + ", ".join(added) + "\n\n" if added else "")
                                    + "Skipped: " + "; ".join(skipped))
        if added:
            self.runner.status(f"Added {len(added)} mod(s) to {self.inst.name}")
            self.reload()
            self.mods_changed.emit()

    # ---- right-click menu ---------------------------------------------------------------------------
    def mod_menu(self, mods: list[LocalMod]) -> QMenu:
        menu = QMenu(self)
        header = menu.addAction(mods[0].title if len(mods) == 1 else f"{len(mods)} mods selected")
        header.setEnabled(False)
        menu.addSeparator()
        one = mods[0] if len(mods) == 1 else None
        if any(not m.enabled for m in mods):
            menu.addAction("Enable", lambda: self.set_enabled(mods, True))
        if any(m.enabled for m in mods):
            menu.addAction("Disable", lambda: self.set_enabled(mods, False))
        with_update = [m for m in mods if m.sha1 in self.updates]
        if with_update:
            label = (f"Update to {self.updates[one.sha1].get('version_number')}" if one
                     else f"Update {len(with_update)} mod(s)")
            menu.addAction(label, lambda: self.update_mods(with_update))
        if one and one.project_id:
            menu.addAction("Change Version…", lambda: self.change_version(one))
            menu.addAction(f"View on {one.source} ↗", lambda: self.view_on_modrinth(one))
        if one:
            menu.addAction("Show in Folder", lambda: show_in_folder(one.path))
        menu.addAction("Copy Name" if one else "Copy Names", lambda: QGuiApplication.clipboard().setText(
            "\n".join(m.title for m in mods)))
        menu.addSeparator()
        menu.addAction("Remove…", lambda: self.remove_mods(mods))
        return menu

    def _mod_menu(self, pos) -> None:
        """Right-click a checked row for all the checked mods, or any other row for just that one."""
        row = self.table.indexAt(pos).row()
        if row < 0 or row >= len(self.mods):
            return
        mod = self.mods[row]
        mods = self.table.checked_mods() if mod.base_name in self.table.checked else [mod]
        self.mod_menu(mods).exec(self.table.viewport().mapToGlobal(pos))

    def set_enabled(self, mods: list[LocalMod], on: bool) -> None:
        for m in mods:
            try:
                self.app.installer.set_enabled(m, on)
            except OSError as exc:
                QMessageBox.warning(self, "Craftd", f"Couldn't rename {m.filename}: {exc}")
        self._hold = True
        self.reload()
        self.mods_changed.emit()

    def view_on_modrinth(self, mod: LocalMod) -> None:
        """View on Modrinth / View on CurseForge."""
        if mod.on_curseforge:
            QDesktopServices.openUrl(QUrl(mod.web_page))
            return
        slug = self.app.cache.projects.get(mod.project_id, {}).get("slug") or mod.project_id
        QDesktopServices.openUrl(QUrl(f"https://modrinth.com/mod/{slug}"))

    _manual = _offer_manual

    def change_version(self, mod: LocalMod) -> None:
        from .dialogs import ChangeVersionDialog
        inst = self.inst
        dialog = ChangeVersionDialog(self.app, self.runner, inst, mod, self, installed=self.mods)
        if not dialog.exec() or not dialog.chosen_version:
            return
        version = dialog.chosen_version

        def work(_p):
            try:
                return self.app.installer.update(inst, mod, version)
            except NeedsManualDownload as exc:
                return exc.item

        def done(result):
            self.updates.pop(mod.sha1, None)
            if isinstance(result, str):
                self.runner.status(result)
            else:
                self._manual([result])
            self.reload()
            self.mods_changed.emit()

        self.runner.run(work, on_done=done,
                        on_error=lambda msg: QMessageBox.warning(self, "Craftd", f"Couldn't change the version: {msg}"))

    def update_mods(self, mods: list[LocalMod]) -> None:
        inst = self.inst
        todo = [(m, self.updates[m.sha1]) for m in mods if m.sha1 in self.updates]
        if not todo:
            return

        manual = []

        def work(progress):
            out = []
            for mod, version in todo:
                progress(f"Updating {mod.title}…")
                try:
                    out.append(self.app.installer.update(inst, mod, version))
                except NeedsManualDownload as exc:
                    manual.append(exc.item)
            return out

        def finished(done):
            self._manual(manual)
            for m, _v in todo:
                self.updates.pop(m.sha1, None)
            self.update_btn.setText(f"Update All ({len(self.updates)})")
            self.update_btn.setVisible(bool(self.updates))
            self.reload()
            self.mods_changed.emit()
            if done:
                self.runner.status("Updated: " + ", ".join(done))
                self.app.notify("installs", f"Updated {len(done)} mod{'' if len(done) == 1 else 's'}", inst.name)

        self.runner.run(work, on_done=finished)

    def remove_mods(self, mods: list[LocalMod]) -> None:
        """Delete mods after asking (the trash can, the selection bar, the Delete key or the right-click menu)."""
        if not mods or not self.inst:
            return
        if len(mods) == 1:
            title, text = "Remove mod", f"Delete {mods[0].title} from {self.inst.name}?"
        else:
            names = "\n".join(f"• {m.title}" for m in mods)
            title, text = "Remove mods", f"Delete these {len(mods)} mods from {self.inst.name}?\n\n{names}"
        if QMessageBox.question(self, title, text) != QMessageBox.StandardButton.Yes:
            return
        for m in mods:
            try:
                self.app.installer.remove(m)
            except OSError as exc:
                QMessageBox.warning(self, "Craftd", f"Couldn't delete {m.filename}: {exc}")
        self.reload()
        self.mods_changed.emit()

    def _check_updates(self) -> None:
        inst, mods = self.inst, list(self.mods)

        def done(updates):
            if not self.inst or self.inst.id != inst.id:
                return  # another instance was picked meanwhile
            self.updates = updates
            if not self._from_a_modpack():
                self.app.updates.put(inst, updates)
                self.updates_changed.emit(inst.id)
            self._fill(inst, self.mods)
            self.runner.status(f"{len(updates)} update(s) available" if updates else "Everything is up to date")

        self.runner.run(lambda p: self.app.installer.check_updates(inst, mods), on_done=done)

    def _update_all(self) -> None:
        self.update_mods([m for m in self.mods if m.sha1 in self.updates])


# =======================================================================================
class _PackSection(QWidget):
    """One list in the Packs & Shaders tab: the resource packs, or the shaders."""

    def __init__(self, tab: "PacksTab", kind: packlib.PackKind, title: str):
        super().__init__()
        self.tab, self.kind = tab, kind
        self.items: list[packlib.InstalledPack] = []
        self.heading = QLabel(title.upper())
        self.heading.setObjectName("SectionLabel")
        self.count = QLabel()
        self.count.setObjectName("Muted")
        both = getattr(tab.app.client, "has_curseforge", False)
        self.add_btn = QPushButton("Browse…" if both else "Add from Modrinth…")
        if both:
            self.add_btn.setToolTip(f"Find {kind.plural} on Modrinth or CurseForge")
        self.add_btn.setProperty("primary", True)
        self.add_btn.clicked.connect(lambda: tab.browse(kind.key))
        self.file_btn = QPushButton("Add File…")
        self.file_btn.setToolTip(f"Add {kind.plural} (.zip) from your computer. You can also drag them onto the list.")
        self.file_btn.clicked.connect(self._add_file)
        self.folder_btn = QPushButton("Open Folder")
        self.folder_btn.setToolTip(f"Open this instance's {kind.folder} folder")
        self.folder_btn.clicked.connect(self._open_folder)
        self.table = ModList.packs()
        self.table.remove_requested.connect(self.remove_packs)
        self.table.checks_changed.connect(self._selection_changed)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.viewport().setAcceptDrops(True)
        self.table.viewport().installEventFilter(self)
        head = QHBoxLayout()
        head.addWidget(self.heading)
        head.addStretch(1)
        head.addWidget(self.count)
        self.extra = QVBoxLayout()  # the Iris line goes here for shaders
        self.extra.setContentsMargins(0, 0, 0, 0)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        # while packs are checked, the buttons give way to what you can do with them (like the Mods list)
        self.selection_bar = QFrame()
        self.selection_bar.setObjectName("QueueBar")
        self.selection_label = QLabel()
        self.sel_remove_btn = QPushButton(" Remove")
        self.sel_remove_btn.clicked.connect(lambda: self.remove_packs(self.selected()))
        self.sel_clear_btn = QPushButton("Clear")
        self.sel_clear_btn.setToolTip("Unselect everything (Esc)")
        self.sel_clear_btn.clicked.connect(self.table.clear_checks)
        bar = QHBoxLayout(self.selection_bar)
        bar.setContentsMargins(12, 4, 8, 4)
        bar.addWidget(self.selection_label)
        bar.addSpacing(8)
        bar.addWidget(self.sel_remove_btn)
        bar.addStretch(1)
        bar.addWidget(self.sel_clear_btn)
        self.top = SwapRow()
        self.top.addWidget(flow_row(self.add_btn, self.file_btn, self.folder_btn))
        self.top.addWidget(self.selection_bar)
        layout.addLayout(head)
        layout.addWidget(self.top)
        layout.addLayout(self.extra)
        layout.addWidget(self.table, 1)
        self._selection_changed()

    @fills_table
    def fill(self, items: list[packlib.InstalledPack]) -> None:
        self.items = items
        self.table.set_mods(items)
        for row, p in enumerate(items):
            self.table.setItem(row, 1, _text_item(p.name, tooltip=str(p.path), bold=True))
            self.table.setItem(row, 2, _text_item(human_size(p.size), "muted"))
            self.table.setItem(row, 3, _text_item("Folder" if p.is_folder else "Zip", "faint"))
        n = len(items)
        self.count.setText(f"{n} {self.kind.noun if n == 1 else self.kind.plural}")
        self._selection_changed()

    def set_enabled(self, on: bool) -> None:
        for b in (self.add_btn, self.file_btn, self.folder_btn):
            b.setEnabled(on)
        self.table.clear_checks()
        self._selection_changed()

    def selected(self) -> list[packlib.InstalledPack]:
        return self.table.checked_mods()

    def retheme(self) -> None:
        self.fill(self.items)

    def _selection_changed(self) -> None:
        chosen = self.selected()
        if not chosen:
            self.top.setCurrentIndex(0)
            return
        self.selection_label.setText(f"{len(chosen)} selected")
        self.sel_remove_btn.setIcon(QIcon(pixelart.trash(theme.color("danger"), 1, self.devicePixelRatioF())))
        self.top.setCurrentIndex(1)

    def _open_folder(self) -> None:
        if self.tab.inst:
            folder = packlib.pack_dir(self.tab.inst, self.kind)
            folder.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _add_file(self) -> None:
        if not self.tab.inst:
            return
        from pathlib import Path
        paths, _ = QFileDialog.getOpenFileNames(self, f"Add {self.kind.plural} to {self.tab.inst.name}",
                                                str(Path.home() / "Downloads"), "Packs (*.zip)")
        if paths:
            self.add_files(paths)

    def add_files(self, paths) -> None:
        inst = self.tab.inst
        if not inst:
            return
        try:
            added, skipped = packlib.add_files(inst, self.kind, paths)
        except OSError as exc:
            QMessageBox.warning(self, "Craftd", f"Couldn't add the files: {exc}")
            return
        if skipped:
            QMessageBox.information(self, "Craftd", ("Added: " + ", ".join(added) + "\n\n" if added else "")
                                    + "Skipped: " + "; ".join(skipped))
        if added:
            self.tab.runner.status(f"Added {len(added)} {self.kind.noun if len(added) == 1 else self.kind.plural} "
                                   f"to {inst.name}")
        self.tab.reload()

    def _remove(self) -> None:
        self.remove_packs(self.selected())

    def remove_packs(self, packs: list[packlib.InstalledPack]) -> None:
        """Delete packs after asking (the trash can, the selection bar, the Delete key or the right-click menu)."""
        if not packs or not self.tab.inst:
            return
        if len(packs) == 1:
            title, text = f"Remove {self.kind.noun}", f"Delete {packs[0].name} from {self.tab.inst.name}?"
        else:
            names = "\n".join(f"• {p.name}" for p in packs)
            title = f"Remove {self.kind.plural}"
            text = f"Delete these {len(packs)} {self.kind.plural} from {self.tab.inst.name}?\n\n{names}"
        if QMessageBox.question(self, title, text) != QMessageBox.StandardButton.Yes:
            return
        for p in packs:
            try:
                packlib.remove(p)
            except OSError as exc:
                QMessageBox.warning(self, "Craftd", f"Couldn't delete {p.path.name}: {exc}")
        self.tab.reload()

    def _menu(self, pos) -> None:
        """Right-click a checked row for all the checked packs, or any other row for just that one."""
        row = self.table.indexAt(pos).row()
        if row < 0 or row >= len(self.items):
            return
        pack = self.items[row]
        packs = self.selected() if self.table.key(pack) in self.table.checked else [pack]
        menu = QMenu(self)
        if len(packs) == 1:
            menu.addAction("Show in Folder", lambda: show_in_folder(packs[0].path))
        menu.addAction("Remove…", lambda: self.remove_packs(packs))
        menu.exec(self.table.viewport().mapToGlobal(pos))

    # drag .zip files onto the list
    @staticmethod
    def _zips(event) -> list[str]:
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        return [u.toLocalFile() for u in urls if u.isLocalFile() and u.toLocalFile().lower().endswith(".zip")]

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if kind in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
            if self.tab.inst and self._zips(event):
                event.acceptProposedAction()
                return True
        elif kind == QEvent.Type.Drop:
            zips = self._zips(event)
            if zips:
                event.acceptProposedAction()
                self.add_files(zips)
                return True
        return False


class PacksTab(QWidget):
    """Resource packs and shaders in the selected instance: add (Modrinth, CurseForge or a file), open the folder, remove."""

    mods_changed = Signal()  # Iris + Sodium were added
    packs_changed = Signal()  # packs or worlds were added
    _manual = _offer_manual

    def __init__(self, app: Craftd, runner: Runner):
        super().__init__()
        self.app, self.runner = app, runner
        self.inst: Instance | None = None
        self.loading = self._again = False
        self._stale = False  # something changed while the tab wasn't showing: look when it is
        self.resourcepacks = _PackSection(self, packlib.RESOURCE_PACKS, "Resource packs")
        self.shaders = _PackSection(self, packlib.SHADERS, "Shaders")
        # Iris / Oculus status under the Shaders heading
        self.iris = QFrame()
        self.iris.setObjectName("WarnBanner")
        self.iris_label = QLabel()
        self.iris_label.setWordWrap(True)
        self.iris_btn = QPushButton()
        self.iris_btn.setProperty("primary", True)
        self.iris_btn.clicked.connect(self.install_shader_mod)
        il = QHBoxLayout(self.iris)
        il.setContentsMargins(10, 6, 10, 6)
        il.addWidget(self.iris_label, 1)
        il.addWidget(self.iris_btn)
        self.iris.hide()
        self.shaders.extra.addWidget(self.iris)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(14)
        layout.addWidget(self.resourcepacks, 1)
        layout.addWidget(self.shaders, 1)

    def retheme(self) -> None:
        for section in (self.resourcepacks, self.shaders):
            section.retheme()

    def set_instance(self, inst: Instance | None) -> None:
        self.inst = inst
        self.iris.hide()
        for section in (self.resourcepacks, self.shaders):
            section.fill([])
            section.count.setText("")
            section.set_enabled(bool(inst))
        self.refresh()

    def refresh(self) -> None:
        """Look again, now or (1.9.1) when the tab is opened: an unzipped pack can have thousands of files to add up."""
        if self.isVisible():
            self.reload()
        else:
            self._stale = True

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._stale:
            self.reload()

    def reload(self) -> None:
        """List the packs, in the background. One look at a time, like the Mods tab."""
        inst = self.inst
        self._stale = False
        if not inst:
            return
        if self.loading:
            self._again = True
            return
        self.loading, self._again = True, False

        def work(_progress):
            packs = [packlib.installed(inst, kind) for kind in (packlib.RESOURCE_PACKS, packlib.SHADERS)]
            return *packs, inst.loader != "vanilla" and packlib.has_shader_mod(self.app.scanner.scan(inst))

        def done(result) -> None:
            if self.inst and self.inst.id == inst.id:
                self.resourcepacks.fill(result[0])
                self.shaders.fill(result[1])
                self._show_iris(result[2], inst)
            finished()

        def failed(message: str) -> None:
            finished()
            self.runner.default_error(message)

        def finished() -> None:
            self.loading = False
            if self._again:
                self.reload()
        self.runner.run(work, on_done=done, on_error=failed, progress=lambda _: None)

    def _show_iris(self, has: bool, inst: Instance | None = None) -> None:
        inst = inst or self.inst
        if not self.inst or not inst or inst.id != self.inst.id:
            return
        if has:
            self.iris.hide()
            return
        if inst.loader == "vanilla":
            self.iris_label.setText("Shaders need a mod loader: vanilla Minecraft can't load them.")
            self.iris_btn.hide()
        else:
            self.iris_label.setText(f"Shaders need {'Oculus' if inst.loader == 'forge' else 'Iris'}, "
                                    f"and this instance doesn't have it yet.")
            self.iris_btn.setText(f"Add {packlib.shader_mod_name(inst)}")
            self.iris_btn.setEnabled(True)
            self.iris_btn.show()
        self.iris.show()

    def install_shader_mod(self) -> None:
        inst = self.inst
        if not inst:
            return
        self.iris_btn.setEnabled(False)

        def done(report):
            self._manual(report.manual)
            if report.failed or report.missing_deps:
                QMessageBox.warning(self, "Craftd", report.summary())
            elif report.installed:
                self.runner.status("Installed " + ", ".join(report.installed))
            self.mods_changed.emit()
            self.reload()

        def failed(msg):
            self.iris_btn.setEnabled(True)
            QMessageBox.warning(self, "Craftd", msg)

        self.runner.run(lambda p: packlib.PackInstaller.install_shader_mod(self.app.installer, inst, p),
                        on_done=done, on_error=failed)

    def browse(self, kind: str) -> None:
        if not self.inst:
            return
        dialog = BrowseModsDialog(self.app, self.runner, self.inst, self, kind=kind)
        dialog.exec()
        if dialog.changed:
            self.mods_changed.emit()
        if dialog.packs_changed:
            self.packs_changed.emit()
        self.reload()


# =======================================================================================
class CarryOverTab(QWidget):
    """The feature Craftd exists for: bring the mods you already use to this instance."""

    mods_changed = Signal()
    _manual = _offer_manual

    def __init__(self, app: Craftd, runner: Runner):
        super().__init__()
        self.app, self.runner = app, runner
        self.inst: Instance | None = None
        self.cands: list[Candidate] = []
        self.shown: list[Candidate] = []
        self.detected_for: str | None = None
        self.detected_source = None
        self.ready_waitlist: list[Candidate] = []

        self.intro = QLabel()
        self.intro.setWordWrap(True)
        self.intro.setTextFormat(Qt.TextFormat.RichText)

        self.source = QComboBox()
        self.source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.source.setMinimumContentsLength(10)
        self.detect_btn = QPushButton("Detect Mods")
        self.detect_btn.clicked.connect(self.detect)
        self.show_installed = QCheckBox("Show already installed")
        self.show_installed.toggled.connect(lambda _: self._fill(self.cands))
        top = QHBoxLayout()
        top.addWidget(QLabel("Copy mods from"))
        top.addWidget(self.source, 1)
        top.addWidget(self.detect_btn)

        self.banner = QWidget()
        self.banner.setObjectName("Banner")
        self.banner_label = QLabel()
        self.banner_label.setWordWrap(True)
        self.banner_btn = QPushButton("Install Now")
        self.banner_btn.setProperty("primary", True)
        self.banner_btn.clicked.connect(self._install_waitlist)
        banner_layout = QHBoxLayout(self.banner)
        banner_layout.setContentsMargins(10, 6, 10, 6)
        banner_layout.addWidget(self.banner_label, 1)
        banner_layout.addWidget(self.banner_btn)
        self.banner.hide()

        self.table = _table(["", "Mod", "Found in", "Status", "New version"], stretch_cols=(1, 4))

        self.summary = QLabel()
        self.summary.setObjectName("Muted")
        self.summary.setWordWrap(True)
        self.copy_local = QCheckBox("Also copy jars not on Modrinth")
        self.copy_local.setToolTip("Copies them as-is. Craftd can't check if they work on this Minecraft version.")
        self.copy_local.toggled.connect(lambda _: self._fill(self.cands))
        self.waitlist_label = QLabel()
        self.waitlist_label.setObjectName("Muted")
        self.waitlist_label.setWordWrap(True)
        self.select_ready = QPushButton("Select Ready")
        self.select_ready.clicked.connect(self._select_ready)
        self.carry_btn = QPushButton("Carry Over Selected")
        self.carry_btn.setProperty("primary", True)
        self.carry_btn.clicked.connect(self._carry)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(self.select_ready)
        bottom.addWidget(self.carry_btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.addWidget(self.intro)
        layout.addLayout(top)
        layout.addWidget(self.banner)
        # ---- packs & settings ("extras") from the source instance
        self.extras_scan = None
        self.pack_choice: set = set()
        self.packs_there: set = set()
        self.extras_title = QLabel("ALSO BRING")
        self.extras_title.setWordWrap(True)  # it names the other instance, which can be long
        self.extras_title.setMinimumWidth(1)
        self.extras_title.setObjectName("SectionLabel")
        self.x_packs = QCheckBox("Packs")
        self.x_packs.setToolTip("Resource packs and shader packs. Packs the new instance already has are left alone.")
        self.x_config = QCheckBox("Mod settings")
        self.x_config.setToolTip("The config folder. Files the new instance already has are kept unless "
                                 "“Replace” is on.")
        self.x_options = QCheckBox("Options && keybinds")
        self.x_options.setToolTip("options.txt: graphics, controls, selected resource packs.")
        self.x_servers = QCheckBox("Server list")
        self.x_servers.setToolTip("servers.dat: your multiplayer server list.")
        self.x_replace = QCheckBox("Replace what's already there")
        self.x_replace.setToolTip("Overwrite settings the new instance already has. Craftd backs them up first "
                                  "(e.g. config.craftd-backup-<date>).")
        self.choose_packs = QPushButton("Choose Packs…")
        self.choose_packs.clicked.connect(self._choose_packs)
        # worlds: never ticked for you, and only ones from the same or an older Minecraft version
        self.world_list: list = []
        self.world_choice: set = set()
        self.x_worlds = QCheckBox("Worlds")
        self.x_worlds.setToolTip("Copies worlds (the originals stay in the old instance). Only to the same or a "
                                 "newer Minecraft version, so they can't get corrupted.")
        self.x_worlds.clicked.connect(self._worlds_clicked)
        self.choose_worlds = QPushButton("Choose Worlds…")
        self.choose_worlds.clicked.connect(self._choose_worlds)
        self.source.currentIndexChanged.connect(lambda _: self._source_changed())

        layout.addWidget(self.table, 1)
        layout.addWidget(flow_row(self.show_installed, self.copy_local, spacing=18))
        layout.addWidget(self.extras_title)
        layout.addWidget(flow_row(self.x_packs, self.choose_packs, self.x_config, self.x_options, self.x_servers,
                                  self.x_worlds, self.choose_worlds, self.x_replace, spacing=14))
        layout.addWidget(self.waitlist_label)
        layout.addWidget(self.summary)
        layout.addLayout(bottom)

    # ---- instance / source selection ---------------------------------------------------------
    def set_instance(self, inst: Instance | None) -> None:
        """1.7.0: the tab fills in when it's shown (or used), not on every click on an instance."""
        self.inst = inst
        self.cands, self.shown, self.detected_for = [], [], None
        self.detected_source = None
        self._pending = True
        if self.isVisible():
            self._ensure_loaded()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._ensure_loaded()

    def _ensure_loaded(self) -> None:
        if getattr(self, "_pending", False):
            self._pending = False
            self._load_instance()

    def _load_instance(self) -> None:
        inst = self.inst
        self.table.setRowCount(0)
        self.banner.hide()
        self.source.blockSignals(True)
        self.source.clear()
        self.source.blockSignals(False)
        if not inst:
            return
        if inst.loader == "vanilla":
            self.intro.setText("This is a Vanilla instance, so it can't load mods.")
            self._set_enabled(False)
            return
        self._set_enabled(True)
        self.copy_local.setChecked(self.app.settings.carry_copy_local)
        self.intro.setText(
            f"Craftd looks at the mods in your other instances and finds the right build of each one for "
            f"{theme.strong(inst.name)} ({theme.strong(inst.summary)}). Nothing is installed until you confirm.")
        everything = self.app.manager.list()
        instances = [i for i in everything if i.id != inst.id]
        suggested = self.app.carry.suggest_source(inst, everything)
        self.source.blockSignals(True)  # one load at the end, not one per item added
        for other in instances:
            label = f"{other.name}  ({other.summary})"
            if suggested and other.id == suggested.id:
                label += "  — suggested"
            self.source.addItem(label, other.id)
        if len(instances) > 1:
            self.source.addItem("All my other instances", "__all__")
        if suggested:
            self.source.setCurrentIndex(self.source.findData(suggested.id))
        self.source.blockSignals(False)
        if not instances:
            self.summary.setText("No other instances yet. Create or import one with mods to carry them over.")
            self._set_enabled(False)
        else:
            self.summary.setText("Press Detect Mods to compare." if not suggested else "")
        self._refresh_waitlist()
        self._load_extras()

    def set_source(self, sources: list[Instance]) -> None:
        self._ensure_loaded()
        if len(sources) == 1:
            idx = self.source.findData(sources[0].id)
        else:
            idx = self.source.findData("__all__")
        if idx >= 0:
            self.source.setCurrentIndex(idx)

    def _set_enabled(self, on: bool) -> None:
        for w in (self.source, self.detect_btn, self.select_ready, self.carry_btn, self.copy_local, self.show_installed,
                  self.x_packs, self.x_config, self.x_options, self.x_servers, self.x_replace, self.choose_packs,
                  self.x_worlds, self.choose_worlds):
            w.setEnabled(on)

    # ---- packs & settings -------------------------------------------------------------------------
    def _extras_source(self) -> Instance | None:
        sources = self._sources()
        if not sources:
            return None
        # with "All my other instances", take packs/settings from the newest one
        return max(sources, key=lambda s: self.app.order.key(s.game_version))

    def _load_worlds(self, src: Instance | None) -> None:
        from .. import worlds
        inst = self.inst
        self.world_list = worlds.scan(src, sizes=False) if (inst and src) else []
        self.world_choice = set()
        ok = [w for w in self.world_list if not worlds.why_not(w, inst, self.app.order)]
        self.x_worlds.setChecked(False)
        if not self.world_list:
            self.x_worlds.setText("Worlds (none)")
        elif len(ok) == len(self.world_list):
            self.x_worlds.setText(f"Worlds ({len(ok)})")
        else:
            self.x_worlds.setText(f"Worlds ({len(ok)} of {len(self.world_list)} can come)")
        self.x_worlds.setEnabled(bool(ok))
        self.choose_worlds.setEnabled(bool(self.world_list))

    def missing_mods(self) -> list[str]:
        """Mods the old instance has that this one won't have after carrying over (for the worlds warning)."""
        chosen = {c.key for c in self._checked()} if self.shown else set()
        out = []
        for c in self.cands:
            if c.status == Status.INSTALLED:
                continue
            coming = c.key in chosen and (c.status == Status.AVAILABLE or
                                          (c.status == Status.LOCAL and self.copy_local.isChecked()))
            if not coming:
                out.append(c.title)
        return out

    def _choose_worlds(self) -> None:
        from .dialogs import ChooseWorldsDialog
        if not self.world_list or not self.inst:
            return
        dlg = ChooseWorldsDialog(self.world_list, self.inst, self.app.order, self.world_choice, self,
                                 missing_mods=self.missing_mods(), runner=self.runner)
        if dlg.exec():
            self.world_choice = dlg.chosen()
            n = len(self.world_choice)
            self.x_worlds.setChecked(n > 0)
            if n:
                self.x_worlds.setText(f"Worlds ({n} picked)")

    def _worlds_clicked(self, checked: bool) -> None:
        if checked and not self.world_choice:  # ticking it means "let me pick which ones"
            self._choose_worlds()
            self.x_worlds.setChecked(bool(self.world_choice))

    def chosen_worlds(self) -> list:
        if not self.x_worlds.isChecked():
            return []
        return [w for w in self.world_list if w.path in self.world_choice]

    def _load_extras(self) -> None:
        from .. import extras
        inst, src = self.inst, self._extras_source()
        self._load_worlds(src)
        self.extras_scan = extras.scan(src) if (inst and src) else None
        found = self.extras_scan
        boxes = (self.x_packs, self.x_config, self.x_options, self.x_servers)
        if not found or found.empty:
            self.extras_title.setText("ALSO BRING" + (f" FROM {src.name.upper()}: NOTHING FOUND" if src else ""))
            for b in boxes + (self.x_replace,):
                b.setChecked(False)
                b.setEnabled(False)
            self.choose_packs.setEnabled(False)
            return
        choice = extras.default_choice(found, inst, self.app.settings)
        self.pack_choice = set(choice.packs)
        self.packs_there = extras.packs_already_there(found, inst)
        self.extras_title.setText(f"ALSO BRING FROM {src.name.upper()}")
        n_packs, n_new = len(found.packs), len(found.packs) - len(self.packs_there)
        size = extras.human_size(sum(extras._size(p) for p in found.packs if p not in self.packs_there))
        if not n_packs:
            self.x_packs.setText("Packs (none)")
        elif n_new == n_packs:
            self.x_packs.setText(f"Packs ({n_packs}, {size})")
        elif n_new:
            self.x_packs.setText(f"Packs ({n_new} new, {size} · {len(self.packs_there)} already copied)")
        else:
            self.x_packs.setText(f"Packs (all {n_packs} already copied)")
        n_cfg, n_cfg_new = len(found.config_files), len(extras.new_config_files(found, inst))
        if not n_cfg:
            self.x_config.setText("Mod settings (none)")
        elif n_cfg_new == n_cfg:
            self.x_config.setText(f"Mod settings ({n_cfg} files)")
        elif n_cfg_new:
            self.x_config.setText(f"Mod settings ({n_cfg_new} new of {n_cfg} files)")
        else:
            self.x_config.setText(f"Mod settings (all {n_cfg} already there)")
        for box, available, on in ((self.x_packs, bool(found.packs), bool(choice.packs)),
                                   (self.x_config, bool(found.config_files), choice.config),
                                   (self.x_options, found.options, choice.options),
                                   (self.x_servers, found.servers, choice.servers)):
            box.setEnabled(available)
            box.setChecked(on)
        self.x_replace.setEnabled(True)
        self.x_replace.setChecked(False)
        self.choose_packs.setEnabled(bool(found.packs))

    def _choose_packs(self) -> None:
        from .dialogs import ChoosePacksDialog
        if not self.extras_scan:
            return
        dlg = ChoosePacksDialog(self.extras_scan, self.pack_choice, self, already=self.packs_there)
        if dlg.exec():
            self.pack_choice = dlg.chosen()
            n = len(self.pack_choice)
            self.x_packs.setChecked(n > 0)
            self.x_packs.setText(f"Packs ({n} of {len(self.extras_scan.packs)})")

    def extras_choice(self):
        from .. import extras
        found = self.extras_scan
        if not found:
            return None
        choice = extras.ExtrasChoice(
            packs=[p for p in found.packs if p in self.pack_choice] if self.x_packs.isChecked() else [],
            config=self.x_config.isChecked(), options=self.x_options.isChecked(),
            servers=self.x_servers.isChecked(), replace=self.x_replace.isChecked())
        if not (choice.packs or choice.config or choice.options or choice.servers):
            return None
        return choice

    def _sources(self) -> list[Instance]:
        data = self.source.currentData()
        others = [i for i in self.app.manager.list() if self.inst and i.id != self.inst.id]
        return others if data == "__all__" else [i for i in others if i.id == data]

    def _source_changed(self) -> None:
        """Keep the mod list and the "Also bring" section on the same source."""
        self._load_extras()
        if (self.inst and self.detected_for == self.inst.id and self.source.currentData()
                and self.source.currentData() != self.detected_source):
            self.detect()

    def ensure_detected(self) -> None:
        """Called when the tab is shown: auto-detect once per instance."""
        self._ensure_loaded()
        if self.inst and self.detected_for != self.inst.id and self.detect_btn.isEnabled() \
                and self.source.currentData():
            self.detect()

    # ---- detection ------------------------------------------------------------------------
    def detect(self) -> None:
        inst, sources = self.inst, self._sources()
        if not inst or not sources:
            return
        self.detected_for = inst.id
        self.detected_source = source = self.source.currentData()
        self.detect_btn.setEnabled(False)
        self.table.setRowCount(0)
        self.summary.setText("Detecting…")

        def done(cands):
            self.detect_btn.setEnabled(True)
            # ignore results from a source the user has since switched away from
            if self.inst and inst.id == self.inst.id and source == self.detected_source:
                self.cands = cands
                self._fill(cands)

        def failed(msg):
            self.detect_btn.setEnabled(True)
            self.detected_for = None
            self.summary.setText(f"Couldn't check mods: {msg}")

        self.runner.run(lambda p: self.app.carry.detect(inst, sources, p), on_done=done, on_error=failed)

    def retheme(self) -> None:
        if self.cands:
            checked = {c.key for c in self._checked()}
            self._fill(self.cands)
            for row, c in enumerate(self.shown):
                item = self.table.item(row, 0)
                if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                    item.setCheckState(Qt.CheckState.Checked if c.key in checked else Qt.CheckState.Unchecked)

    @fills_table
    def _fill(self, cands: list[Candidate]) -> None:
        show_installed = self.show_installed.isChecked()
        self.shown = [c for c in cands if show_installed or c.status != Status.INSTALLED]
        self.table.setRowCount(len(self.shown))
        tips = {
            Status.AVAILABLE: "A build for this instance exists and will be downloaded.",
            Status.UNAVAILABLE: "No build for this version yet. If selected, Craftd adds it to the waitlist and "
                                "tells you when one is released.",
            Status.LOCAL: "This jar isn't on Modrinth, so Craftd can't check it against this version.",
            Status.INSTALLED: "Already in this instance.",
            Status.WRONG_LOADER: "This mod isn't made for this loader, so there's nothing to wait for.",
            Status.WAITLISTED: "Already on the waitlist. Craftd tells you when a build for this version comes out.",
        }
        for row, c in enumerate(self.shown):
            if c.status == Status.AVAILABLE:
                check = _check_item(True)
            elif c.status == Status.UNAVAILABLE:
                check = _check_item(True)  # selected by default -> goes on the waitlist
            elif c.status == Status.LOCAL:
                check = _check_item(False, enabled=self.copy_local.isChecked())
            else:
                check = _check_item(False, enabled=False)
            self.table.setItem(row, 0, check)
            self.table.setItem(row, 1, _text_item(c.title, bold=True))
            self.table.setItem(row, 2, _text_item(", ".join(c.sources), "muted"))
            status_label = (f"Not for {self.inst.loader_label}" if c.status == Status.WRONG_LOADER and self.inst
                            else STATUS_LABELS[c.status])
            self.table.setItem(row, 3, _text_item(status_label, c.status.value, c.note or tips[c.status], bold=True))
            label = c.target_version_number + ("  beta" if c.is_prerelease else "") + ("  📌" if c.note.startswith("Exact") else "")
            self.table.setItem(row, 4, _text_item(label, "unavailable" if c.is_prerelease else "muted", c.note or None,
                                                  mono=True))

        counts = {s: sum(1 for c in cands if c.status == s) for s in Status}
        if not cands:
            self.summary.setText("The source instance has no mods.")
        else:
            self.summary.setText(
                f"{counts[Status.AVAILABLE]} ready · {counts[Status.UNAVAILABLE]} no build yet · "
                f"{counts[Status.LOCAL]} not on Modrinth · {counts[Status.INSTALLED]} already installed"
                + (f" · {counts[Status.WAITLISTED]} waitlisted" if counts[Status.WAITLISTED] else "")
                + (f" · {counts[Status.WRONG_LOADER]} not for {self.inst.loader_label}"
                   if counts[Status.WRONG_LOADER] and self.inst else ""))

    def _select_ready(self) -> None:
        for row, c in enumerate(self.shown):
            item = self.table.item(row, 0)
            if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                item.setCheckState(Qt.CheckState.Checked if c.status == Status.AVAILABLE else Qt.CheckState.Unchecked)

    def _checked(self) -> list[Candidate]:
        return [c for row, c in enumerate(self.shown)
                if self.table.item(row, 0).checkState() == Qt.CheckState.Checked]

    # ---- applying ---------------------------------------------------------------------------
    def _carry(self) -> None:
        inst, chosen = self.inst, self._checked()
        x_choice, x_found = self.extras_choice(), self.extras_scan
        worlds_chosen = self.chosen_worlds()
        if not inst or not (chosen or x_choice or worlds_chosen):
            self.summary.setText("Tick the mods, packs, settings or worlds you want first.")
            return
        ready = sum(1 for c in chosen if c.status == Status.AVAILABLE)
        waiting = sum(1 for c in chosen if c.status == Status.UNAVAILABLE)
        local = sum(1 for c in chosen if c.status == Status.LOCAL)
        lines = [f"• Download {ready} mod(s) (plus any required dependencies)"] if ready else []
        if waiting:
            lines.append(f"• Waitlist {waiting} mod(s) that have no {inst.game_version} build yet")
        if local:
            lines.append(f"• Copy {local} jar(s) as-is (unverified)")
        if x_choice:
            what = []
            if x_choice.packs:
                what.append(f"{len(x_choice.packs)} pack(s)")
            if x_choice.config:
                what.append("mod settings")
            if x_choice.options:
                what.append("options & keybinds")
            if x_choice.servers:
                what.append("server list")
            lines.append(f"• Copy {', '.join(what)} from {x_found.source.name}")
            if x_choice.replace:
                lines.append("• Replace settings it already has (backed up first)")
            else:
                lines.append("• Keep any settings it already has")
        if worlds_chosen:
            lines.append(f"• Copy {len(worlds_chosen)} world(s): {', '.join(w.name for w in worlds_chosen)} "
                         "(the originals stay where they are)")
            missing = self.missing_mods()
            if missing:
                names = ", ".join(missing[:5]) + ("…" if len(missing) > 5 else "")
                lines.append(f"\n⚠ {len(missing)} mod(s) from the old instance won't be in this one ({names}). "
                             "Their blocks and items disappear from the copied worlds when you open them.")
        if QMessageBox.question(self, "Carry over", f"For {inst.name}:\n\n" + "\n".join(lines)) \
                != QMessageBox.StandardButton.Yes:
            return
        self.carry_btn.setEnabled(False)

        def done(report):
            self.carry_btn.setEnabled(True)
            QMessageBox.information(self, "Carry over finished", report.summary())
            self._manual(getattr(report, "manual", []))
            self.mods_changed.emit()
            self.detected_for = None
            self.detect()
            self._refresh_waitlist()

        def failed(msg):
            self.carry_btn.setEnabled(True)
            QMessageBox.warning(self, "Craftd", msg)

        copy_local = self.copy_local.isChecked()
        manual = []

        def work(progress):
            from .. import extras
            texts = []
            if chosen:
                carried = self.app.carry.carry(inst, chosen, progress, copy_local=copy_local)
                manual.extend(carried.manual)
                texts.append(carried.summary())
            if x_choice:
                texts.append(extras.apply(x_found, inst, x_choice, progress).summary())
            if worlds_chosen:
                from .. import worlds
                texts.append(worlds.copy_worlds(worlds_chosen, inst, self.app.order, progress).summary())
            return "\n".join(t for t in texts if t) or "Nothing to do."

        def done_text(text):
            class _R:  # the finished dialog only needs .summary() and .manual
                def summary(self):
                    return text
            _R.manual = manual
            done(_R())
            self._load_extras()

        self.runner.run(work, on_done=done_text, on_error=failed)

    # ---- waitlist -----------------------------------------------------------------------------
    def _refresh_waitlist(self) -> None:
        inst = self.inst
        if not inst:
            return
        waiting = self.app.carry.waitlist(inst)
        self.waitlist_label.setText(
            f"Waitlist: {', '.join(e['title'] for e in waiting)}. Craftd checks for new builds every time it starts."
            if waiting else "")
        if waiting:
            def done(ready):
                if self.inst and inst.id == self.inst.id:
                    self.show_ready(ready)
            self.runner.run(lambda p: self.app.carry.check_waitlist(inst), on_done=done, on_error=lambda _: None)

    def show_ready(self, ready: list[Candidate]) -> None:
        self._ensure_loaded()
        self.ready_waitlist = ready
        if ready:
            names = ", ".join(c.title for c in ready)
            self.banner_label.setText(f"🎉 New builds for {self.inst.game_version} are out: {names}")
            self.banner.show()
        else:
            self.banner.hide()

    def _install_waitlist(self) -> None:
        inst, ready = self.inst, list(self.ready_waitlist)

        def done(report):
            self.banner.hide()
            QMessageBox.information(self, "Craftd", report.summary())
            self._manual(report.manual)
            self.mods_changed.emit()
            self._refresh_waitlist()
            if self.detected_for:
                self.detected_for = None
                self.detect()

        self.runner.run(lambda p: self.app.carry.install_from_waitlist(inst, ready, p), on_done=done)


# =======================================================================================
class CrashTab(QWidget):
    """Explains the newest crash report for the selected instance in plain English."""

    unseen = Signal(bool)

    def __init__(self, app: Craftd, runner: Runner):
        super().__init__()
        from PySide6.QtWidgets import QScrollArea
        self.app, self.runner = app, runner
        self.inst: Instance | None = None
        self.diag = None

        self.title = QLabel()
        self.title.setObjectName("DetailTitle")
        self.title.setWordWrap(True)
        self.meta = QLabel()
        self.meta.setObjectName("Muted")
        self.meta.setWordWrap(True)
        self.explanation = QLabel()
        self.explanation.setWordWrap(True)
        self.explanation.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        try_label = QLabel("WHAT TO TRY")
        try_label.setObjectName("SectionLabel")
        self.suggestions = QLabel()
        self.suggestions.setWordWrap(True)
        self.suggestions.setTextFormat(Qt.TextFormat.RichText)
        report_label = QLabel("FROM THE REPORT")
        report_label.setObjectName("SectionLabel")
        self.excerpt = QLabel()
        self.excerpt.setObjectName("Excerpt")
        self.excerpt.setWordWrap(True)
        self.excerpt.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.open_btn = QPushButton("Open Crash Report")
        self.open_btn.clicked.connect(self._open_report)
        self.rescan_btn = QPushButton("Rescan")
        self.rescan_btn.clicked.connect(self.refresh)
        buttons = QHBoxLayout()
        self.share_btn = QPushButton("Share Report…")
        self.share_btn.setToolTip("Get a link to this report for a friend or a bug report. You see what's uploaded first.")
        self.share_btn.clicked.connect(self._share_report)
        buttons.addWidget(self.open_btn)
        buttons.addWidget(self.share_btn)
        buttons.addWidget(self.rescan_btn)
        buttons.addStretch(1)

        self.details = QWidget()
        dl = QVBoxLayout(self.details)
        dl.setContentsMargins(0, 0, 8, 0)
        dl.setSpacing(8)
        for w in (self.title, self.meta, self.explanation, try_label, self.suggestions, report_label, self.excerpt):
            dl.addWidget(w)
        dl.addLayout(buttons)
        dl.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self.details)
        self.scroll = scroll

        self.empty = QLabel()
        self.empty.setObjectName("Muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(self.empty, 1)
        self._show(None, searching=True)

    def set_instance(self, inst: Instance | None) -> None:
        self.inst = inst
        self.diag = None
        self.unseen.emit(False)
        if inst:
            self.refresh()
        else:
            self._show(None)

    def refresh(self) -> None:
        inst = self.inst
        if not inst:
            return
        from ..crash import latest_diagnosis

        def done(diag):
            if self.inst and inst.id == self.inst.id:
                self.diag = diag
                self._show(diag)
                seen = self.app.manager.load_meta(inst).get("crash_seen", 0)
                self.unseen.emit(bool(diag and not diag.resolved and diag.when > seen + 0.5))

        self.runner.run(lambda p: latest_diagnosis(inst), on_done=done, on_error=lambda _: self._show(None),
                        progress=lambda _: None)

    def mark_seen(self) -> None:
        if self.inst and self.diag:
            meta = self.app.manager.load_meta(self.inst)
            meta["crash_seen"] = self.diag.when
            self.app.manager.save_meta(self.inst, meta)
        self.unseen.emit(False)

    def _show(self, diag, searching: bool = False) -> None:
        from html import escape
        self.scroll.setVisible(diag is not None)
        self.empty.setVisible(diag is None)
        if diag is None:
            self.empty.setText("Looking for crash reports…" if searching else
                               "No crashes found for this instance.\n\nIf the game crashes, open this tab and Craftd "
                               "will explain what went wrong.")
            return
        self.title.setText(diag.title)
        where = diag.source.name if diag.source else ""
        if diag.resolved:
            self.meta.setText(f"✓ Old crash ({diag.when_text}). The game has started fine since, so this is "
                              f"probably already fixed. · {where}")
        else:
            self.meta.setText(f"Newest crash: {diag.when_text} · {where}")
        self.explanation.setText(diag.explanation)
        self.suggestions.setText("<ul style='margin-left:-20px'>" +
                                 "".join(f"<li>{escape(s)}</li>" for s in diag.suggestions) + "</ul>")
        self.excerpt.setText(diag.excerpt or "(no single error line found)")
        self.excerpt.setFont(theme.mono_font())

    def _share_report(self) -> None:
        from ..gamelog import Log4jText, read
        from .sharelog import share
        if not (self.diag and self.diag.source):
            return
        try:
            text = Log4jText().feed(read(self.diag.source)[0])
        except (OSError, EOFError) as exc:
            QMessageBox.warning(self, "Craftd", f"Couldn't read the report: {exc}")
            return
        self._share_dialog = share(self.app, text, self.window())

    def _open_report(self) -> None:
        if self.diag and self.diag.source:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.diag.source)))
