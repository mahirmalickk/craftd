"""The movable sidebar: a smooth stone grip next to the logo. Click, hold and drag it to the other side.

While dragging, the side it would land on lights up green; let go there and the sidebar moves.
Esc or letting go anywhere else leaves it where it was. The side is saved (Settings → Appearance too).
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QWidget

from . import theme

# A 16×16 smooth stone block with a 2×3 grip of dots pressed into it
STONE_FACE, STONE_EDGE, STONE_LIGHT, STONE_SPECK, STONE_DOT = "#a0a0a0", "#7f7f7f", "#b4b4b4", "#9a9a9a", "#6c6c6c"
_SPECKS = [(3, 4), (9, 2), (12, 9), (5, 11), (10, 13), (2, 8), (13, 5)]


def smooth_stone_image() -> QImage:
    img = QImage(16, 16, QImage.Format.Format_ARGB32)
    for x in range(16):
        for y in range(16):
            if x in (0, 15) or y in (0, 15):
                c = STONE_EDGE
            elif (y == 1 and 1 <= x <= 14) or (x == 1 and 1 <= y <= 14):
                c = STONE_LIGHT
            else:
                c = STONE_FACE
            img.setPixelColor(x, y, QColor(c))
    for x, y in _SPECKS:
        img.setPixelColor(x, y, QColor(STONE_SPECK))
    for cx in (5, 9):
        for cy in (4, 7, 10):
            for dx in (0, 1):
                for dy in (0, 1):
                    img.setPixelColor(cx + dx, cy + dy, QColor(STONE_DOT))
    return img


def smooth_stone(size: int) -> QPixmap:
    return QPixmap.fromImage(smooth_stone_image()).scaled(
        size, size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)


class DropZone(QWidget):
    """Drawn over the window while dragging: the side the sidebar can move to, and the stone under the cursor."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.zone = QRect()
        self.hot = False
        self.cursor = QPoint()
        self.ghost = smooth_stone(32)
        self.hide()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        accent = QColor(theme.color("accent"))
        fill = QColor(accent)
        fill.setAlpha(60 if self.hot else 22)
        p.fillRect(self.zone, fill)
        pen = QPen(accent)
        pen.setWidth(3)
        pen.setStyle(Qt.PenStyle.SolidLine if self.hot else Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.drawRect(self.zone.adjusted(2, 2, -3, -3))
        f = QFont(self.font())
        f.setPixelSize(theme.px("base"))
        p.setFont(f)
        p.setPen(QColor(theme.color("available")))
        p.drawText(self.zone, Qt.AlignmentFlag.AlignCenter,
                   "Let go to move\nthe sidebar here" if self.hot else "Drag here to move\nthe sidebar")
        p.setOpacity(0.9)
        p.drawPixmap(self.cursor - QPoint(16, 16), self.ghost)
        p.end()


class SidebarGrip(QLabel):
    """The smooth stone handle. Emits moved("left"/"right") when dropped on the other side."""

    moved = Signal(str)
    THRESHOLD = 6  # pixels before a press counts as a drag

    def __init__(self, window, size: int = 24):
        super().__init__()
        self.window_ = window
        self.setObjectName("SidebarGrip")
        self.set_size(size)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("Drag to move the sidebar to the other side")
        self.setAccessibleName("Move sidebar")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._press: QPoint | None = None
        self.dragging = False
        self.overlay: DropZone | None = None

    def set_size(self, size: int) -> None:
        self.setPixmap(smooth_stone(size))
        self.setFixedSize(size + 4, size + 4)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    # where the sidebar would go
    def _target_side(self) -> str:
        return "right" if self.window_.sidebar_side == "left" else "left"

    def _zone(self) -> QRect:
        central = self.window_.centralWidget()
        geo = central.geometry()
        width = max(self.window_.sidebar.width(), 220)
        if self._target_side() == "right":
            return QRect(geo.right() - width + 1, geo.top(), width, geo.height())
        return QRect(geo.left(), geo.top(), width, geo.height())

    def _over_target(self, pos_in_window: QPoint) -> bool:
        mid = self.window_.centralWidget().geometry().center().x()
        return pos_in_window.x() > mid if self._target_side() == "right" else pos_in_window.x() < mid

    # mouse
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.position().toPoint()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._press is None:
            return super().mouseMoveEvent(event)
        pos = event.position().toPoint()
        if not self.dragging and (pos - self._press).manhattanLength() >= self.THRESHOLD:
            self._start()
        if self.dragging:
            self._track(self.mapTo(self.window_, pos))
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if self._press is None:
            return super().mouseReleaseEvent(event)
        drop = self.dragging and self._over_target(self.mapTo(self.window_, event.position().toPoint()))
        self._finish()
        if drop:
            self.moved.emit(self._target_side())
        event.accept()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape and self.dragging:
            self._finish()
            return
        super().keyPressEvent(event)

    def _start(self) -> None:
        self.dragging = True
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.grabKeyboard()  # so Esc cancels
        if self.overlay is None:
            self.overlay = DropZone(self.window_)
        self.overlay.setGeometry(self.window_.rect())
        self.overlay.zone = self._zone()
        self.overlay.raise_()
        self.overlay.show()

    def _track(self, pos: QPoint) -> None:
        if self.overlay:
            self.overlay.cursor = pos
            self.overlay.hot = self._over_target(pos)
            self.overlay.update()

    def _finish(self) -> None:
        if self.dragging:
            self.releaseKeyboard()
        self._press = None
        self.dragging = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if self.overlay:
            self.overlay.hide()
