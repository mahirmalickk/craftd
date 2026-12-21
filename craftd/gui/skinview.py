"""A Minecraft player model drawn from a skin: spin it by dragging, thumbnails for the skin library.

Each face of each body part is its patch of the 64x64 skin, drawn onto the screen with an affine transform
(orthographic view), nearest-neighbour so the pixels stay sharp. Faces are sorted back to front and faces
turned away are skipped. No OpenGL needed. The same geometry tells the skin editor which skin pixel is
under the mouse, so you can paint on the model.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QSizePolicy, QWidget

PARTS = ("head", "body", "right_arm", "left_arm", "right_leg", "left_leg")
PART_LABELS = {"head": "Head", "body": "Body", "right_arm": "Right arm", "left_arm": "Left arm",
               "right_leg": "Right leg", "left_leg": "Left leg"}


@dataclass
class Box:
    part: str
    layer: str  # "base" or "outer"
    u: int  # where its faces start in the skin
    v: int
    w: int  # size in pixels: width (x), height (y), depth (z)
    h: int
    d: int
    x: float  # the corner with the smallest x, y, z, in model space (y up, the player faces +z)
    y: float
    z: float
    grow: float = 0.0  # outer layers sit a little outside the body


def boxes(slim: bool) -> list[Box]:
    """The player model, Minecraft's layout. 'right' is the player's right (on the left as you face them)."""
    aw = 3 if slim else 4
    base = [
        Box("head", "base", 0, 0, 8, 8, 8, -4, 24, -4),
        Box("body", "base", 16, 16, 8, 12, 4, -4, 12, -2),
        Box("right_arm", "base", 40, 16, aw, 12, 4, -4 - aw, 12, -2),
        Box("left_arm", "base", 32, 48, aw, 12, 4, 4, 12, -2),
        Box("right_leg", "base", 0, 16, 4, 12, 4, -4, 0, -2),
        Box("left_leg", "base", 16, 48, 4, 12, 4, 0, 0, -2),
    ]
    outer_uv = {"head": (32, 0, 0.5), "body": (16, 32, 0.25), "right_arm": (40, 32, 0.25),
                "left_arm": (48, 48, 0.25), "right_leg": (0, 32, 0.25), "left_leg": (0, 48, 0.25)}
    outer = [Box(b.part, "outer", outer_uv[b.part][0], outer_uv[b.part][1], b.w, b.h, b.d, b.x, b.y, b.z,
                 outer_uv[b.part][2]) for b in base]
    return base + outer


@dataclass
class Face:
    box: Box
    name: str  # top, bottom, right, front, left, back
    rect: tuple[int, int, int, int]  # its patch of the skin: x, y, w, h
    origin: tuple[float, float, float]  # 3D position of the patch's top-left corner
    du: tuple[float, float, float]  # 3D step for one pixel to the right in the patch
    dv: tuple[float, float, float]  # … and one pixel down
    normal: tuple[float, float, float]


def faces(box: Box) -> list[Face]:
    u, v, w, h, d = box.u, box.v, box.w, box.h, box.d
    g = box.grow
    x0, x1 = box.x - g, box.x + w + g
    y0, y1 = box.y - g, box.y + h + g
    z0, z1 = box.z - g, box.z + d + g
    sx, sy, sz = (x1 - x0) / w, (y1 - y0) / h, (z1 - z0) / d  # one skin pixel in model units (outer: a bit more)
    return [
        # the strip around the sides: right | front | left | back, each read left to right, top to bottom
        Face(box, "right", (u, v + d, d, h), (x0, y1, z0), (0, 0, sz), (0, -sy, 0), (-1, 0, 0)),
        Face(box, "front", (u + d, v + d, w, h), (x0, y1, z1), (sx, 0, 0), (0, -sy, 0), (0, 0, 1)),
        Face(box, "left", (u + d + w, v + d, d, h), (x1, y1, z1), (0, 0, -sz), (0, -sy, 0), (1, 0, 0)),
        Face(box, "back", (u + d + w + d, v + d, w, h), (x1, y1, z0), (-sx, 0, 0), (0, -sy, 0), (0, 0, -1)),
        Face(box, "top", (u + d, v, w, d), (x0, y1, z0), (sx, 0, 0), (0, 0, sz), (0, 1, 0)),
        Face(box, "bottom", (u + d + w, v, w, d), (x0, y0, z1), (sx, 0, 0), (0, 0, -sz), (0, -1, 0)),
    ]


def cape_faces() -> list[Face]:
    """A cape (64x32 texture, 10x16x1 box) hanging from the shoulders behind the body, its bottom swung back a little.

    Minecraft turns the cape box half a turn, so its "front" patch (the picture) faces away from the player
    and reads left to right when you look at their back."""
    box = Box("cape", "cape", 0, 0, 10, 16, 1, -5, 8, 2)  # built in front, then turned round to the back
    out = faces(box)
    tilt = math.radians(10)
    pivot_y, pivot_z = 24.0, -3.0  # its outer top edge, so no corner rises above the shoulders

    def place(p, point=True):
        x, y, z = p
        x, z = -x, -z  # half a turn round the vertical axis: now behind the player
        if not point:
            return (x, y * math.cos(tilt) - z * math.sin(tilt), y * math.sin(tilt) + z * math.cos(tilt))
        dy, dz = y - pivot_y, z - pivot_z
        # lower points move further back (more negative z)
        return (x, pivot_y + dy * math.cos(tilt) - dz * math.sin(tilt),
                pivot_z + dy * math.sin(tilt) + dz * math.cos(tilt))

    for f in out:
        f.origin = place(f.origin)
        f.du, f.dv, f.normal = place(f.du, False), place(f.dv, False), place(f.normal, False)
    return out


class Camera:
    def __init__(self, yaw: float = -30, pitch: float = 12):
        self.yaw, self.pitch = yaw, pitch

    def rotate(self, p) -> tuple[float, float, float]:
        x, y, z = p
        a, b = math.radians(self.yaw), math.radians(self.pitch)
        x1 = x * math.cos(a) + z * math.sin(a)
        z1 = -x * math.sin(a) + z * math.cos(a)
        y2 = y * math.cos(b) - z1 * math.sin(b)
        z2 = y * math.sin(b) + z1 * math.cos(b)
        return x1, y2, z2


@dataclass
class Placed:
    """A face as it lands on screen: patch pixel (i, j) → screen via `screen`; depth grows towards you."""
    face: Face
    image: QImage
    screen: QTransform
    o: tuple[float, float, float]  # the patch's corner, direction steps per pixel, in camera space
    u: tuple[float, float, float]
    v: tuple[float, float, float]
    faded: bool
    back: bool = False  # turned away from you: only its wireframe is drawn (see-through, like Skindex)

    def depth(self, i: float, j: float) -> float:
        return self.o[2] + self.u[2] * i + self.v[2] * j


def place(skin: QImage, rect: QRectF, camera: Camera, slim: bool = False, layers=("base", "outer"),
          hidden: frozenset = frozenset(), cape: QImage | None = None, zoom: float = 1.0,
          pan: tuple[float, float] = (0.0, 0.0), faded=(), backs: bool = False) -> list[Placed]:
    """Every face facing you, back to front, with where it lands in rect. backs: the faces turned away too
    (marked .back), for a see-through wireframe."""
    model_h, model_w = 34.0, 20.0  # the player with some room for the hat and arms
    scale = min(rect.width() / model_w, rect.height() / model_h) * zoom
    cx, cy = rect.center().x() + pan[0], rect.center().y() + pan[1]
    mid_y = 16.0  # model height the view centres on

    todo = []
    for box in boxes(slim):
        if box.layer not in layers or box.part in hidden:
            continue
        for f in faces(box):
            todo.append((f, skin))
    if cape is not None and not cape.isNull() and "body" not in hidden:
        for f in cape_faces():
            todo.append((f, cape))

    drawn = []
    for f, img in todo:
        n = camera.rotate(f.normal)
        back = n[2] <= 1e-6  # turned away from us
        if back and (not backs or f.box.layer == "cape"):
            continue
        x, y, w, h = f.rect
        o, u, v = camera.rotate(f.origin), camera.rotate(f.du), camera.rotate(f.dv)
        centre = o[2] + (u[2] * w + v[2] * h) / 2
        layer_rank = 1 if f.box.layer == "outer" else 0
        t = QTransform(u[0] * scale, -u[1] * scale, v[0] * scale, -v[1] * scale,
                       cx + o[0] * scale, cy - (o[1] - mid_y) * scale)
        drawn.append((centre, layer_rank, Placed(f, img, t, o, u, v, f.box.layer in faded, back)))
    drawn.sort(key=lambda d: (d[0], d[1]))
    return [d[2] for d in drawn]


def draw(painter: QPainter, placed: list[Placed], grid: bool = False, line: QColor | None = None) -> None:
    """Draw the faces back to front. With `line` (the skin editor), every face gets a wireframe, the faces
    turned away from you too, so a see-through skin still shows the whole body (the way Skindex draws it):
    a line between every skin pixel with `grid`, else just each face's edges."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    pens = {}
    if line is not None:
        for key, alpha in (("fine", 70), ("edge", 150), ("fine_back", 35), ("edge_back", 80)):
            c = QColor(line)
            c.setAlpha(alpha)
            pens[key] = QPen(c, 0)  # width 0: always 1 screen pixel, however far you zoom
    for pl in placed:
        x, y, w, h = pl.face.rect
        painter.setOpacity(0.3 if pl.faded else 1.0)
        painter.setTransform(pl.screen)
        if not pl.back:
            # a hair larger, so neighbouring faces meet without hairline gaps
            painter.drawImage(QRectF(-0.02, -0.02, w + 0.04, h + 0.04), pl.image.copy(x, y, w, h), QRectF(0, 0, w, h))
        if not pens or pl.face.box.layer == "cape":
            continue
        suffix = "_back" if pl.back else ""
        if grid:
            painter.setPen(pens["fine" + suffix])
            for i in range(1, w):
                painter.drawLine(QPointF(i, 0), QPointF(i, h))
            for j in range(1, h):
                painter.drawLine(QPointF(0, j), QPointF(w, j))
        painter.setPen(pens["edge" + suffix])
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(0, 0, w, h))
    painter.restore()


