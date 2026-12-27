"""Minecraft-style buttons (1.8.0): stone in Netherite (dark), quartz in Iron (light), green for main buttons.

The textures are made here from a few colors and seeded noise. They're drawn to look like the blocks and aren't
Minecraft's own files, which Craftd may not ship. Each art pixel is a whole number of screen pixels (also on 125%
and 150% Windows scaling), like the rest of Craftd's pixel art.

CraftdStyle hands every QPushButton to BLOCKS, which paints it, so buttons in message boxes and dialogs match too.
The style sheet still decides how big a button is.
"""

from __future__ import annotations

import random
import zlib
from functools import lru_cache

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QPushButton, QStyle, QStyleOptionButton

from . import theme

TILE_W, TILE_H = 160, 48  # art pixels; repeats on wider buttons
BASE = {"stone": (111, 111, 111), "green": (74, 138, 70), "quartz": (238, 233, 226),
        "stone-off": (44, 44, 44), "quartz-off": (221, 219, 216)}
# what each texture is outlined and written with: edge, text (no shadow behind it: Mahir's choice, 1.8.1)
INK = {"stone": ("#000000", "#ffffff"), "green": ("#000000", "#ffffff"), "quartz": ("#70665c", "#1f1c1a"),
       "stone-off": ("#000000", "#a0a0a0"), "quartz-off": ("#a09e9c", "#625f5c")}
ARROW = ["#####", ".###.", "..#.."]  # a button that opens a menu


def _runs(kind: str) -> list[list[tuple[int, int, int]]]:
    """Stone's (and the green button's) short horizontal streaks."""
    rnd, base = random.Random(7), BASE[kind]
    strength = 0.5 if kind.endswith("-off") else 1.0
    rows = []
    for _y in range(TILE_H):
        row: list[tuple[int, int, int]] = []
        while len(row) < TILE_W:
            shade = int(rnd.choice((-7, -4, -2, 0, 0, 0, 2, 4, 7)) * strength)
            row += [tuple(c + shade for c in base)] * rnd.randint(2, 7)
        rows.append(row[:TILE_W])
    return rows


def _quartz(kind: str) -> list[list[tuple[int, int, int]]]:
    """Quartz: warm, smooth and nearly plain. Soft clouds, a few slightly darker lines and a little grain."""
    rnd, base = random.Random(5), BASE[kind]
    strength = 0.35 if kind.endswith("-off") else 1.0
    cell = 8
    cols, lines = TILE_W // cell, TILE_H // cell
    grid = [[rnd.random() for _ in range(cols)] for _ in range(lines)]
    rows = []
    for y in range(TILE_H):
        tint = rnd.choice((0, 0, 0, -3, 2))
        gy, fy = divmod(y / cell, 1)
        row = []
        for x in range(TILE_W):
            gx, fx = divmod(x / cell, 1)
            a, b = int(gy) % lines, int(gx) % cols
            c, d = (a + 1) % lines, (b + 1) % cols
            soft = (grid[a][b] * (1 - fx) + grid[a][d] * fx) * (1 - fy) + (grid[c][b] * (1 - fx) + grid[c][d] * fx) * fy
            shade = int((int((soft - 0.5) * 9) + tint + rnd.choice((0, 0, 0, 0, -2, 2))) * strength)
            row.append(tuple(min(255, v + shade) for v in base))
        rows.append(row)
    return rows


@lru_cache(maxsize=32)
def tile(kind: str, px: int) -> QPixmap:
    """One repeat of a texture, each art pixel `px` screen pixels wide."""
    img = QImage(TILE_W, TILE_H, QImage.Format.Format_RGB32)
    for y, row in enumerate(_quartz(kind) if kind.startswith("quartz") else _runs(kind)):
        for x, rgb in enumerate(row):
            img.setPixel(x, y, 0xFF000000 | rgb[0] << 16 | rgb[1] << 8 | rgb[2])
    return QPixmap.fromImage(img.scaled(TILE_W * px, TILE_H * px, Qt.AspectRatioMode.IgnoreAspectRatio,
                                        Qt.TransformationMode.FastTransformation))


def art_pixel() -> int:
    """An art pixel in logical pixels: the font's own pixel (2, or 3 with Large text)."""
    return max(2, round(theme.px("button") / 9)) if theme.is_pixel() else 2


def kind_of(btn: QPushButton) -> str:
    """Which texture a button has right now."""
    block = "stone" if theme.is_dark() else "quartz"
    if not btn.isEnabled():
        return block + "-off"
    if btn.property("primary") or (btn.isCheckable() and btn.isChecked()):
        return "green"
    return block


def is_block(btn: QPushButton) -> bool:
    """Every button except the ones that look like a link (Rail's "Instances /")."""
    return not btn.isFlat()


def shown_text(text: str) -> str:
    """The text as Qt shows it: "&&" is an "&", a single "&" marks a shortcut key."""
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&").strip()


