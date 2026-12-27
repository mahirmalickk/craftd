"""Draws the pixel art for text boxes, dropdowns and number boxes (1.8.2), and for panels, lists, checkboxes and radio
buttons (1.8.3, colors in craftd/gui/frames.py) into craftd/assets/ui.

An art pixel is 12 picture pixels here and 2 on screen (3 with Large text, more with Windows scaling). Qt smooths
pictures it makes bigger, but making them this much smaller keeps every edge sharp. Run it again after changing a color:
    python tools/make_field_art.py
"""

import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from craftd.gui import frames  # noqa: E402

BIG = 12
OUT = ROOT / "craftd" / "assets" / "ui"
# outline, shadow (top and left: the box is sunken), light (bottom and right), inside
FIELDS = {
    "field-dark": ("#787375", "#0d0a0b", "#2a2526", "#1b1718"),
    "field-dark-focus": ("#5cb85c", "#0d0a0b", "#2a2526", "#1b1718"),
    "field-dark-off": ("#433e40", "#1f1b1c", "#1f1b1c", "#1f1b1c"),
    "field-light": ("#70665c", "#cfcbc6", "#ffffff", "#f3f3f3"),
    "field-light-focus": ("#1d612b", "#cfcbc6", "#ffffff", "#f3f3f3"),
    "field-light-off": ("#a8a8a8", "#dedede", "#dedede", "#dedede"),
}
# outline, light (top and left), shadow (bottom and right), face: the color picker's green
BUTTONS = {
    "arrow-button": ("#000000", "#8fd48f", "#3f913f", "#5cb85c"),
    "arrow-button-hover": ("#000000", "#a5e0a5", "#4aa04a", "#6dc66d"),
    "arrow-button-down": ("#000000", "#3f913f", "#5cb85c", "#4cae4c"),
    "arrow-button-dark-off": ("#433e40", "#343031", "#292526", "#2e2a2b"),
    "arrow-button-light-off": ("#a8a8a8", "#d6d6d6", "#c0c0c0", "#cbcbcb"),
}
UP = ["..#..", ".###.", "#####"]
INK = "#0d1a0d"


def rgb(color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    return *(int(color[i:i + 2], 16) for i in (1, 3, 5)), alpha


def frame(edge: str, first: str | tuple, last: str | tuple, inside: str | None) -> Image.Image:
    """`first` and `last` can be (color, how much of 255), for frames with a see-through middle (inside=None)."""
    img = Image.new("RGBA", (8, 8), rgb(inside) if inside else (0, 0, 0, 0))
    for i in range(8):
        for at, color in (((i, 6), last), ((6, i), last), ((i, 1), first), ((1, i), first)):
            img.putpixel(at, rgb(color) if isinstance(color, str) else rgb(*color))
    for i in range(8):
        for at in ((i, 0), (i, 7), (0, i), (7, i)):
            img.putpixel(at, rgb(edge))
    return img


def enlarged(img: Image.Image, times: int = 1) -> Image.Image:
    size = (img.width * BIG * times, img.height * BIG * times)
    return img.resize(size, Image.Resampling.NEAREST)


def checks(shape: str) -> list[tuple[str, bool]]:
    """Which looks a shape needs: a dash ("some") is never empty."""
    looks = [("on", True), ("disabled-dark", True), ("disabled-light", True)]
    if shape != "some":
        looks += [(f"{look}-{mode}", False) for look in ("off", "hot", "disabled") for mode in ("dark", "light")]
    return looks


def pictures() -> dict[str, Image.Image]:
    """Every picture, by its file name."""
    out = {name: enlarged(frame(*colors)) for name, colors in {**FIELDS, **BUTTONS}.items()}
    for name, (edge, first, last) in frames.FRAMES.items():
        out[f"frame-{name}"] = enlarged(frame(edge, first, last, None))
    for shape in frames.MARKS:
        for look, marked in checks(shape):
            img = Image.new("RGBA", (frames.SIDE, frames.SIDE), (0, 0, 0, 0))
            for y, row in enumerate(frames.check_pixels(shape, look, marked)):
                for x, color in enumerate(row):
                    if color:
                        img.putpixel((x, y), rgb(color))
            out[f"{shape}-{look}{'-on' if marked and look != 'on' else ''}"] = enlarged(img)
    for name, art in (("spin-up", UP), ("spin-down", UP[::-1])):
        img = Image.new("RGBA", (5, 3), (0, 0, 0, 0))
        for y, row in enumerate(art):
            for x, ch in enumerate(row):
                if ch == "#":
                    img.putpixel((x, y), rgb(INK))
        out[name] = enlarged(img)
        out[f"{name}@2x"] = enlarged(img, 2)
    return out


def main() -> None:
    for name, img in pictures().items():
        img.save(OUT / f"{name}.png")


if __name__ == "__main__":
    main()
