"""The sidebar's icon grid: instances and folders as tiles (icon + name), like Prism and MultiMC.

The default icons are PNGs you can edit: craftd/assets/icons/instance.png (a grass block) and folder.png. They're
16×16 pixel art, scaled up with sharp pixels; any size up to 64×64 stays crisp. If a file is missing, the same
pictures are drawn from the pixel maps below. Custom icons that are small pixel art are scaled the same way.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QDrag, QFont, QFontMetrics, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListView, QListWidget, QStyle, QStyledItemDelegate

from . import frames, theme
from .blocks import INK

ICONS_DIR = Path(__file__).resolve().parent.parent / "assets" / "icons"
from .widgets import BADGE_ROLE

ENTRY_ROLE = Qt.ItemDataRole.UserRole + 40  # ("instance", id) or ("folder", id)
ICON_ROLE = Qt.ItemDataRole.UserRole + 41  # QPixmap at the tile's icon size
UPDATES_ROLE = Qt.ItemDataRole.UserRole + 46  # how many updates the instance has (1.9.0)
SUBTITLE_ROLE = Qt.ItemDataRole.UserRole + 42  # cards: the line under the name ("Fabric 26.3", "3 instances")
PLAY_ROLE = Qt.ItemDataRole.UserRole + 43  # cards: "play", "stop", or "" (a folder, or can't be launched here)
PIN_ROLE = Qt.ItemDataRole.UserRole + 44  # pinned to the top (1.6.1): a little pin in the corner
PLAYED_ROLE = Qt.ItemDataRole.UserRole + 45  # cards: playtime and last played ("12h 40m · today")

PIN_ART = ["..###..",
           ".#####.",
           ".#####.",
           "..###..",
           "#######",
           "...#...",
           "...#...",
           "...#..."]


def draw_pin(painter: QPainter, x: int, y: int, scale: int = 2) -> None:
    """A small pixel pin (the theme's accent), drawn with its top-left at (x, y)."""
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(theme.color("accent")))
    for j, row in enumerate(PIN_ART):
        for i, ch in enumerate(row):
            if ch == "#":
                painter.drawRect(x + i * scale, y + j * scale, scale, scale)
    painter.restore()

_GRASS = ("GGgGGGGgGGGGgGGG",
          "GgGGGgGGGGgGGGgG",
          "GGGGGGGGgGGGGGGG",
          "gGdGGgGGGGGdGgGG",
          "dGddGdGdGgdddGdG",
          "ddLddddDdddddLdd",
          "dDdddLdddDdddddD",
          "dddddddddddLdddd",
          "dLddDdddLdddddDd",
          "ddddddDddddDdddd",
          "dDdLdddddLddddLd",
          "dddddDdddddddddd",
          "ddLddddddDddLddd",
          "dddddLddddddddDd",
          "DdddddddLddDdddd",
          "dddLdDdddddddLdd")
_FOLDER = ("................",
           "................",
           ".OOOOOO.........",
           "OYYYYYYO........",
           "OYYYYYYOOOOOOOO.",
           "OHHHHHHHHHHHHHHO",
           "OYYYYYYYYYYYYYYO",
           "OYYYYYYYYYYYYYYO",
           "OYYYYYYYYYYYYYYO",
           "OYYYYYYYYYYYYYYO",
           "OYYYYYYYYYYYYYYO",
           "OYYYYYYYYYYYYYYO",
           "OyyyyyyyyyyyyyyO",
           ".OOOOOOOOOOOOOO.",
           "................",
           "................")
_COLORS = {"G": "#62a83f", "g": "#7cc24f", "d": "#8b5a35", "D": "#6c4428", "L": "#a8744a",
           "O": "#8a6420", "Y": "#e7b54c", "y": "#cf9a35", "H": "#f6d27a"}


