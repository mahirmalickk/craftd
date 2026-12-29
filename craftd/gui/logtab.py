"""The Logs tab (1.6.3): the Game Log (everything Minecraft prints, live while it runs) and Crash Help, behind a
Game Log | Crash Help switch so the tab bar keeps its seven tabs."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QTimer, QUrl, Qt, Signal
from PySide6.QtGui import (QColor, QDesktopServices, QGuiApplication, QKeySequence, QShortcut, QSyntaxHighlighter,
                           QTextCharFormat, QTextCursor, QPainter, QTextOption)
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QHBoxLayout, QLabel, QPlainTextEdit,
                               QPushButton, QStackedWidget, QTextEdit, QVBoxLayout, QWidget)

from .. import gamelog
from ..core import Craftd
from ..instances import Instance
from . import theme
from .widgets import SearchBox, flow_row

LEVEL_STATE = {"": 0, "info": 1, "warn": 2, "error": 3, "debug": 4}
STATE_LEVEL = {v: k for k, v in LEVEL_STATE.items()}
LEVEL_COLOR = {"": "muted", "info": "text", "warn": "unavailable", "error": "danger", "debug": "faint"}
MAX_MATCHES = 5000


class _SourceBox(QComboBox):
    """As wide as its longest log name when there's room; shrinks (with …) in a narrow window."""

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(min(hint.width(), 160))
        return hint


class LogText(QPlainTextEdit):
    """The log's text. A line too long for the window wraps, and a thin bar in the left margin runs down all of its
    rows, so the wrapped part doesn't look like a new line."""

    GUTTER = 12

    def __init__(self):
        super().__init__()
        self.document().setDocumentMargin(self.GUTTER)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self.viewport())
        color = QColor(theme.color("faint"))
        color.setAlpha(140)
        offset = self.contentOffset()
        bottom = event.rect().bottom()
        block = self.firstVisibleBlock()
        while block.isValid():
            geo = self.blockBoundingGeometry(block).translated(offset)
            if geo.top() > bottom:
                break
            if block.isVisible() and block.layout() is not None and block.layout().lineCount() > 1:
                painter.fillRect(int(self.GUTTER / 2) - 1, int(geo.top()) + 3, 3, int(geo.height()) - 6, color)
            block = block.next()
        painter.end()


class LevelHighlighter(QSyntaxHighlighter):
    """Colors each line by its level; a stack trace keeps the color of the error above it."""

    def highlightBlock(self, text: str) -> None:
        previous = STATE_LEVEL.get(self.previousBlockState(), "")
        level = gamelog.levels([text], previous)[0]
        self.setCurrentBlockState(LEVEL_STATE[level])
        if level != "info":
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(theme.color(LEVEL_COLOR[level])))
            self.setFormat(0, len(text), fmt)


