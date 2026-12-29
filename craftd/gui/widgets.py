"""Custom-drawn pieces of the UI."""

from __future__ import annotations

from functools import wraps

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (QCheckBox, QHeaderView, QLabel, QLayout, QLineEdit, QSizePolicy, QStackedWidget, QStyle,
                               QStyledItemDelegate, QStyleOptionButton, QWidget)

from . import theme

NAME_ROLE = Qt.ItemDataRole.UserRole + 1
SUMMARY_ROLE = Qt.ItemDataRole.UserRole + 2
BADGE_ROLE = Qt.ItemDataRole.UserRole + 3
KIND_ROLE = Qt.ItemDataRole.UserRole + 4


class _MinimizeCraftd(QObject):
    """See can_minimize()."""

    def __init__(self, dialog, main):
        super().__init__(dialog)
        self.dialog, self.main = dialog, main

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.WindowStateChange and self.dialog.isMinimized():
            QTimer.singleShot(0, self._minimize)
        return False

    def _minimize(self) -> None:
        # the window itself stays as it is: Windows hides it together with Craftd, and shows it again with Craftd
        self.dialog.setWindowState(self.dialog.windowState() & ~Qt.WindowState.WindowMinimized)
        self.main.showMinimized()


def can_minimize(dialog) -> None:
    """Give a window that takes a while (a download) a minimize button, which minimizes all of Craftd. The main window
    can't be minimized while a window like that is open. Call it before the window is shown."""
    main = dialog.parentWidget().window() if dialog.parentWidget() else None
    if main is None:
        return
    W = Qt.WindowType
    dialog.setWindowFlags(W.Dialog | W.WindowTitleHint | W.WindowSystemMenuHint | W.WindowMinimizeButtonHint
                          | W.WindowCloseButtonHint)
    dialog.installEventFilter(_MinimizeCraftd(dialog, main))


def wrap_words(text: str, fm: QFontMetrics, width: int, sep: str = " ") -> list[str]:
    """Greedy line wrap at `sep` (a word that alone is too wide is split by characters). Never drops text."""
    width = max(width, fm.horizontalAdvance("W"))
    lines: list[str] = []
    for word in [w for w in text.split(sep) if w] or [""]:
        while fm.horizontalAdvance(word) > width:  # one very long word: break it
            n = len(word)
            while n > 1 and fm.horizontalAdvance(word[:n]) > width:
                n -= 1
            if lines and lines[-1] == "":
                lines.pop()
            lines.append(word[:n])
            word = word[n:]
        if lines and fm.horizontalAdvance(lines[-1] + sep + word) <= width and lines[-1]:
            lines[-1] += sep + word
        else:
            lines.append(word)
    return lines


def fills_table(method):
    """For a method that fills self.table row by row: the columns that fit their text are measured once, at the end.
    Qt measures them again for every cell that's set otherwise, which took seconds with hundreds of mods (1.8.1)."""
    @wraps(method)
    def fill(self, *args, **kwargs):
        header, mode = self.table.horizontalHeader(), QHeaderView.ResizeMode
        cols = [c for c in range(self.table.columnCount()) if header.sectionResizeMode(c) == mode.ResizeToContents]
        for c in cols:
            header.setSectionResizeMode(c, mode.Fixed)
        try:
            return method(self, *args, **kwargs)
        finally:
            for c in cols:
                header.setSectionResizeMode(c, mode.ResizeToContents)
    return fill