def paint_block(p: QPainter, rect: QRect, kind: str, px: int, seed: int = 0, down: bool = False,
                lit: bool = False) -> None:
    """A block `rect` (in screen pixels): its texture, a one-pixel outline, and light on top, shadow below."""
    x, y, w, h = rect.getRect()
    offset = QPoint(seed % TILE_W * px, seed // 7 % TILE_H * px)
    p.drawTiledPixmap(rect, tile(kind, px), offset)
    off, quartz = kind.endswith("-off"), kind.startswith("quartz")
    if lit:
        p.fillRect(rect, QColor(255, 255, 255, 60 if quartz else 28))
    if not off:
        light, dark, deep = ((QColor(255, 255, 255, 190), QColor(60, 45, 30, 34), QColor(60, 45, 30, 72)) if quartz
                             else (QColor(255, 255, 255, 88), QColor(0, 0, 0, 52), QColor(0, 0, 0, 88)))
        if down:  # pressed in: the shadow moves to the top
            p.fillRect(x + px, y + px, w - 2 * px, 2 * px, deep)
            p.fillRect(x + px, y + 3 * px, px, h - 4 * px, dark)
        else:
            p.fillRect(x + px, y + px, w - 2 * px, px, light)
            p.fillRect(x + px, y + 2 * px, px, h - 5 * px, light)
            p.fillRect(x + w - 2 * px, y + 2 * px, px, h - 5 * px, dark)
            p.fillRect(x + px, y + h - 3 * px, w - 2 * px, 2 * px, deep)
    edge = QColor(INK[kind][0])
    if lit:
        edge = QColor("#1f1c1a" if not theme.is_dark() else "#ffffff")
    for side in (QRect(x, y, w, px), QRect(x, y + h - px, w, px), QRect(x, y, px, h), QRect(x + w - px, y, px, h)):
        p.fillRect(side, edge)


def paint_button(btn: QPushButton) -> None:
    opt = QStyleOptionButton()
    btn.initStyleOption(opt)
    state = opt.state
    flag = QStyle.StateFlag
    on = btn.isEnabled()
    keyboard = bool(state & flag.State_HasFocus) and bool(state & flag.State_KeyboardFocusChange)
    lit = on and (bool(state & flag.State_MouseOver) or keyboard)
    checked = btn.isCheckable() and btn.isChecked()
    down = on and (btn.isDown() or checked)
    kind, scale, text = kind_of(btn), art_pixel(), shown_text(btn.text())
    ink = INK[kind][1]

    p = QPainter(btn)
    dpr = btn.devicePixelRatioF()
    p.save()
    p.scale(1 / dpr, 1 / dpr)  # whole screen pixels, whatever Windows' scaling is
    px = max(1, round(scale * dpr))
    paint_block(p, QRect(0, 0, round(btn.width() * dpr), round(btn.height() * dpr)), kind, px,
                zlib.crc32(text.encode()), down, lit)
    p.restore()

    r = btn.rect()
    menu = btn.menu() is not None
    if menu:
        img = QImage(5, 3, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        for y, row in enumerate(ARROW):
            for x, ch in enumerate(row):
                if ch == "#":
                    img.setPixelColor(x, y, QColor(ink))
        p.drawImage(QRect(r.right() - 8 * scale, (r.height() - 3 * scale) // 2, 5 * scale, 3 * scale), img)
        r = r.adjusted(0, 0, -7 * scale, 0)
    icon = btn.icon()
    size = btn.iconSize() if not icon.isNull() else None
    p.setFont(btn.font())
    fm = p.fontMetrics()
    gap = 8 if size is not None and text else 0
    icon_w = size.width() if size is not None else 0
    text = fm.elidedText(text, Qt.TextElideMode.ElideRight, max(0, r.width() - 4 * scale - icon_w - gap)) if text else ""
    left = r.left() + (r.width() - icon_w - gap - fm.horizontalAdvance(text)) // 2
    drop = scale // 2 if down else 0  # the label goes in with the button
    if size is not None:
        pm = icon.pixmap(size, dpr, QIcon.Mode.Normal if on else QIcon.Mode.Disabled)
        p.drawPixmap(QRect(QPoint(left, (r.height() - size.height()) // 2 + drop), size), pm)
        left += icon_w + gap
    if text:
        base = (r.height() + fm.ascent() - fm.descent()) // 2 - scale // 2 + drop
        p.setPen(QColor(ink))
        p.drawText(left, base, text)
    p.end()


class _Blocks(QObject):
    """Paints the buttons it's installed on, instead of the style sheet doing it."""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Paint and isinstance(obj, QPushButton) and is_block(obj):
            paint_button(obj)
            return True
        return False


_blocks: _Blocks | None = None


def install(btn: QPushButton) -> None:
    global _blocks
    if _blocks is None:
        _blocks = _Blocks()
    btn.installEventFilter(_blocks)  # installing it twice is fine: Qt keeps one
