"""1.3.0 in the window: the Launch button, the Launch dialog, a running game, crashes, Java & Memory settings."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from craftd.gui.main_window import MainWindow  # noqa: E402
from craftd.gui.play import CrashedDialog, LaunchDialog  # noqa: E402
from craftd.settings import Settings  # noqa: E402
from test_launch import fake_java, signed_in  # noqa: E402


def qapp():
    return QApplication.instance() or QApplication([])


def wait(cond, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        qapp().processEvents()
        if cond():
            return True
        time.sleep(0.02)
    raise AssertionError("timed out")


def non_blocking_exec(monkeypatch, record=None):
    """LaunchDialog.exec() without blocking: show it and wait until it's done (game started or failed)."""
    def fake_exec(self):
        self.show()
        wait(lambda: self.game is not None or self.error is not None or not self.isVisible())
        if record is not None:
            record.append(self)
        return 1 if self.game else 0
    monkeypatch.setattr(LaunchDialog, "exec", fake_exec)


def window(app, inst):
    win = MainWindow(app)
    win.resize(1100, 700)
    win.show()
    win.refresh_instances(select_id=inst.id)
    wait(lambda: not win.runner.active)
    return win


def test_launch_button_for_every_loader(app):
    qapp()
    win = None
    for loader in ("vanilla", "fabric", "quilt", "neoforge", "forge"):
        inst = app.manager.create(f"{loader} 26.3", "26.3", loader)
        if win is None:
            win = window(app, inst)
        win.refresh_instances(select_id=inst.id)
        assert win.launch_btn.text() == "▶ Launch" and win.launch_btn.isEnabled(), loader


def test_launch_runs_the_game_then_notices_it_closed(app, tmp_path, monkeypatch):
    qapp()
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    inst = app.manager.create("Vanilla", "26.3", "vanilla")
    win = window(app, inst)
    dialogs = []
    non_blocking_exec(monkeypatch, dialogs)
    win.launch()
    assert dialogs[0].bar.value() == 1000
    assert inst.id in win.running and win.launch_btn.text() == "⏹ Stop"
    assert "is running" in win.statusBar().currentMessage()
    wait(lambda: inst.id not in win.running)  # the fake game exits right away; the timer notices
    assert win.launch_btn.text() == "▶ Launch" and "Minecraft closed" in win.statusBar().currentMessage()
    assert (inst.game_dir / "args.json").is_file()


def test_double_click_launches(app, tmp_path, monkeypatch):
    qapp()
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    inst = app.manager.create("Vanilla", "26.3", "vanilla")
    win = window(app, inst)
    non_blocking_exec(monkeypatch)
    row = next(i for i in range(win.list.count()) if win.list.item(i).text() == "Vanilla")
    win._tile_double_clicked(win.list.item(row))
    wait(lambda: (inst.game_dir / "args.json").is_file())


def test_a_crash_offers_crash_help(app, tmp_path, monkeypatch):
    qapp()
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path, exit_code=1))
    inst = app.manager.create("Vanilla", "26.3", "vanilla")
    win = window(app, inst)
    non_blocking_exec(monkeypatch)
    shown = []
    monkeypatch.setattr(CrashedDialog, "exec", lambda self: (shown.append(self), CrashedDialog.CRASH_HELP)[1])
    win.launch()
    wait(lambda: shown)
    assert win.tabs.currentWidget() is win.logs_tab and win.logs_tab.showing_crash_help()
    assert "exit code 1" in win.statusBar().currentMessage()


def test_stopping_the_game(app, tmp_path, monkeypatch):
    qapp()
    signed_in(app)
    script = tmp_path / "slow_java.py"
    script.write_text("import time\ntime.sleep(30)\n")
    import sys
    launcher = tmp_path / ("slow.bat" if os.name == "nt" else "slow")
    if os.name == "nt":
        launcher.write_text(f'@"{sys.executable}" "{script}" %*\n')
    else:
        launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}"\n')
        launcher.chmod(0o755)
    app.settings.java_path = str(launcher)
    inst = app.manager.create("Vanilla", "26.3", "vanilla")
    win = window(app, inst)
    non_blocking_exec(monkeypatch)
    win.launch()
    assert inst.id in win.running
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    crashed = []
    monkeypatch.setattr(CrashedDialog, "exec", lambda self: crashed.append(self) or 0)
    win.launch_or_stop()
    wait(lambda: inst.id not in win.running)
    assert not crashed  # stopping it yourself isn't a crash


def test_launch_without_an_account_offers_sign_in(app, monkeypatch):
    qapp()
    inst = app.manager.create("Vanilla", "26.3", "vanilla")
    win = window(app, inst)
    dialogs = []
    non_blocking_exec(monkeypatch, dialogs)
    opened = []
    monkeypatch.setattr(win, "open_settings", lambda page="General": opened.append(page))
    win.launch()
    dlg = dialogs[0]
    assert dlg.needs_sign_in and "Sign in" in dlg.status.text() and dlg.bar.isHidden()
    assert [b.text() for b in dlg.buttons.buttons()][0] == "Sign In…"


def test_java_and_memory_settings(app):
    from craftd.gui.dialogs import SettingsDialog
    qapp()
    win = MainWindow(app)
    app.java.ensure("java-runtime-delta")
    dlg = SettingsDialog(app, win.themer, win, page="Java")
    assert dlg.java_auto.isChecked() and not dlg.java_path.isEnabled()
    dlg.java_custom.setChecked(True)
    dlg.java_path.setText("/opt/java/bin/java")
    dlg.jvm_args.setText("-XX:+UseZGC")
    dlg.max_mem.setValue(6144)
    dlg.min_mem.setValue(8192)  # can't be more than the maximum
    assert "6 GB" in dlg.mem_note.text()
    dlg._save()
    s = Settings.load(app.home)
    assert (s.java_path, s.jvm_args, s.max_memory_mb) == ("/opt/java/bin/java", "-XX:+UseZGC", 6144)
    assert s.min_memory_mb <= 6144
    again = SettingsDialog(app, win.themer, win, page="Java")
    again.java_auto.setChecked(True)
    again._save()
    assert Settings.load(app.home).java_path == ""  # Automatic clears the custom Java
