"""Settings → Skins: your skin and cape, and a library of skins to switch between, import, edit and export.

Changes here happen right away (like clearing the cache), not on Save: "Use" changes your Minecraft skin
through Mojang's official services, the cape menu changes your cape.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMenu, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from .. import skins as skinlib
from ..core import Craftd
from .skinview import SkinView, thumbnail
from .widgets import flow_row
from .workers import Runner

SKIN_ROLE = Qt.ItemDataRole.UserRole + 40
THUMB = QSize(84, 128)


def _muted(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("Muted")
    label.setWordWrap(True)
    return label


class SkinsPanel(QWidget):
    """The Skins page. `open_accounts` asks Settings to show the Accounts page (when nobody's signed in)."""

    open_accounts = Signal()

    def __init__(self, app: Craftd, parent=None, load: bool = True):
        """load=False: wait until the page is shown (Settings calls load_current) before asking Mojang."""
        super().__init__(parent)
        self.app = app
        self.runner = Runner(lambda _m: None, self._error)
        self.profile: skinlib.Profile | None = None
        self.current_png: bytes | None = None
        self.in_use: str | None = None  # id of the library skin that's your skin right now
        self.busy = False
        self.shown_for: str | None = "?"  # the account whose skin is showing (None: nobody signed in)

        # ---- your skin --------------------------------------------------------------------------------
        self.view = SkinView()
        self.view.setFixedSize(220, 300)
        self.who = QLabel()
        self.who.setObjectName("SectionLabel")
        self.cape = QComboBox()
        self.cape.setToolTip("Capes your account owns. Mojang doesn't let launchers add new ones.")
        self.cape.activated.connect(self._cape_chosen)
        self.keep_btn = QPushButton("Save to Library")
        self.keep_btn.setToolTip("Keep your current skin in the library, so you can switch back to it later")
        self.keep_btn.clicked.connect(self.keep_current)
        self.status = _muted("")
        self.sign_in_btn = QPushButton("Sign In…")
        self.sign_in_btn.clicked.connect(self.open_accounts)
        self.sign_in_btn.hide()
        cape_row = QHBoxLayout()
        cape_row.addWidget(QLabel("Cape"))
        cape_row.addWidget(self.cape, 1)
        left = QVBoxLayout()
        left.addWidget(self.who)
        left.addWidget(self.view, 0, Qt.AlignmentFlag.AlignHCenter)
        left.addLayout(cape_row)
        left.addWidget(self.keep_btn)
        left.addWidget(self.sign_in_btn)
        left.addStretch(1)
        left_box = QWidget()
        left_box.setLayout(left)
        left_box.setFixedWidth(max(250, self.keep_btn.sizeHint().width() + 24))  # Large text needs more

        # ---- the library -------------------------------------------------------------------------------
        self.list = QListWidget()
        self.list.setObjectName("SkinLibrary")
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setIconSize(THUMB)
        self.list.setGridSize(QSize(THUMB.width() + 36, THUMB.height() + 44))
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setWordWrap(True)
        self.list.setMinimumHeight(THUMB.height() * 2 + 100)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.list.itemDoubleClicked.connect(lambda _i: self.edit_selected())
        self.list.itemSelectionChanged.connect(self._selected_changed)

        self.add_btn = QPushButton("Add")
        add_menu = QMenu(self.add_btn)
        add_menu.addAction("From a File…", self.add_from_file)
        add_menu.addAction("From a Player…", self.add_from_player)
        self.launcher_action = add_menu.addAction("From the Minecraft Launcher", self.add_from_launcher)
        self.add_btn.setMenu(add_menu)
        self.new_btn = QPushButton("New Skin…")
        self.new_btn.clicked.connect(self.new_skin)
        self.use_btn = QPushButton("Use")
        self.use_btn.setProperty("primary", True)
        self.use_btn.setToolTip("Make this your Minecraft skin")
        self.use_btn.clicked.connect(self.use_selected)
        self.edit_btn = QPushButton("Edit…")
        self.edit_btn.clicked.connect(self.edit_selected)
        self.arms = QComboBox()
        self.arms.addItem("Classic arms (4 px)", "classic")
        self.arms.addItem("Slim arms (3 px)", "slim")
        self.arms.setToolTip("Which arms this skin was made for")
        self.arms.activated.connect(self._arms_chosen)
        self.more_btn = QPushButton("More")
        self.more_menu = QMenu(self.more_btn)
        self.more_menu.addAction("Rename…", self.rename_selected)
        self.more_menu.addAction("Duplicate", self.duplicate_selected)
        self.more_menu.addAction("Export PNG…", self.export_selected)
        self.more_menu.addSeparator()
        self.more_menu.addAction("Delete…", self.delete_selected)
        self.more_btn.setMenu(self.more_menu)
        self.empty = _muted("No skins yet. Add one from a file or another player, or make a new one.")

        lib_head = QHBoxLayout()
        lib_label = QLabel("LIBRARY")
        lib_label.setObjectName("SectionLabel")
        lib_head.addWidget(lib_label)
        lib_head.addStretch(1)
        lib_head.addWidget(self.add_btn)
        lib_head.addWidget(self.new_btn)
        right = QVBoxLayout()
        right.addLayout(lib_head)
        right.addWidget(self.empty)
        right.addWidget(self.list, 1)
        right.addWidget(flow_row(self.use_btn, self.edit_btn, self.arms, self.more_btn))

        top = QHBoxLayout()
        top.setSpacing(18)
        top.addWidget(left_box, 0)
        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.VLine)
        divider.setObjectName("Divider")
        top.addWidget(divider)
        top.addLayout(right, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(top)
        layout.addWidget(self.status)
        note = _muted("Use changes your skin with Mojang right away: it shows in game the next time you join a world "
                      "or server. Skins in the library stay on this computer.")
        layout.addWidget(note)

        self.fill_library()
        if load:
            self.load_current()

    # ---- helpers ----------------------------------------------------------------------------------------
    def _error(self, message: str) -> None:
        self._set_busy(False)
        self.status.setText(message)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        for w in (self.use_btn, self.cape, self.keep_btn):
            w.setEnabled(not busy and (w is not self.use_btn or self.selected() is not None))
        if not busy:
            self._selected_changed()

    def selected(self) -> skinlib.Skin | None:
        item = self.list.currentItem()
        return self.app.skins.get(item.data(SKIN_ROLE)) if item and item.isSelected() else None

    def _image(self, skin: skinlib.Skin) -> QImage:
        try:
            return self.app.skins.image(skin)
        except (OSError, skinlib.SkinError):
            return QImage()

    # ---- your skin ----------------------------------------------------------------------------------
    def load_current(self, note: str = "") -> None:
        """Show the active account's skin and capes. `note` is shown once they're loaded."""
        self._note = note
        acc = self.app.accounts.active()
        self.shown_for = acc.uuid if acc else None
        self.sign_in_btn.setVisible(acc is None)
        if acc is None:
            self.who.setText("NOT SIGNED IN")
            self.status.setText("Sign in to see and change your Minecraft skin. The library works without it.")
            self.view.set_skin(None)
            self.cape.clear()
            self.cape.setEnabled(False)
            self.keep_btn.setEnabled(False)
            return
        self.who.setText(f"{acc.name.upper()}'S SKIN")
        self.status.setText("Loading your skin…")
        service = self.app.skin_service

        def work(_p):
            prof = service.current()
            cape_png = None
            if prof.cape and prof.cape.url:
                try:
                    cape_png = self.app.auth.download_png(prof.cape.url)
                except Exception:  # a missing cape picture isn't worth an error
                    cape_png = None
            return prof, service.current_png(prof), cape_png

        self._set_busy(True)
        self.runner.run(work, on_done=self._show_current, on_error=self._error)

    def _show_current(self, result) -> None:
        prof, png, cape_png = result
        self.profile, self.current_png = prof, png
        img = QImage.fromData(png) if png else QImage()
        cape = QImage.fromData(cape_png) if cape_png else None
        self.view.set_skin(img if not img.isNull() else None, prof.variant == "slim", cape)
        self.cape.clear()
        self.cape.addItem("No cape", None)
        for c in prof.capes:
            self.cape.addItem(c.name, c.id)
        active = prof.cape
        self.cape.setCurrentIndex(self.cape.findData(active.id) if active else 0)
        self.cape.setEnabled(bool(prof.capes))
        if not prof.capes:
            self.cape.setItemText(0, "No capes on this account")
        match = self.app.skins.find_same(png) if png else None
        self.in_use = match.id if match else None
        self.status.setText(getattr(self, "_note", ""))
        self._set_busy(False)
        self.fill_library()

    def _cape_chosen(self, index: int) -> None:
        cape_id = self.cape.itemData(index)
        if self.profile and (self.profile.cape.id if self.profile.cape else None) == cape_id:
            return
        self.status.setText("Changing your cape…")
        self._set_busy(True)
        service = self.app.skin_service
        name = self.cape.itemText(index)
        self.runner.run(lambda _p: service.set_cape(cape_id),
                        on_done=lambda _prof: self.load_current(note=f"Cape: {name}." if cape_id else "Cape hidden."),
                        on_error=self._error)

    def keep_current(self) -> None:
        if not self.current_png:
            return
        same = self.app.skins.find_same(self.current_png)
        if same:
            self.status.setText(f"It's already in the library as {same.name}.")
            self._select(same.id)
            return
        acc = self.app.accounts.active()
        skin = self.app.skins.add(self.current_png, f"{acc.name}'s skin" if acc else "My skin",
                                  self.profile.variant if self.profile else None, source="current")
        self.in_use = skin.id
        self.fill_library(select=skin.id)
        self.status.setText(f"Saved as {skin.name}.")

    # ---- the library ----------------------------------------------------------------------------------
    def fill_library(self, select: str | None = None) -> None:
        keep = select or (self.selected().id if self.selected() else None)
        self.list.clear()
        for skin in self.app.skins.skins:
            img = self._image(skin)
            pm = thumbnail(img, THUMB, skin.slim) if not img.isNull() else None
            icon = QIcon()
            if pm:  # the same picture when selected (Qt would tint it grey)
                icon.addPixmap(pm, QIcon.Mode.Normal)
                icon.addPixmap(pm, QIcon.Mode.Selected)
            item = QListWidgetItem(icon, skin.name + ("\n✓ In use" if skin.id == self.in_use else ""))
            item.setData(SKIN_ROLE, skin.id)
            item.setToolTip(f"{skin.name} · {'slim' if skin.slim else 'classic'} arms")
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            self.list.addItem(item)
            if skin.id == keep:
                self.list.setCurrentItem(item)
        self.empty.setVisible(not self.app.skins.skins)
        self.list.setVisible(bool(self.app.skins.skins))
        from ..external import default_folder
        self.launcher_action.setEnabled(bool(skinlib.launcher_skins(default_folder("official"))))
        self._selected_changed()

    def _select(self, skin_id: str) -> None:
        for i in range(self.list.count()):
            if self.list.item(i).data(SKIN_ROLE) == skin_id:
                self.list.setCurrentItem(self.list.item(i))
                self.list.item(i).setSelected(True)

    def _selected_changed(self) -> None:
        skin = self.selected()
        signed_in = self.app.accounts.active() is not None
        self.use_btn.setEnabled(skin is not None and signed_in and not self.busy)
        self.use_btn.setToolTip("Make this your Minecraft skin" if signed_in else "Sign in first (Accounts)")
        for w in (self.edit_btn, self.arms, self.more_btn):
            w.setEnabled(skin is not None)
        if skin:
            self.arms.setCurrentIndex(self.arms.findData(skin.variant))

    def _arms_chosen(self, index: int) -> None:
        skin = self.selected()
        if skin and self.arms.itemData(index) != skin.variant:
            self.app.skins.set_variant(skin, self.arms.itemData(index))
            self.fill_library(select=skin.id)

    def _added(self, skin: skinlib.Skin) -> None:
        self.fill_library(select=skin.id)
        self.status.setText(f"Added {skin.name}.")

    def add_from_file(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Add Skins", str(Path.home()), "Skins (*.png)")
        added = None
        for path in paths:
            try:
                added = self.app.skins.add_file(Path(path))
            except (OSError, skinlib.SkinError) as exc:
                QMessageBox.warning(self, "Craftd", f"Couldn't add {Path(path).name}: {exc}")
        if added:
            self._added(added)

    def add_from_player(self) -> None:
        name, ok = QInputDialog.getText(self, "Add a Player's Skin", "Minecraft name:", QLineEdit.EchoMode.Normal, "")
        if not ok or not name.strip():
            return
        self.status.setText(f"Getting {name.strip()}'s skin…")
        service = self.app.skin_service

        def done(result):
            real, png, variant = result
            self.status.setText("")
            self._added(self.app.skins.add(png, real, variant, source=f"player:{real}"))

        self.runner.run(lambda _p: service.player(name), on_done=done, on_error=self._error)

    def add_from_launcher(self) -> None:
        from ..external import default_folder
        found = skinlib.launcher_skins(default_folder("official"))
        new = [(n, png, v) for n, png, v in found if not self.app.skins.find_same(png)]
        if not new:
            self.status.setText("Every skin from the Minecraft Launcher is already in the library.")
            return
        last = None
        for name, png, variant in new:
            last = self.app.skins.add(png, name, variant, source="launcher")
        self.fill_library(select=last.id)
        self.status.setText(f"Added {len(new)} skin(s) from the Minecraft Launcher.")

    def use_selected(self) -> None:
        skin = self.selected()
        if not skin or self.busy:
            return
        png = self.app.skins.path(skin).read_bytes()
        self.status.setText(f"Changing your skin to {skin.name}…")
        self._set_busy(True)
        service = self.app.skin_service

        def done(_prof):
            self.in_use = skin.id
            self.load_current(note=f"Your skin is now {skin.name}. It shows in game the next time you join a world.")

        self.runner.run(lambda _p: service.use(png, skin.variant), on_done=done, on_error=self._error)

    def edit_selected(self) -> None:
        skin = self.selected()
        if skin:
            self.open_editor(skin=skin)

    def new_skin(self) -> None:
        from .skineditor import NewSkinDialog
        dialog = NewSkinDialog(self.app, self, current=self.current_png,
                               current_variant=self.profile.variant if self.profile else "classic")
        if dialog.exec() and dialog.image is not None:
            self.open_editor(image=dialog.image, variant=dialog.variant, name=dialog.name)

    def open_editor(self, skin: skinlib.Skin | None = None, image: QImage | None = None, variant: str = "classic",
                    name: str = "New skin") -> None:
        from .skineditor import SkinEditor
        editor = SkinEditor(self.app, self, skin=skin, image=image, variant=variant, name=name)
        editor.exec()
        if editor.saved is not None:
            self.fill_library(select=editor.saved.id)
            if editor.used:
                self.in_use = editor.saved.id
                self.load_current()

    def rename_selected(self) -> None:
        skin = self.selected()
        if not skin:
            return
        name, ok = QInputDialog.getText(self, "Rename Skin", "Name:", QLineEdit.EchoMode.Normal, skin.name)
        if ok and name.strip():
            try:
                self.app.skins.rename(skin, name)
            except skinlib.SkinError as exc:
                QMessageBox.warning(self, "Craftd", str(exc))
                return
            self.fill_library(select=skin.id)

    def duplicate_selected(self) -> None:
        skin = self.selected()
        if skin:
            self._added(self.app.skins.duplicate(skin))

    def export_selected(self) -> None:
        skin = self.selected()
        if not skin:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Skin", str(Path.home() / f"{skin.name}.png"),
                                              "PNG image (*.png)")
        if path:
            try:
                self.app.skins.export(skin, Path(path))
                self.status.setText(f"Exported {skin.name}.")
            except OSError as exc:
                QMessageBox.warning(self, "Craftd", f"Couldn't export it: {exc}")

    def delete_selected(self) -> None:
        skin = self.selected()
        if not skin:
            return
        note = "\n\nIt's your skin right now: deleting it here doesn't change that." if skin.id == self.in_use else ""
        if QMessageBox.question(self, "Delete Skin", f"Delete {skin.name} from the library?{note}") \
                != QMessageBox.StandardButton.Yes:
            return
        self.app.skins.delete(skin)
        if skin.id == self.in_use:
            self.in_use = None
        self.fill_library()

    def _menu(self, pos) -> None:
        item = self.list.itemAt(pos)
        if not item:
            return
        self.list.setCurrentItem(item)
        menu = QMenu(self)
        use = menu.addAction("Use", self.use_selected)
        use.setEnabled(self.use_btn.isEnabled())
        menu.addAction("Edit…", self.edit_selected)
        menu.addSeparator()
        menu.addAction("Rename…", self.rename_selected)
        menu.addAction("Duplicate", self.duplicate_selected)
        menu.addAction("Export PNG…", self.export_selected)
        menu.addSeparator()
        menu.addAction("Delete…", self.delete_selected)
        menu.exec(self.list.viewport().mapToGlobal(pos))
