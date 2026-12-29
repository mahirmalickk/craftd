"""Settings → Storage (1.9.0): what Craftd is using, what can go, and the biggest instances."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QFile, QUrl, Qt
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                               QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import storage
from ..core import Craftd
from ..extras import human_size
from . import frames, theme
from .widgets import WrapCheckBox, flow_row
from .workers import Runner

COLORS = {"Instances": "#5cb85c", "Minecraft and Java": "#8a8d91", "World backups": "#c08a4e", "Logs": "#4f8fc9",
          "Cache": "#d9b43a", "Other": "#a06cc0"}
BIGGEST = 5  # instances listed


def _label(text: str = "", name: str = "", wrap: bool = True) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(wrap)
    if name:
        label.setObjectName(name)
    return label


def _section(text: str) -> QLabel:
    return _label(text.upper(), "SectionLabel", wrap=False)


class UsageBar(QWidget):
    """One bar, a color for each kind of file."""

    def __init__(self):
        super().__init__()
        self.parts: list[tuple[str, int]] = []
        self.setFixedHeight(26)

    def show_parts(self, parts: list[tuple[str, int]]) -> None:
        self.parts = [p for p in parts if p[1] > 0]
        self.setAccessibleDescription(", ".join(f"{label}: {human_size(size)}" for label, size in self.parts))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        frames.draw_frame(p, self.rect(), "sunken", theme.color("input"))
        edge = 2 * frames.pixel()
        inside = self.rect().adjusted(edge, edge, -edge, -edge)
        total = sum(size for _label, size in self.parts)
        x, so_far = inside.left(), 0
        for label, size in self.parts:
            so_far += size
            end = inside.left() + round(inside.width() * so_far / total)
            w = max(end - x, 2)  # even the smallest shows
            p.fillRect(x, inside.top(), w, inside.height(), QColor(COLORS[label]))
            p.fillRect(x, inside.top(), w, 2, QColor(255, 255, 255, 60))
            p.fillRect(x, inside.bottom() - 1, w, 2, QColor(0, 0, 0, 60))
            x += w
        p.end()


class StoragePanel(QWidget):
    def __init__(self, app: Craftd, runner: Runner, running: dict | None = None):
        """running: the window's games ({instance id: GameProcess}): their files are left alone."""
        super().__init__()
        self.app, self.runner, self.running = app, runner, running if running is not None else {}
        self.usage: storage.Usage | None = None
        self.busy = False
        self.checks: list[tuple[WrapCheckBox, storage.CleanUp]] = []

        self.total = _label("Measuring…")
        self.bar = UsageBar()
        self.legend = QGridLayout()
        self.legend.setHorizontalSpacing(8)
        self.legend.setVerticalSpacing(4)
        self.clean_box = QVBoxLayout()
        self.clean_box.setSpacing(8)
        self.nothing = _label("Nothing to clean up right now.", "Muted")
        self.nothing.hide()
        self.note = _label("Your worlds, mods and settings are never touched. Backups you tick go to the Recycle Bin, "
                           "and each world keeps its newest one. Minecraft versions and the cache are downloaded "
                           "again when they're needed.", "Muted")
        self.clean_btn = QPushButton("Clean Up")
        self.clean_btn.setProperty("primary", True)
        self.clean_btn.setEnabled(False)
        self.clean_btn.clicked.connect(self.clean_up)
        self.again_btn = QPushButton("Measure Again")
        self.again_btn.clicked.connect(self.measure)
        self.result = _label("", "Muted")
        self.result.hide()
        self.biggest = QTreeWidget()
        self.biggest.setHeaderLabels(["Instance", "Mods", "Total"])
        self.biggest.setRootIsDecorated(False)
        self.biggest.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.biggest.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.biggest.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.biggest.header().setStretchLastSection(False)
        self.biggest.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.linked_note = _label("Linked instances aren't counted: their files belong to their own launcher.", "Muted")
        self.linked_note.setVisible(any(i.linked for i in app.manager.list()))
        open_data = QPushButton("Open Data Folder")
        open_data.clicked.connect(lambda: self._open(app.home))
        open_games = QPushButton("Open Game Files Folder")
        open_games.clicked.connect(lambda: (app.games.root.mkdir(parents=True, exist_ok=True),
                                            self._open(app.games.root)))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.total)
        layout.addWidget(self.bar)
        layout.addLayout(self.legend)
        layout.addSpacing(10)
        layout.addWidget(_section("Clean up"))
        layout.addLayout(self.clean_box)
        layout.addWidget(self.nothing)
        layout.addWidget(self.note)
        layout.addWidget(flow_row(self.clean_btn, self.again_btn))
        layout.addWidget(self.result)
        layout.addSpacing(10)
        self.biggest_title = _section("Biggest instances")
        layout.addWidget(self.biggest_title)
        layout.addWidget(self.biggest)
        layout.addWidget(self.linked_note)
        layout.addSpacing(10)
        layout.addWidget(flow_row(open_data, open_games))

    @staticmethod
    def _open(path: Path) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    # ---- measuring -------------------------------------------------------------------------------------------------
    def shown(self) -> None:
        """The page was opened: measure, the first time."""
        if self.usage is None:
            self.measure()

    def _playing(self) -> dict[str, str]:
        return {inst_id: game.plan.inst.game_version for inst_id, game in list(self.running.items())}

    def measure(self) -> None:
        if self.busy:
            return
        self._set_busy(True)
        self.total.setText("Measuring…")
        playing = self._playing()
        self.runner.run(lambda p: storage.measure(self.app, p, playing), on_done=self._measured,
                        on_error=self._failed, progress=self.total.setText)

    def _failed(self, message: str) -> None:
        self._set_busy(False)
        self.total.setText(f"Couldn't measure it: {message}")

    def _set_busy(self, on: bool) -> None:
        self.busy = on
        self.again_btn.setEnabled(not on)
        for box, _item in self.checks:
            box.setEnabled(not on)
        self._ticked()

    def _measured(self, usage: storage.Usage) -> None:
        self.usage = usage
        self.total.setText(f"Craftd is using {human_size(usage.total)}")
        self.bar.show_parts(usage.parts)
        parts = [p for p in usage.parts if p[1] > 0]
        wide = self.total.fontMetrics().horizontalAdvance
        room = self.window().width() - 240 - 32  # beside the list of pages, and the gap in the middle
        two = sum(max(wide(label) for label, _s in side) + max(wide(human_size(size)) for _l, size in side) + 38
                  for side in (parts[::2], parts[1::2]) if side)
        self._fill_legend(parts, 2 if two <= room else 1)  # Large text: one under the other

        self._clear(self.clean_box)
        self.checks = []
        for item in usage.cleanups:
            box = WrapCheckBox(item.label)
            box.setChecked(item.ticked)
            box.toggled.connect(self._ticked)
            row = QHBoxLayout()
            row.addWidget(box, 1)
            row.addWidget(_label(human_size(item.size), "Muted", wrap=False))
            self.clean_box.addLayout(row)
            self.checks.append((box, item))
        self.nothing.setVisible(not usage.cleanups)
        self.note.setVisible(bool(usage.cleanups))
        self.clean_btn.setVisible(bool(usage.cleanups))
        self._set_busy(False)

        self.biggest.clear()
        for inst in usage.instances[:BIGGEST]:
            self.biggest.addTopLevelItem(QTreeWidgetItem([inst.name, human_size(inst.mods), human_size(inst.total)]))
        for col in (1, 2):
            self.biggest.resizeColumnToContents(col)
            self.biggest.setColumnWidth(col, self.biggest.columnWidth(col) + 20)  # so the numbers don't touch
        rows = self.biggest.topLevelItemCount()
        self.biggest_title.setVisible(rows > 0)
        self.biggest.setVisible(rows > 0)
        self.biggest.ensurePolished()
        row_height = max(self.biggest.sizeHintForRow(0), self.biggest.fontMetrics().height() + 2)
        self.biggest.setFixedHeight(self.biggest.header().sizeHint().height() + rows * row_height
                                    + 2 * self.biggest.frameWidth() + 8)

    def _fill_legend(self, parts: list[tuple[str, int]], columns: int) -> None:
        self._clear(self.legend)
        for n, (label, size) in enumerate(parts):
            row, col = n // columns, (n % columns) * 4
            square = QPixmap(14, 14)
            square.fill(QColor(COLORS[label]))
            dot = QLabel()
            dot.setPixmap(square)
            self.legend.addWidget(dot, row, col)
            self.legend.addWidget(QLabel(label), row, col + 1)
            self.legend.addWidget(_label(human_size(size), "Muted", wrap=False), row, col + 2)
        self.legend.setColumnMinimumWidth(3, 32 if columns == 2 else 0)
        self.legend.setColumnStretch(7, 1)

    @staticmethod
    def _clear(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
            elif item.layout() is not None:
                StoragePanel._clear(item.layout())
                item.layout().deleteLater()

    # ---- cleaning up -------------------------------------------------------------------------------------------------
    def chosen(self) -> list[storage.CleanUp]:
        return [item for box, item in self.checks if box.isChecked()]

    def _ticked(self) -> None:
        chosen = self.chosen()
        self.clean_btn.setEnabled(bool(chosen) and not self.busy)
        size = sum(i.size for i in chosen)
        self.clean_btn.setText(f"Clean Up {human_size(size)}" if chosen else "Clean Up")

    def clean_up(self) -> None:
        chosen = self.chosen()
        if not chosen or self.busy:
            return
        if any(i.key == "versions" for i in chosen) and self.running:
            QMessageBox.information(self, "Clean up", "Minecraft is running, so its files can't be cleaned up now. Close "
                                    "the game, or untick the Minecraft versions.")
            return
        lines = "\n".join(f"• {i.label} ({human_size(i.size)})" + (": to the Recycle Bin" if i.to_trash else "")
                          for i in chosen)
        if QMessageBox.question(self, "Clean up", f"Clean these up?\n\n{lines}\n\nYour worlds, mods and settings stay "
                                "as they are.") != QMessageBox.StandardButton.Yes:
            return
        self._set_busy(True)
        self.result.setText("Cleaning up…")
        self.result.show()

        binned = [i for i in chosen if i.to_trash]

        def done(result):
            freed, problems = result
            if binned:  # here, not in the background: Windows' Recycle Bin wants the window's own thread
                more, stuck = storage.clean(self.app, binned, lambda path: bool(QFile.moveToTrash(str(path))))
                freed, problems = freed + more, problems + stuck
            text = f"Done: {human_size(freed)} cleaned up."
            if problems:
                text += f" {len(problems)} couldn't be removed because something has them open: {', '.join(problems[:3])}"
            self.result.setText(text)
            self.busy = False
            self.measure()

        def failed(message):
            self.result.setText(f"Couldn't finish cleaning up: {message}")
            self.busy = False
            self.measure()

        self.runner.run(lambda p: storage.clean(self.app, [i for i in chosen if not i.to_trash], lambda _path: False, p),
                        on_done=done, on_error=failed, progress=self.result.setText)