def render(painter: QPainter, skin: QImage, rect: QRectF, camera: Camera, slim: bool = False,
           layers=("base", "outer"), hidden: frozenset = frozenset(), cape: QImage | None = None) -> None:
    """Draw the player into rect, as large as fits."""
    if skin is None or skin.isNull():
        return
    draw(painter, place(skin, rect, camera, slim, layers, hidden, cape))


def hit(placed: list[Placed], point: QPointF) -> tuple[Placed, int, int] | None:
    """The nearest face under a screen point (faded ones are see-through), and which of its pixels."""
    best = None
    for pl in placed:
        if pl.faded or pl.back or pl.face.box.layer == "cape":
            continue
        inverse, ok = pl.screen.inverted()
        if not ok:
            continue
        q = inverse.map(point)
        _x, _y, w, h = pl.face.rect
        if 0 <= q.x() < w and 0 <= q.y() < h:
            d = pl.depth(q.x(), q.y())
            # the outer layer sits on top of its own body face, so it wins a tie
            key = (round(d, 3), pl.face.box.layer == "outer")
            if best is None or key > best[0]:
                best = (key, pl, int(q.x()), int(q.y()))
    return (best[1], best[2], best[3]) if best else None


def texel_at(placed: list[Placed], point: QPointF) -> tuple[Face, tuple[int, int]] | None:
    """Which skin pixel is under a screen point: (its face, (x, y) in the 64x64 skin)."""
    found = hit(placed, point)
    if found is None:
        return None
    pl, i, j = found
    x, y, _w, _h = pl.face.rect
    return pl.face, (x + i, y + j)