class InstanceDelegate(QStyledItemDelegate):
    """Sidebar row: instance name, muted version/loader/launcher line, optional 'N ready' pill.

    Nothing is cut off: when the sidebar is narrow, the name wraps between words and the details wrap
    between their parts ("1.21.11 · Fabric" / "MultiMC"), and the row grows taller."""

    PAD_X, PAD_Y = 24, 9  # 14 left + 10 right inside the row; 9 above and below the text

    def _fonts(self, base: QFont) -> tuple[QFont, QFont, QFont]:
        name = QFont(base)
        name.setPixelSize(theme.emphasis_px("base", 1.05))
        name.setWeight(theme.weight("demibold"))
        sub = QFont(base)
        sub.setPixelSize(theme.px("small"))
        badge = QFont(base)
        badge.setPixelSize(theme.px("caption"))
        badge.setWeight(theme.weight("bold"))
        return theme.crisp(name), theme.crisp(sub), theme.crisp(badge)

    @staticmethod
    def _badge_label(index) -> str:
        count = index.data(BADGE_ROLE) or 0
        return f"{count} ready" if count else ""

    def layout(self, index, row_width: int, base: QFont) -> tuple[list[str], list[str], int]:
        """(name lines, detail lines, row height) for a row this wide."""
        name_f, sub_f, badge_f = self._fonts(base)
        text_w = row_width - 2 - self.PAD_X
        badge = self._badge_label(index)
        badge_w = QFontMetrics(badge_f).horizontalAdvance(badge) + 22 if badge else 0
        name_lines = wrap_words(index.data(NAME_ROLE) or "", QFontMetrics(name_f), text_w - badge_w)
        parts = [p for p in (index.data(SUMMARY_ROLE) or "").split(" · ") if p]
        if index.data(KIND_ROLE):  # "Prism" or "MultiMC" for linked instances
            parts.append(index.data(KIND_ROLE))
        sub_lines = wrap_words(" · ".join(parts), QFontMetrics(sub_f), text_w, sep=" · ")
        height = (len(name_lines) * QFontMetrics(name_f).height() + 2
                  + len(sub_lines) * QFontMetrics(sub_f).height() + 2 * self.PAD_Y + 4)
        return name_lines, sub_lines, height

    def _row_width(self, option) -> int:
        view = self.parent()
        if view is not None and hasattr(view, "viewport"):
            return view.viewport().width()
        return option.rect.width()

    def sizeHint(self, option, index) -> QSize:
        width = self._row_width(option)
        return QSize(width, self.layout(index, width, option.font)[2])

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect.adjusted(0, 2, -2, -2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected or hover:
            painter.fillRect(r, QColor(theme.color("selected" if selected else "hover")))
        if selected:
            painter.fillRect(QRect(r.left(), r.top(), 4, r.height()), QColor(theme.color("accent")))

        name_f, sub_f, badge_f = self._fonts(option.font)
        name_lines, sub_lines, _ = self.layout(index, option.rect.width(), option.font)
        text = r.adjusted(14, self.PAD_Y, -10, -self.PAD_Y)
        name_h, sub_h = QFontMetrics(name_f).height(), QFontMetrics(sub_f).height()

        badge = self._badge_label(index)
        if badge:
            bm = QFontMetrics(badge_f)
            badge_w = bm.horizontalAdvance(badge) + 14
            pill = QRect(text.right() - badge_w, text.top() + (name_h - bm.height() - 4) // 2, badge_w, bm.height() + 4)
            painter.fillRect(pill, QColor(theme.color("accent")))
            painter.setFont(badge_f)
            painter.setPen(QColor(theme.color("on_accent")))
            painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, badge)

        y = text.top()
        painter.setFont(name_f)
        painter.setPen(QColor(theme.color("text")))
        for line in name_lines:
            painter.drawText(QRect(text.left(), y, text.width(), name_h),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, line)
            y += name_h
        y += 2
        painter.setFont(sub_f)
        painter.setPen(QColor(theme.color("muted")))
        for line in sub_lines:
            painter.drawText(QRect(text.left(), y, text.width(), sub_h),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, line)
            y += sub_h
        painter.restore()


class FlowLayout(QLayout):
    """Lays out widgets left to right and wraps them onto new lines (for the category chips)."""

    def __init__(self, parent=None, spacing: int = 6, right: bool = False):
        super().__init__(parent)
        self._items = []
        self._spacing = spacing
        self._right = right  # against the right edge, and asking for room to be on one line
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._layout(QRect(0, 0, width, 0), dry=True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._layout(rect, dry=False)

    def sizeHint(self):
        size = self.minimumSize()
        if self._right and self._items:
            size.setWidth(sum(i.sizeHint().width() for i in self._items) + self._spacing * (len(self._items) - 1) + 1)
        return size

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _layout(self, rect, dry):
        x, y, line_h = rect.x(), rect.y(), 0
        lines: list[list] = [[]]
        for item in self._items:
            hint = item.sizeHint()
            if x + hint.width() > rect.right() and line_h:
                x, y, line_h = rect.x(), y + line_h + self._spacing, 0
                lines.append([])
            lines[-1].append((item, QRect(QPoint(x, y), hint)))
            x += hint.width() + self._spacing
            line_h = max(line_h, hint.height())
        if not dry:
            for line in lines:
                shift = max(rect.right() - line[-1][1].right(), 0) if self._right and line else 0
                for item, place in line:
                    item.setGeometry(place.translated(shift, 0))
        return y + line_h - rect.y()


def flow_row(*widgets, spacing: int = 6, right: bool = False) -> QWidget:
    """A row of widgets that wraps onto the next line when the window is narrow. right: for the right end of a row."""
    row = QWidget()
    row.setObjectName("FlowRow")
    lay = FlowLayout(row, spacing, right)
    for wdg in widgets:
        lay.addWidget(wdg)
    return row


class ElidedLabel(QLabel):
    """A one-line label that shortens itself with "…" instead of forcing the window wider.
    The full text is in the tooltip."""

    def __init__(self, text: str = "", mode: Qt.TextElideMode = Qt.TextElideMode.ElideMiddle):
        super().__init__()
        self._full, self._mode = "", mode
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def setText(self, text: str) -> None:
        self._full = text
        self.setToolTip(text)
        self._refresh()

    def fullText(self) -> str:
        return self._full

    def minimumSizeHint(self) -> QSize:
        return QSize(40, super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._refresh()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._refresh()

    def _refresh(self) -> None:
        QLabel.setText(self, self.fontMetrics().elidedText(self._full, self._mode, max(0, self.width())))


class FittedLabel(ElidedLabel):
    """An ElidedLabel that asks for its whole text's width, so it shows in full when there's room and only
    shortens when there isn't (the status bar's playtime)."""

    def __init__(self, text: str = "", mode: Qt.TextElideMode = Qt.TextElideMode.ElideLeft):
        super().__init__(text, mode)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

    def setText(self, text: str) -> None:
        super().setText(text)
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        return QSize(self.fontMetrics().horizontalAdvance(self._full) + 12, super().sizeHint().height())


class SwapRow(QStackedWidget):
    """Rows that take turns in one spot (the buttons, and the bar that replaces them while things are selected).

    Exactly as tall as the tallest of them at the current width, so swapping never moves what's below and a
    row of buttons that fits on one line isn't padded to the height it would need if every button wrapped."""

    def _height(self, width: int) -> int:
        pages = [self.widget(i) for i in range(self.count())]
        return max((p.heightForWidth(width) if p.hasHeightForWidth() else p.sizeHint().height()) for p in pages) \
            if pages else 0

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._height(width)

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        return QSize(hint.width(), self._height(self.width() if self.width() > 50 else hint.width()))

    def minimumSizeHint(self) -> QSize:
        hint = super().minimumSizeHint()
        return QSize(hint.width(), self._height(self.width() if self.width() > 50 else hint.width()))



class WrapCheckBox(QCheckBox):
    """A checkbox whose text wraps onto more lines when the window is narrow, instead of pushing everything wider
    (1.6.4: Settings → General cut its text off). Everything else works like a QCheckBox."""

    GAP = 8  # between the box and the text (theme: QCheckBox spacing)

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        policy = self.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Preferred)
        policy.setVerticalPolicy(QSizePolicy.Policy.Preferred)  # a checkbox is Fixed: it couldn't get taller
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def _indicator(self) -> QSize:
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        rect = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, opt, self)
        return rect.size()

    def shown_text(self) -> str:
        """The text as Qt shows it: "&&" is an "&", a single "&" marks a shortcut key."""
        return self.text().replace("&&", "\0").replace("&", "").replace("\0", "&")

    def _text_rect(self, width: int) -> QRect:
        left = self._indicator().width() + self.GAP
        return QRect(left, 0, max(width - left, 20), 100000)

    def _text_height(self, width: int) -> int:
        fm = self.fontMetrics()
        r = fm.boundingRect(self._text_rect(width), int(Qt.TextFlag.TextWordWrap), self.shown_text())
        return r.height()

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return max(self._indicator().height(), self._text_height(width)) + 2

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        w = self._indicator().width() + self.GAP + fm.horizontalAdvance(self.shown_text()) + 4
        return QSize(w, self.heightForWidth(w))

    def minimumSizeHint(self) -> QSize:
        fm = self.fontMetrics()
        longest = max((fm.horizontalAdvance(word) for word in self.shown_text().split()), default=0)
        w = self._indicator().width() + self.GAP + min(longest, 160) + 4
        return QSize(w, self._indicator().height())

    def hitButton(self, pos: QPoint) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        opt.text = ""
        ind = self._indicator()
        first_line = self.fontMetrics().height()
        opt.rect = QRect(0, max(0, (first_line - ind.height()) // 2) + 1, ind.width(), ind.height())
        self.style().drawPrimitive(QStyle.PrimitiveElement.PE_IndicatorCheckBox, opt, painter, self)
        painter.setPen(self.palette().color(self.foregroundRole()) if self.isEnabled()
                       else QColor(theme.color("faint")))
        painter.setFont(self.font())
        painter.drawText(self._text_rect(self.width()), int(Qt.TextFlag.TextWordWrap), self.shown_text())
        if self.hasFocus():
            r = self.fontMetrics().boundingRect(self._text_rect(self.width()), int(Qt.TextFlag.TextWordWrap),
                                                self.shown_text())
            painter.setPen(QColor(theme.color("accent")))
            painter.drawLine(r.left(), r.bottom() + 1, r.right(), r.bottom() + 1)
        painter.end()


def room_for_everything(window: QWidget, width: int) -> None:
    """At least `width` wide, wider if its rows need it (Large text), and tall enough for text that wraps."""
    layout = window.layout()
    layout.activate()
    screen = window.screen()
    most = screen.availableGeometry().width() - 40 if screen else 1200
    window.setMinimumWidth(min(max(width, layout.totalMinimumSize().width()), max(width, most)))
    if layout.hasHeightForWidth():
        need = layout.totalHeightForWidth(max(window.width(), window.minimumWidth()))
        if window.height() < need:
            window.resize(max(window.width(), window.minimumWidth()), need)


class SearchBox(QLineEdit):
    """A search bar with a sensible width (1.8.2): it shrinks in a narrow window, but in a wide one it stops growing
    once there's room for its hint and a longish search. Add it with add_search()."""

    LETTERS = 32  # room for a search this long

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setClearButtonEnabled(True)

    def fit(self) -> None:
        fm = self.fontMetrics()
        self.setMinimumWidth(fm.horizontalAdvance("n" * 9) + 2 * fm.height())
        self.setMaximumWidth(max(fm.horizontalAdvance("n" * self.LETTERS),
                                 fm.horizontalAdvance(self.placeholderText())) + 2 * fm.height() + 24)

    def setPlaceholderText(self, text: str) -> None:  # noqa: N802
        super().setPlaceholderText(text)
        self.fit()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):  # Settings → Appearance → Text size
            self.fit()


def add_search(row, box: SearchBox) -> None:
    """Put a search bar in a toolbar: the room it doesn't take stays empty, between it and what comes next."""
    box.fit()
    row.addWidget(box, 1000)
    row.addStretch(1)