class GameLogView(QWidget):
    """One instance's game log: pick a log, follow it live, search it, copy it."""

    def __init__(self, app: Craftd, is_running: Callable[[Instance], bool]):
        super().__init__()
        self.app, self.is_running = app, is_running
        self.inst: Instance | None = None
        self.loaded_for: str | None = None
        self.sources: list[gamelog.LogSource] = []
        self.lines: list[str] = []
        self.line_levels: list[str] = []
        self.follower: gamelog.Follower | None = None
        self.converter = gamelog.Log4jText()  # Minecraft's XML log events → plain lines
        self.matches: list[QTextCursor] = []
        self.match = -1

        self.source_box = _SourceBox()
        self.source_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.source_box.setToolTip("Craftd's log of the last launch, or Minecraft's own logs in the instance's "
                                   "logs folder")
        self.source_box.currentIndexChanged.connect(self._source_changed)
        self.follow = QCheckBox("Follow")
        self.follow.setToolTip("Keep scrolling to the newest line while the game runs")
        self.follow.setChecked(True)
        self.follow.toggled.connect(lambda on: on and self._to_end())
        self.problems = QCheckBox("Only Problems")
        self.problems.setToolTip("Show only warnings and errors (and the stack traces under them)")
        self.problems.toggled.connect(self._render)

        self.search = SearchBox()
        self.search.setPlaceholderText("Search the log…")
        self.search.textChanged.connect(self._find_all)
        self.search.returnPressed.connect(self.next_match)
        QShortcut(QKeySequence("Shift+Return"), self.search, self.previous_match,
                  context=Qt.ShortcutContext.WidgetShortcut)
        self.count = QLabel()
        self.count.setObjectName("Muted")
        self.prev_btn = QPushButton("Previous")
        self.prev_btn.clicked.connect(self.previous_match)
        self.next_btn = QPushButton("Next")
        self.next_btn.clicked.connect(self.next_match)
        find = QHBoxLayout()
        find.addWidget(self.search, 1000)
        find.addWidget(self.count)
        find.addWidget(self.prev_btn)
        find.addWidget(self.next_btn)
        find.addStretch(1)

        self.text = LogText()
        self.text.setReadOnly(True)
        self.text.setUndoRedoEnabled(False)
        self.text.setMaximumBlockCount(250_000)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)  # long lines wrap to the window
        self.text.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)  # long paths too
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                          Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.highlighter = LevelHighlighter(self.text.document())
        self.empty = QLabel()
        self.empty.setObjectName("Muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)

        self.copy_btn = QPushButton("Copy All")
        self.copy_btn.setToolTip("Copy the log (or just what's selected), e.g. to paste into Discord or a bug report")
        self.copy_btn.clicked.connect(self.copy)
        self.share_btn = QPushButton("Share Log…")
        self.share_btn.setToolTip("Get a link to this log for a friend or a bug report. You see what's uploaded first.")
        self.share_btn.clicked.connect(self.share)
        self.open_btn = QPushButton("Open File")
        self.open_btn.clicked.connect(lambda: self._open(self.current_path()))
        self.show_btn = QPushButton("Show in Folder")
        self.show_btn.clicked.connect(lambda: self._open(self.current_path().parent if self.current_path() else None))
        self.text.selectionChanged.connect(
            lambda: self.copy_btn.setText("Copy" if self.text.textCursor().hasSelection() else "Copy All"))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(find)  # the log picker sits in the Logs tab's top row, beside the switch
        layout.addWidget(self.text, 1)
        layout.addWidget(self.empty, 1)
        ticks = QWidget()  # these two stay together when the row wraps
        tl = QHBoxLayout(ticks)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addWidget(self.follow)
        tl.addWidget(self.problems)
        layout.addWidget(flow_row(self.copy_btn, self.share_btn, self.open_btn, self.show_btn, ticks))
        self.timer = QTimer(self)
        self.timer.setInterval(400)
        self.timer.timeout.connect(self.poll)
        self.text.setFont(theme.mono_font())
        self._show_empty(True)

    # ---- which log -------------------------------------------------------------------------------------------
    def set_instance(self, inst: Instance | None) -> None:
        self.inst = inst
        self.loaded_for = None
        if self.isVisible():
            self.reload()
        else:
            self.timer.stop()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.text.setFont(theme.mono_font())
        if self.loaded_for != (self.inst.id if self.inst else None) or not self.sources:
            self.reload()
        self.timer.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.timer.stop()

    def craftd_log(self) -> Path | None:
        if not self.inst:
            return None
        from ..launch import game_log_path
        return game_log_path(self.app.home, self.inst)

    def reload(self, prefer_live: bool = False) -> None:
        """List the instance's logs again and show the newest (Craftd's while its game runs)."""
        inst = self.inst
        self.loaded_for = inst.id if inst else None
        self.sources = gamelog.sources(self.craftd_log(), inst.game_dir) if inst else []
        self.source_box.blockSignals(True)
        self.source_box.clear()
        for s in self.sources:
            self.source_box.addItem(s.label, str(s.path))
        pick = 0
        running = bool(inst) and self.is_running(inst)
        if len(self.sources) > 1 and self.sources[0].live and not (running or prefer_live):
            try:  # played in another launcher since? its latest.log is newer
                if self.sources[1].path.stat().st_mtime > self.sources[0].path.stat().st_mtime + 2:
                    pick = 1
            except OSError:
                pass
        self.source_box.setCurrentIndex(pick)
        self.source_box.blockSignals(False)
        self.source_box.setEnabled(bool(self.sources))
        self._load()

    def _source_changed(self, _index: int) -> None:
        self._load()

    def current_source(self) -> gamelog.LogSource | None:
        i = self.source_box.currentIndex()
        return self.sources[i] if 0 <= i < len(self.sources) else None

    def current_path(self) -> Path | None:
        s = self.current_source()
        return s.path if s else None

    def _load(self) -> None:
        source = self.current_source()
        self.follower = None
        self.converter = gamelog.Log4jText()
        if source is None:
            self.lines, self.line_levels = [], []
            self._show_empty(True)
            return
        try:
            text, offset = gamelog.read(source.path)
        except (OSError, EOFError) as exc:
            text, offset = f"(Couldn't read {source.path.name}: {exc})\n", 0
        text = self.converter.feed(text)
        self.lines = text.splitlines()
        self.line_levels = gamelog.levels(self.lines)
        if source.live:
            self.follower = gamelog.Follower(source.path, offset)
        self._show_empty(False)
        self._render()

    def _show_empty(self, empty: bool) -> None:
        self.text.setVisible(not empty)
        self.empty.setVisible(empty)
        for w in (self.copy_btn, self.share_btn, self.open_btn, self.show_btn, self.search, self.prev_btn, self.next_btn,
                  self.follow, self.problems):
            w.setEnabled(not empty)
        if empty:
            self.text.clear()
            self.count.clear()
            self.empty.setText("No game log yet.\n\nLaunch this instance and everything Minecraft prints shows up "
                               "here as it happens." if self.inst else "")

    # ---- showing it ------------------------------------------------------------------------------------------
    def _shown(self, lines: list[str], levels: list[str]) -> list[str]:
        if not self.problems.isChecked():
            return lines
        return [line for line, lv in zip(lines, levels) if lv in ("warn", "error")]

    def _render(self) -> None:
        shown = self._shown(self.lines, self.line_levels)
        self.text.setPlainText("\n".join(shown))
        if self.problems.isChecked() and not shown and self.lines:
            self.text.setPlainText("(No warnings or errors in this log.)")
        self._find_all()
        if self.follow.isChecked() or not self.search.text():
            self._to_end()

    def poll(self) -> None:
        """New lines from a running game."""
        if not self.follower or not self.isVisible():
            if self.inst and self.isVisible() and not self.sources and self.craftd_log() and \
                    self.craftd_log().is_file():
                self.reload(prefer_live=True)  # the first launch just made the log
            return
        new = self.follower.poll()
        if new is None:  # a new launch started the file over
            self._load()
            return
        if not new:
            return
        lines = self.converter.feed(new).splitlines()
        if not lines:
            return  # the middle of an event: the rest comes next time
        previous = self.line_levels[-1] if self.line_levels else ""
        levels = gamelog.levels(lines, previous)
        self.lines += lines
        self.line_levels += levels
        shown = self._shown(lines, levels)
        if not shown:
            return
        bar = self.text.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 2
        keep = bar.value()
        cursor = QTextCursor(self.text.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(("\n" if self.text.document().characterCount() > 1 else "") + "\n".join(shown))
        if self.follow.isChecked() or at_end:
            self._to_end()
        else:
            bar.setValue(keep)
        if self.search.text():
            self._find_all(keep_place=True)

    def games_changed(self) -> None:
        """A game started (show its live log) or closed (pick up the last lines and the after-exit output)."""
        if self.inst and self.is_running(self.inst):
            self.loaded_for = None
            if self.isVisible():
                self.reload(prefer_live=True)
        elif self.isVisible():
            self.poll()

    def _to_end(self) -> None:
        bar = self.text.verticalScrollBar()
        bar.setValue(bar.maximum())

    # ---- search ----------------------------------------------------------------------------------------------
    def _find_all(self, *_args, keep_place: bool = False) -> None:
        word = self.search.text()
        old = self.match
        self.matches = []
        if word:
            doc = self.text.document()
            cursor = QTextCursor(doc)
            while len(self.matches) < MAX_MATCHES:
                cursor = doc.find(word, cursor)
                if cursor.isNull():
                    break
                self.matches.append(QTextCursor(cursor))
        if keep_place and 0 <= old < len(self.matches):
            self.match = old
        else:
            self.match = len(self.matches) - 1 if self.matches else -1  # the newest one: logs are read bottom-up
        self._mark()

    def _mark(self) -> None:
        selections = []
        hit = QColor(theme.color("unavailable"))
        hit.setAlpha(90)
        here = QColor(theme.color("accent"))
        for i, cursor in enumerate(self.matches):
            sel = QTextEdit.ExtraSelection()
            sel.cursor = cursor
            sel.format.setBackground(here if i == self.match else hit)
            if i == self.match:
                sel.format.setForeground(QColor(theme.color("on_accent")))
            selections.append(sel)
        self.text.setExtraSelections(selections)
        word = self.search.text()
        n = len(self.matches)
        more = "+" if n >= MAX_MATCHES else ""
        self.count.setText("" if not word else "No matches" if not n else f"{self.match + 1} of {n}{more}")
        self.prev_btn.setEnabled(n > 1)
        self.next_btn.setEnabled(n > 1)
        if 0 <= self.match < n:
            c = QTextCursor(self.matches[self.match])
            c.clearSelection()
            self.text.setTextCursor(c)
            self.text.centerCursor()
            if self.follow.isChecked() and self.match != n - 1:
                self.follow.setChecked(False)  # looking back: don't jump away to new lines

    def next_match(self) -> None:
        if self.matches:
            self.match = (self.match + 1) % len(self.matches)
            self._mark()

    def previous_match(self) -> None:
        if self.matches:
            self.match = (self.match - 1) % len(self.matches)
            self._mark()

    # ---- actions ---------------------------------------------------------------------------------------------
    def copy(self) -> None:
        cursor = self.text.textCursor()
        text = cursor.selectedText().replace(chr(0x2029), "\n") if cursor.hasSelection() else self.text.toPlainText()
        QGuiApplication.clipboard().setText(text)
        self.copy_btn.setText("Copied")
        QTimer.singleShot(1500, lambda: self.copy_btn.setText(
            "Copy" if self.text.textCursor().hasSelection() else "Copy All"))

    def share(self) -> None:
        """The whole log, even when only its problems are showing."""
        from .sharelog import share
        self._share_dialog = share(self.app, "\n".join(self.lines), self.window())

    @staticmethod
    def _open(path: Path | None) -> None:
        if path and path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


class LogsTab(QWidget):
    """Game Log | Crash Help."""

    unseen = Signal(bool)  # a new crash: the tab shows ●

    def __init__(self, app: Craftd, crash_tab: QWidget, is_running: Callable[[Instance], bool]):
        super().__init__()
        self.crash = crash_tab
        self.game_log = GameLogView(app, is_running)
        self.log_chip = QPushButton("Game Log")
        self.crash_chip = QPushButton("Crash Help")
        group = QButtonGroup(self)
        for chip in (self.log_chip, self.crash_chip):
            chip.setObjectName("Chip")
            chip.setCheckable(True)
            group.addButton(chip)
        self.log_chip.setChecked(True)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.game_log)
        self.stack.addWidget(self.crash)
        self.log_chip.clicked.connect(self.show_game_log)
        self.crash_chip.clicked.connect(self.show_crash_help)
        chips = QHBoxLayout()
        chips.setSpacing(6)
        chips.addWidget(self.log_chip)
        chips.addWidget(self.crash_chip)
        chips.addStretch(1)
        chips.addWidget(self.game_log.source_box)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(10)
        layout.addLayout(chips)
        layout.addWidget(self.stack, 1)
        self.crash.layout().setContentsMargins(0, 0, 0, 0)
        self.crash.unseen.connect(self._crash_unseen)

    def set_instance(self, inst: Instance | None) -> None:
        self.game_log.set_instance(inst)
        self.crash.set_instance(inst)

    def games_changed(self) -> None:
        self.game_log.games_changed()

    def retheme(self) -> None:
        self.game_log.highlighter.rehighlight()
        self.game_log.text.setFont(theme.mono_font())
        self.game_log._mark()

    def show_game_log(self) -> None:
        self.log_chip.setChecked(True)
        self.stack.setCurrentWidget(self.game_log)
        self.game_log.source_box.show()

    def show_crash_help(self) -> None:
        self.crash_chip.setChecked(True)
        self.stack.setCurrentWidget(self.crash)
        self.game_log.source_box.hide()
        self.crash.refresh()  # opened: the crash counts as seen
        self.crash.mark_seen()

    def showing_crash_help(self) -> bool:
        return self.stack.currentWidget() is self.crash

    def _crash_unseen(self, unseen: bool) -> None:
        self.crash_chip.setText("Crash Help ●" if unseen else "Crash Help")
        self.unseen.emit(unseen)