def thumbnail(skin: QImage, size: QSize, slim: bool = False, yaw: float = -25, pitch: float = 10) -> QPixmap:
    pm = QPixmap(size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    render(p, skin, QRectF(0, 0, size.width(), size.height()), Camera(yaw, pitch), slim)
    p.end()
    return pm


class SkinView(QWidget):
    """The player, turned by dragging. Double-click faces you again.

    In the skin editor (editing=True) the left button paints instead: right-drag turns, the wheel zooms
    towards the mouse, middle-drag moves the model. It reports skin pixels; the editor does the painting."""

    turned = Signal()
    pressed = Signal(object, bool, bool)  # skin pixel or None, right button, shift held
    dragged = Signal(object)  # skin pixel under the mouse while the left button is held
    released = Signal()
    hovered = Signal(object)  # skin pixel under the mouse, or None

    def __init__(self, parent=None, editing: bool = False):
        super().__init__(parent)
        self.skin: QImage | None = None
        self.cape: QImage | None = None
        self.slim = False
        self.layers = ("base", "outer")
        self.hidden: frozenset = frozenset()
        self.faded: tuple = ()  # layers drawn see-through (and clicked through)
        self.camera = Camera()
        self.zoom = 1.0
        self.pan = QPointF(0, 0)
        self.editing = editing
        self.marks: list[tuple[int, int]] = []  # skin pixels to outline (the editor's hover and its mirror)
        self.grid = editing  # lines between skin pixels (else just each face's edges)
        self.line_color: QColor | None = QColor(128, 128, 128) if editing else None  # wireframe; None: none
        self.mark_color = QColor("#ffffff")  # with a dark edge, so it shows on any skin color
        self._placed: list[Placed] = []
        self._drag: QPointF | None = None  # turning (left outside the editor, right inside it)
        self._move: QPointF | None = None  # middle-drag: moving
        self._paint: QPointF | None = None  # left held in the editor
        self._last_texel = None
        self._right_turned = False
        self._hover = None
        self.setMinimumSize(160, 240)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        if editing:
            self.setMouseTracking(True)
            self.setCursor(Qt.CursorShape.CrossCursor)
            self.setToolTip("Click to paint. Right-drag to turn, scroll to zoom, middle-drag to move.")
        else:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.setToolTip("Drag to turn. Double-click to face front.")

    def set_skin(self, skin: QImage | None, slim: bool | None = None, cape: QImage | None = None) -> None:
        self.skin = skin
        if slim is not None:
            self.slim = slim
        self.cape = cape
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(220, 320)

    def reset_view(self) -> None:
        self.camera = Camera(0, 0) if not self.editing else Camera()
        self.zoom, self.pan = 1.0, QPointF(0, 0)
        self.update()
        self.turned.emit()

    # ---- drawing -----------------------------------------------------------------------------------------
    def area(self) -> QRectF:
        return QRectF(self.rect()).adjusted(8, 8, -8, -8)

    def placed(self) -> list[Placed]:
        if self.skin is None or self.skin.isNull():
            return []
        return place(self.skin, self.area(), self.camera, self.slim, self.layers, self.hidden, self.cape,
                     self.zoom, (self.pan.x(), self.pan.y()), self.faded, backs=self.line_color is not None)

    def texel_at(self, point: QPointF, placed: list[Placed] | None = None):
        """The skin pixel under a point, as the model is now (not as it was last drawn)."""
        found = texel_at(self.placed() if placed is None else placed, point)
        return found[1] if found else None

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if self.skin is None or self.skin.isNull():
            p.setPen(QColor(128, 128, 128))
            p.drawText(self.area(), Qt.AlignmentFlag.AlignCenter, "No skin")
            p.end()
            return
        p.setClipRect(self.rect())
        self._placed = self.placed()
        draw(p, self._placed, self.grid, self.line_color)
        self._draw_marks(p)
        p.end()

    def _draw_marks(self, p: QPainter) -> None:
        """Outline each marked skin pixel where it shows on the model."""
        for tx, ty in self.marks:
            for pl in self._placed:
                x, y, w, h = pl.face.rect
                if pl.faded or pl.back or not (x <= tx < x + w and y <= ty < y + h):
                    continue
                i, j = tx - x, ty - y
                centre = pl.screen.map(QPointF(i + 0.5, j + 0.5))
                found = hit(self._placed, centre)
                if found is None or found[0] is not pl:
                    continue  # hidden behind something
                corners = [pl.screen.map(QPointF(i + a, j + b)) for a, b in ((0, 0), (1, 0), (1, 1), (0, 1))]
                p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(0, 0, 0, 160), 3))
                p.drawPolygon(corners)
                p.setPen(QPen(self.mark_color, 1.5))
                p.drawPolygon(corners)

    # ---- mouse -------------------------------------------------------------------------------------------
    def _turn(self, delta: QPointF) -> None:
        self.camera.yaw = (self.camera.yaw + delta.x() * 0.8) % 360  # the side facing you follows the mouse
        self.camera.pitch = max(-80.0, min(80.0, self.camera.pitch + delta.y() * 0.6))
        self.update()
        self.turned.emit()

    def mousePressEvent(self, event) -> None:
        pos, button = event.position(), event.button()
        if not self.editing:
            if button == Qt.MouseButton.LeftButton:
                self._drag = pos
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if button == Qt.MouseButton.RightButton:
            self._drag, self._right_turned = pos, False
        elif button == Qt.MouseButton.MiddleButton:
            self._move = pos
            self.setCursor(Qt.CursorShape.SizeAllCursor)
        elif button == Qt.MouseButton.LeftButton:
            self._paint = pos
            self._last_texel = self.texel_at(pos)
            shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            self.pressed.emit(self._last_texel, False, shift)

    def mouseDoubleClickEvent(self, event) -> None:
        if self.editing:
            self.mousePressEvent(event)  # a quick second click still paints
        else:
            self.reset_view()

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        if self._drag is not None:
            delta = pos - self._drag
            if self.editing and not self._right_turned and abs(delta.x()) + abs(delta.y()) < 4:
                return  # not a drag yet: maybe a right-click
            self._right_turned = True
            self._drag = pos
            self._turn(delta)
            return
        if self._move is not None:
            self.pan += pos - self._move
            self._move = pos
            self.update()
            return
        if not self.editing:
            return
        if self._paint is not None:
            # sample along the way, so a fast stroke doesn't skip pixels
            placed = self.placed()
            start, steps = self._paint, max(1, int(max(abs(pos.x() - self._paint.x()),
                                                       abs(pos.y() - self._paint.y())) / 1.5))
            for n in range(1, steps + 1):
                t = self.texel_at(start + (pos - start) * (n / steps), placed)
                if t is not None and t != self._last_texel:
                    self._last_texel = t
                    self.dragged.emit(t)
            self._paint = pos
        t = self.texel_at(pos)
        if t != self._hover:
            self._hover = t
            self.hovered.emit(t)

    def mouseReleaseEvent(self, event) -> None:
        button = event.button()
        if not self.editing:
            self._drag = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            return
        if button == Qt.MouseButton.RightButton and self._drag is not None:
            if not self._right_turned:  # a right-click, not a drag: pick (or lighten with Shade)
                t = self.texel_at(event.position())
                if t is not None:
                    self.pressed.emit(t, True, False)
                    self.released.emit()
            self._drag = None
        elif button == Qt.MouseButton.MiddleButton:
            self._move = None
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif button == Qt.MouseButton.LeftButton and self._paint is not None:
            self._paint = None
            self.released.emit()

    def leaveEvent(self, _event) -> None:
        if self.editing and self._hover is not None:
            self._hover = None
            self.hovered.emit(None)

    def wheelEvent(self, event) -> None:
        if not self.editing:
            return
        steps = event.angleDelta().y() / 120
        new = max(1.0, min(4.0, self.zoom * (1.2 ** steps)))
        if new == self.zoom:
            return
        # keep the point under the mouse where it is
        c = self.area().center() + self.pan
        pos = event.position()
        self.pan = pos - (pos - c) * (new / self.zoom) - self.area().center()
        self.zoom = new
        self.update()
