"""The Mods list: a select checkbox, the mod, its version and file, where it's from, an on/off switch and a trash can.

Clicking a row (or its checkbox) selects it; Shift-click selects a range. The selection is the set of
checked rows, so it survives a refresh. The switch slides one art pixel at a time when it's flipped.
`ModList.packs()` makes the same list for Packs & Shaders: name, size, kind and a trash can, no switch.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QRect, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QStyledItemDelegate, QTableWidget, QTableWidgetItem

from ..mods import LocalMod
from . import frames, pixelart, theme

SELECT, NAME, VERSION, SOURCE, SWITCH, TRASH = range(6)
HEADERS = ["", "Mod", "Version", "Source", "On", ""]
# Settings.mods_sort -> (column, backwards)
SORTS = {"off": (SWITCH, False), "on": (SWITCH, True), "name": (NAME, False), "name-back": (NAME, True),
         "version": (VERSION, False), "version-back": (VERSION, True), "source": (SOURCE, False), "source-back": (SOURCE, True)}
SORT_TIPS = {NAME: "Sort by name", VERSION: "Sort by version: mods with an update first", SOURCE: "Sort by where it's from",
             SWITCH: "Sort by on or off"}
SORT_ARROW = ["..#..", ".###.", "#####"]
FILE_ROLE = Qt.ItemDataRole.UserRole + 1
UPDATE_ROLE = Qt.ItemDataRole.UserRole + 2  # the newer version, when Check for Updates found one

SWITCH_SCALE, TRASH_SCALE = 4, 2  # art pixels → screen pixels
SLIDE_MS = 150  # off → on, 25 ms per art pixel


def _px(art: int, scale: int) -> int:
    return art * scale


class _SelectHeader(QHeaderView):
    """The header: a checkbox over the select column (empty, a dash for some, a check for all)."""

    def __init__(self, view: "ModList"):
        super().__init__(Qt.Orientation.Horizontal, view)
        self.view = view
        self.setSectionsClickable(True)
        self.setHighlightSections(False)
        self.sectionClicked.connect(self._clicked)
        self.hot = -1  # the sortable column under the mouse
        self.setMouseTracking(True)

    def _clicked(self, section: int) -> None:
        if section == self.view.c_select:
            self.view.toggle_all()
        elif section in self.view.sortable:
            column, backwards = self.view.sort
            self.view.set_sort(section, section == column and not backwards)
            self.view.sort_changed.emit(*self.view.sort)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        super().mouseMoveEvent(event)
        self._hover(self.logicalIndexAt(event.position().toPoint()))

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self._hover(-1)

    def _hover(self, section: int) -> None:
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if section in self.view.sortable or
                                  section == self.view.c_select else Qt.CursorShape.ArrowCursor)
        hot = section if section in self.view.sortable else -1
        if hot != self.hot:
            self.hot = hot
            self.viewport().update()

    def _arrow(self, painter: QPainter, rect: QRect, logical: int) -> None:
        """A pixel arrow after the column's name: the sorted column's (up, or down when it's backwards), or a faint one
        under the mouse."""
        column, backwards = self.view.sort
        font = QFont(self.font())
        font.setPixelSize(theme.px("caption"))
        font.setBold(True)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.6)
        a = 3 if theme.px("caption") > 14 else 2
        x = rect.left() + 6 + QFontMetrics(font).horizontalAdvance(self.view.horizontalHeaderItem(logical).text()) + 4 * a
        y = rect.center().y() - len(SORT_ARROW) * a // 2
        color = QColor(theme.color("text" if logical == column else "faint"))
        for row, line in enumerate(reversed(SORT_ARROW) if logical == column and backwards else SORT_ARROW):
            for col, ch in enumerate(line):
                if ch == "#":
                    painter.fillRect(x + col * a, y + row * a, a, a, color)

    def paintSection(self, painter: QPainter, rect: QRect, logical: int) -> None:
        painter.save()
        super().paintSection(painter, rect, logical)
        painter.restore()
        if logical in self.view.sortable and (logical == self.view.sort[0] or logical == self.hot):
            self._arrow(painter, rect, logical)
        if logical != self.view.c_select or not self.view.mods:
            return
        n, total = len(self.view.checked), len(self.view.mods)
        frames.draw_check(painter, rect.center(), "on" if n == total else "some" if n else "off")


class _RowDelegate(QStyledItemDelegate):
    def __init__(self, view: "ModList"):
        super().__init__(view)
        self.view = view

    def sizeHint(self, option, index) -> QSize:
        fm = QFontMetrics(index.data(Qt.ItemDataRole.FontRole) or option.font)
        text = index.data() or ""
        return QSize(fm.horizontalAdvance(text) + 20, self.view.row_height)

    def paint(self, p: QPainter, option, index) -> None:
        v, row, col = self.view, index.row(), index.column()
        if row >= len(v.mods):
            return
        mod = v.mods[row]
        r = option.rect
        checked = v.key(mod) in v.checked
        on = getattr(mod, "enabled", True)
        p.save()
        if checked:
            fill = QColor(theme.color("accent"))
            fill.setAlpha(40)
            p.fillRect(r, fill)
        elif row == v.hover[0]:
            fill = QColor(theme.color("text"))
            fill.setAlpha(14)
            p.fillRect(r, fill)
        p.setPen(QColor(theme.color("grid")))
        p.drawLine(r.left(), r.bottom(), r.right(), r.bottom())
        dpr = v.devicePixelRatioF()

        if col == v.c_select:
            frames.draw_check(p, r.center(), "on" if checked else "off", hot=v.hover == (row, col))
        elif col == v.c_switch:
            self._center(p, r, pixelart.switch(v.knob(row), theme.color("switch_on"), SWITCH_SCALE, dpr))
        elif col == v.c_trash:
            hot = v.hover == (row, col)
            if hot:
                bg = QColor(theme.color("danger"))
                bg.setAlpha(36)
                box = QRect(0, 0, _px(16, TRASH_SCALE) + 6, _px(16, TRASH_SCALE) + 6)
                box.moveCenter(r.center())
                p.fillRect(box, bg)
            self._center(p, r, pixelart.trash(theme.color("danger") if hot else theme.color("muted"),
                                              TRASH_SCALE, dpr))
        else:
            if not on:
                p.setOpacity(0.5)
            if col == v.c_two_line:
                self._two_lines(p, r, index, option.font)
            else:
                self._text(p, r, index, Qt.TextElideMode.ElideRight)
        p.restore()

    @staticmethod
    def _center(p: QPainter, r: QRect, pm) -> None:
        size = pm.deviceIndependentSize().toSize()
        p.drawPixmap(r.center().x() - size.width() // 2 + 1, r.center().y() - size.height() // 2 + 1, pm)

    @staticmethod
    def _color(index, fallback: str) -> QColor:
        brush = index.data(Qt.ItemDataRole.ForegroundRole)
        return brush.color() if brush is not None else QColor(theme.color(fallback))

    def _text(self, p: QPainter, r: QRect, index, elide) -> None:
        font = index.data(Qt.ItemDataRole.FontRole) or self.view.font()
        fm = QFontMetrics(font)
        box = r.adjusted(10, 0, -10, 0)
        p.setFont(font)
        p.setPen(self._color(index, "text"))
        p.drawText(box, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(index.data() or "", elide, box.width()))

    def _two_lines(self, p: QPainter, r: QRect, index, base: QFont) -> None:
        """The version on top, the file name under it (shortened in the middle so the end stays visible)."""
        font = index.data(Qt.ItemDataRole.FontRole) or self.view.font()
        small = theme.mono_font()
        fm, sfm = QFontMetrics(font), QFontMetrics(small)
        width = r.width() - 20
        top = r.top() + (r.height() - fm.height() - 2 - sfm.height()) // 2
        p.setFont(font)
        p.setPen(self._color(index, "text"))
        p.drawText(QRect(r.left() + 10, top, width, fm.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   fm.elidedText(index.data() or "", Qt.TextElideMode.ElideRight, width))
        newer = index.data(UPDATE_ROLE)
        if newer:  # the update takes the file name's line (the file name stays in the tooltip)
            p.setFont(font)
            p.setPen(QColor(theme.color("available")))
            p.drawText(QRect(r.left() + 10, top + fm.height() + 2, width, sfm.height()),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(f"↑ {newer}", Qt.TextElideMode.ElideRight, width))
            return
        p.setFont(small)
        p.setPen(QColor(theme.color("faint")))
        p.drawText(QRect(r.left() + 10, top + fm.height() + 2, width, sfm.height()),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   sfm.elidedText(index.data(FILE_ROLE) or "", Qt.TextElideMode.ElideMiddle, width))


class ModList(QTableWidget):
    """Shows LocalMods. The tab fills the Mod / Version / Source cells; this draws the controls and keeps the
    checked set, the hover and the switch animations."""

    toggled = Signal(object, bool)     # a mod's switch was flipped: (mod, on)
    remove_requested = Signal(list)    # the trash can (or Delete) was used on these mods
    checks_changed = Signal()
    sort_changed = Signal(int, bool)   # a header was clicked: (column, backwards)

    def __init__(self, parent=None, *, headers=HEADERS, select=SELECT, switch: int | None = SWITCH, trash=TRASH,
                 two_line: int | None = VERSION, stretch=(NAME, VERSION), sortable=tuple(SORT_TIPS), key=lambda m: m.base_name):
        super().__init__(0, len(headers), parent)
        self.c_select, self.c_switch, self.c_trash, self.c_two_line = select, switch, trash, two_line
        self.sortable: tuple = sortable
        self.sort: tuple[int, bool] = (-1, False)  # (column, backwards); the tab puts the rows in order
        self.key = key  # what identifies a row across refreshes (a mod's file name without .disabled)
        self.mods: list = []  # the rows: LocalMods here, InstalledPacks in Packs & Shaders
        self.checked: set[str] = set()   # key of each checked row
        self.hover = (-1, -1)
        self.row_height = 48
        self._anchor: int | None = None  # the last row clicked, for Shift-click
        self._anims: dict[str, QVariantAnimation] = {}

        self.setHorizontalHeader(_SelectHeader(self))
        self.setHorizontalHeaderLabels(headers)
        for col in sortable:
            self.horizontalHeaderItem(col).setToolTip(SORT_TIPS[col] + ". Click again to turn it around.")
        self.setItemDelegate(_RowDelegate(self))
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.verticalHeader().hide()
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        header = self.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setMinimumSectionSize(24)
        fixed = {select: frames.check_side() + 26, trash: _px(16, TRASH_SCALE) + 22}
        if switch is not None:
            fixed[switch] = _px(12, SWITCH_SCALE) + 28
        for col in range(len(headers)):
            if col in fixed:
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
                self.setColumnWidth(col, fixed[col])
            else:
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch if col in stretch
                                            else QHeaderView.ResizeMode.ResizeToContents)
        self.apply_metrics()

    def set_sort(self, column: int, backwards: bool = False) -> None:
        self.sort = (column, backwards)
        self.horizontalHeader().viewport().update()

    # ---- filling ----------------------------------------------------------------------------------
    def apply_metrics(self) -> None:
        """Row height from the current text size: two lines in the Version column, with room to breathe."""
        fm, sfm = QFontMetrics(self.font()), QFontMetrics(theme.mono_font())
        text = fm.height() + sfm.height() if self.c_two_line is not None else fm.height()
        self.row_height = max(text + 16, _px(16, TRASH_SCALE) + 10, 44 if self.c_two_line is not None else 40)
        self.verticalHeader().setDefaultSectionSize(self.row_height)
        self.setColumnWidth(self.c_select, frames.check_side() + 26)  # Large text has bigger checkboxes

    def set_mods(self, mods: list[LocalMod]) -> None:
        """New rows. Checks stay on mods that are still there; the cells for the tab to fill are left empty."""
        self.mods = list(mods)
        names = {self.key(m) for m in self.mods}
        before = len(self.checked)
        self.checked &= names
        self.apply_metrics()
        self.setRowCount(len(self.mods))
        for row, mod in enumerate(self.mods):
            tips = [(self.c_select, "Select"), (self.c_trash, f"Delete {self.title(mod)}")]
            if self.c_switch is not None:
                tips.append((self.c_switch, "Turn off" if mod.enabled else "Turn on"))
            for col, tip in tips:
                item = QTableWidgetItem()
                item.setToolTip(tip)
                self.setItem(row, col, item)
        self.horizontalHeader().viewport().update()
        if len(self.checked) != before:
            self.checks_changed.emit()

    @staticmethod
    def title(row) -> str:
        return getattr(row, "title", None) or getattr(row, "name", "")

    @classmethod
    def packs(cls, parent=None) -> "ModList":
        """The Packs & Shaders version: select, Name, Size, Kind, trash. No switch: packs are chosen in-game."""
        return cls(parent, headers=["", "Name", "Size", "Kind", ""], select=0, switch=None, trash=4, two_line=None,
                   stretch=(1,), sortable=(), key=lambda p: p.path.name)

    def checked_mods(self) -> list:
        return [m for m in self.mods if self.key(m) in self.checked]

    # ---- checking ---------------------------------------------------------------------------------
    def set_checked(self, rows, on: bool) -> None:
        for row in rows:
            if 0 <= row < len(self.mods):
                (self.checked.add if on else self.checked.discard)(self.key(self.mods[row]))
        self._checks_updated()

    def toggle_check(self, row: int, shift: bool = False) -> None:
        if not 0 <= row < len(self.mods):
            return
        on = self.key(self.mods[row]) not in self.checked
        if shift and self._anchor is not None and self._anchor < len(self.mods):
            lo, hi = sorted((self._anchor, row))
            on = self.key(self.mods[self._anchor]) in self.checked  # extend the anchor's state over the range
            self.set_checked(range(lo, hi + 1), on)
        else:
            self.set_checked([row], on)
        self._anchor = row

    def toggle_all(self) -> None:
        everything = len(self.checked) == len(self.mods)
        self.set_checked(range(len(self.mods)), not everything)

    def clear_checks(self) -> None:
        if self.checked:
            self.checked.clear()
            self._checks_updated()

    def _checks_updated(self) -> None:
        self.viewport().update()
        self.horizontalHeader().viewport().update()
        self.checks_changed.emit()

    # ---- the switch ---------------------------------------------------------------------------------
    def knob(self, row: int) -> int:
        """Where the switch's knob is drawn: mid-slide while it animates, otherwise from the mod's state."""
        mod = self.mods[row]
        anim = self._anims.get(self.key(mod))
        if anim is not None:
            return int(anim.currentValue())
        return pixelart.KNOB_ON if mod.enabled else pixelart.KNOB_OFF

    def flip(self, row: int) -> None:
        if self.c_switch is None or not 0 <= row < len(self.mods):
            return
        mod = self.mods[row]
        mod.locate()  # flip what's really on disk, even if a newer scan hasn't arrived yet
        on = not mod.enabled
        start, end = self.knob(row), (pixelart.KNOB_ON if on else pixelart.KNOB_OFF)
        key = self.key(mod)
        old = self._anims.pop(key, None)
        if old is not None:
            old.stop()
        if pixelart.animations_enabled() and start != end:
            anim = QVariantAnimation(self)
            anim.setStartValue(start)
            anim.setEndValue(end)  # whole numbers in between: the knob moves one art pixel at a time
            span = pixelart.KNOB_ON - pixelart.KNOB_OFF
            anim.setDuration(max(1, SLIDE_MS * abs(end - start) // span))
            anim.valueChanged.connect(lambda _v: self.viewport().update())
            anim.finished.connect(lambda k=key, a=anim: self._slid(k, a))
            self._anims[key] = anim
            anim.start()
        self.toggled.emit(mod, on)
        self.viewport().update()

    def _slid(self, key: str, anim: QVariantAnimation) -> None:
        if self._anims.get(key) is anim:
            del self._anims[key]
        anim.deleteLater()
        self.viewport().update()

    # ---- mouse and keys -----------------------------------------------------------------------------
    def _cell(self, event) -> tuple[int, int]:
        idx = self.indexAt(event.position().toPoint())
        return (idx.row(), idx.column()) if idx.isValid() else (-1, -1)

    def _click(self, event, double: bool = False) -> None:
        row, col = self._cell(event)
        if row < 0:
            return
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        if col == self.c_switch:
            self.flip(row)
        elif col == self.c_trash:
            if not double:
                self.remove_requested.emit([self.mods[row]])
        else:
            self.toggle_check(row, shift=bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._click(event)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        # a quick second click counts as another click (another check or flip), never as two deletes
        if event.button() == Qt.MouseButton.LeftButton:
            self._click(event, double=True)
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        cell = self._cell(event)
        if cell != self.hover:
            self.hover = cell
            hand = cell[1] in (self.c_select, self.c_switch, self.c_trash) and cell[0] >= 0
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if hand else Qt.CursorShape.ArrowCursor)
            self.viewport().update()
        super().mouseMoveEvent(event)

    def viewportEvent(self, event) -> bool:
        if event.type() == QEvent.Type.Leave and self.hover != (-1, -1):
            self.hover = (-1, -1)
            self.viewport().unsetCursor()
            self.viewport().update()
        return super().viewportEvent(event)

    def keyPressEvent(self, event) -> None:
        key, mods = event.key(), event.modifiers()
        if key == Qt.Key.Key_A and mods & Qt.KeyboardModifier.ControlModifier:
            self.set_checked(range(len(self.mods)), True)
        elif key == Qt.Key.Key_Escape and self.checked:
            self.clear_checks()
        elif key == Qt.Key.Key_Delete and self.checked:
            self.remove_requested.emit(self.checked_mods())
        else:
            super().keyPressEvent(event)
            return
        event.accept()
