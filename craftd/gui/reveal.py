"""The setup's "one by one" animation (1.8.0): the old step fades out, then each row of the new one fades in and
rises a little, just after the row above it.

It plays with pictures of both steps, on top of the new step, which is already in place: a click during the
animation goes to the real button."""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from . import pixelart, theme

# "A little slower" in the mockup Mahir picked: one and a half times the first version's times
OUT_MS, WAIT_MS, ROW_MS, BAR_MS = 135, 90, 270, 360
GAP_MS, GAPS_MS = 52, 360  # between rows; with many rows, all the gaps together
RISE = 10


def ease(t: float) -> float:
    """Fast at first, then settling (an ease-out)."""
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 3


def row_delay(n: int, rows: int) -> float:
    return WAIT_MS + n * min(GAP_MS, GAPS_MS / max(1, rows))


def total_ms(rows: int) -> int:
    return round(max(BAR_MS, row_delay(max(0, rows - 1), rows) + ROW_MS))


class Reveal(QWidget):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.old, self.new = QPixmap(), QPixmap()
        self.rows: list[QRect] = []
        self.elapsed = 0.0
        self.anim = QVariantAnimation(self)
        self.anim.valueChanged.connect(self._tick)
        self.anim.finished.connect(self.hide)
        self.hide()

    @property
    def playing(self) -> bool:
        return self.anim.state() == QVariantAnimation.State.Running

    def play(self, old: QPixmap, new: QPixmap, rows: list[QRect]) -> None:
        self.anim.stop()
        if not pixelart.animations_enabled():  # Windows' "Animation effects" is off
            self.hide()
            return
        self.old, self.new, self.rows, self.elapsed = old, new, rows, 0.0
        ms = total_ms(len(rows))
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(float(ms))
        self.anim.setDuration(ms)
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.anim.start()

    def update_new(self, new: QPixmap, rows: list[QRect]) -> None:
        """The step changed while it was coming in (its list loaded): carry on with the new picture."""
        if self.playing:
            self.new, self.rows = new, rows
            self.update()

    def finish(self) -> None:
        self.anim.stop()
        self.hide()

    def _tick(self, value) -> None:
        self.elapsed = float(value)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.color("bg")))
        if self.elapsed < OUT_MS:
            p.setOpacity(1 - (self.elapsed / OUT_MS) ** 2)
            p.drawPixmap(0, 0, self.old)
        dpr = self.new.devicePixelRatio()
        for n, row in enumerate(self.rows):
            t = ease((self.elapsed - row_delay(n, len(self.rows))) / ROW_MS)
            if t <= 0:
                continue
            p.setOpacity(t)
            source = QRect(round(row.x() * dpr), round(row.y() * dpr), round(row.width() * dpr),
                           round(row.height() * dpr))
            p.drawPixmap(row.translated(0, round(RISE * (1 - t))), self.new, source)
        p.end()
