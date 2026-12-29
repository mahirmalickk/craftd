"""New Instance, Import from, Settings, Issues, Choose Packs/Worlds, Share and Change Version dialogs."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QRadioButton,
    QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from ..core import Craftd
from ..external import external_folder
from ..instances import LOADER_LABELS, LOADERS, Instance
from ..paths import prism_instance_dirs
from . import theme
from .blocks import art_pixel
from .widgets import ElidedLabel, WrapCheckBox, can_minimize, flow_row, room_for_everything
from .workers import Runner


def _muted(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("Muted")
    label.setWordWrap(True)
    return label


def fit_combo(combo: QComboBox, chars: int = 10) -> QComboBox:
    """Let a combo box shrink with its window instead of growing to its longest item (long items are cut
    off with … and shown in full in the open list)."""
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(chars)
    combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return combo


def creatable_loaders() -> list[str]:
    """Loaders New Instance offers: the ones Craftd can launch, Vanilla first."""
    from ..launch import SUPPORTED_LOADERS
    return ["vanilla"] + [key for key in LOADERS if key in SUPPORTED_LOADERS and key != "vanilla"]


# ---------------------------------------------------------------------------------------
class NewInstanceDialog(QDialog):
    """Name, Minecraft version, loader, and where to carry mods over from. The instance is Craftd's own."""

    def __init__(self, app: Craftd, parent=None):
        super().__init__(parent)
        self.app = app
        self.setWindowTitle("New Instance")
        self.setMinimumWidth(600)
        self._name_edited = False
        self.instances = app.manager.list()

        self.name = QLineEdit()
        self.name.textEdited.connect(lambda _: setattr(self, "_name_edited", True))
        self.version = QComboBox()
        self.version.setEditable(True)
        self.snapshots = QCheckBox("Show snapshots")
        self.snapshots.toggled.connect(self._fill_versions)
        self.loader = QComboBox()
        for key in creatable_loaders():  # Vanilla first, and the default
            self.loader.addItem(LOADER_LABELS[key], key)
        self.loader.setCurrentIndex(max(0, self.loader.findData("vanilla")))

        self.carry_box = QCheckBox("Carry over mods from")
        self.carry_box.setChecked(True)
        self.source = fit_combo(QComboBox(), 14)
        self.carry_hint = _muted("")

        version_row = QHBoxLayout()
        version_row.addWidget(self.version, 1)
        version_row.addWidget(self.snapshots)
        form = QFormLayout()
        form.addRow("Name", self.name)
        form.addRow("Minecraft", version_row)
        form.addRow("Mod loader", self.loader)

        carry_row = QHBoxLayout()
        carry_row.addWidget(self.carry_box)
        carry_row.addWidget(self.source, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Create")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setProperty("primary", True)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addSpacing(8)
        layout.addLayout(carry_row)
        layout.addWidget(self.carry_hint)
        layout.addWidget(buttons)

        self._fill_versions()
        self.version.currentTextChanged.connect(self._changed)
        self.loader.currentIndexChanged.connect(self._changed)
        self.carry_box.toggled.connect(self.source.setEnabled)
        self._changed()

    def _fill_versions(self) -> None:
        current = self.version.currentText()
        self.version.blockSignals(True)
        self.version.clear()
        show_all = self.snapshots.isChecked()
        for gv in self.app.game_versions:
            if show_all or gv.get("version_type") == "release":
                self.version.addItem(gv["version"])
        if not self.app.game_versions:
            self.version.lineEdit().setPlaceholderText("Type a version, e.g. 26.3")
        if current:
            self.version.setCurrentText(current)
        self.version.blockSignals(False)
        self._changed()

    def _draft(self) -> Instance:
        return Instance(id="__new__", name=self.name.text(), game_version=self.version.currentText().strip(),
                        loader=self.loader.currentData(), root=Path("."), game_dir=Path("."))

    def _changed(self, *_):
        draft = self._draft()
        if not self._name_edited:
            self.name.setText(f"{LOADER_LABELS[draft.loader]} {draft.game_version}".strip())
        # Re-suggest the best source every time the version/loader changes
        self.source.clear()
        suggested = self.app.carry.suggest_source(draft, self.instances) if draft.game_version else None
        candidates = [i for i in self.instances]
        for inst in candidates:
            label = f"{inst.name}  ({inst.summary})"
            if suggested and inst.id == suggested.id:
                label += "  — suggested"
            self.source.addItem(label, inst.id)
        if len(candidates) > 1:
            self.source.addItem("All my instances", "__all__")
        if suggested:
            self.source.setCurrentIndex(self.source.findData(suggested.id))
        vanilla = draft.loader == "vanilla"
        has_source = bool(candidates) and not vanilla
        self.carry_box.setEnabled(has_source)
        self.source.setEnabled(has_source and self.carry_box.isChecked())
        if vanilla:
            self.carry_hint.setText("Vanilla can't load mods, so there's nothing to carry over.")
        elif not candidates:
            self.carry_hint.setText("No other instances yet. Once you have some, Craftd will offer their mods here.")
        elif suggested:
            self.carry_hint.setText(f"Craftd picked {suggested.name}: same loader, closest Minecraft version. "
                                    "You'll review every mod before anything is installed.")
        else:
            self.carry_hint.setText("None of your instances have mods yet.")
        if self.isVisible():
            room_for_everything(self, 600)  # the hint may need another line now

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        room_for_everything(self, 600)

    def _accept(self):
        if not self.version.currentText().strip():
            QMessageBox.warning(self, "Craftd", "Pick a Minecraft version.")
            return
        self.accept()

    def values(self) -> tuple[str, str, str, list[Instance]]:
        sources: list[Instance] = []
        if self.carry_box.isEnabled() and self.carry_box.isChecked():
            data = self.source.currentData()
            sources = list(self.instances) if data == "__all__" else [i for i in self.instances if i.id == data]
        return self.name.text().strip(), self.version.currentText().strip(), self.loader.currentData(), sources


# ---------------------------------------------------------------------------------------
MULTIMC_HOW_TO = ("To find it: open MultiMC and click Folders → View Instance Folder in the top toolbar, then "
                  "copy the path from File Explorer's address bar. It's the “instances” folder next to "
                  "MultiMC.exe.\nExample: C:\\MultiMC\\instances")


class ImportPrismDialog(QDialog):
    """Link existing Prism Launcher or MultiMC instances so Craftd can read and sync their mods.

    Both launchers use the same instance format. Prism's folder is found automatically; MultiMC is
    portable (it lives wherever it was unzipped), so its folder comes from Settings or is chosen here."""

    def __init__(self, app: Craftd, parent=None, launcher: str = "prism"):
        super().__init__(parent)
        self.app, self.launcher = app, launcher
        self.launcher_name = "MultiMC" if launcher == "multimc" else "Prism"
        self.setWindowTitle("Import from MultiMC" if launcher == "multimc" else "Import from Prism Launcher")
        self.setMinimumSize(520, 380)
        if launcher == "multimc":
            saved = Path(app.settings.multimc_folder) if app.settings.multimc_folder else None
            self.folder = saved if saved and saved.is_dir() else None
        else:
            defaults = prism_instance_dirs(app.settings.prism_folder)  # the folder set in Settings comes first
            self.folder = defaults[0] if defaults else None

        self.folder_label = _muted("")
        change = QPushButton("Choose Folder…")
        change.clicked.connect(self._choose)
        top = QHBoxLayout()
        top.addWidget(self.folder_label, 1)
        top.addWidget(change)

        self.list = QListWidget()
        self.list.setObjectName("Plain")
        info = _muted("Instances are linked in place: Craftd reads them where they are and only changes their "
                      "files when you ask it to. Unlinking one from Craftd never deletes it.")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Link Selected")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setProperty("primary", True)
        buttons.accepted.connect(self._link)
        buttons.rejected.connect(self.reject)
        self.linked: list[Instance] = []

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.list, 1)
        layout.addWidget(info)
        layout.addWidget(buttons)
        self._refresh()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        room_for_everything(self, 520)

    def _choose(self):
        start = str(self.folder or Path.home())
        path = QFileDialog.getExistingDirectory(self, f"{self.launcher_name}'s instances folder (or one instance)",
                                                start)
        if path:
            self.folder = Path(path)
            if self.launcher == "multimc":  # remember it, so next time it opens right there
                folder = self.folder.parent if (self.folder / "mmc-pack.json").is_file() else self.folder
                self.app.settings.multimc_folder = str(folder)
                self.app.settings.save(self.app.home)
            self._refresh()

    def _refresh(self):
        self.list.clear()
        if not self.folder:
            if self.launcher == "multimc":
                self.folder_label.setText("Choose MultiMC's instances folder. " + MULTIMC_HOW_TO)
            else:
                self.folder_label.setText("Prism Launcher's instances folder wasn't found. Choose it manually "
                                          "(on macOS: ~/Library/Application Support/PrismLauncher/instances; "
                                          "press Cmd+Shift+G in the picker to type that path).")
            return
        self.folder_label.setText(str(self.folder))
        if (self.folder / "mmc-pack.json").is_file():
            found = self.app.manager.discover_prism(self.folder.parent, self.launcher)
            found = [(p, i) for p, i in found if p.resolve() == self.folder.resolve()]
        else:
            found = self.app.manager.discover_prism(self.folder, self.launcher)
        for path, info in found:
            item = QListWidgetItem(f"{info['name']}    {info['game_version']} · {LOADER_LABELS[info['loader']]}")
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.list.addItem(item)
        if not found:
            self.list.addItem(f"No new {self.launcher_name} instances here (already linked ones are hidden).")

    def _link(self):
        for row in range(self.list.count()):
            item = self.list.item(row)
            path = item.data(Qt.ItemDataRole.UserRole)
            if path and item.checkState() == Qt.CheckState.Checked:
                self.linked.append(self.app.manager.link_prism(Path(path), self.launcher))
        self.accept()


# ---------------------------------------------------------------------------------------
EXTERNAL_HELP = {
    "official": "Choose the .minecraft folder (Windows: %APPDATA%\\.minecraft; macOS: ~/Library/Application "
                "Support/minecraft).",
    "modrinth": "Choose the Modrinth App's folder, the one with app.db in it (Windows: %APPDATA%\\ModrinthApp). "
                "If you moved it, the app's settings show where.",
    "curseforge": "Choose CurseForge's Instances folder (Windows: C:\\Users\\you\\curseforge\\minecraft\\Instances). "
                  "If you moved it, CurseForge's Minecraft settings show the modding folder.",
}


