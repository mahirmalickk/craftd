"""Windows notifications (1.9.0): only while Craftd is minimized or behind another window, and only the kinds that are
ticked in Settings → General. Clicking one brings Craftd back."""

from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from ..log import log

KINDS = {"installs": "notify_installs", "crashes": "notify_crashes", "updates": "notify_updates"}
SHOWN_FOR = 12_000  # ms: Windows only shows a notification while its app has an icon by the clock


class Notifier:
    def __init__(self, window):
        self.window = window
        self.tray: QSystemTrayIcon | None = None
        self.hide = QTimer(window, singleShot=True, interval=SHOWN_FOR)
        self.hide.timeout.connect(self._gone)

    def in_front(self) -> bool:
        return not self.window.isMinimized() \
            and QApplication.applicationState() == Qt.ApplicationState.ApplicationActive

    def __call__(self, kind: str, title: str, text: str) -> bool:
        """Show one, if it's wanted and you aren't looking at Craftd already. True if it was shown."""
        if not getattr(self.window.app.settings, KINDS[kind], False) or self.in_front():
            return False
        QApplication.alert(self.window)  # its taskbar button lights up as well
        return self._show(title, text)

    def _show(self, title: str, text: str) -> bool:
        if not QSystemTrayIcon.isSystemTrayAvailable() or not QSystemTrayIcon.supportsMessages():
            return False
        if self.tray is None:
            self.tray = QSystemTrayIcon(self.window.windowIcon(), self.window)
            self.tray.setToolTip("Craftd")
            self.tray.messageClicked.connect(self.bring_back)
            self.tray.activated.connect(lambda _why: self.bring_back())
        self.tray.show()
        self.tray.showMessage(title, text, self.window.windowIcon(), SHOWN_FOR - 2000)
        self.hide.start()
        log.info("Notification: %s", title)
        return True

    def bring_back(self) -> None:
        self._gone()
        w = self.window
        w.setWindowState(w.windowState() & ~Qt.WindowState.WindowMinimized)
        w.show()
        w.raise_()
        w.activateWindow()

    def hide_now(self) -> None:
        self._gone()

    def _gone(self) -> None:
        self.hide.stop()
        if self.tray is not None:
            self.tray.hide()