def _pixel_art(rows: tuple[str, ...]) -> QImage:
    img = QImage(16, 16, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch in _COLORS:
                img.setPixelColor(x, y, QColor(_COLORS[ch]))
    return img


def _scaled(img: QImage, size: int) -> QPixmap:
    if img.isNull():
        return QPixmap()
    sharp = max(img.width(), img.height()) <= 64  # pixel art: keep the pixels square and crisp
    mode = Qt.TransformationMode.FastTransformation if sharp else Qt.TransformationMode.SmoothTransformation
    scaled = img.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, mode)
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.drawImage((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)
    p.end()
    return out


_PIXMAPS: dict[tuple, QPixmap] = {}  # 1.7.0: icons are made once per picture and size, not on every refresh


def _remembered(key: tuple, make) -> QPixmap | None:
    if key in _PIXMAPS:
        return _PIXMAPS[key]
    pix = make()
    if len(_PIXMAPS) > 600:  # plenty for every icon at a couple of sizes; drop the lot rather than grow forever
        _PIXMAPS.clear()
    _PIXMAPS[key] = pix
    return pix


def _default(name: str, rows: tuple[str, ...], size: int) -> QPixmap:
    png = ICONS_DIR / f"{name}.png"
    try:
        stamp = png.stat().st_mtime_ns
    except OSError:
        stamp = None  # no PNG: the drawn one

    def make():
        img = QImage(str(png))
        return _scaled(img if not img.isNull() else _pixel_art(rows), size)
    return _remembered(("default", str(png), stamp, size), make)


def default_instance_icon(size: int) -> QPixmap:
    return _default("instance", _GRASS, size)


def default_folder_icon(size: int) -> QPixmap:
    return _default("folder", _FOLDER, size)


def icon_from_data(data: bytes | None, size: int) -> QPixmap | None:
    """An icon from image bytes (a data: URI's contents, or a downloaded logo)."""
    if not data:
        return None
    img = QImage.fromData(data)
    return None if img.isNull() else _scaled(img, size)


def icon_from_pixmap(pm: QPixmap | None, size: int) -> QPixmap | None:
    return None if pm is None or pm.isNull() else _scaled(pm.toImage(), size)


def icon_from_file(path: Path | None, size: int) -> QPixmap | None:
    if not path:
        return None
    try:
        st = Path(path).stat()
    except OSError:
        return None

    def make():
        img = QImage(str(path))
        return None if img.isNull() else _scaled(img, size)
    return _remembered(("file", str(path), st.st_size, st.st_mtime_ns, size), make)


UPDATE_ARROW = ["..#..", ".###.", "#####", "..#..", "..#.."]


def draw_updates(painter: QPainter, icon: QRect, count: int, font: QFont, past: int = 10) -> QRect:
    """The green block with an arrow and the number of updates, at the icon's bottom-right corner (1.9.0). past: how
    far it sticks out to the right."""
    fm = QFontMetrics(font)
    text = str(count) if count < 100 else "99+"
    a = max(2, round(fm.height() / 8))  # the arrow's pixels grow with Large text
    h = max(5 * a + 10, fm.height() + 2)
    w = 5 * a + fm.horizontalAdvance(text) + 14
    b = QRect(icon.right() + 1 + past - w, icon.bottom() + 2 - h, w, h)
    frames.draw_block(painter, b, "green")
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    x, y = b.left() + 5, b.top() + (h - 5 * a) // 2
    for row, line in enumerate(UPDATE_ARROW):
        for col, ch in enumerate(line):
            if ch == "#":
                painter.fillRect(x + col * a, y + row * a, a, a, QColor("#ffffff"))
    painter.setFont(font)
    painter.setPen(QColor("#ffffff"))
    painter.drawText(QRect(x + 5 * a + 2, b.top(), b.right() - x - 5 * a - 5, h), Qt.AlignmentFlag.AlignCenter, text)
    painter.restore()
    return b


class TileDelegate(QStyledItemDelegate):
    """One tile: icon on top, name under it (up to 2 lines, then "…"), an "N ready" dot for the waitlist."""

    PAD = 6

    def _font(self, base: QFont) -> QFont:
        f = QFont(base)
        f.setPixelSize(max(10, int(theme.px("base") * 0.85)))
        return f

    def name_lines(self, text: str, width: int, base: QFont) -> list[str]:
        """Up to 2 lines, broken only between words: a word too long for the tile ends in "…"
        ("Skybl…", never "Skybloc" / "k"). The full name shows on hover."""
        fm = QFontMetrics(self._font(base))
        lines: list[str] = []
        for word in text.split() or [""]:
            if lines and fm.horizontalAdvance(lines[-1] + " " + word) <= width:
                lines[-1] += " " + word
            else:
                lines.append(word)
        if len(lines) > 2:
            lines = [lines[0], " ".join(lines[1:])]
        return [fm.elidedText(line, Qt.TextElideMode.ElideRight, width) for line in lines]

    def sizeHint(self, option, index) -> QSize:
        view = self.parent()
        return view.gridSize() if view is not None else QSize(80, 90)

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.parent().is_dragged(painter, index.row()):
            painter.setOpacity(0.35)
        r = option.rect.adjusted(2, 2, -2, -2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected or hover:
            if selected:
                frames.draw_frame(painter, r, "chosen", theme.color("selected"))
            else:
                painter.fillRect(r, QColor(theme.color("hover")))

        pm: QPixmap = index.data(ICON_ROLE)
        icon_size = pm.width() if pm is not None and not pm.isNull() else 0
        top = r.top() + self.PAD
        if icon_size:
            painter.drawPixmap(r.left() + (r.width() - icon_size) // 2, top, pm)
        if index.data(PIN_ROLE):  # pinned: a little pin at the icon's top-left corner
            draw_pin(painter, r.left() + (r.width() - icon_size) // 2 - 8, top - 4, 2)

        count = index.data(BADGE_ROLE) or 0
        if count:
            font = self._font(option.font)
            fm = QFontMetrics(font)
            label = str(count)
            d = max(fm.height(), fm.horizontalAdvance(label) + 8)
            dot = QRect(r.left() + (r.width() + icon_size) // 2 - d // 2, top - 3, d, d)
            painter.fillRect(dot, QColor(theme.color("accent")))
            painter.setFont(font)
            painter.setPen(QColor(theme.color("on_accent")))
            painter.drawText(dot, Qt.AlignmentFlag.AlignCenter, label)
        if index.data(UPDATES_ROLE) and icon_size:
            icon = QRect(r.left() + (r.width() - icon_size) // 2, top, icon_size, icon_size)
            draw_updates(painter, icon, index.data(UPDATES_ROLE), self._font(option.font))

        font = self._font(option.font)
        fm = QFontMetrics(font)
        painter.setFont(font)
        painter.setPen(QColor(theme.color("text")))
        y = top + icon_size + 4
        for line in self.name_lines(index.data(Qt.ItemDataRole.DisplayRole) or "", r.width() - 6, option.font):
            painter.drawText(QRect(r.left() + 3, y, r.width() - 6, fm.height()), Qt.AlignmentFlag.AlignHCenter, line)
            y += fm.height()
        painter.restore()


class CardDelegate(QStyledItemDelegate):
    """The Rail layout's instance card: icon, name and a line under it, and a ▶ button (⏹ while it's running)."""

    MARGIN = 6

    def sizeHint(self, option, index) -> QSize:
        view = self.parent()
        return view.gridSize() if view is not None else QSize(300, 90)

    def card_rect(self, rect: QRect) -> QRect:
        return rect.adjusted(self.MARGIN, self.MARGIN, -self.MARGIN, -self.MARGIN)

    def play_rect(self, rect: QRect) -> QRect:
        r = self.card_rect(rect)
        size = max(28, min(40, r.height() - 24))
        return QRect(r.right() - 12 - size, r.center().y() - size // 2, size, size)

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.parent().is_dragged(painter, index.row()):
            painter.setOpacity(0.35)
        r = self.card_rect(option.rect)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        frames.draw_frame(painter, r, "chosen" if selected else "raised",
                          theme.color("selected" if selected else "hover" if hover else "surface"))

        pm: QPixmap = index.data(ICON_ROLE)
        icon = pm.width() if pm is not None and not pm.isNull() else 0
        x = r.left() + 12
        if icon:
            painter.drawPixmap(x, r.center().y() - icon // 2, pm)
        if index.data(PIN_ROLE):
            draw_pin(painter, r.left() + 4, r.top() + 4, 2)
        if index.data(UPDATES_ROLE) and icon:
            small = QFont(option.font)
            small.setPixelSize(max(10, int(theme.px("base") * 0.85)))
            draw_updates(painter, QRect(x, r.center().y() - icon // 2, icon, icon), index.data(UPDATES_ROLE), small, 4)
        x += icon + 12
        play = index.data(PLAY_ROLE) or ""
        right = (self.play_rect(option.rect).left() - 10) if play else r.right() - 12
        name_font = QFont(option.font)
        name_font.setPixelSize(theme.px("base"))
        name_font.setBold(True)
        sub_font = QFont(option.font)
        sub_font.setPixelSize(max(10, int(theme.px("base") * 0.85)))
        nfm, sfm = QFontMetrics(name_font), QFontMetrics(sub_font)
        played = index.data(PLAYED_ROLE) or ""
        lines = nfm.height() + sfm.height() + 2 + ((sfm.height() + 1) if played else 0)
        top = r.center().y() - lines // 2
        painter.setFont(name_font)
        painter.setPen(QColor(theme.color("text")))
        name = index.data(Qt.ItemDataRole.DisplayRole) or ""
        painter.drawText(QRect(x, top, right - x, nfm.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         nfm.elidedText(name, Qt.TextElideMode.ElideRight, right - x))
        painter.setFont(sub_font)
        painter.setPen(QColor(theme.color("muted")))
        sub = index.data(SUBTITLE_ROLE) or ""
        painter.drawText(QRect(x, top + nfm.height() + 2, right - x, sfm.height()),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         sfm.elidedText(sub, Qt.TextElideMode.ElideRight, right - x))
        if played:
            painter.drawText(QRect(x, top + nfm.height() + 3 + sfm.height(), right - x, sfm.height()),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             sfm.elidedText(played, Qt.TextElideMode.ElideRight, right - x))

        if play:
            b = self.play_rect(option.rect)
            block = "green" if play != "off" else "stone-off" if theme.is_dark() else "quartz-off"
            frames.draw_block(painter, b, block)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(INK[block][1]))
            s = b.height() // 3
            c = b.center()
            if play == "stop":
                painter.drawRect(QRect(c.x() - s // 2, c.y() - s // 2, s, s))
            else:
                from PySide6.QtCore import QPointF
                from PySide6.QtGui import QPolygonF
                painter.drawPolygon(QPolygonF([QPointF(c.x() - s / 2 + 1, c.y() - s / 2 - 1),
                                               QPointF(c.x() - s / 2 + 1, c.y() + s / 2 + 1),
                                               QPointF(c.x() + s / 2 + 2, c.y())]))
        painter.restore()


TILE_ICON = {"small": 32, "medium": 48, "large": 64}


class InstanceGrid(QListWidget):
    """Instances and folders as tiles that wrap to the sidebar's width (3 to a row, 2 when it's narrow).
    Drag a tile between two others to move it there (1.9.1), or an instance onto a folder to put it in."""

    moved = Signal(int, int)  # a tile was dragged: from this row, to before that row (the count: to the end)
    dropped_on_folder = Signal(str, str)  # instance id, folder id
    layout_changed = Signal()  # tile size changed: icons need redrawing at the new size
    play_clicked = Signal(str)  # cards: the ▶ / ⏹ button on an instance's card

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setSpacing(0)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setMouseTracking(True)
        self.mode = "sidebar"  # "sidebar" (Craftd), "wide" (Classic: as many columns as fit) or "cards" (Rail)
        self.tile = "medium"  # Settings → Layout → Instance tiles
        self._tiles = TileDelegate(self)
        self._cards = CardDelegate(self)
        self.setItemDelegate(self._tiles)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)  # never let Qt remove the dragged tile
        self.viewport().setAcceptDrops(True)  # setMovement(Static) turned this off, so no drop ever arrived
        self.can_arrange = True  # off while searching: only some of the instances are showing
        self.dragged_row = -1  # the tile being dragged, drawn faint
        self._drop: tuple[str, int] | None = None  # where it would go now: ("into", row) or ("before", row)
        self._drag_y = 0
        self._scroller = QTimer(self, interval=30)  # holding a tile at the top or bottom edge scrolls
        self._scroller.timeout.connect(self._scroll_while_dragging)
        self.icon_size = 48
        self._fit()

    # ---- sizing ------------------------------------------------------------------------------------
    def set_mode(self, mode: str, tile: str | None = None) -> None:
        """How the grid shows: tiles in the sidebar, a wide grid of tiles, or cards. tile: small/medium/large."""
        self.mode = mode
        if tile:
            self.tile = tile
        self.setItemDelegate(self._cards if mode == "cards" else self._tiles)
        self.setSpacing(0)
        self._fit()
        self.doItemsLayout()
        self.viewport().update()

    def _fit(self) -> None:
        # leave room for the scroll bar: Qt wraps a row early if it might need one
        width = max(self.viewport().width() - self.verticalScrollBar().sizeHint().width() - 2, 110)
        if not self.isVisible():  # not on screen yet (or parked while the layout changes): size for the usual width
            width = max(width, 266)
        mode, tile = getattr(self, "mode", "sidebar"), getattr(self, "tile", "medium")
        if mode == "cards":
            icon = TILE_ICON[tile]
            min_w = {"small": 230, "medium": 290, "large": 350}[tile]
            cols = max(1, width // min_w)
            self._apply(QSize(width // cols, max(icon + 28, 3 * QFontMetrics(self.font()).height() + 12)
                              + 2 * CardDelegate.MARGIN), icon)
            return
        fm = QFontMetrics(self._tiles._font(self.font()))
        if mode == "wide":
            icon = TILE_ICON[tile]
            cell = {"small": 84, "medium": 104, "large": 132}[tile]
            cell = width // max(1, width // cell)  # spread the columns out evenly
            self._apply(QSize(cell, TileDelegate.PAD + icon + 4 + 2 * fm.height() + 8), icon)
            return
        if tile == "small":
            cols = 4 if width >= 4 * 62 else 3
        elif tile == "large":
            cols = 2
        else:
            cols = 3 if width >= 3 * 70 else 2
        cell = width // cols
        if tile == "small":
            icon = 32
        elif tile == "large":
            icon = 64 if cell >= 100 else 48
        else:
            icon = 48 if cell >= 84 else 40 if cell >= 70 else 32
        self._apply(QSize(cell, TileDelegate.PAD + icon + 4 + 2 * fm.height() + 8), icon)

    def _apply(self, size: QSize, icon: int) -> None:
        changed = icon != self.icon_size
        self.icon_size = icon
        if size != self.gridSize():
            self.setGridSize(size)
        if changed:
            self.layout_changed.emit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def play_hit(self, pos) -> str | None:
        """The instance whose card's ▶ button is at pos (cards only)."""
        if self.mode != "cards":
            return None
        index = self.indexAt(pos)
        if not index.isValid() or not index.data(PLAY_ROLE):
            return None
        entry = index.data(ENTRY_ROLE) or ("", "")
        rect = self.visualRect(index)
        return entry[1] if entry[0] == "instance" and self._cards.play_rect(rect).contains(pos) else None

    def mousePressEvent(self, event) -> None:
        hit = self.play_hit(event.position().toPoint()) if event.button() == Qt.MouseButton.LeftButton else None
        if hit:
            self.setCurrentIndex(self.indexAt(event.position().toPoint()))
            self.play_clicked.emit(hit)
            event.accept()
            return
        super().mousePressEvent(event)

    def is_dragged(self, painter: QPainter, row: int) -> bool:
        """Draw this tile faint: it's being dragged (but not in the picture under the mouse)."""
        return row == self.dragged_row and painter.device() is self.viewport()

    # ---- dragging tiles --------------------------------------------------------------------------------
    def _kind(self, row: int) -> str:
        item = self.item(row)
        return (item.data(ENTRY_ROLE) or ("", ""))[0] if item else ""

    def _one_column(self) -> bool:
        return self.viewport().width() < 2 * self.gridSize().width()

    def _place(self, pos) -> tuple[str, int] | None:
        """Where a tile dropped at pos goes: into a folder (its middle), or before a row (the side of a tile that's
        nearer; in a single column, above or below). None: it would stay where it is."""
        source = self.dragged_row
        if source < 0 or not self.count():
            return None
        row = self.indexAt(pos).row()
        if row < 0:  # past a row's last tile, or under everything
            rects = [(n, self.visualItemRect(self.item(n))) for n in range(self.count())]
            line = [n for n, r in rects if r.top() <= pos.y() <= r.bottom()]
            before = line[-1] + 1 if line else self.count() if pos.y() > rects[-1][1].bottom() else 0
        else:
            r = self.visualItemRect(self.item(row))
            part = (pos.y() - r.top()) / max(r.height(), 1) if self._one_column() else (pos.x() - r.left()) / max(r.width(), 1)
            if self._kind(row) == "folder" and self._kind(source) == "instance" and \
                    (0.25 <= part <= 0.75 or not self.can_arrange):
                return "into", row
            before = row + (part > 0.5)
        if not self.can_arrange or before in (source, source + 1):
            return None
        return "before", before

    def startDrag(self, actions) -> None:  # noqa: N802
        """Qt's own version keeps Python's other threads waiting until the mouse is let go, which would pause a
        download; QDrag.exec() doesn't."""
        row = self.currentRow()
        if row < 0:
            return
        rect = self.visualItemRect(self.item(row))
        drag = QDrag(self)
        drag.setMimeData(self.mimeData([self.item(row)]))
        solid = self.viewport().grab(rect)
        seen = QPixmap(solid.size())  # see-through, so it doesn't hide the green bar under it
        seen.setDevicePixelRatio(solid.devicePixelRatio())
        seen.fill(Qt.GlobalColor.transparent)
        p = QPainter(seen)
        p.setOpacity(0.6)
        p.drawPixmap(0, 0, solid)
        p.end()
        drag.setPixmap(seen)
        drag.setHotSpot(self.viewport().mapFromGlobal(QCursor.pos()) - rect.topLeft())
        self.dragged_row = row  # after the picture, which shouldn't be faint
        self.viewport().update()
        try:
            drag.exec(Qt.DropAction.CopyAction)
        finally:
            self._stop_dragging()

    def _stop_dragging(self) -> None:
        self.dragged_row = -1
        self._show_drop(None)
        self._scroller.stop()

    def _show_drop(self, drop: tuple[str, int] | None) -> None:
        if drop != self._drop:
            self._drop = drop
        self.viewport().update()

    def _scroll_while_dragging(self) -> None:
        edge, h = 32, self.viewport().height()
        step = -10 if self._drag_y < edge else 10 if self._drag_y > h - edge else 0
        if step:
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() + step)

    def dragEnterEvent(self, event) -> None:
        if event.source() is self:
            event.acceptProposedAction()
            self._scroller.start()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if event.source() is not self:
            event.ignore()
            return
        pos = event.position().toPoint()
        self._drag_y = pos.y()
        self._show_drop(self._place(pos))
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()  # everywhere, so the "not here" cursor doesn't flicker between two tiles

    def dragLeaveEvent(self, event) -> None:
        self._show_drop(None)
        self._scroller.stop()
        event.accept()

    def dropEvent(self, event) -> None:
        if event.source() is not self:
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        source, drop = self.dragged_row, self._place(event.position().toPoint())
        entries = [self.item(n).data(ENTRY_ROLE) for n in range(self.count())]
        self._stop_dragging()
        if drop is None:
            return
        what, row = drop  # after this event: whoever listens rebuilds the list, and Qt is still using it here
        if what == "into":
            QTimer.singleShot(0, lambda: self.dropped_on_folder.emit(entries[source][1], entries[row][1]))
        else:
            QTimer.singleShot(0, lambda: self.moved.emit(source, row))

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if self._drop is None:
            return
        what, row = self._drop
        p = QPainter(self.viewport())
        if what == "into":
            r = self.visualItemRect(self.item(row)).adjusted(2, 2, -2, -2)
            for n in range(3):
                p.setPen(QColor(theme.color("accent")))
                p.drawRect(r.adjusted(n, n, -n - 1, -n - 1))
            p.end()
            return
        # a green bar in the gap where it goes: before `row`, or after the tile before it when that ends a line
        after = row >= self.count() or (row > 0 and not self._one_column() and
                                        self.visualItemRect(self.item(row)).top() > self.visualItemRect(self.item(row - 1)).top()
                                        and self._drag_y < self.visualItemRect(self.item(row)).top())
        r = self.visualItemRect(self.item(row - 1 if after else row))
        if self._one_column():
            y = min(max(r.bottom() if after else r.top(), 3), self.viewport().height() - 4)
            bar = QRect(r.left() + 8, y - 2, r.width() - 16, 5)
        else:
            x = min(max(r.right() if after else r.left(), 3), self.viewport().width() - 4)
            bar = QRect(x - 2, r.top() + 6, 5, r.height() - 12)
        p.fillRect(bar.adjusted(-1, -1, 1, 1), QColor("#000000"))
        p.fillRect(bar, QColor("#5cb85c"))
        p.end()