class ImportExternalDialog(QDialog):
    """Import from the Minecraft Launcher, the Modrinth App or CurseForge: tick instances, Link Selected."""

    def __init__(self, app: Craftd, parent=None, launcher: str = "modrinth"):
        super().__init__(parent)
        from ..external import EXTERNAL
        self.app, self.launcher = app, launcher
        self.launcher_name = EXTERNAL[launcher]
        self.setWindowTitle(f"Import from {self.launcher_name}")
        self.setMinimumSize(620, 420)
        self.folder = external_folder(app.settings, launcher)
        self.found: list = []

        self.folder_label = _muted("")
        self.folder_label.setWordWrap(True)
        change = QPushButton("Choose Folder…")
        change.clicked.connect(self._choose)
        top = QHBoxLayout()
        top.addWidget(self.folder_label, 1)
        top.addWidget(change, 0, Qt.AlignmentFlag.AlignTop)

        self.list = QListWidget()
        self.list.setObjectName("Plain")
        self.list.setWordWrap(True)
        self.list.itemChanged.connect(lambda _i: self._count())
        info = _muted(f"Instances are linked in place: Craftd plays them where they are, with its own official game "
                      f"files, and never changes {self.launcher_name}'s own records. Renaming one or changing its "
                      f"version in Craftd only changes how Craftd plays it.")
        info.setWordWrap(True)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.link_btn = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.link_btn.setText("Link Selected")
        self.link_btn.setProperty("primary", True)
        self.buttons.accepted.connect(self._link)
        self.buttons.rejected.connect(self.reject)
        self.linked: list[Instance] = []

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.list, 1)
        layout.addWidget(info)
        layout.addWidget(self.buttons)
        self._refresh()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        room_for_everything(self, 620)

    def _choose(self) -> None:
        from .. import external
        start = str(self.folder or Path.home())
        path = QFileDialog.getExistingDirectory(self, f"{self.launcher_name}'s folder", start)
        if not path:
            return
        folder = external.normalize(self.launcher, Path(path))
        if not external.looks_like(self.launcher, folder):
            QMessageBox.warning(self, "Craftd", f"That doesn't look like {self.launcher_name}'s folder.\n\n"
                                + EXTERNAL_HELP[self.launcher])
            return
        self.folder = folder
        setattr(self.app.settings, f"{self.launcher}_folder", str(folder))  # next time it opens right there
        try:
            self.app.settings.save(self.app.home)
        except OSError:
            pass
        self._refresh()

    def _refresh(self) -> None:
        self.list.clear()
        if not self.folder:
            self.folder_label.setText(f"{self.launcher_name} wasn't found in its usual place. "
                                      + EXTERNAL_HELP[self.launcher])
            self.found = []
            self._count()
            return
        self.folder_label.setText(str(self.folder))
        try:
            self.found = self.app.manager.discover_external(self.launcher, self.folder)
        except OSError as exc:
            self.found = []
            self.list.addItem(f"Couldn't read it: {exc}")
        self.list.blockSignals(True)
        for f in self.found:
            item = QListWidgetItem(f"{f.name}    {f.summary}" + (f"\n    {f.problem}" if f.problem else ""))
            item.setData(Qt.ItemDataRole.UserRole, f.key)
            if f.problem:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)  # shown, with why it can't come over
            else:
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked)
            self.list.addItem(item)
        self.list.blockSignals(False)
        if not self.found:
            self.list.addItem(f"No new {self.launcher_name} instances here (already linked ones are hidden).")
        self._count()

    def chosen(self) -> list:
        keys = {self.list.item(r).data(Qt.ItemDataRole.UserRole) for r in range(self.list.count())
                if self.list.item(r).checkState() == Qt.CheckState.Checked}
        return [f for f in self.found if f.key in keys and not f.problem]

    def _count(self) -> None:
        n = len(self.chosen())
        self.link_btn.setEnabled(n > 0)
        self.link_btn.setText(f"Link {n}" if n else "Link Selected")

    def _link(self) -> None:
        for f in self.chosen():
            try:
                self.linked.append(self.app.manager.link_external(f))
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "Craftd", f"Couldn't link {f.name}: {exc}")
        self.accept()


# ---------------------------------------------------------------------------------------
class _OptionRow(QFrame):
    """One launcher in the Import from list: a radio button, a short line under it, maybe a tag."""

    def __init__(self, title: str, detail: str = "", soon: bool = False, found: bool = False):
        super().__init__()
        self.setObjectName("OptionRow")
        self.radio = QRadioButton(title)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(self.radio)
        self.detail = QLabel(("● " if found else "") + detail)
        self.detail.setObjectName("OptionFound" if found else "Muted")
        self.detail.setWordWrap(True)
        self.detail.setContentsMargins(26, 0, 0, 0)  # lines up under the radio's text
        if detail:
            col.addWidget(self.detail)
        lay.addLayout(col, 1)
        if soon:
            tag = QLabel("Coming soon")
            tag.setObjectName("SoonTag")
            lay.addWidget(tag, 0, Qt.AlignmentFlag.AlignVCenter)
            self.setEnabled(False)
        self.radio.toggled.connect(self._mark)

    def _mark(self, on: bool) -> None:
        self.setProperty("selected", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event) -> None:  # the whole row is clickable, not just the dot
        if self.isEnabled():
            self.radio.setChecked(True)
        super().mousePressEvent(event)


class ImportDialog(QDialog):
    """Import from: pick the launcher (or a modpack file), then Next.

    Prism, the Minecraft Launcher, the Modrinth App and CurseForge are found automatically when they're in
    their usual place; MultiMC's folder is picked once and remembered."""

    EXTERNAL_ROWS = (("official", "Minecraft Launcher", "The official launcher's installations"),
                     ("modrinth", "Modrinth App", "Its instances and modpacks"),
                     ("curseforge", "CurseForge", "Its profiles and modpacks"))

    def __init__(self, app: Craftd, parent=None):
        super().__init__(parent)
        self.app = app
        self.choice: str | None = None
        self.setWindowTitle("Import Instances")
        self.setMinimumWidth(640)
        heading = QLabel("Import from")
        heading.setObjectName("DialogTitle")
        question = QLabel("Which launcher are your instances in?")
        question.setWordWrap(True)

        prism = prism_instance_dirs(app.settings.prism_folder)
        self.rows = {
            "prism": _OptionRow("Prism Launcher", "Found automatically" if prism else
                                "Not found automatically: you'll choose its folder next", found=bool(prism)),
            "multimc": _OptionRow("MultiMC", "Craftd remembers the folder you pick"),
        }
        for key, title, what in self.EXTERNAL_ROWS:
            here = external_folder(app.settings, key) is not None
            self.rows[key] = _OptionRow(title, f"{what} · " + ("found automatically" if here else
                                                              "not found automatically: you'll choose its folder"),
                                        found=here)
        self.rows["mrpack"] = _OptionRow("Modpack file (.mrpack)", "From Share Instance, or downloaded from Modrinth")
        group = QButtonGroup(self)
        for row in self.rows.values():
            group.addButton(row.radio)
        soon_rows: list = []

        # MultiMC's folder, shown while MultiMC is picked
        self.folder_box = QFrame()
        self.folder_box.setObjectName("FolderBox")
        fb = QVBoxLayout(self.folder_box)
        fb.setContentsMargins(12, 10, 12, 10)
        title = QLabel("MULTIMC INSTANCES FOLDER")
        title.setObjectName("SectionLabel")
        self.mmc_folder = QLineEdit(app.settings.multimc_folder)
        self.mmc_folder.setPlaceholderText(r"e.g. C:\MultiMC\instances")
        browse = QPushButton("Browse")
        browse.clicked.connect(self._browse)
        frow = QHBoxLayout()
        frow.addWidget(self.mmc_folder, 1)
        frow.addWidget(browse)
        fb.addWidget(title)
        fb.addLayout(frow)
        fb.addWidget(_muted("In MultiMC: Folders → View Instance Folder. It's the “instances” folder next to "
                            "MultiMC.exe."))

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.next_btn = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.next_btn.setText("Next")
        self.next_btn.setProperty("primary", True)
        self.buttons.accepted.connect(self._next)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(question)
        for row in list(self.rows.values()) + soon_rows:
            layout.addWidget(row)
        layout.addWidget(self.folder_box)
        layout.addStretch(1)
        layout.addWidget(self.buttons)

        for row in self.rows.values():
            row.radio.toggled.connect(lambda _on: self._changed())
        self.mmc_folder.textChanged.connect(lambda _t: self._changed())
        self.rows["prism" if prism or not app.settings.multimc_folder else "multimc"].radio.setChecked(True)
        self._changed()

    def selected(self) -> str:
        return next(key for key, row in self.rows.items() if row.radio.isChecked())

    def _changed(self) -> None:
        key = self.selected()
        self.folder_box.setVisible(key == "multimc")
        folder = self.mmc_folder.text().strip()
        self.next_btn.setEnabled(key != "multimc" or bool(folder and Path(folder).is_dir()))
        lay = self.layout()
        if lay:  # wrapped text needs its height at this exact width, or the folder box gets squashed
            lay.invalidate()
            lay.activate()
            need = lay.totalHeightForWidth(self.width()) if lay.hasHeightForWidth() else lay.totalSizeHint().height()
            need = max(need, lay.totalMinimumSize().height())
            self.setMinimumHeight(need)
            self.resize(self.width(), need)

    def _browse(self) -> None:
        start = self.mmc_folder.text().strip() or str(Path.home())
        path = QFileDialog.getExistingDirectory(self, "MultiMC's instances folder", start)
        if path:
            folder = Path(path)
            if (folder / "mmc-pack.json").is_file():  # picked one instance: use the folder it's in
                folder = folder.parent
            self.mmc_folder.setText(str(folder))

    def _next(self) -> None:
        self.choice = self.selected()
        if self.choice == "multimc":
            self.app.settings.multimc_folder = self.mmc_folder.text().strip()
            self.app.settings.save(self.app.home)
        self.accept()


