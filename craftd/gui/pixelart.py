"""Mahir's pixel art: the Mods list's on/off switch and trash can, and the Settings gear.

The art lives here as text grids so it can be recolored for each theme. Each art pixel is drawn as a whole
number of screen pixels (also on 125%/150% Windows scaling), so the edges stay sharp.
"""

from __future__ import annotations

import sys
from functools import lru_cache

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPixmap

# ---- the art ------------------------------------------------------------------------------------------
# Trash can (16×16).
TRASH = [
    "................",
    "................",
    "....########....",
    "....#......#....",
    "..############..",
    "...#........#...",
    "...#..#..#..#...",
    "...#..#..#..#...",
    "...#..#..#..#...",
    "...#..#..#..#...",
    "...#..#..#..#...",
    "...#..#..#..#...",
    "...#........#...",
    "...##########...",
    "................",
    "................",
]

# On/off switch (12×6): a rounded outline, a fill, and a 2×2 knob on rows 2–3.
SWITCH_W, SWITCH_H = 12, 6
KNOB_OFF, KNOB_ON = 2, 8  # the knob's left column when off / on
SWITCH_OUTLINE = "#000000"
SWITCH_OFF_FILL = "#808080"


# Settings gear (13×13, on a 16×16 canvas; trimmed here so it centers). # outline, d/m/l dark/mid/light gray.
GEAR = [
    ".....###.....",
    "..##.#m#.##..",
    ".#dm#mml#ml#.",
    ".#mmmmmmmmm#.",
    "..#mm###mm#..",
    "##dm#...#ml##",
    "#mmm#...#mmm#",
    "##dm#...#ml##",
    "..#mm###mm#..",
    ".#mmmmmmmmm#.",
    ".#dm#dml#ml#.",
    "..##.#m#.##..",
    ".....###.....",
]
GEAR_COLORS = {"#": "#000000", "d": "#404040", "m": "#808080", "l": "#a0a0a0"}


def _image(w: int, h: int) -> QImage:
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    return img


def _pixmap(img: QImage, scale: int, dpr: float) -> QPixmap:
    """`img` blown up so each art pixel is `scale` logical pixels, made of whole device pixels."""
    device = max(1, round(scale * dpr))
    pm = QPixmap.fromImage(img.scaled(img.width() * device, img.height() * device,
                                      Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation))
    pm.setDevicePixelRatio(device / scale)
    return pm


@lru_cache(maxsize=64)
def trash(color: str, scale: int = 2, dpr: float = 1.0) -> QPixmap:
    img = _image(16, 16)
    for y, row in enumerate(TRASH):
        for x, ch in enumerate(row):
            if ch == "#":
                img.setPixelColor(x, y, QColor(color))
    return _pixmap(img, scale, dpr)


@lru_cache(maxsize=128)
def switch(knob: int, on_fill: str, scale: int = 4, dpr: float = 1.0) -> QPixmap:
    """The switch with its knob at column `knob` (2 = off … 8 = on). While it slides, the on color fills
    in behind the knob, so the frames in between show it filling up (or draining)."""
    knob = min(KNOB_ON, max(KNOB_OFF, knob))
    img = _image(SWITCH_W, SWITCH_H)
    outline, on, off = QColor(SWITCH_OUTLINE), QColor(on_fill), QColor(SWITCH_OFF_FILL)
    for x in range(1, SWITCH_W - 1):  # top and bottom edges, corners left out so it looks rounded
        img.setPixelColor(x, 0, outline)
        img.setPixelColor(x, SWITCH_H - 1, outline)
    for y in range(1, SWITCH_H - 1):
        img.setPixelColor(0, y, outline)
        img.setPixelColor(SWITCH_W - 1, y, outline)
        for x in range(1, SWITCH_W - 1):
            green = knob == KNOB_ON or (knob > KNOB_OFF and x <= knob)
            img.setPixelColor(x, y, on if green else off)
    for x in (knob, knob + 1):
        for y in (2, 3):
            img.setPixelColor(x, y, outline)
    return _pixmap(img, scale, dpr)


@lru_cache(maxsize=16)
def gear(scale: int = 2, dpr: float = 1.0, on_stone: bool = False) -> QPixmap:
    """on_stone: lighter grays, so the gear shows up on a stone button (1.8.0)."""
    img = _image(len(GEAR[0]), len(GEAR))
    for y, row in enumerate(GEAR):
        for x, ch in enumerate(row):
            if ch in GEAR_COLORS:
                c = QColor(GEAR_COLORS[ch])
                if on_stone and ch != "#":
                    c = QColor(*[min(255, round(c.red() * 1.4) + 40)] * 3)
                img.setPixelColor(x, y, c)
    return _pixmap(img, scale, dpr)


def animations_enabled() -> bool:
    """False when Windows' "Animation effects" (Settings → Accessibility → Visual effects) is turned off."""
    if sys.platform.startswith("win"):
        try:
            import ctypes
            value = ctypes.c_int(1)
            SPI_GETCLIENTAREAANIMATION = 0x1042
            if ctypes.windll.user32.SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(value), 0):
                return bool(value.value)
        except (AttributeError, OSError):
            pass
    return True
