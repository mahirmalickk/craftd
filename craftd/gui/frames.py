"""Blocky frames, checkboxes and radio buttons (1.8.3), to go with the buttons (blocks.py) and text boxes.

A frame is two art pixels: an outline, then light on one side and shadow on the other. "raised" is for panels and
cards, "sunken" is for lists. The middle is see-through, so a frame goes on any color.

The style sheet uses pictures of these (craftd/assets/ui, made by tools/make_field_art.py); lists that paint their own
rows call draw_frame() and draw_check(). Both read the colors here, so they always match.
"""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

from . import theme

WHITE, BLACK = "#ffffff", "#000000"
# outline, then the inside edge's top/left and bottom/right as (color, how much of 255)
FRAMES = {
    "raised-dark": ("#0b0809", (WHITE, 30), (BLACK, 92)),
    "raised-light": ("#7d746b", (WHITE, 215), (BLACK, 44)),
    "sunken-dark": ("#5a5456", (BLACK, 120), (WHITE, 12)),
    "sunken-light": ("#7d746b", (BLACK, 40), (WHITE, 200)),
    "chosen-dark": ("#5cb85c", (WHITE, 30), (BLACK, 92)),
    "chosen-light": ("#1d612b", (WHITE, 215), (BLACK, 44)),
    "warning-dark": ("#e6b450", (WHITE, 30), (BLACK, 92)),
    "warning-light": ("#7c4b00", (WHITE, 215), (BLACK, 44)),
}

SIDE = 9  # art pixels: a checkbox and a radio button are both 9 x 9
CHECK = [".........",
         ".........",
         "......##.",
         ".....###.",
         ".##.###..",
         ".#####...",
         "..###....",
         "...#.....",
         "........."]
DASH = ["........."] * 4 + ["..#####.."] + ["........."] * 4
DOT = ["........."] * 3 + ["...###..."] * 3 + ["........."] * 3
ROUND = [3, 1, 1, 0, 0, 0, 1, 1, 3]  # see-through art pixels at both ends of a radio button's rows
MARKS = {"check": CHECK, "some": DASH, "radio": DOT}
# outline, top/left, bottom/right, inside, mark
CHECKS = {
    "off-dark": ("#787375", "#0d0a0b", "#2a2526", "#1b1718", None),
    "off-light": ("#70665c", "#cfcbc6", "#ffffff", "#f3f3f3", None),
    "hot-dark": ("#5cb85c", "#0d0a0b", "#2a2526", "#1b1718", None),  # the mouse is on it
    "hot-light": ("#1d612b", "#cfcbc6", "#ffffff", "#f3f3f3", None),
    "on": ("#000000", "#6dc66d", "#3f913f", "#4a9a4a", "#ffffff"),  # white on green, like the main buttons
    "disabled-dark": ("#433e40", "#1f1b1c", "#1f1b1c", "#1f1b1c", "#857b7d"),
    "disabled-light": ("#a8a8a8", "#dedede", "#dedede", "#dedede", "#6b6b6b"),
}


def mode() -> str:
    return "dark" if theme.is_dark() else "light"


def check_pixels(shape: str, look: str, marked: bool) -> list[list[str | None]]:
    """A checkbox ("check", or "some" with a dash) or a radio button ("radio"), as rows of colors."""
    edge, first, last, inside, ink = CHECKS[look]
    end = SIDE - 1
    rows: list[list[str | None]] = []
    for y in range(SIDE):
        cut = wide = 0
        if shape == "radio":
            cut = ROUND[y]
            wide = max(ROUND[max(y - 1, 0)], ROUND[min(y + 1, end)])  # the outline also covers the steps
        row: list[str | None] = []
        for x in range(SIDE):
            out = min(x, end - x)
            if out < cut:
                row.append(None)
            elif y in (0, end) or out == cut or out < wide:
                row.append(edge)
            elif marked and ink and MARKS[shape][y][x] == "#":
                row.append(ink)
            elif y == 1 or (x == 1 and shape != "radio"):
                row.append(first)
            elif y == end - 1 or (x == end - 1 and shape != "radio"):
                row.append(last)
            else:
                row.append(inside)
        rows.append(row)
    return rows


@lru_cache(maxsize=64)
def _check_pixmap(shape: str, look: str, marked: bool) -> QPixmap:
    img = QImage(SIDE, SIDE, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    for y, row in enumerate(check_pixels(shape, look, marked)):
        for x, color in enumerate(row):
            if color:
                img.setPixelColor(x, y, QColor(color))
    return QPixmap.fromImage(img)


def _to_screen(p: QPainter, rect: QRect) -> tuple[QRect, float]:
    """`rect` in screen pixels, with the painter set to draw in them (call it between save() and restore())."""
    dpr = p.device().devicePixelRatioF()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
    p.scale(1 / dpr, 1 / dpr)
    left, top = round(rect.left() * dpr), round(rect.top() * dpr)
    return QRect(left, top, round((rect.left() + rect.width()) * dpr) - left,
                 round((rect.top() + rect.height()) * dpr) - top), dpr


def pixel(dpr: float = 1.0) -> int:
    """An art pixel in screen pixels."""
    from .blocks import art_pixel
    return max(1, round(art_pixel() * dpr))


def draw_frame(p: QPainter, rect: QRect, kind: str, face: str) -> None:
    """A "raised", "sunken", "chosen" or "warning" frame filled with `face`."""
    edge, first, last = FRAMES[f"{kind}-{mode()}"]
    p.save()
    r, dpr = _to_screen(p, rect)
    a = pixel(dpr)
    x, y, w, h = r.getRect()
    p.fillRect(r, QColor(face))
    light, dark = QColor(first[0]), QColor(last[0])
    light.setAlpha(first[1])
    dark.setAlpha(last[1])
    p.fillRect(x + a, y + a, w - 2 * a, a, light)
    p.fillRect(x + a, y + 2 * a, a, h - 3 * a, light)
    p.fillRect(x + 2 * a, y + h - 2 * a, w - 3 * a, a, dark)
    p.fillRect(x + w - 2 * a, y + 2 * a, a, h - 4 * a, dark)
    for side in (QRect(x, y, w, a), QRect(x, y + h - a, w, a), QRect(x, y, a, h), QRect(x + w - a, y, a, h)):
        p.fillRect(side, QColor(edge))
    p.restore()


def draw_block(p: QPainter, rect: QRect, kind: str, seed: int = 0) -> None:
    """A button's block (blocks.py), for lists that paint their own buttons."""
    from .blocks import paint_block
    p.save()
    r, dpr = _to_screen(p, rect)
    paint_block(p, r, kind, pixel(dpr), seed)
    p.restore()


def check_side() -> int:
    """How wide and tall a checkbox is."""
    return SIDE * pixel()


def draw_check(p: QPainter, center: QPoint, state: str, hot: bool = False) -> None:
    """A checkbox: "on", "off" or "some"."""
    side = check_side()
    look = "on" if state != "off" else f"{'hot' if hot else 'off'}-{mode()}"
    p.save()
    r, dpr = _to_screen(p, QRect(center.x() - side // 2, center.y() - side // 2, side, side))
    size = SIDE * pixel(dpr)
    r = QRect(r.left() + (r.width() - size) // 2, r.top() + (r.height() - size) // 2, size, size)
    p.drawPixmap(r, _check_pixmap("some" if state == "some" else "check", look, state != "off"))
    p.restore()