# ---------------------------------------------------------------------------------------
class SettingsDialog(QDialog):
    """Prism-style settings: a list of pages on the left, the chosen page on the right.

    Appearance previews live; everything else applies on Save. Cancel puts everything back.
    Cleaning up (Storage) happens right away, since it can't be "un-saved"."""

    PAGES = ["General", "Accounts", "Skins", "Appearance", "Layout", "Java", "Memory", "Mods", "Carry Over",
             "Storage", "Network", "Guide", "About"]

    def __init__(self, app: Craftd, themer, parent=None, page: str = "General"):
        super().__init__(parent)
        from dataclasses import replace

        self.app, self.themer = app, themer
        self.then = None  # what the window does after Settings closes (the Guide page)
        # appearance as it's showing now (the theme manager's), everything else as saved
        self.original = replace(app.settings, theme=themer.settings.theme, text_scale=themer.settings.text_scale)
        self.setWindowTitle("Settings")
        self.resize(920, 600)
        self.setMinimumSize(640, 440)
        self.runner = Runner(lambda _msg: None, lambda _msg: None)

        self.nav = QListWidget()
        self.nav.setObjectName("SettingsNav")
        self.pages = QStackedWidget()
        builders = [self._general, self._accounts, self._skins, self._appearance, self._layout, self._java,
                    self._memory, self._mods, self._carry, self._storage, self._network, self._guide, self._about]
        for name, build in zip(self.PAGES, builders):
            self.nav.addItem(name)
            self.pages.addWidget(self._page(name, build()))
        self.nav.ensurePolished()
        widest = max(self.nav.fontMetrics().horizontalAdvance(name) for name in self.PAGES)
        # Large text needs more: room for the padding, the frame (4 art pixels) and the scroll bar (6)
        self.nav.setFixedWidth(max(190, widest + 36 + 10 * art_pixel()))
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.nav.currentRowChanged.connect(self._page_shown)
        self.nav.setCurrentRow(self.PAGES.index(page) if page in self.PAGES else 0)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Save")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setProperty("primary", True)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)

        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(self.nav)
        body.addWidget(self.pages, 1)
        layout = QVBoxLayout(self)
        layout.addLayout(body, 1)
        layout.addWidget(buttons)

        self.theme.currentIndexChanged.connect(self._preview)
        self.size.currentIndexChanged.connect(self._preview)

    # ---- page scaffolding ------------------------------------------------------------------------
    @staticmethod
    def _page(title: str, content: QWidget) -> QWidget:
        heading = QLabel(title)
        heading.setObjectName("DialogTitle")
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.addWidget(heading)
        lay.addWidget(content)
        lay.addStretch(1)
        scroll = QScrollArea()  # Large text can make a page taller than the window
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # text wraps instead (1.6.4)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(inner)
        return scroll

    @staticmethod
    def _section(text: str) -> QLabel:
        label = QLabel(text.upper())
        label.setObjectName("SectionLabel")
        return label

    @staticmethod
    def _column(*items) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        for item in items:
            if isinstance(item, QWidget):
                lay.addWidget(item)
            elif item == "gap":
                lay.addSpacing(10)
            else:
                lay.addLayout(item)
        return w

    @staticmethod
    def _open(path: Path) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _page_shown(self, row: int) -> None:
        # signed in or switched account on the Accounts page: the Skins page shows that account's skin
        if self.PAGES[row] == "Storage":
            self.storage_panel.shown()
        if self.PAGES[row] == "Skins":
            acc = self.app.accounts.active()
            if (acc.uuid if acc else None) != self.skins_panel.shown_for:
                self.skins_panel.load_current()

    # ---- pages -----------------------------------------------------------------------------------
    def _skins(self) -> QWidget:
        from .skinpage import SkinsPanel
        self.skins_panel = SkinsPanel(self.app, self, load=False)  # asks Mojang only once the page is shown
        self.skins_panel.open_accounts.connect(lambda: self.nav.setCurrentRow(self.PAGES.index("Accounts")))
        return self.skins_panel

    def _accounts(self) -> QWidget:
        from .accounts import AccountsPanel
        self.accounts_panel = AccountsPanel(self.app, self.runner, self)  # changes apply right away
        return self.accounts_panel

    def _general(self) -> QWidget:
        s = self.original
        self.check_waitlist = WrapCheckBox("Check the waitlist when Craftd starts")
        self.check_waitlist.setChecked(s.check_waitlist_on_start)
        waitlist_note = _muted("Craftd tells you when a waitlisted mod gets a build for your Minecraft version.")

        auto = prism_instance_dirs()
        self.prism_folder = QLineEdit(s.prism_folder)
        self.prism_folder.setPlaceholderText(f"Found automatically: {auto[0]}" if auto
                                             else "Not found automatically — choose it")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse_prism)
        reset = QPushButton("Find Automatically")
        reset.clicked.connect(lambda: self.prism_folder.clear())
        prism_row = QHBoxLayout()
        prism_row.addWidget(self.prism_folder, 1)
        prism_row.addWidget(browse)
        prism_row.addWidget(reset)
        prism_note = _muted("Used by Import from, + New Instance and modpacks. Set this if you use a portable "
                            "Prism or moved its instances folder.")

        self.multimc_folder = QLineEdit(s.multimc_folder)
        self.multimc_folder.setPlaceholderText("Not set: needed to import or create MultiMC instances")
        mmc_browse = QPushButton("Browse…")
        mmc_browse.clicked.connect(self._browse_multimc)
        mmc_clear = QPushButton("Clear")
        mmc_clear.clicked.connect(lambda: self.multimc_folder.clear())
        mmc_row = QHBoxLayout()
        mmc_row.addWidget(self.multimc_folder, 1)
        mmc_row.addWidget(mmc_browse)
        mmc_row.addWidget(mmc_clear)
        mmc_note = _muted("MultiMC runs from wherever you unzipped it, so Craftd can't find it on its own. "
                          + MULTIMC_HOW_TO)

        data = QLabel(str(self.app.home))
        data.setObjectName("Muted")
        data.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        data.setWordWrap(True)
        open_data = QPushButton("Open Data Folder")
        open_data.clicked.connect(lambda: self._open(self.app.home))
        self.backup_worlds = WrapCheckBox("Back up worlds before changing an instance's Minecraft version")
        self.backup_worlds.setChecked(self.app.settings.backup_worlds_on_version_change)
        backup_note = _muted("Opening a world in a newer version upgrades it for good, and an older version can break "
                             "it. The backups go in the instance's backups folder (the newest 3 per world are kept); "
                             "restore one from the Worlds tab → Backups….")
        self.open_log = WrapCheckBox("Open the game log when a game starts")
        self.open_log.setChecked(self.app.settings.open_log_on_launch)
        log_note = _muted("Launching switches to the instance's Logs tab, so you can watch Minecraft start and see "
                          "any errors as they happen.")
        self.check_mods = WrapCheckBox("Check mods before every launch")
        self.check_mods.setChecked(self.app.settings.check_mods_before_launch)
        check_note = _muted("Finds missing or mismatched mods before the game crashes, and offers to fix them. Mods the "
                            "game already ran fine with aren't checked again.")
        # 1.9.0: Windows notifications
        self.notify_installs = WrapCheckBox("A mod or modpack finished installing")
        self.notify_installs.setChecked(self.app.settings.notify_installs)
        self.notify_crashes = WrapCheckBox("Minecraft crashed")
        self.notify_crashes.setChecked(self.app.settings.notify_crashes)
        self.notify_updates = WrapCheckBox("Updates are ready for your mods")
        self.notify_updates.setChecked(self.app.settings.notify_updates)
        notify_note = _muted("Only shown when Craftd is minimized or behind another window.")
        # 1.9.0: Discord
        self.discord_status = WrapCheckBox("Show what I'm playing on Discord")
        self.discord_status.setChecked(self.app.settings.discord_status)
        discord_note = _muted("Friends see the instance's name, its version and how long you've played. Discord has to be "
                              "open on this computer.")
        self.discord_state = QLabel()
        self.discord_state.setWordWrap(True)
        self.discord_status.toggled.connect(self._show_discord_state)
        timer = QTimer(self, interval=1000)
        timer.timeout.connect(self._show_discord_state)
        timer.start()
        self._show_discord_state()
        notify_title = "Windows notifications" if sys.platform.startswith("win") else "Notifications"
        return self._column(self._section("Launching"), self.open_log, log_note, self.check_mods, check_note, "gap",
                            self._section(notify_title), self.notify_installs, self.notify_crashes, self.notify_updates,
                            notify_note, "gap",
                            self._section("Discord"), self.discord_status, discord_note, self.discord_state,
                            QLabel("What friends see:"),
                            self._discord_card(), "gap",
                            self._section("Worlds"), self.backup_worlds, backup_note, "gap",
                            self._section("Waitlist"), self.check_waitlist, waitlist_note, "gap",
                            self._section("Prism Launcher instances folder"), prism_row, prism_note, "gap",
                            self._section("MultiMC instances folder"), mmc_row, mmc_note, "gap",
                            self._section("Craftd's data folder"), data, flow_row(open_data))

    def _show_discord_state(self, *_args) -> None:
        """Whether it's working right now: without this, a Discord that isn't found looks like a broken setting."""
        if not self.discord_status.isChecked():
            text = "Off."
        elif not self.app.settings.discord_status:
            text = "Click Save to turn it on."
        else:
            text = {"idle": "On. It shows while a game is running.",
                    "connecting": "Connecting to Discord…",
                    "shown": "Connected. If friends can't see it, turn on activity sharing in Discord's own settings.",
                    "not found": "Discord isn't open. Craftd keeps looking while the game runs.",
                    "refused": "Discord is open but didn't take it. Craftd keeps trying while the game runs.",
                    }[self.app.discord.state]
        if text != self.discord_state.text():
            self.discord_state.setText(text)
            self.discord_state.setStyleSheet(f"color: {theme.color('available')};" if text.startswith("Connected") else "")

    def _discord_card(self) -> QWidget:
        """An example of how it looks on Discord, with the instance you played last."""
        from .theme import logo_pixmap
        inst = max(self.app.manager.list(), key=lambda i: self.app.activity.last_played(i) or 0, default=None)
        card = QFrame()
        card.setObjectName("SetupBox")
        icon = QLabel()
        icon.setPixmap(logo_pixmap(48))
        words = QVBoxLayout()
        words.setSpacing(1)
        words.addWidget(QLabel("Playing Craftd"))
        name = ElidedLabel(inst.name if inst else "Survival", mode=Qt.TextElideMode.ElideRight)
        words.addWidget(name)
        words.addWidget(_muted(f"{inst.loader_label} {inst.game_version}" if inst else "Fabric 26.3"))
        words.addWidget(_muted("1:24:07 elapsed"))
        row = QHBoxLayout(card)
        row.setContentsMargins(14, 10, 14, 10)
        row.addWidget(icon)
        row.addSpacing(6)
        row.addLayout(words, 1)
        self.discord_card = card
        return card

    def _browse_multimc(self) -> None:
        start = self.multimc_folder.text() or str(Path.home())
        path = QFileDialog.getExistingDirectory(self, "MultiMC's instances folder", start)
        if path:
            self.multimc_folder.setText(path)

    def _browse_prism(self) -> None:
        start = self.prism_folder.text() or str(Path.home())
        path = QFileDialog.getExistingDirectory(self, "Prism's instances folder", start)
        if path:
            self.prism_folder.setText(path)

    def _appearance(self) -> QWidget:
        from ..settings import SYSTEM_THEME_LABEL, SYSTEM_THEME_WHERE, TEXT_SIZES, THEMES
        self.theme = QComboBox()
        for key, label in THEMES.items():
            self.theme.addItem(label, key)
        self.theme.setCurrentIndex(self.theme.findData(self.original.theme))
        self.size = QComboBox()
        for scale, label in TEXT_SIZES.items():
            self.size.addItem(label, scale)
        self.size.setCurrentIndex(max(0, self.size.findData(self.original.text_scale)))
        form = QFormLayout()
        form.addRow("Appearance", self.theme)
        form.addRow("Text size", self.size)
        return self._column(form, _muted("Changes show up right away. Dark is styled after the block of netherite, "
                                         f"Light after the block of iron. “{SYSTEM_THEME_LABEL}” picks one by "
                                         f"following {SYSTEM_THEME_WHERE}."),
                            _muted("How the window is arranged is on the Layout page."))

    def _layout(self) -> QWidget:
        """Pick a layout (Craftd, Classic or Rail), then fine-tune it. Applies when you Save."""
        from ..settings import LAYOUT_NOTES, LAYOUTS, SIDE_SETTING, SIDEBAR_SIDES, TILE_SIZES
        from .layouts import LayoutCard
        s = self.app.settings
        # each layout keeps its own side; the Side box shows the chosen layout's
        self._sides = {key: getattr(s, attr) for key, attr in SIDE_SETTING.items()}
        self._side_for = s.layout
        self.layout_cards: dict[str, LayoutCard] = {}
        cards = QHBoxLayout()
        cards.setSpacing(12)
        group = QButtonGroup(self)
        for key, label in LAYOUTS.items():
            card = LayoutCard(key, label, LAYOUT_NOTES[key])
            group.addButton(card.radio)
            card.radio.setChecked(key == s.layout)
            card.radio.toggled.connect(lambda _on: self._layout_chosen())
            cards.addWidget(card, 1)
            self.layout_cards[key] = card
        self.sidebar_side = QComboBox()
        for key, label in SIDEBAR_SIDES.items():
            self.sidebar_side.addItem(label, key)
        self.sidebar_side.setCurrentIndex(max(0, self.sidebar_side.findData(self._sides.get(s.layout, "left"))))
        self.sidebar_side.setMaximumWidth(260)
        self.tile_size = QComboBox()
        for key, label in TILE_SIZES.items():
            self.tile_size.addItem(label, key)
        self.tile_size.setCurrentIndex(max(0, self.tile_size.findData(s.tile_size)))
        self.tile_size.setMaximumWidth(260)
        self.status_bar = WrapCheckBox("Status bar (messages at the bottom of the window)")
        self.status_bar.setChecked(s.status_bar)
        self.rail_labels = WrapCheckBox("Names under the rail icons")
        self.rail_labels.setChecked(s.rail_labels)
        form = QFormLayout()
        self.side_label = QLabel("Sidebar side")
        form.addRow(self.side_label, self.sidebar_side)
        form.addRow("Instance tiles", self.tile_size)
        self._layout_chosen()
        return self._column(_muted("Pick the layout you're used to. Everything works the same way in each; only "
                                   "where things are changes. Applies when you Save."),
                            cards, "gap", self._section("Fine-tune"), form, self.status_bar, self.rail_labels,
                            _muted("In the Craftd layout you can also drag the smooth stone next to the logo "
                                   "across to move the sidebar."))

    def layout_choice(self) -> str:
        return next((k for k, c in self.layout_cards.items() if c.radio.isChecked()), "craftd")

    def _side_values(self) -> dict:
        from ..settings import SIDE_SETTING
        self._sides[self._side_for] = self.sidebar_side.currentData()
        return {attr: self._sides[key] for key, attr in SIDE_SETTING.items()}

    def _layout_chosen(self) -> None:
        key = self.layout_choice()
        if hasattr(self, "_side_for") and key != self._side_for:  # keep the old one's side, show this one's
            self._sides[self._side_for] = self.sidebar_side.currentData()
            self._side_for = key
            self.sidebar_side.setCurrentIndex(max(0, self.sidebar_side.findData(self._sides[key])))
        for k, card in self.layout_cards.items():
            card.set_chosen(k == key)
        self.side_label.setText({"craftd": "Sidebar side", "classic": "Side panel side",
                                 "rail": "Rail side"}[key])
        self.rail_labels.setEnabled(key == "rail")

    def _mods(self) -> QWidget:
        s = self.original
        self.builds = QComboBox()
        self.builds.addItem("The stable build (recommended)", True)
        self.builds.addItem("The newest build, even betas", False)
        self.builds.setCurrentIndex(0 if s.stable_first else 1)
        builds_label = QLabel("When a mod has stable and beta builds, pick:")
        builds_note = _muted("Used when installing, carrying over and updating. Betas are newer but more likely "
                             "to crash; if a mod only has betas, Craftd uses the beta either way.")
        self.auto_deps = WrapCheckBox("Install required dependencies (recommended)")
        self.auto_deps.setChecked(s.auto_dependencies)
        deps_note = _muted("For example, Fabric API for most Fabric mods. When off, Craftd lists what's "
                           "missing instead.")
        self.hide_installed = WrapCheckBox("Hide mods I already have in Add from Modrinth")
        self.hide_installed.setChecked(s.hide_installed)
        self.check_updates = WrapCheckBox("Look for updates in the background")
        self.check_updates.setChecked(self.app.settings.check_updates_on_start)
        updates_note = _muted("When Craftd starts, and every few hours while it's open. An instance with updates gets a "
                              "green badge with how many. One made from a modpack gets it when the pack itself has a "
                              "newer version.")
        return self._column(self._section("Builds"), builds_label, flow_row(self.builds), builds_note, "gap",
                            self._section("Updates"), self.check_updates, updates_note, "gap",
                            self._section("Dependencies"), self.auto_deps, deps_note, "gap",
                            self._section("Add from Modrinth"), self.hide_installed)

    def _carry(self) -> QWidget:
        s = self.original
        self.c_local = WrapCheckBox("Jars that aren't on Modrinth (copied as-is)")
        self.c_local.setChecked(s.carry_copy_local)
        self.c_packs = WrapCheckBox("Packs the new instance doesn't have")
        self.c_packs.setChecked(s.carry_packs)
        self.c_config = WrapCheckBox("Mod settings it doesn't have")
        self.c_config.setChecked(s.carry_config)
        self.c_opts = WrapCheckBox("Options && server list, if it has none yet")
        self.c_opts.setChecked(s.carry_options_servers)
        note = _muted("What the Carry Over tab ticks for you. Packs means resource and shader packs; options "
                      "includes keybinds. You can still change each one there before carrying over. Nothing the new instance already has is replaced unless you choose "
                      "“Replace what's already there” (and Craftd backs it up first).")
        return self._column(self._section("Ticked by default"), self.c_local, self.c_packs, self.c_config,
                            self.c_opts, "gap", note)

    def _storage(self) -> QWidget:
        from .storagepage import StoragePanel
        self.storage_panel = StoragePanel(self.app, self.runner, getattr(self.parent(), "running", None))
        return self.storage_panel  # measures once the page is shown

    def _java(self) -> QWidget:
        s = self.original
        self.java_auto = QRadioButton("Automatic (recommended)")
        self.java_custom = QRadioButton("Use this Java:")
        self.java_auto.setChecked(not s.java_path)
        self.java_custom.setChecked(bool(s.java_path))
        self.java_path = QLineEdit(s.java_path)
        self.java_path.setPlaceholderText(r"C:\Program Files\Java\jdk-25\bin\javaw.exe" if sys.platform.startswith("win")
                                          else "/usr/lib/jvm/java-25/bin/java")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._pick_java)
        path_row = QHBoxLayout()
        path_row.addWidget(self.java_path, 1)
        path_row.addWidget(browse)
        self.java_custom.toggled.connect(lambda on: (self.java_path.setEnabled(on), browse.setEnabled(on)))
        self.java_path.setEnabled(bool(s.java_path))
        browse.setEnabled(bool(s.java_path))
        auto_note = _muted("Automatic uses Mojang's Java for each Minecraft version, the same one the official "
                           "launcher uses (Java 8, 17, 21 or 25), downloaded the first time a version needs it. "
                           "Pick your own only if you know you need it: a Java that's too old or too new stops "
                           "Minecraft from starting.")
        from ..extras import human_size
        runtimes = self.app.java.installed()
        have = _muted("\n".join(f"• Java {r.version} ({r.component}) · {human_size(r.size)}" for r in runtimes)
                      if runtimes else "None yet. Craftd gets one the first time you launch.")
        open_btn = QPushButton("Open Java Folder")
        open_btn.clicked.connect(lambda: (self.app.java.root.mkdir(parents=True, exist_ok=True),
                                          self._open(self.app.java.root)))
        self.jvm_args = QLineEdit(s.jvm_args)
        self.jvm_args.setPlaceholderText("Leave empty unless you know you need something here")
        args_note = _muted("Added to every launch, after Craftd's own. Memory is set on the Memory page.")
        return self._column(self._section("Which Java"), self.java_auto, self.java_custom, path_row, auto_note,
                            "gap", self._section("Downloaded by Craftd"), have, flow_row(open_btn),
                            "gap", self._section("Java arguments"), self.jvm_args, args_note)

    def _pick_java(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        name = "Java (java.exe javaw.exe)" if sys.platform.startswith("win") else "Java (java)"
        path, _ = QFileDialog.getOpenFileName(self, "Choose Java", self.java_path.text() or str(Path.home()), name)
        if path:
            self.java_path.setText(path)

    def _memory(self) -> QWidget:
        from ..launch import system_memory_mb
        from ..settings import MAX_MEMORY_MB, MIN_MEMORY_MB
        s = self.original
        total = system_memory_mb()
        self.max_mem = QSpinBox()
        self.max_mem.setRange(MIN_MEMORY_MB, MAX_MEMORY_MB)
        self.max_mem.setSingleStep(512)
        self.max_mem.setSuffix(" MB")
        self.max_mem.setValue(s.max_memory_mb)
        self.min_mem = QSpinBox()
        self.min_mem.setRange(256, MAX_MEMORY_MB)
        self.min_mem.setSingleStep(256)
        self.min_mem.setSuffix(" MB")
        self.min_mem.setValue(s.min_memory_mb)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        form.addRow("Maximum", self.max_mem)
        form.addRow("Minimum", self.min_mem)
        self.mem_note = _muted("")
        self.mem_note.setObjectName("Muted")

        def update(*_):
            mx = self.max_mem.value()
            self.min_mem.setMaximum(mx)
            gb = f"{mx / 1024:g} GB"
            text = f"Minecraft can use up to {gb}."
            if total:
                text += f" This computer has {total / 1024:.0f} GB."
                if mx > total * 0.75:
                    text += " That leaves too little for Windows and everything else: try less." if \
                        sys.platform.startswith("win") else " That leaves too little for everything else: try less."
            self.mem_note.setText(text)

        self.max_mem.valueChanged.connect(update)
        update()
        tips = _muted("Vanilla runs well with 2–4 GB, and most modpacks want 4–8 GB. More isn't faster: give "
                      "Minecraft what it needs and leave the rest to your computer.")
        return self._column(self._section("Memory for Minecraft"), form, self.mem_note, "gap", tips)

    def _network(self) -> QWidget:
        from ..settings import PROXY_MODES
        s = self.original
        self.proxy_group = QButtonGroup(self)
        radios = []
        for i, (key, label) in enumerate(PROXY_MODES.items()):
            radio = QRadioButton(label)
            radio.setProperty("mode", key)
            radio.setChecked(key == s.proxy)
            self.proxy_group.addButton(radio, i)
            radios.append(radio)
        self.proxy_host = QLineEdit(s.proxy_host)
        self.proxy_host.setPlaceholderText("127.0.0.1")
        self.proxy_port = QSpinBox()
        self.proxy_port.setRange(1, 65535)
        self.proxy_port.setValue(s.proxy_port)
        host_row = QHBoxLayout()
        host_row.addWidget(QLabel("Address"))
        host_row.addWidget(self.proxy_host, 1)
        host_row.addWidget(QLabel("Port"))
        host_row.addWidget(self.proxy_port)
        self.proxy_group.buttonToggled.connect(lambda *_: self._proxy_fields())
        self._proxy_fields()

        self.timeout = QSpinBox()
        self.timeout.setRange(5, 120)
        self.timeout.setSuffix(" seconds")
        self.timeout.setValue(s.timeout)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        form.addRow("Give up after", self.timeout)

        test = QPushButton("Test Connection")
        test.clicked.connect(self._test_connection)
        self.test_result = _muted("")
        note = _muted("Only Craftd's own downloads (Modrinth and CurseForge) use this. Minecraft and Prism have "
                      "their own network settings.")
        return self._column(self._section("Proxy"), *radios, host_row, "gap", self._section("Requests"), form,
                            "gap", flow_row(test), self.test_result, note)

    def _proxy_mode(self) -> str:
        checked = self.proxy_group.checkedButton()
        return checked.property("mode") if checked else "system"

    def _proxy_fields(self) -> None:
        on = self._proxy_mode() == "http"
        self.proxy_host.setEnabled(on)
        self.proxy_port.setEnabled(on)

    def _test_connection(self) -> None:
        from ..modrinth import ModrinthClient
        s = self.current()
        self.test_result.setText("Connecting…")

        cf = getattr(self.app, "curseforge", None)

        def work(_progress):
            client = ModrinthClient(timeout=s.timeout)
            client.configure_network(s.proxy, s.proxy_host, s.proxy_port, s.timeout)
            text = client.ping()
            if cf is not None:  # this copy has a CurseForge key: test that too
                from ..curseforge import CurseForgeClient, CurseForgeError
                other = CurseForgeClient(cf.key, timeout=s.timeout)
                other.configure_network(s.proxy, s.proxy_host, s.proxy_port, s.timeout)
                try:
                    text += " · " + other.ping()
                except CurseForgeError as exc:
                    text += f" · ⚠ Couldn't reach CurseForge: {exc}"
            return text

        self.runner.run(work, on_done=lambda text: self.test_result.setText("✓ " + text),
                        on_error=lambda msg: self.test_result.setText(f"Couldn't reach Modrinth: {msg}"))

    def _guide(self) -> QWidget:
        """Take the tour again, jump to one part of it, or run the first-start setup again (1.8.0)."""
        from .guide import TOPICS
        win = self.parent()

        def go(action):
            self.then = action
            self._save()  # like Save: a theme or layout picked just now stays

        start = QPushButton("Start the Guide")
        start.setProperty("primary", True)
        start.clicked.connect(lambda: go(lambda: win.start_guide()))
        again = QPushButton("Run Setup Again")
        again.clicked.connect(lambda: go(lambda: win.start_setup()))
        topics = QGridLayout()
        topics.setColumnStretch(1, 1)
        topics.setHorizontalSpacing(16)
        have = bool(getattr(win, "instances", None))
        self.guide_buttons = {}
        for row, (key, name, what) in enumerate(TOPICS):
            btn = QPushButton("Show Me")
            btn.setAccessibleName(f"Show me: {name}")
            btn.clicked.connect(lambda _c=False, k=key: go(lambda: win.start_guide(only=k)))
            if row >= 3 and not have:
                btn.setEnabled(False)
                btn.setToolTip("Add an instance first: this part points at one")
            topics.addWidget(QLabel(name), row, 0)
            topics.addWidget(_muted(what), row, 1)
            topics.addWidget(btn, row, 2)
            self.guide_buttons[key] = btn
        if not hasattr(win, "start_guide"):
            for b in (start, again, *self.guide_buttons.values()):
                b.setEnabled(False)
        return self._column(_muted("A quick tour of Craftd. Start it from the beginning, or jump to one part."),
                            flow_row(start), "gap", topics, "gap", self._section("Setup"),
                            _muted("The steps from the first time Craftd started: sign in, bring in instances from your "
                                   "other launchers, pick your look and carry your mods to the newest Minecraft."),
                            flow_row(again))

    def _about(self) -> QWidget:
        import platform

        import PySide6

        from .. import __version__
        name = QLabel(f"Craftd {__version__}")
        name.setObjectName("InstanceTitle")
        logo = QLabel()
        logo.setPixmap(theme.logo_pixmap(64))
        logo.setAccessibleName("Craftd logo")
        title_row = QHBoxLayout()
        title_row.setSpacing(16)
        title_row.addWidget(logo)
        title_row.addWidget(name, 1)
        tagline = _muted("A personal Minecraft launcher that carries your mods, packs and settings from one "
                         "instance to the next.")
        credits = QLabel(
            "Made by <a href='https://github.com/mahirmalickk'>mahirmalickk</a><br>"
            "Mod data from <a href='https://modrinth.com'>Modrinth</a>"
            + (" and <a href='https://www.curseforge.com/minecraft'>CurseForge</a>"
               if getattr(self.app.client, "has_curseforge", False) else "") + "<br>"
            "Font: <a href='https://github.com/IdreesInc/Monocraft'>Monocraft</a> by Idrees Hassan "
            "(SIL Open Font License 1.1)<br>"
            f"Python {platform.python_version()} · PySide6 {PySide6.__version__}")
        credits.setTextFormat(Qt.TextFormat.RichText)
        credits.setOpenExternalLinks(True)
        credits.setWordWrap(True)
        from ..log import log_file
        from .theme import FONTS_DIR
        license_btn = QPushButton("Font License")
        license_btn.clicked.connect(lambda: self._open(FONTS_DIR / "monocraft" / "OFL.txt"))
        log_btn = QPushButton("Open Log Folder")
        log_btn.clicked.connect(lambda: self._open(self.app.home))
        log_note = _muted(f"Reporting a bug? Attach {log_file(self.app.home).name} from the log folder: it shows "
                          "what Craftd was doing when something went wrong.")
        return self._column(title_row, tagline, "gap", credits, "gap", flow_row(log_btn, license_btn), log_note)

    # ---- saving ----------------------------------------------------------------------------------
    def current(self):
        from dataclasses import replace
        # start from what's saved, so settings changed elsewhere (like the skin editor's Swap Views) carry over
        return replace(
            self.app.settings,
            layout=self.layout_choice(), tile_size=self.tile_size.currentData(),
            status_bar=self.status_bar.isChecked(), rail_labels=self.rail_labels.isChecked(),
            theme=self.theme.currentData(), text_scale=self.size.currentData(),
            **self._side_values(),
            check_waitlist_on_start=self.check_waitlist.isChecked(),
            backup_worlds_on_version_change=self.backup_worlds.isChecked(),
            open_log_on_launch=self.open_log.isChecked(),
            check_mods_before_launch=self.check_mods.isChecked(),
            notify_installs=self.notify_installs.isChecked(), notify_crashes=self.notify_crashes.isChecked(),
            notify_updates=self.notify_updates.isChecked(), discord_status=self.discord_status.isChecked(),
            check_updates_on_start=self.check_updates.isChecked(),
            prism_folder=self.prism_folder.text().strip(), multimc_folder=self.multimc_folder.text().strip(),
            stable_first=bool(self.builds.currentData()), auto_dependencies=self.auto_deps.isChecked(),
            hide_installed=self.hide_installed.isChecked(),
            carry_copy_local=self.c_local.isChecked(), carry_packs=self.c_packs.isChecked(),
            carry_config=self.c_config.isChecked(), carry_options_servers=self.c_opts.isChecked(),
            proxy=self._proxy_mode(), proxy_host=self.proxy_host.text().strip(),
            proxy_port=self.proxy_port.value(), timeout=self.timeout.value(),
            java_path=self.java_path.text().strip() if self.java_custom.isChecked() else "",
            jvm_args=self.jvm_args.text().strip(),
            max_memory_mb=self.max_mem.value(), min_memory_mb=min(self.min_mem.value(), self.max_mem.value()),
            last_launcher=self.app.settings.last_launcher,
            dismissed_imports=list(self.app.settings.dismissed_imports),
            official_folder=self.app.settings.official_folder, modrinth_folder=self.app.settings.modrinth_folder,
            curseforge_folder=self.app.settings.curseforge_folder)

    def _preview(self, *_):
        from dataclasses import replace
        self.themer.apply(replace(self.original, theme=self.theme.currentData(),
                                  text_scale=self.size.currentData()))

    def _save(self):
        new = self.current()
        self.app.apply_settings(new)
        self.themer.apply(new)
        new.save(self.app.home)
        self.accept()

    def reject(self):
        self.themer.apply(self.original)
        super().reject()


# ---------------------------------------------------------------------------------------
class IssuesDialog(QDialog):
    """The compatibility check's findings, with what to do about each."""

    def __init__(self, issues, inst: Instance, parent=None, action: str = "", note: str = ""):
        """action: a second button ("Ignore All"); acted says whether it was clicked."""
        super().__init__(parent)
        from html import escape
        self.acted = False

        from PySide6.QtWidgets import QTextBrowser
        self.setWindowTitle(f"Compatibility check: {inst.name}")
        self.resize(640, 480)
        head = _muted(f"Checked against Minecraft {inst.game_version} and {inst.loader_text}, using the rules each "
                      "mod declares in its own files." + (f" {note}" if note else ""))
        body = QTextBrowser()
        body.setOpenExternalLinks(False)
        rows = []
        for i in issues:
            tag = "Problem" if i.severity == "error" else "Warning"
            fix = f"<br><i>What to do:</i> {escape(i.fix)}" if i.fix else ""
            rows.append(f"<p>{theme.strong(f'{tag}: {escape(i.mod)}')}<br>{escape(i.message)}{fix}</p>")
        body.setHtml("".join(rows) or "<p>No problems found.</p>")
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        layout = QVBoxLayout(self)
        layout.addWidget(head)
        layout.addWidget(body, 1)
        row = QHBoxLayout()
        self.action_btn = QPushButton(action)
        self.action_btn.setVisible(bool(action))
        self.action_btn.clicked.connect(self._act)
        row.addWidget(self.action_btn)
        row.addStretch(1)
        row.addWidget(close)
        layout.addLayout(row)

    def _act(self) -> None:
        self.acted = True
        self.accept()



# ---------------------------------------------------------------------------------------
class ChoosePacksDialog(QDialog):
    """Pick which resource packs and shader packs to bring along."""

    def __init__(self, found, chosen: set, parent=None, already: set | None = None):
        super().__init__(parent)
        from ..extras import PACK_FOLDERS, _size, human_size
        self.found = found
        self.setWindowTitle(f"Packs from {found.source.name}")
        self.resize(680, 420)
        heading = QLabel("Tick the packs to bring along")
        heading.setObjectName("SectionLabel")
        self.list = QListWidget()
        self.list.setObjectName("Plain")
        for pack in found.packs:
            kind = PACK_FOLDERS.get(pack.parent.name, "Pack").rstrip("s")
            note = " · already copied" if already and pack in already else ""
            item = QListWidgetItem(f"{pack.name}    {kind} · {human_size(_size(pack))}{note}")
            item.setData(Qt.ItemDataRole.UserRole, str(pack))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if pack in chosen else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        note = _muted("Packs are copied as-is. Ones the new instance already has are left alone.")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setProperty("primary", True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(self.list, 1)
        layout.addWidget(note)
        layout.addWidget(buttons)

    def chosen(self) -> set:
        out = set()
        for row in range(self.list.count()):
            item = self.list.item(row)
            if item.checkState() == Qt.CheckState.Checked:
                out.add(Path(item.data(Qt.ItemDataRole.UserRole)))
        return out



# ---------------------------------------------------------------------------------------
class EditInstanceDialog(QDialog):
    """Change an instance's name, Minecraft version or loader (e.g. 26.3 Vanilla → 26.3 Fabric).

    Loader versions come from the launcher's own list, named the way it expects them."""

    def __init__(self, app: Craftd, inst: Instance, runner: Runner, parent=None):
        super().__init__(parent)
        from ..instances import LOADER_LABELS
        from ..mods import mod_files
        self.app, self.inst, self.runner = app, inst, runner
        self.launcher = inst.launcher if inst.kind == "prism" else "prism"
        self.result_instance: Instance | None = None
        self._request = 0
        self.mod_count = len(mod_files(inst.mods_dir)) if inst.mods_dir.is_dir() else 0
        saves = inst.game_dir / "saves"
        self.world_count = sum(1 for d in saves.iterdir() if (d / "level.dat").is_file()) if saves.is_dir() else 0
        self.setWindowTitle(f"Edit Instance: {inst.name}")

        self.name = QLineEdit(inst.name)
        self.name.setMinimumWidth(320)  # keeps the window wide enough to read
        self.mc = QComboBox()
        self.mc.setEditable(True)  # snapshots and versions Modrinth doesn't list can be typed in
        releases = [v["version"] for v in app.game_versions if v.get("version_type") == "release"]
        if inst.game_version not in releases:
            releases.insert(0, inst.game_version)
        self.mc.addItems(releases)
        self.mc.setCurrentText(inst.game_version)
        self.loader = QComboBox()
        for key in ("vanilla", "fabric", "quilt", "neoforge", "forge"):
            self.loader.addItem(LOADER_LABELS[key], key)
        self.loader.setCurrentIndex(self.loader.findData(inst.loader))
        self.loader_version = QComboBox()
        self.version_status = _muted("")

        form = QFormLayout()
        form.addRow("Name", self.name)
        form.addRow("Minecraft version", self.mc)
        form.addRow("Loader", self.loader)
        form.addRow("Loader version", self.loader_version)

        self.warning = QLabel()
        self.warning.setWordWrap(True)
        self.warning_box = QFrame()
        self.warning_box.setObjectName("WarnBanner")
        box = QVBoxLayout(self.warning_box)
        box.setContentsMargins(12, 10, 12, 10)
        box.addWidget(self.warning)
        if inst.kind == "prism":
            where = _muted(f"Craftd changes {inst.launcher_label}'s own instance file (mmc-pack.json) and saves a "
                           f"backup next to it first. {inst.launcher_label} needs to be closed while it saves.")
        elif inst.kind == "external":
            where = _muted(f"Linked from {inst.launcher_label}: these changes are how Craftd plays it. "
                           f"{inst.launcher_label} keeps its own settings for it, untouched.")
        else:
            where = _muted("This is a Craftd instance: only Craftd's own record changes.")

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.save_btn = self.buttons.button(QDialogButtonBox.StandardButton.Save)
        self.save_btn.setProperty("primary", True)
        self.buttons.accepted.connect(self._save)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.version_status)
        layout.addWidget(self.warning_box)
        layout.addWidget(where)
        layout.addWidget(self.buttons)

        # a fixed width (wider with Large text) so wrapped warnings get exactly the height they need
        self.setFixedWidth(max(600, layout.totalMinimumSize().width()))
        self.mc.currentTextChanged.connect(lambda _: self._changed())
        self.loader.currentIndexChanged.connect(lambda _: self._changed())
        self._changed()

    # ---- choices ---------------------------------------------------------------------------------
    def chosen(self) -> tuple[str, str, str, str | None]:
        loader = self.loader.currentData()
        version = self.loader_version.currentData() if loader != "vanilla" else None
        return self.name.text().strip() or self.inst.name, self.mc.currentText().strip(), loader, version

    def _changed(self) -> None:
        self._update_warning()
        loader, mc = self.loader.currentData(), self.mc.currentText().strip()
        self.loader_version.clear()
        if loader == "vanilla":
            self.loader_version.setEnabled(False)
            self._status("Vanilla Minecraft has no loader.")
            self.save_btn.setEnabled(bool(mc))
            return
        self.loader_version.setEnabled(False)
        self.save_btn.setEnabled(False)
        self._status(f"Loading {self.loader.currentText()} versions for Minecraft {mc}…")
        self._request += 1
        token = self._request
        launcher = self.launcher

        def done(versions):
            if token == self._request:  # ignore answers for a choice that has since changed
                self._fill_versions(versions)

        def failed(msg):
            if token == self._request:
                self._status(f"Couldn't load loader versions: {msg}")

        self.runner.run(lambda p: self.app.loader_versions(loader, mc, launcher), on_done=done, on_error=failed)

    def _fill_versions(self, versions) -> None:
        from ..loaders import default_version
        loader, mc = self.loader.currentData(), self.mc.currentText().strip()
        if not versions:
            self._status(f"{self.loader.currentText()} has no builds for Minecraft {mc} yet.")
            return
        for v in versions:
            self.loader_version.addItem(v.label, v.version)
        pick = default_version(versions).version
        if loader == self.inst.loader and mc == self.inst.game_version and self.inst.loader_version:
            if self.loader_version.findData(self.inst.loader_version) < 0:  # keep the one it has now
                self.loader_version.insertItem(0, f"{self.inst.loader_version} (current)", self.inst.loader_version)
            pick = self.inst.loader_version
        self.loader_version.setCurrentIndex(self.loader_version.findData(pick))
        self.loader_version.setEnabled(True)
        self.save_btn.setEnabled(True)
        self._status(f"{len(versions)} {self.loader.currentText()} builds for Minecraft {mc}. "
                                    "Recommended (or newest stable) is picked for you.")
        self._fit()

    def _status(self, text: str) -> None:
        """The line under the loader version; refit, since a longer line (an error, say) needs more room."""
        self.version_status.setText(text)
        self._update_warning()

    def _update_warning(self) -> None:
        from ..instances import LOADER_LABELS, loader_family
        loader, mc = self.loader.currentData(), self.mc.currentText().strip()
        notes = []
        if self.mod_count and loader_family(loader) != loader_family(self.inst.loader):
            old = LOADER_LABELS[self.inst.loader]
            if loader == "vanilla":
                notes.append(f"⚠ This instance has {self.mod_count} mod(s). Vanilla Minecraft won't load them.")
            else:
                notes.append(f"⚠ This instance has {self.mod_count} mod(s) made for {old}. They won't load on "
                             f"{LOADER_LABELS[loader]}: remove them afterwards, or use Carry Over to get "
                             f"{LOADER_LABELS[loader]} versions.")
        if self.mod_count and mc and mc != self.inst.game_version and loader != "vanilla":
            notes.append(f"⚠ The mods are for Minecraft {self.inst.game_version}. After saving, use Check for "
                         f"Updates (or Carry Over) to get builds for {mc}.")
        worlds = self.world_count if mc and mc != self.inst.game_version else 0
        if worlds:
            if self.app.order.newer(self.inst.game_version, mc):
                notes.append(f"⚠ {mc} is older than {self.inst.game_version}. Worlds played in a newer version can "
                             "break in an older one.")
            if self.app.settings.backup_worlds_on_version_change:
                notes.append(f"Your {worlds} world{'' if worlds == 1 else 's'} will be backed up first (Worlds tab → "
                             "Backups… to restore).")
        self.warning.setText("\n\n".join(notes))
        self.warning_box.setVisible(bool(notes))
        # a wrapped label doesn't report its full height on its own: give it exactly what its lines need
        m = self.layout().contentsMargins() if self.layout() else None
        text_w = self.width() - (m.left() + m.right() if m else 22) - 2 * 12 - 2
        self.warning.setMinimumHeight(self.warning.heightForWidth(text_w) if notes else 0)
        self._fit()

    def _fit(self) -> None:
        """Grow (or shrink) to fit the current text: recalculate the layout first, then resize."""
        self.warning_box.layout().activate()  # the warning box's own layout first, then the dialog's
        self.warning_box.updateGeometry()
        if self.layout():
            self.layout().invalidate()
            self.layout().activate()
        lay = self.layout()
        if not lay:
            return
        # wrapped labels count as one line in the plain minimum: ask for the height at this exact width
        need = lay.totalHeightForWidth(self.width()) if lay.hasHeightForWidth() else lay.totalMinimumSize().height()
        need = max(need, lay.totalMinimumSize().height())
        self.setMinimumHeight(need)
        self.resize(self.width(), need)

    # ---- saving ----------------------------------------------------------------------------------
    def _save(self) -> None:
        from ..loaders import launcher_running
        name, mc, loader, version = self.chosen()
        if not mc:
            return
        if loader != "vanilla" and not version:
            return
        if self.inst.kind == "prism":
            while launcher_running(self.inst.launcher):
                answer = QMessageBox.warning(
                    self, "Close " + self.inst.launcher_label,
                    f"{self.inst.launcher_label} is open. Close it first: it can overwrite the change while "
                    "it's running.\n\nClick Retry once it's closed.",
                    QMessageBox.StandardButton.Retry | QMessageBox.StandardButton.Cancel)
                if answer != QMessageBox.StandardButton.Retry:
                    return
        if mc != self.inst.game_version and self.world_count and self.app.settings.backup_worlds_on_version_change:
            self._backup_then_apply(name, mc, loader, version)
            return
        self._apply(name, mc, loader, version)

    def _backup_then_apply(self, name, mc, loader, version) -> None:
        """Zip the worlds first (marked "before <version>"), then save the change."""
        from .. import worlds as worldlib
        inst = self.inst
        self.setEnabled(False)

        def done(made):
            self.setEnabled(True)
            self.runner.status(f"Backed up {len(made)} world(s) before changing to {mc}")
            self._apply(name, mc, loader, version)

        def failed(msg):
            self.setEnabled(True)
            answer = QMessageBox.warning(self, "Craftd", f"Couldn't back up the worlds:\n\n{msg}\n\nChange the version "
                                         "anyway?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if answer == QMessageBox.StandardButton.Yes:
                self._apply(name, mc, loader, version)

        self.runner.run(lambda p: worldlib.backup_all(inst, f"before {mc}", p), on_done=done, on_error=failed)

    def _apply(self, name, mc, loader, version) -> None:
        try:
            self.result_instance = self.app.manager.edit(self.inst, name, mc, loader, version)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Craftd", f"Couldn't save the change: {exc}")
            return
        self.accept()


# ---------------------------------------------------------------------------------------
class ChooseWorldsDialog(QDialog):
    """Pick worlds to copy over. Ones that can't go to this instance are shown, greyed out, with why."""

    LINE_ROLE = Qt.ItemDataRole.UserRole + 1  # the row's text before and after the size

    def __init__(self, found: list, target: Instance, order, chosen: set, parent=None, missing_mods=(),
                 runner=None):
        super().__init__(parent)
        from ..worlds import why_not
        self.setWindowTitle(f"Worlds for {target.name}")
        self.resize(700, 440)
        heading = QLabel("Tick the worlds to copy")
        heading.setObjectName("SectionLabel")
        self.list = QListWidget()
        self.list.setObjectName("Plain")
        self.worlds = list(found)
        for w in found:
            reason = why_not(w, target, order)
            played = f"Minecraft {w.version}" if w.version else "an old version (before 1.9)"
            item = QListWidgetItem()
            item.setData(self.LINE_ROLE, (f"{w.name}    {played}", f"\n    {reason}" if reason else ""))
            self._write(item, w)
            item.setData(Qt.ItemDataRole.UserRole, str(w.path))
            if reason:
                item.setFlags(Qt.ItemFlag.NoItemFlags)
            else:
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if w.path in chosen else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        notes = [f"Worlds are copied: the originals stay playable in the old instance. Minecraft upgrades a copied "
                 f"world to {target.game_version} the first time you open it there."]
        if missing_mods:
            names = ", ".join(list(missing_mods)[:6]) + ("…" if len(missing_mods) > 6 else "")
            notes.append(f"⚠ The old instance has mods this one won't have yet ({names}). Blocks and items from "
                         "those mods disappear from a world when it's opened without them.")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setProperty("primary", True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(self.list, 1)
        for n in notes:
            layout.addWidget(_muted(n))
        layout.addWidget(buttons)
        self._measure(runner)

    def _write(self, item: QListWidgetItem, world) -> None:
        from ..extras import human_size
        before, after = item.data(self.LINE_ROLE)
        item.setText(f"{before} · {'measuring…' if world.size is None else human_size(world.size)}{after}")

    def _measure(self, runner) -> None:
        """The worlds' sizes, in the background when there's a runner: a big world has thousands of files."""
        from ..worlds import folder_size
        todo = [w for w in self.worlds if w.size is None]
        if not todo:
            return

        def measured(sizes):
            for w, size in zip(todo, sizes):
                w.size = size
            for row, w in enumerate(self.worlds):
                self._write(self.list.item(row), w)

        if runner is None:
            measured([folder_size(w.path) for w in todo])
        else:
            runner.run(lambda _p: [folder_size(w.path) for w in todo], on_done=measured, progress=lambda _m: None)

    def chosen(self) -> set:
        out = set()
        for row in range(self.list.count()):
            item = self.list.item(row)
            if item.flags() & Qt.ItemFlag.ItemIsUserCheckable and item.checkState() == Qt.CheckState.Checked:
                out.add(Path(item.data(Qt.ItemDataRole.UserRole)))
        return out


# ---------------------------------------------------------------------------------------
class ShareDialog(QDialog):
    """Share Instance: save the instance as a small .mrpack file to send to a friend."""

    def __init__(self, app: Craftd, inst: Instance, runner: Runner, parent=None):
        super().__init__(parent)
        from ..extras import human_size
        from ..worlds import scan
        self.app, self.inst, self.runner = app, inst, runner
        self.saved: Path | None = None
        self.setWindowTitle(f"Share Instance: {inst.name}")
        self.setMinimumWidth(640)
        heading = QLabel("Share Instance")
        heading.setObjectName("DialogTitle")
        intro = _muted("Saves a small .mrpack file you can send to a friend. Mods go in as Modrinth links, so the "
                       "file stays tiny and they get exactly the same builds. They open it in Craftd with "
                       "Import from → Modpack file, or in Prism or the Modrinth App.")
        gd = inst.game_dir
        self.config = WrapCheckBox("Mod settings (config folder)")
        self.resourcepacks = WrapCheckBox("Resource packs")
        self.shaderpacks = WrapCheckBox("Shader packs")
        self.options = WrapCheckBox("Options && keybinds")
        self.servers = WrapCheckBox("Server list")
        self.local_jars = WrapCheckBox("Jars not on Modrinth (put in as files)")
        for box, there, on in ((self.config, (gd / "config").is_dir(), True),
                               (self.resourcepacks, (gd / "resourcepacks").is_dir(), True),
                               (self.shaderpacks, (gd / "shaderpacks").is_dir(), True),
                               (self.options, (gd / "options.txt").is_file(), True),
                               (self.servers, (gd / "servers.dat").is_file(), False),
                               (self.local_jars, True, True)):
            box.setChecked(on and there)
            box.setEnabled(there)
        self.worlds = QListWidget()
        self.worlds.setObjectName("Plain")
        row = self.worlds.fontMetrics().height() + 12
        self.worlds.setMinimumHeight(2 * row + 12)  # at least two rows, up to four
        self.worlds.setMaximumHeight(4 * row + 12)
        found = scan(inst)
        for w in found:
            item = QListWidgetItem(f"{w.name}    {human_size(w.size)}")
            item.setData(Qt.ItemDataRole.UserRole, w.folder)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.worlds.addItem(item)
        self.status = _muted("")
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.save_btn = self.buttons.button(QDialogButtonBox.StandardButton.Save)
        self.save_btn.setText("Save .mrpack…")
        self.save_btn.setProperty("primary", True)
        self.buttons.accepted.connect(self._save)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(intro)
        layout.addWidget(SettingsDialog._section("Include"))
        for box in (self.config, self.resourcepacks, self.shaderpacks, self.options, self.servers, self.local_jars):
            layout.addWidget(box)
        layout.addWidget(SettingsDialog._section("Worlds (big: off unless you tick them)"))
        if found:
            layout.addWidget(self.worlds)
        else:
            layout.addWidget(_muted("This instance has no worlds."))
        layout.addWidget(self.status)
        layout.addWidget(self.buttons)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        room_for_everything(self, 640)  # the text above the checkboxes wraps

    def options_chosen(self):
        from ..mrpack import ShareOptions
        worlds = [self.worlds.item(r).data(Qt.ItemDataRole.UserRole) for r in range(self.worlds.count())
                  if self.worlds.item(r).checkState() == Qt.CheckState.Checked]
        return ShareOptions(config=self.config.isChecked(), resourcepacks=self.resourcepacks.isChecked(),
                            shaderpacks=self.shaderpacks.isChecked(), options=self.options.isChecked(),
                            servers=self.servers.isChecked(), local_jars=self.local_jars.isChecked(), worlds=worlds)

    def _save(self, dest: Path | None = None) -> None:
        from ..launchers import folder_name
        from ..mrpack import export
        if dest is None:
            start = Path.home() / "Desktop"
            start = start if start.is_dir() else Path.home()
            path, _ = QFileDialog.getSaveFileName(self, "Save the shared instance",
                                                  str(start / f"{folder_name(self.inst.name, Path('/nonexistent'))}.mrpack"),
                                                  "Modrinth modpack (*.mrpack)")
            if not path:
                return
            dest = Path(path if path.lower().endswith(".mrpack") else path + ".mrpack")
        app, inst, options = self.app, self.inst, self.options_chosen()
        self.save_btn.setEnabled(False)

        def work(progress):
            version = inst.loader_version
            if inst.loader != "vanilla" and not version:
                version = app.default_loader_version(inst.loader, inst.game_version,
                                                     inst.launcher if inst.kind == "prism" else "prism")
            return export(app.scanner, app.client, inst, dest, options, version, progress)

        def done(report):
            self.saved = dest
            self.save_btn.setEnabled(True)
            box = QMessageBox(self)
            box.setWindowTitle("Shared")
            box.setText(report.summary() + "\n\nSend this file to your friend.")
            show = box.addButton("Show in Folder", QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Ok)
            box.exec()
            if box.clickedButton() is show:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(dest.parent)))
            self.accept()

        def failed(msg):
            self.save_btn.setEnabled(True)
            self.status.setText(f"Couldn't save it: {msg}")

        self.runner.run(work, on_done=done, on_error=failed, progress=self.status.setText)


# ---------------------------------------------------------------------------------------
class InstallPackDialog(QDialog):
    """Before installing a modpack file: what it is, its name, and which launcher to make it in."""

    def __init__(self, app: Craftd, index, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Install {index.name}")
        self.setMinimumWidth(500)
        heading = QLabel(index.name)
        heading.setObjectName("DialogTitle")
        heading.setWordWrap(True)
        what = _muted(f"Minecraft {index.game_version} · {index.loader_text} · {len(index.files)} file(s) to "
                      "download" + (f"\n{index.summary}" if index.summary else ""))
        self.name = QLineEdit(index.name)
        form = QFormLayout()
        form.addRow("Name", self.name)
        from ..launch import can_launch
        draft = Instance(id="__pack__", name=index.name, game_version=index.game_version, loader=index.loader,
                         root=Path("."), game_dir=Path("."))
        why = can_launch(draft)
        note = _muted(f"Heads-up: {why} It installs now and launches once Craftd supports it." if why else
                      "It becomes a Craftd instance, ready to launch.")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText("Install")
        ok.setProperty("primary", True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(what)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addWidget(buttons)

    def values(self) -> str:
        return self.name.text().strip()


# ---------------------------------------------------------------------------------------
class ChangeVersionDialog(QDialog):
    """Right-click a mod → Change Version: pick any build of it for this instance (older ones too)."""

    def __init__(self, app: Craftd, runner: Runner, inst: Instance, mod, parent=None, installed=None):
        super().__init__(parent)
        from ..instances import compatible_loaders
        self.app, self.inst, self.mod = app, inst, mod
        self.chosen_version: dict | None = None
        self.versions: list[dict] = []
        self.pins: list = []  # (dependent mod, this mod, the version id it needs)
        self.setWindowTitle(f"Change Version: {mod.title}")
        self.resize(560, 420)
        heading = QLabel(f"Builds of {mod.title} for {inst.summary}")
        heading.setObjectName("SectionLabel")
        heading.setWordWrap(True)
        self.list = QListWidget()
        self.list.setObjectName("Plain")
        self.list.setWordWrap(True)  # long version names and notes wrap instead of hiding off the edge
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.status = _muted(f"Loading versions from {mod.source}…")
        # another mod needs one exact version of this one (Iris needs a specific Sodium): say so up front
        self.pin_note = QLabel()
        self.pin_note.setWordWrap(True)
        self.pin_box = QFrame()
        self.pin_box.setObjectName("WarnBanner")
        pin_lay = QVBoxLayout(self.pin_box)
        pin_lay.setContentsMargins(12, 10, 12, 10)
        pin_lay.addWidget(self.pin_note)
        self.pin_box.hide()
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText("Install This Version")
        self.ok.setProperty("primary", True)
        self.ok.setEnabled(False)
        self.buttons.accepted.connect(self._pick)
        self.buttons.rejected.connect(self.reject)
        self.list.currentRowChanged.connect(self._row)
        self.list.itemDoubleClicked.connect(lambda _i: self._pick())
        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(self.pin_box)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.status)
        layout.addWidget(self.buttons)
        pid, others = mod.project_id, list(installed or [])

        def work(_p):
            versions = app.client.project_versions(pid, compatible_loaders(inst.loader), [inst.game_version])
            return versions, app.installer.pinned_by([mod], others)

        runner.run(work, on_done=self._fill, on_error=lambda msg: self.status.setText(f"Couldn't load versions: {msg}"),
                   progress=lambda _m: None)

    def number(self, version_id: str) -> str:
        """A version id as its version number, when we know it."""
        if version_id == self.mod.version_id and self.mod.version_number:
            return self.mod.version_number
        return next((v.get("version_number") for v in self.versions if v.get("id") == version_id), None) or version_id

    def _fill(self, result) -> None:
        versions, self.pins = result
        self.versions = versions
        if self.pins:
            lines = []
            for dependent, _mod, vid in self.pins:
                now = " (the one you have now)" if vid == self.mod.version_id else ""
                lines.append(f"{dependent.title} needs exactly {self.mod.title} {self.number(vid)}{now}.")
            who = " and ".join(sorted({d.title for d, _m, _v in self.pins}))
            self.pin_note.setText("⚠ " + " ".join(lines) + f" A different version stops {who} from loading "
                                  f"until {who} has a build made for it.")
            self.pin_box.show()
        needed = {vid: d.title for d, _m, vid in self.pins}
        for v in versions:
            kind = v.get("version_type", "release")
            date = (v.get("date_published") or "")[:10]
            parts = [v.get("version_number") or "", date] + ([kind] if kind != "release" else [])
            if v.get("id") == self.mod.version_id:
                parts.append("installed")
            if v.get("id") in needed:
                parts.append(f"needed by {needed[v.get('id')]}")
            text = "  ·  ".join(p for p in parts if p)
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, v.get("id"))
            self.list.addItem(item)
        self.status.setText(f"{len(versions)} build(s). The one you pick replaces the jar you have now."
                            if versions else f"{self.mod.source} has no builds of {self.mod.title} for {self.inst.summary}.")

    def _row(self, row: int) -> None:
        ok = 0 <= row < len(getattr(self, "versions", [])) and self.versions[row].get("id") != self.mod.version_id
        self.ok.setEnabled(ok)

    def broken_by(self, version: dict) -> list[str]:
        """The mods that stop loading if this version is installed."""
        return sorted({d.title for d, _m, vid in self.pins if vid != version.get("id")})

    def _pick(self) -> None:
        row = self.list.currentRow()
        if not self.ok.isEnabled() or row < 0:
            return
        version = self.versions[row]
        broken = self.broken_by(version)
        if broken:
            who = " and ".join(broken)
            needs = "; ".join(f"{d.title} needs {self.mod.title} {self.number(vid)}" for d, _m, vid in self.pins
                              if d.title in broken)
            box = QMessageBox(QMessageBox.Icon.Warning, "Change Version",
                              f"{needs}.\n\nIf you install {self.mod.title} {version.get('version_number')}, {who} "
                              f"won't load until it has a build made for it (Change Version on {who} too, or remove "
                              f"it for now).", parent=self)
            anyway = box.addButton("Install Anyway", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            if box.clickedButton() is not anyway:
                return
        self.chosen_version = version
        self.accept()


# ---------------------------------------------------------------------------------------
class _Steps(QObject):
    """Carries download progress from the worker thread to the dialog (signals cross threads safely)."""
    moved = Signal(int, int)


class GameDownloadDialog(QDialog):
    """Download Game Files: Minecraft's jar, libraries and assets for a version, with progress and Cancel.

    The bar starts empty and fills to 100%: files already here or copied from another launcher count too."""

    def __init__(self, app: Craftd, runner: Runner, version: str, parent=None):
        import threading
        from PySide6.QtWidgets import QProgressBar
        super().__init__(parent)
        self.app, self.version = app, version
        self.report = None
        self.cancel = threading.Event()
        self.setWindowTitle(f"Minecraft {version}")
        can_minimize(self)
        self.setMinimumWidth(640)
        heading = QLabel(f"Getting Minecraft {version}")
        heading.setObjectName("DialogTitle")
        heading.setWordWrap(True)
        self.status = _muted("Starting…")
        self.bar = QProgressBar()
        self.bar.setObjectName("DownloadBar")
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)  # starts empty
        self.bar.setTextVisible(True)
        self.bar.setFormat("%p%")
        self.bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.steps = _Steps(self)
        self.steps.moved.connect(self._step)
        note = _muted("From Mojang's official servers. Files your other launchers already have are copied "
                      "instead of downloaded, and every file is checked.")
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(self.status)
        layout.addWidget(self.bar)
        layout.addWidget(note)
        layout.addWidget(self.buttons)
        cancel, emit = self.cancel, self.steps.moved.emit
        runner.run(lambda p: app.games.download(version, progress=p, cancel=cancel, step=emit),
                   on_done=self._done, on_error=self._failed, progress=self._progress)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._fit()

    def _fit(self) -> None:
        """Tall enough for every wrapped line (Qt sizes wrapped text as if it were one line)."""
        lay = self.layout()
        lay.activate()
        need = lay.totalHeightForWidth(self.width()) if lay.hasHeightForWidth() else lay.totalSizeHint().height()
        need = max(need, lay.totalMinimumSize().height())
        if self.height() < need:
            self.setMinimumHeight(need)
            self.resize(self.width(), need)

    def _progress(self, text: str) -> None:
        if self.cancel.is_set():
            return
        self.status.setText(text)
        self._fit()

    def _step(self, done: int, total: int) -> None:
        if not self.cancel.is_set():
            self.bar.setRange(0, max(total, 1))
            self.bar.setValue(max(self.bar.value(), done))  # never goes backwards

    def _done(self, report) -> None:
        if self.cancel.is_set():
            return
        self.report = report
        self.bar.setValue(self.bar.maximum())
        self.status.setText(report.summary())
        self._fit()
        self.buttons.clear()
        ok = self.buttons.addButton(QDialogButtonBox.StandardButton.Ok)
        ok.setProperty("primary", True)
        ok.style().unpolish(ok)
        ok.style().polish(ok)
        self.buttons.accepted.connect(self.accept)

    def _failed(self, message: str) -> None:
        if self.cancel.is_set():
            return
        self.status.setText(f"Couldn't finish: {message}\nRun it again to pick up where it stopped.")

    def reject(self) -> None:
        self.cancel.set()
        super().reject()


class ModpackInstallDialog(QDialog):
    """Installing a modpack (Browse Modpacks or an .mrpack file): the pack's logo, a bar that fills as its mods
    download, the file it's on, and Cancel (which removes the half-made instance). Ends with Done."""

    def __init__(self, app: Craftd, runner: Runner, title: str, get_pack, name: str | None = None,
                 icon=None, parent=None, origin: dict | None = None):
        """get_pack(progress) returns the modpack file's path (downloading it first if needed). origin: the Modrinth
        or CurseForge version it is, when that's known."""
        import threading
        from PySide6.QtWidgets import QProgressBar
        from .. import mrpack
        from ..packupdate import load_record
        super().__init__(parent)
        self.app = app
        self.installed: Instance | None = None
        self.cancel = threading.Event()
        self.setWindowTitle(f"Installing {title}")
        can_minimize(self)
        self.setMinimumWidth(640)

        self.logo = QLabel()
        self.logo.setFixedSize(64, 64)
        self.logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if icon is not None and not icon.isNull():
            self.logo.setPixmap(icon.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio,
                                            Qt.TransformationMode.SmoothTransformation))
        else:
            self.logo.hide()
        self.heading = QLabel(f"Installing {title}")
        self.heading.setObjectName("DialogTitle")
        self.heading.setWordWrap(True)
        top = QHBoxLayout()
        top.addWidget(self.logo, 0, Qt.AlignmentFlag.AlignTop)
        top.addWidget(self.heading, 1)

        self.status = _muted("Starting…")
        self.status.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setObjectName("DownloadBar")
        self.bar.setRange(0, 0)  # busy until the pack says how many files it has
        self.bar.setTextVisible(True)
        self.bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.steps = _Steps(self)
        self.steps.moved.connect(self._step)
        self.note = _muted("Every mod comes from Modrinth or CurseForge and is checked against its SHA-1. Cancel "
                           "stops it and removes what was installed so far.")
        self.manual: list = []  # CurseForge files whose authors only allow downloads from the website
        self.note.setWordWrap(True)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.status)
        layout.addWidget(self.bar)
        layout.addWidget(self.note)
        layout.addWidget(self.buttons)

        cancel, step, manual = self.cancel, self.steps.moved.emit, self.manual

        def work(progress):
            pack = get_pack(progress)
            if cancel.is_set():
                raise mrpack.InstallCancelled("Cancelled")
            inst = mrpack.install(app.manager, app.client, pack, name or None, progress, step=step, cancel=cancel,
                                  manual=manual, origin=origin)
            progress("Getting the modpack's logo…")
            rec = load_record(inst)
            return inst, mrpack.find_logo(app.client, pack, app.home / "cache" / "logos",
                                          rec.project_id if rec else "")

        runner.run(work, on_done=self._done, on_error=self._failed, progress=self._progress)

    def _progress(self, text: str) -> None:
        if not self.cancel.is_set():
            self.status.setText(text)

    def _step(self, done: int, total: int) -> None:
        if self.cancel.is_set():
            return
        self.bar.setRange(0, max(total, 1))
        self.bar.setValue(done if total else 1)
        self.bar.setFormat(f"{done} of {total} files" if total else "%p%")

    def _done(self, result) -> None:
        from ..packupdate import logo_done
        inst, logo = result
        if logo:
            try:
                self.app.folders.set_instance_icon(inst.id, logo)
                logo_done(inst)
            except (OSError, ValueError):
                pass
        if self.cancel.is_set():  # finished just as Cancel was pressed: it's installed anyway
            self.installed = inst
            return
        self.installed = inst
        if logo and self.logo.isHidden():
            from PySide6.QtGui import QPixmap
            pm = QPixmap(str(logo))
            if not pm.isNull():
                self.logo.setPixmap(pm.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation))
                self.logo.show()
        self.bar.setRange(0, max(self.bar.maximum(), 1))
        self.bar.setValue(self.bar.maximum())
        self.heading.setText(f"Installed {inst.name}")
        self.app.notify("installs", f"Installed {inst.name}", "It's ready to play." if not self.manual else
                        "A few files are left for you to download.")
        self.status.setText("Ready to play: select it and press ▶ Launch.")
        if self.manual:
            from .manualdl import offer
            self.status.setText(f"Almost ready: {len(self.manual)} file(s) must be downloaded from CurseForge's "
                                "website first. The Download from CurseForge window shows which.")
            offer(self, self.manual)
        self.note.hide()
        self.buttons.clear()
        done = self.buttons.addButton("Done", QDialogButtonBox.ButtonRole.AcceptRole)
        done.setProperty("primary", True)
        done.style().unpolish(done)  # the property arrived after the style was applied: apply it again
        done.style().polish(done)
        done.setDefault(True)
        self.buttons.accepted.connect(self.accept)

    def _failed(self, message: str) -> None:
        if self.cancel.is_set():
            return
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        self.bar.setFormat("Stopped")
        self.status.setText(f"Couldn't install the modpack: {message}")
        self.buttons.clear()
        self.buttons.addButton(QDialogButtonBox.StandardButton.Close)
        self.buttons.rejected.connect(super().reject)

    def reject(self) -> None:
        if self.installed is None:
            self.cancel.set()  # the worker stops before the next file and removes the half-made instance
        super().reject()

