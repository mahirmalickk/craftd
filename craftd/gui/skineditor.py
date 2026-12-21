"""The skin editor: paint on the flat 64x64 skin with a live 3D preview next to it.

Tools: pencil, eraser, fill, color picker and shade (darker; right-click for lighter). Right-click with the
other tools picks the color under the mouse. You paint one layer at a time (the body, or the outer layer:
hat, jacket, sleeves, trousers), and Mirror paints the matching pixel on the other side too (left arm ↔ right
arm, either half of the face). Fill stays inside one face of one body part. Undo/redo keep the last 100 steps.

Painting straight onto the 3D model comes in 1.5.1.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QRadioButton, QSizePolicy, QToolButton, QVBoxLayout,
    QWidget,
)

from .. import skins as skinlib
from ..core import Craftd
from . import theme
from .skinview import PART_LABELS, PARTS, Box, SkinView, boxes, faces

TOOLS = (("pencil", "Pencil", "B"), ("eraser", "Eraser", "E"), ("fill", "Fill", "G"), ("picker", "Pick", "I"),
         ("shade", "Shade", "S"))
PALETTE = ["#000000", "#3f3f3f", "#7f7f7f", "#bfbfbf", "#ffffff", "#5a3a22", "#8a5a3c", "#c69c7a", "#f0c8a0",
           "#b02e26", "#f9801d", "#fed83d", "#80c71f", "#5e7c16", "#169c9c", "#3ab3da", "#3c44aa", "#8932b8",
           "#c74ebd", "#f38baa"]
UNDO_LIMIT = 100


@dataclass(frozen=True)
class Spot:
    """Where a skin pixel is on the body."""
    box: Box
    face: str
    i: int  # column and row inside the face's patch
    j: int


def spot_map(slim: bool) -> dict[tuple[int, int], Spot]:
    """Every paintable skin pixel → its body part, face and place in that face."""
    out = {}
    for box in boxes(slim):
        for f in faces(box):
            x, y, w, h = f.rect
            for i in range(w):
                for j in range(h):
                    out[(x + i, y + j)] = Spot(box, f.name, i, j)
    return out


MIRROR_PART = {"right_arm": "left_arm", "left_arm": "right_arm", "right_leg": "left_leg", "left_leg": "right_leg"}
MIRROR_FACE = {"right": "left", "left": "right"}


def mirrored(spot: Spot, slim: bool) -> tuple[int, int] | None:
    """The matching pixel on the other side of the body (same layer)."""
    part = MIRROR_PART.get(spot.box.part, spot.box.part)
    box = next(b for b in boxes(slim) if b.part == part and b.layer == spot.box.layer)
    name = MIRROR_FACE.get(spot.face, spot.face)
    f = next(f for f in faces(box) if f.name == name)
    x, y, w, h = f.rect
    i = w - 1 - spot.i
    if not (0 <= i < w and 0 <= spot.j < h):
        return None
    return x + i, y + spot.j


def shaded(c: QColor, lighter: bool) -> QColor:
    h, s, l, a = c.getHslF()
    l = min(1.0, l + 0.08) if lighter else max(0.0, l - 0.08)
    out = QColor.fromHslF(max(h, 0.0), s, l, a)
    return out


# ---------------------------------------------------------------------------------------------------------
class SkinCanvas(QWidget):
    """The flat skin, zoomed in, with each body part's faces outlined. Paint with the mouse."""

    def __init__(self, editor: "SkinEditor"):
        super().__init__(editor)
        self.editor = editor
        self.setMouseTracking(True)
        self.setMinimumSize(64 * 4 + 2, 64 * 4 + 2)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.hover: tuple[int, int] | None = None
        self._pressed = False

    def sizeHint(self) -> QSize:
        return QSize(64 * 9, 64 * 9)

    # ---- geometry ----------------------------------------------------------------------------------
    def zoom(self) -> int:
        return max(1, min(self.width(), self.height()) // 64)

    def origin(self) -> QPoint:
        z = self.zoom()
        return QPoint((self.width() - 64 * z) // 2, (self.height() - 64 * z) // 2)

    def texel(self, pos) -> tuple[int, int] | None:
        z, o = self.zoom(), self.origin()
        x, y = int((pos.x() - o.x()) // z), int((pos.y() - o.y()) // z)
        return (x, y) if 0 <= x < 64 and 0 <= y < 64 else None

    # ---- drawing -----------------------------------------------------------------------------------
    def paintEvent(self, _event) -> None:
        ed = self.editor
        z, o = self.zoom(), self.origin()
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.color("bg")))
        area = QRect(o.x(), o.y(), 64 * z, 64 * z)
        empty = QColor(theme.color("text"))  # not part of the body: plainly not paintable, in either theme
        empty.setAlpha(28)
        p.fillRect(area, QColor(theme.color("bg")))
        p.fillRect(area, empty)
        light, dark = QColor("#cfcfcf"), QColor("#a8a8a8")
        for (x, y), spot in ed.spots.items():  # checkerboard where a body pixel is see-through
            cell = QRect(o.x() + x * z, o.y() + y * z, z, z)
            p.fillRect(cell, light if (x + y) % 2 == 0 else dark)
        p.drawImage(area, ed.image)
        dim = QColor(theme.color("bg"))
        dim.setAlpha(170)
        for (x, y), spot in ed.spots.items():  # the other layer, faded
            if spot.box.layer != ed.layer:
                p.fillRect(QRect(o.x() + x * z, o.y() + y * z, z, z), dim)
        if ed.grid.isChecked() and z >= 4:  # inside the body's faces only
            p.setPen(QPen(QColor(0, 0, 0, 40), 1))
            for box in boxes(ed.slim):
                for f in faces(box):
                    x, y, w, h = f.rect
                    for i in range(1, w):
                        p.drawLine(o.x() + (x + i) * z, o.y() + y * z, o.x() + (x + i) * z, o.y() + (y + h) * z - 1)
                    for j in range(1, h):
                        p.drawLine(o.x() + x * z, o.y() + (y + j) * z, o.x() + (x + w) * z - 1, o.y() + (y + j) * z)
        outline = QColor(theme.color("faint"))
        for box in boxes(ed.slim):
            if box.layer != ed.layer:
                continue
            for f in faces(box):
                x, y, w, h = f.rect
                p.setPen(QPen(outline, 1))
                p.drawRect(o.x() + x * z, o.y() + y * z, w * z - 1, h * z - 1)
        if self.hover and self.hover in ed.spots:
            marks = [self.hover]
            if ed.mirror.isChecked():
                m = mirrored(ed.spots[self.hover], ed.slim)
                if m:
                    marks.append(m)
            p.setPen(QPen(QColor(theme.color("accent")), 2))
            for x, y in marks:
                p.drawRect(o.x() + x * z, o.y() + y * z, z - 1, z - 1)
        p.end()

    # ---- painting (the editor does it, the same way for the flat skin and the model) ----------------
    def mousePressEvent(self, event) -> None:
        t = self.texel(event.position())
        if t is None:
            return
        self._pressed = True
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self.editor.press(t, event.button() == Qt.MouseButton.RightButton, shift)

    def mouseMoveEvent(self, event) -> None:
        t = self.texel(event.position())
        if t != self.hover:
            self.editor.hover_at(t)
        if t and self._pressed:
            self.editor.drag(t, connect=True)

    def mouseReleaseEvent(self, _event) -> None:
        if self._pressed:
            self.editor.release()
        self._pressed = False

    def leaveEvent(self, _event) -> None:
        self.editor.hover_at(None)


def line(a, b):
    """The pixels from a to b (Bresenham), so fast strokes don't leave gaps."""
    (x0, y0), (x1, y1) = a, b
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err = dx + dy
    while True:
        yield x0, y0
        if (x0, y0) == (x1, y1):
            return
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


class Swatch(QToolButton):
    def __init__(self, color: QColor, size: int = 22, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.set_color(color)

    def set_color(self, color: QColor) -> None:
        self.color = QColor(color)
        border = theme.color("border")
        self.setStyleSheet(f"QToolButton {{ background: {self.color.name(QColor.NameFormat.HexArgb)}; "
                           f"border: 1px solid {border}; border-radius: 4px; }}")
        self.setToolTip(self.color.name())


# ---------------------------------------------------------------------------------------------------------
class SkinEditor(QDialog):
    """Edit a library skin (or a new one). Save to Library, Export PNG, or Save & Use (upload)."""

    def __init__(self, app: Craftd, parent=None, skin: skinlib.Skin | None = None, image: QImage | None = None,
                 variant: str = "classic", name: str = "New skin"):
        super().__init__(parent)
        self.app = app
        self.skin = skin
        self.saved: skinlib.Skin | None = None
        self.used = False
        if skin is not None:
            self.image = app.skins.image(skin)
            variant, name = skin.variant, skin.name
        else:
            self.image = (image or skinlib.blank_image()).convertToFormat(QImage.Format.Format_ARGB32)
        self.slim = variant == "slim"
        self.spots = spot_map(self.slim)
        self.layer = "base"
        self.tool = "pencil"
        self.color = QColor("#8a5a3c")
        self.recent: list[QColor] = []
        self.undo_stack: list[QImage] = []
        self.redo_stack: list[QImage] = []
        self._before: QImage | None = None
        self._stroke: dict | None = None  # the stroke in progress: shade lighter?, last pixel, pixels shaded
        self.dirty = skin is None
        self.setWindowTitle(f"Skin Editor · {name}")
        self.resize(1180, 760)

        # ---- top: name, arms, layer -------------------------------------------------------------------
        self.name = QLineEdit(name)
        self.name.setMaximumWidth(280)
        self.name.textEdited.connect(lambda _t: self._mark_dirty())
        self.arms = QComboBox()
        self.arms.addItem("Classic arms (4 px)", "classic")
        self.arms.addItem("Slim arms (3 px)", "slim")
        self.arms.setCurrentIndex(1 if self.slim else 0)
        self.arms.currentIndexChanged.connect(self._arms_changed)
        self.body_radio = QRadioButton("Body")
        self.outer_radio = QRadioButton("Outer layer")
        self.body_radio.setChecked(True)
        self.body_radio.setToolTip("Paint the body itself")
        self.outer_radio.setToolTip("Paint the hat, jacket, sleeves and trousers that sit over the body")
        layer_group = QButtonGroup(self)
        layer_group.addButton(self.body_radio)
        layer_group.addButton(self.outer_radio)
        self.body_radio.toggled.connect(lambda on: self._set_layer("base" if on else "outer"))
        top = QHBoxLayout()
        top.addWidget(QLabel("Name"))
        top.addWidget(self.name)
        top.addSpacing(12)
        top.addWidget(self.arms)
        top.addSpacing(12)
        top.addWidget(QLabel("Paint on"))
        top.addWidget(self.body_radio)
        top.addWidget(self.outer_radio)
        top.addStretch(1)

        # ---- tools (left) --------------------------------------------------------------------------------
        self.tool_buttons: dict[str, QPushButton] = {}
        tools = QVBoxLayout()
        tool_group = QButtonGroup(self)
        for key, label, shortcut in TOOLS:
            b = QPushButton(label)
            b.setCheckable(True)
            b.setToolTip({"pencil": "Paint pixels", "eraser": "Make pixels see-through",
                          "fill": "Fill an area of one color (stays inside one face)",
                          "picker": "Pick a color from the skin (right-click does this with any tool)",
                          "shade": "Darker; right-click or Shift for lighter"}[key] + f"  ({shortcut})")
            b.clicked.connect(lambda _c=False, k=key: self.set_tool(k))
            tool_group.addButton(b)
            tools.addWidget(b)
            self.tool_buttons[key] = b
            QShortcut(QKeySequence(shortcut), self, activated=lambda k=key: self.set_tool(k))
        self.tool_buttons["pencil"].setChecked(True)
        tools.addSpacing(10)
        self.mirror = QCheckBox("Mirror")
        self.mirror.setToolTip("Paint the matching pixel on the other side too  (M)")
        self.mirror.toggled.connect(lambda _on: self.hover_at(self.canvas.hover))
        QShortcut(QKeySequence("M"), self, activated=self.mirror.toggle)
        self.grid = QCheckBox("Grid")
        self.grid.setChecked(True)
        self.grid.toggled.connect(self._grid_toggled)
        tools.addWidget(self.mirror)
        tools.addWidget(self.grid)
        tools.addSpacing(10)
        self.undo_btn = QPushButton("Undo")
        self.undo_btn.setToolTip("Ctrl+Z")
        self.undo_btn.clicked.connect(self.undo)
        self.redo_btn = QPushButton("Redo")
        self.redo_btn.setToolTip("Ctrl+Y")
        self.redo_btn.clicked.connect(self.redo)
        tools.addWidget(self.undo_btn)
        tools.addWidget(self.redo_btn)
        QShortcut(QKeySequence.StandardKey.Undo, self, activated=self.undo)
        QShortcut(QKeySequence.StandardKey.Redo, self, activated=self.redo)
        QShortcut(QKeySequence("Ctrl+Y"), self, activated=self.redo)
        tools.addSpacing(10)
        tools.addWidget(QLabel("Color"))
        self.color_btn = Swatch(self.color, 44)
        self.color_btn.setToolTip("Choose a color")
        self.color_btn.clicked.connect(self.choose_color)
        self.hex = QLineEdit(self.color.name())
        self.hex.setMaximumWidth(110)
        self.hex.editingFinished.connect(self._hex_entered)
        tools.addWidget(self.color_btn)
        tools.addWidget(self.hex)
        self.palette = QGridLayout()
        self.palette.setSpacing(4)
        for n, c in enumerate(PALETTE):
            sw = Swatch(QColor(c))
            sw.clicked.connect(lambda _c=False, s=sw: self.set_color(s.color))
            self.palette.addWidget(sw, n // 4, n % 4)
        tools.addLayout(self.palette)
        tools.addWidget(QLabel("Recent"))
        self.recent_row = QGridLayout()
        self.recent_row.setSpacing(4)
        tools.addLayout(self.recent_row)
        tools.addStretch(1)
        tool_box = QWidget()
        tool_box.setLayout(tools)
        tool_box.setFixedWidth(130)

        # ---- the flat skin and the model: one big in the middle, the other on the right ----------------------
        self.canvas = SkinCanvas(self)
        self.preview = SkinView(editing=True)
        self.preview.line_color = QColor(theme.color("text"))  # the wireframe: readable in both themes
        self.preview.pressed.connect(self.press)
        self.preview.dragged.connect(lambda t: self.drag(t, connect=False))
        self.preview.released.connect(self.release)
        self.preview.hovered.connect(self.hover_at)
        self.where = QLabel("")
        self.where.setObjectName("Muted")
        self.big_slot = QVBoxLayout()
        middle = QVBoxLayout()
        middle.addLayout(self.big_slot, 1)
        middle.addWidget(self.where)

        self.small_slot = QVBoxLayout()
        view_row = QVBoxLayout()
        self.swap_btn = QPushButton("Swap Views")
        self.swap_btn.clicked.connect(self.swap_views)
        self.reset_btn = QPushButton("Reset View")
        self.reset_btn.setToolTip("Turn, zoom and move the model back")
        self.reset_btn.clicked.connect(self.preview.reset_view)
        view_row.addWidget(self.swap_btn)
        view_row.addWidget(self.reset_btn)
        self.show_outer = QCheckBox("Show outer layer")
        self.show_outer.setChecked(True)
        self.show_outer.toggled.connect(self._preview_options)
        self.part_boxes: dict[str, QCheckBox] = {}
        parts = QGridLayout()
        for n, part in enumerate(PARTS):
            cb = QCheckBox(PART_LABELS[part])
            cb.setChecked(True)
            cb.toggled.connect(self._preview_options)
            parts.addWidget(cb, n // 2, n % 2)
            self.part_boxes[part] = cb
        right = QVBoxLayout()
        right.addLayout(self.small_slot, 1)
        right.addLayout(view_row)
        right.addWidget(self.show_outer)
        right.addLayout(parts)
        hint = QLabel("On the model: click to paint, right-drag to turn, scroll to zoom, middle-drag to move.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        right.addWidget(hint)
        right_box = QWidget()
        right_box.setLayout(right)
        right_box.setFixedWidth(300)
        self.model_big = bool(app.settings.skin_editor_model_big)
        self._place_views()

        body = QHBoxLayout()
        body.addWidget(tool_box)
        line_ = QFrame()
        line_.setFrameShape(QFrame.Shape.VLine)
        body.addWidget(line_)
        body.addLayout(middle, 1)
        body.addWidget(right_box)

        # ---- bottom ------------------------------------------------------------------------------------
        self.buttons = QDialogButtonBox()
        self.export_btn = self.buttons.addButton("Export PNG…", QDialogButtonBox.ButtonRole.ActionRole)
        self.export_btn.clicked.connect(self.export)
        self.save_btn = self.buttons.addButton("Save to Library", QDialogButtonBox.ButtonRole.ActionRole)
        self.save_btn.clicked.connect(self.save)
        self.use_btn = self.buttons.addButton("Save && Use", QDialogButtonBox.ButtonRole.ActionRole)
        self.use_btn.setProperty("primary", True)
        self.use_btn.setToolTip("Save it, then make it your Minecraft skin")
        self.use_btn.clicked.connect(self.save_and_use)
        self.use_btn.setEnabled(app.accounts.active() is not None)
        close = self.buttons.addButton(QDialogButtonBox.StandardButton.Close)
        close.clicked.connect(self.reject)
        self.status = QLabel("")
        self.status.setObjectName("Muted")

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(body, 1)
        layout.addWidget(self.status)
        layout.addWidget(self.buttons)
        self._refresh()

    # ---- state ------------------------------------------------------------------------------------------
    def _mark_dirty(self) -> None:
        self.dirty = True

    def _refresh(self) -> None:
        self.canvas.update()
        self.preview.set_skin(self.image, self.slim)
        self.undo_btn.setEnabled(bool(self.undo_stack))
        self.redo_btn.setEnabled(bool(self.redo_stack))

    def _preview_options(self) -> None:
        self.preview.layers = ("base", "outer") if self.show_outer.isChecked() else ("base",)
        self.preview.hidden = frozenset(p for p, cb in self.part_boxes.items() if not cb.isChecked())
        # painting the body: the outer layer is see-through on the model, and clicks go through it
        self.preview.faded = ("outer",) if self.layer == "base" else ()
        self.preview.update()

    def _set_layer(self, layer: str) -> None:
        self.layer = layer
        if layer == "outer" and not self.show_outer.isChecked():
            self.show_outer.setChecked(True)  # you can't paint what isn't shown
        self._preview_options()
        self.canvas.update()

    def _place_views(self) -> None:
        big, small = (self.preview, self.canvas) if self.model_big else (self.canvas, self.preview)
        for w in (self.canvas, self.preview):
            self.big_slot.removeWidget(w)
            self.small_slot.removeWidget(w)
        self.big_slot.addWidget(big)
        self.small_slot.addWidget(small)
        self.preview.setMinimumSize(*((360, 420) if self.model_big else (220, 300)))
        self.swap_btn.setToolTip("Put the flat skin in the middle" if self.model_big else "Put the model in the middle")
        self._preview_options() if hasattr(self, "part_boxes") else None

    def swap_views(self) -> None:
        self.model_big = not self.model_big
        self._place_views()
        self.app.settings.skin_editor_model_big = self.model_big
        self.app.settings.save(self.app.home)

    def _grid_toggled(self, on: bool) -> None:
        self.preview.grid = on
        self.canvas.update()
        self.preview.update()

    def describe(self, t) -> str:
        if t is None:
            return ""
        spot = self.spots.get(t)
        if spot is None:
            return f"x {t[0]}, y {t[1]} · not part of the body"
        layer = "outer layer" if spot.box.layer == "outer" else "body"
        return f"{PART_LABELS[spot.box.part]} · {spot.face} ({layer}) · x {t[0]}, y {t[1]}"

    def hover_at(self, t) -> None:
        """Outline the pixel under the mouse (and its mirror twin) on both the flat skin and the model."""
        self.canvas.hover = t
        marks = [t] if t in self.spots else []
        if marks and self.mirror.isChecked():
            m = mirrored(self.spots[t], self.slim)
            if m and m != t:
                marks.append(m)
        self.preview.marks = marks
        self.where.setText(self.describe(t))
        self.canvas.update()
        self.preview.update()

    def _arms_changed(self, _i: int) -> None:
        self.slim = self.arms.currentData() == "slim"
        self.spots = spot_map(self.slim)
        self.hover_at(None)
        self._mark_dirty()
        self._refresh()

    def set_tool(self, tool: str) -> None:
        self.tool = tool
        self.tool_buttons[tool].setChecked(True)

    def set_color(self, color: QColor) -> None:
        self.color = QColor(color)
        self.color_btn.set_color(self.color)
        self.hex.setText(self.color.name() if self.color.alpha() == 255 else self.color.name(QColor.NameFormat.HexArgb))

    def _hex_entered(self) -> None:
        c = QColor(self.hex.text().strip())
        if c.isValid():
            self.set_color(c)
        else:
            self.hex.setText(self.color.name())

    def color_dialog(self) -> QColorDialog:
        dlg = QColorDialog(self.color, self)
        dlg.setWindowTitle("Color")
        dlg.setOption(QColorDialog.ColorDialogOption.ShowAlphaChannel)
        dlg.setStyleSheet(theme.green_spin_buttons())  # the number boxes' arrows, easy to see in both themes
        return dlg

    def choose_color(self) -> None:
        dlg = self.color_dialog()
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.currentColor().isValid():
            self.set_color(dlg.currentColor())

    def _remember_color(self, color: QColor) -> None:
        if color.alpha() == 0:
            return
        self.recent = [color] + [c for c in self.recent if c.rgba() != color.rgba()][:9]
        while self.recent_row.count():
            w = self.recent_row.takeAt(0).widget()
            if w:
                w.hide()  # gone now, not when Qt gets round to deleting it
                w.deleteLater()
        for n, c in enumerate(self.recent):
            sw = Swatch(c)
            sw.clicked.connect(lambda _c=False, s=sw: self.set_color(s.color))
            self.recent_row.addWidget(sw, n // 4, n % 4)

    # ---- painting: the flat skin and the model both call press / drag / release ----------------------------
    def press(self, t, right: bool = False, shift: bool = False) -> None:
        """Mouse down on pixel t (None: on the model, but not on it). Right-click picks, or lightens with Shade."""
        tool = self.tool
        if (right and tool != "shade") or tool == "picker":
            if t is not None:
                self.pick(t)
            return
        self.begin_stroke()
        self._stroke = {"lighter": right or shift, "last": None, "done": set()}
        if t is not None:
            if tool == "fill":
                self.fill(t)
            else:
                self._apply(t)
            self._stroke["last"] = t

    def drag(self, t, connect: bool = True) -> None:
        """The mouse moved on to pixel t with the button held. connect: paint the straight line from the last
        pixel (on the flat skin; on the model the view sends every pixel itself)."""
        st = self._stroke
        if st is None or t is None or self.tool not in ("pencil", "eraser", "shade"):
            return
        points = line(st["last"], t) if connect and st["last"] else [t]
        for point in points:
            self._apply(point)
        st["last"] = t

    def release(self) -> None:
        if self._stroke is not None:
            self._stroke = None
            self.end_stroke()

    def _apply(self, t) -> None:
        if self.tool == "shade":
            done = self._stroke["done"]
            if t in done:
                return  # once per stroke, or it'd go black
            done.add(t)
            self.shade(t, lighter=self._stroke["lighter"])
        else:
            self.put(t, QColor(0, 0, 0, 0) if self.tool == "eraser" else self.color)

    def paintable(self, t) -> bool:
        spot = self.spots.get(t)
        return spot is not None and spot.box.layer == self.layer

    def begin_stroke(self) -> None:
        self._before = self.image.copy()

    def end_stroke(self) -> None:
        if self._before is None:
            return
        if self._before != self.image:
            self.undo_stack.append(self._before)
            del self.undo_stack[:-UNDO_LIMIT]
            self.redo_stack.clear()
            self.dirty = True
            if self.tool in ("pencil", "fill"):
                self._remember_color(self.color)
        self._before = None
        self._refresh()

    def _targets(self, t) -> list[tuple[int, int]]:
        out = [t]
        if self.mirror.isChecked():
            m = mirrored(self.spots[t], self.slim)
            if m and m != t:
                out.append(m)
        return out

    def put(self, t, color: QColor) -> None:
        if not self.paintable(t):
            return
        if self.layer == "base" and color.alpha() not in (0, 255):
            color = QColor(color.red(), color.green(), color.blue())  # the body can't be half see-through
        for x, y in self._targets(t):
            self.image.setPixelColor(x, y, color)
        self._refresh()

    def shade(self, t, lighter: bool) -> None:
        if not self.paintable(t):
            return
        for x, y in self._targets(t):
            c = self.image.pixelColor(x, y)
            if c.alpha():
                self.image.setPixelColor(x, y, shaded(c, lighter))
        self._refresh()

    def fill(self, t) -> None:
        if not self.paintable(t):
            return
        for start in self._targets(t):
            self._flood(start)
        self._refresh()

    def _flood(self, start) -> None:
        spot = self.spots[start]
        face = next(f for f in faces(spot.box) if f.name == spot.face)
        fx, fy, fw, fh = face.rect
        target = self.image.pixelColor(*start).rgba()
        if target == self.color.rgba():
            return
        stack, seen = [start], set()
        while stack:
            x, y = stack.pop()
            if (x, y) in seen or not (fx <= x < fx + fw and fy <= y < fy + fh):
                continue
            seen.add((x, y))
            if self.image.pixelColor(x, y).rgba() != target:
                continue
            self.image.setPixelColor(x, y, self.color)
            stack.extend(((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))

    def pick(self, t) -> None:
        c = self.image.pixelColor(*t)
        if c.alpha():
            self.set_color(c)
            if self.tool == "picker":
                self.set_tool("pencil")  # like most editors: pick, then paint

    def undo(self) -> None:
        if self.undo_stack:
            self.redo_stack.append(self.image.copy())
            self.image = self.undo_stack.pop()
            self.dirty = True
            self._refresh()

    def redo(self) -> None:
        if self.redo_stack:
            self.undo_stack.append(self.image.copy())
            self.image = self.redo_stack.pop()
            self.dirty = True
            self._refresh()

    # ---- saving ------------------------------------------------------------------------------------------
    def variant(self) -> str:
        return "slim" if self.slim else "classic"

    def save(self) -> skinlib.Skin | None:
        lib = self.app.skins
        name = self.name.text().strip() or "New skin"
        try:
            if self.skin is None:
                self.skin = lib.add(self.image, name, self.variant(), source="editor")
            else:
                lib.update_image(self.skin, self.image)
                if name != self.skin.name:
                    lib.rename(self.skin, name)
                lib.set_variant(self.skin, self.variant())
        except (OSError, skinlib.SkinError) as exc:
            QMessageBox.warning(self, "Craftd", f"Couldn't save it: {exc}")
            return None
        self.name.setText(self.skin.name)
        self.saved = self.skin
        self.dirty = False
        self.setWindowTitle(f"Skin Editor · {self.skin.name}")
        self.status.setText(f"Saved {self.skin.name} to the library.")
        return self.skin

    def save_and_use(self) -> None:
        if not any(self.image.pixelColor(x, y).alpha() for (x, y), s in self.spots.items() if s.box.layer == "base"):
            QMessageBox.information(self, "Craftd", "Paint the body first: Minecraft won't take an empty skin.")
            return
        skin = self.save()
        if skin is None:
            return
        self.status.setText("Changing your skin…")
        self.use_btn.setEnabled(False)
        from .workers import Runner
        png = self.app.skins.path(skin).read_bytes()
        service = self.app.skin_service

        def done(_prof):
            self.used = True
            self.use_btn.setEnabled(True)
            self.status.setText(f"Your skin is now {skin.name}. It shows in game the next time you join a world.")

        def failed(message):
            self.use_btn.setEnabled(True)
            self.status.setText(f"Saved, but couldn't change your skin: {message}")

        self._runner = Runner(lambda _m: None, failed)
        self._runner.run(lambda _p: service.use(png, skin.variant), on_done=done, on_error=failed)

    def export(self) -> None:
        from pathlib import Path
        path, _ = QFileDialog.getSaveFileName(self, "Export Skin",
                                              str(Path.home() / f"{self.name.text().strip() or 'skin'}.png"),
                                              "PNG image (*.png)")
        if path:
            try:
                Path(path).write_bytes(skinlib.png_bytes(self.image))
                self.status.setText(f"Exported to {path}.")
            except OSError as exc:
                QMessageBox.warning(self, "Craftd", f"Couldn't export it: {exc}")

    def reject(self) -> None:
        """Close, Esc and the window's ×: ask first when there are unsaved changes."""
        if self.dirty:
            answer = QMessageBox.question(
                self, "Skin Editor", "Save your changes to the library first?",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel)
            if answer == QMessageBox.StandardButton.Cancel:
                return
            if answer == QMessageBox.StandardButton.Save and self.save() is None:
                return
        super().reject()


# ---------------------------------------------------------------------------------------------------------
class NewSkinDialog(QDialog):
    """New Skin: start blank, from Steve or Alex (read from your downloaded game), or from your current skin."""

    def __init__(self, app: Craftd, parent=None, current: bytes | None = None, current_variant: str = "classic"):
        super().__init__(parent)
        self.app = app
        self.image: QImage | None = None
        self.variant = "classic"
        self.name = "New skin"
        self.setWindowTitle("New Skin")
        self.setMinimumWidth(460)
        heading = QLabel("New Skin")
        heading.setObjectName("DialogTitle")
        self.name_edit = QLineEdit("New skin")
        self.choices: dict[str, tuple[QImage, str] | None] = {}
        steve = skinlib.default_skin(app.games.root, "Steve")
        alex = skinlib.default_skin(app.games.root, "Alex")
        options = [("blank", "Blank", (skinlib.blank_image(), "classic")),
                   ("steve", "Steve", (QImage.fromData(steve[0]), steve[1]) if steve else None),
                   ("alex", "Alex", (QImage.fromData(alex[0]), alex[1]) if alex else None),
                   ("current", "Your current skin", (skinlib.load_image(current), current_variant)
                    if current else None)]
        group = QButtonGroup(self)
        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        row = QHBoxLayout()
        row.addWidget(QLabel("Name"))
        row.addWidget(self.name_edit, 1)
        layout.addLayout(row)
        layout.addWidget(QLabel("Start from"))
        self.radios: dict[str, QRadioButton] = {}
        for key, label, choice in options:
            rb = QRadioButton(label)
            if choice is None:
                rb.setEnabled(False)
                rb.setText(label + ("  (download any Minecraft version in Craftd first)" if key in ("steve", "alex")
                                    else "  (sign in first)"))
            group.addButton(rb)
            layout.addWidget(rb)
            self.radios[key] = rb
            self.choices[key] = choice
        self.radios["blank"].setChecked(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Start Editing")
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _ok(self) -> None:
        key = next(k for k, rb in self.radios.items() if rb.isChecked())
        img, self.variant = self.choices[key]
        self.image = img.copy()
        self.name = self.name_edit.text().strip() or "New skin"
        self.accept()
