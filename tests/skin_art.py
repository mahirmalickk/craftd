"""An original test skin drawn in code (an adventurer), for tests and screenshots. Not Mojang's art."""

from PySide6.QtGui import QColor, QImage

from craftd.gui.skinview import boxes, faces


def adventurer(slim: bool = False, shirt: str = "#3f8f4a") -> QImage:
    img = QImage(64, 64, QImage.Format.Format_ARGB32)
    img.fill(0)
    skin, hair, pants, shoes, belt = QColor("#c98e68"), QColor("#4a2f1b"), QColor("#2f4f8f"), QColor("#4b4b4b"), \
        QColor("#6b4a2a")
    shirt_c = QColor(shirt)

    def paint(part, layer, fn):
        for box in boxes(slim):
            if box.part == part and box.layer == layer:
                for f in faces(box):
                    x, y, w, h = f.rect
                    for i in range(w):
                        for j in range(h):
                            c = fn(f.name, i, j, w, h)
                            if c is not None:
                                img.setPixelColor(x + i, y + j, c)

    def head(face, i, j, w, h):
        if face == "top" or (face in ("back", "right", "left") and j < 5) or (face == "front" and j < 2):
            return hair
        if face == "front" and j == 4 and i in (1, 2, 5, 6):
            return QColor("#ffffff") if i in (1, 6) else QColor("#2b4fa0")
        if face == "front" and j == 6 and 2 <= i <= 5:
            return QColor("#8a4f3a")
        return skin

    paint("head", "base", head)
    paint("body", "base", lambda f, i, j, w, h: belt if j == 10 else shirt_c)
    for arm in ("right_arm", "left_arm"):
        paint(arm, "base", lambda f, i, j, w, h: skin if (j >= 4 or f == "bottom") and f != "top" else shirt_c)
    for leg in ("right_leg", "left_leg"):
        paint(leg, "base", lambda f, i, j, w, h: shoes if j >= 10 or f == "bottom" else pants)
    # a hat brim on the outer layer
    paint("head", "outer", lambda f, i, j, w, h: QColor("#7a5230") if f in ("front", "back", "right", "left")
          and j == 0 or f == "top" else None)
    return img
