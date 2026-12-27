"""A layer over Craftd's whole window (1.8.0): the first-start setup and the guide."""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QWidget


class Cover(QWidget):
    """Covers the window and keeps the mouse and keyboard to itself while it's open. The window's own shortcuts
    check win.cover (main_window.py)."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        win.cover = self
        win.installEventFilter(self)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setGeometry(win.rect())

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.win and event.type() == QEvent.Type.Resize:
            self.setGeometry(self.win.rect())
        return False

    def open(self) -> None:
        self.setGeometry(self.win.rect())
        self.show()
        self.raise_()
        self.setFocus()

    def leave(self) -> None:
        """Close it and give the window back."""
        self.win.removeEventFilter(self)
        if self.win.cover is self:
            self.win.cover = None
        self.hide()
        self.deleteLater()
        self.win.list.setFocus()

    def window_closing(self) -> None:
        """Craftd is closing: stop anything still waiting."""

    def focusNextPrevChild(self, forward: bool) -> bool:  # noqa: N802
        """Tab stays inside, instead of going to the window underneath."""
        stops = [w for w in self.findChildren(QWidget) if w.isVisibleTo(self) and w.isEnabled()
                 and w.focusPolicy() & Qt.FocusPolicy.TabFocus]
        if not stops:
            return True
        here = self.focusWidget()
        at = stops.index(here) if here in stops else (-1 if forward else 0)
        reason = Qt.FocusReason.TabFocusReason if forward else Qt.FocusReason.BacktabFocusReason
        stops[(at + (1 if forward else -1)) % len(stops)].setFocus(reason)
        return True

    # nothing falls through to the window underneath
    def mousePressEvent(self, event) -> None:  # noqa: N802
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        event.accept()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        event.accept()

    def wheelEvent(self, event) -> None:  # noqa: N802
        event.accept()

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        event.accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        event.accept()
