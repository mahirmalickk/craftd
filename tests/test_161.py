"""1.6.1: playtime (per instance and in total, like Prism), last played, Play Last, pins and keyboard shortcuts."""

import json
import os
import time
from datetime import datetime
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import craftd.gui.main_window as mw  # noqa: E402
from craftd.activity import Activity, duration, when  # noqa: E402
from craftd.gui.grid import ENTRY_ROLE, PIN_ROLE, PLAYED_ROLE  # noqa: E402
from craftd.gui.main_window import MainWindow  # noqa: E402

HOUR = 3600
DAY = 86400


def qapp():
    return QApplication.instance() or QApplication([])


def spin(n=5):
    for _ in range(n):
        qapp().processEvents()


@pytest.fixture(autouse=True)
def no_launchers(monkeypatch):
    monkeypatch.setattr(mw, "available", lambda settings: {})


def prism_instance(tmp_path, name="My Prism Pack", played=None, launched=None):
    root = tmp_path / "PrismLauncher" / "instances" / name.replace(" ", "")
    (root / "minecraft" / "mods").mkdir(parents=True)
    cfg = f"[General]\nname={name}\n"
    if played is not None:
        cfg += f"totalTimePlayed={played}\nlastTimePlayed=120\n"
    if launched is not None:
        cfg += f"lastLaunchTime={int(launched * 1000)}\n"
    (root / "instance.cfg").write_text(cfg)
    (root / "mmc-pack.json").write_text(json.dumps({"components": [
        {"uid": "net.minecraft", "version": "26.2"},
        {"uid": "net.fabricmc.fabric-loader", "version": "0.17.0"}]}))
    return root


@pytest.fixture
def three(app, tmp_path):
    a = app.manager.create("Beta World", "26.3", "fabric")
    b = app.manager.create("Alpha Pack", "26.2", "vanilla")
    linked = app.manager.link_prism(prism_instance(tmp_path, played=2 * HOUR, launched=time.time() - 3 * DAY))
    return a, b, linked


def window(app, layout="craftd"):
    qapp()
    app.settings.layout = layout
    win = MainWindow(app)
    win.resize(1200, 760)
    win.show()
    QTest.qWaitForWindowActive(win, 2000)  # shortcuts only reach the active window
    spin()
    return win


def ids(win):
    return [win.list.item(i).data(ENTRY_ROLE)[1] for i in range(win.list.count())]


class FakeGame:
    def __init__(self, inst, started, code=None):
        self.started, self.code, self.stopped_by_user = started, code, False
        self.plan = SimpleNamespace(inst=inst, log_path="latest.log")

    def poll(self):
        return self.code


# ---- the store ----------------------------------------------------------------------------------------------
def test_sessions_add_up_and_are_saved(app, three):
    a, b, _ = three
    act = app.activity
    t0 = time.time() - 2 * HOUR
    act.started(a.id, t0)
    assert act.last == a.id and act.last_played(a) == t0 and act.played(a) == 0
    assert act.finished(a.id, t0, t0 + 90 * 60) == 90 * 60
    act.finished(a.id, t0 + DAY, t0 + DAY + 30 * 60)
    assert act.played(a) == 2 * HOUR and act.last_played(a) == t0 + DAY
    assert act.played(a, running_since=time.time() - 600) == 2 * HOUR + 600  # a game running now counts
    again = Activity(app.home)  # saved
    assert again.played(a) == 2 * HOUR and again.last == a.id and again.played(b) == 0
    assert again.total([a, b]) == 2 * HOUR


def test_prism_instances_include_prisms_own_playtime(app, three):
    a, b, linked = three
    act = app.activity
    assert act.played(linked) == 2 * HOUR  # recorded by Prism
    assert when(act.last_played(linked)) == "3 days ago"
    act.finished(linked.id, time.time() - 600, time.time())
    assert act.played(linked) == 2 * HOUR + 600 and when(act.last_played(linked)) == "today"
    cfg = linked.root / "instance.cfg"
    cfg.write_text(cfg.read_text().replace("totalTimePlayed=7200", "totalTimePlayed=10800"))
    os.utime(cfg, (time.time() + 5, time.time() + 5))  # Prism played it more since
    assert act.played(linked) == 3 * HOUR + 600
    assert "totalTimePlayed=10800" in cfg.read_text()  # Craftd never writes Prism's files


def test_pins_forget_and_rekey(app, three):
    a, b, _ = three
    act = app.activity
    act.set_pinned(a.id, True)
    act.finished(a.id, 0, 60)
    act.started(a.id)
    assert Activity(app.home).pinned(a.id)
    act.rekey(a.id, "moved-id")
    assert act.pinned("moved-id") and not act.pinned(a.id) and act.last == "moved-id"
    act.forget("moved-id")
    again = Activity(app.home)
    assert not again.pinned("moved-id") and again.last is None and "moved-id" not in again.entries


def test_bad_activity_file(app):
    (app.home / "activity.json").write_text("{nope")
    assert Activity(app.home).entries == {}
    (app.home / "activity.json").write_text(json.dumps({"instances": {"x": {"seconds": "lots", "pinned": "yes"},
                                                                       "y": "no", "z": {"seconds": 61.7}}}))
    act = Activity(app.home)
    assert act.entries["x"] == {"seconds": 0, "last_played": None, "pinned": False}
    assert act.entries["z"]["seconds"] == 61 and "y" not in act.entries


def test_words():
    assert duration(0) == "" and duration(30) == "under a minute" and duration(45 * 60) == "45m"
    assert duration(12 * HOUR + 40 * 60) == "12h 40m" and duration(130 * HOUR) == "130h 0m"
    now = datetime(2026, 12, 15, 15, 0).timestamp()
    assert when(None) == ""
    assert when(datetime(2026, 12, 15, 1, 0).timestamp(), now) == "today"
    assert when(datetime(2026, 12, 14, 23, 0).timestamp(), now) == "yesterday"
    assert when(datetime(2026, 12, 11, 9, 0).timestamp(), now) == "4 days ago"
    assert when(datetime(2026, 12, 2, 9, 0).timestamp(), now) == "on Dec 2"
    assert when(datetime(2025, 7, 4, 9, 0).timestamp(), now) == "on Jul 4, 2025"


# ---- the window -----------------------------------------------------------------------------------------------
def test_a_game_session_is_recorded(app, three):
    a, *_ = three
    win = window(app)
    win.refresh_instances(select_id=a.id)
    assert "Not played yet" in win.subtitle.fullText()
    started = time.time() - 95 * 60
    win.running[a.id] = FakeGame(a, started)
    app.activity.started(a.id, started)
    win._check_games()  # still running: counts up
    assert "Played 1h 35m · playing now" in win.played_text(a)
    assert "Beta World: played 1h 35m" in win.playtime_label.fullText()
    win.running[a.id].code = 0
    win._check_games()  # closed
    assert a.id not in win.running and app.activity.played(a) >= 95 * 60
    assert "played 1h 35m" in win.statusBar().currentMessage()
    assert "Played 1h 35m" in win.subtitle.fullText() and f"last played {when(app.activity.last_played(a))}" in win.played_text(a)
    assert win.playtime_label.fullText().endswith("Total playtime: 3h 35m")  # + Prism's 2h


def test_closing_craftd_mid_game_keeps_the_time(app, three):
    a, *_ = three
    win = window(app)
    win.running[a.id] = FakeGame(a, time.time() - 20 * 60)
    win.close()
    assert Activity(app.home).played(a) >= 20 * 60


def test_playtime_in_each_layout(app, three):
    a, b, linked = three
    app.activity.finished(a.id, time.time() - 3 * HOUR, time.time() - HOUR)
    day = when(app.activity.last_played(a))  # "today", or "yesterday" when the test runs just after midnight
    win = window(app, "classic")
    win.refresh_instances(select_id=a.id)
    assert win.shell.played.text() == f"Played 2h 0m\nlast played {day}"
    win.refresh_instances(select_id=b.id)
    assert win.shell.played.text() == "Not played yet"
    app.settings.layout = "rail"
    win.apply_layout()
    played = {win.list.item(i).data(ENTRY_ROLE)[1]: win.list.item(i).data(PLAYED_ROLE) for i in range(win.list.count())}
    assert played[a.id] == f"2h 0m · {day}" and played[linked.id] == "2h 0m · 3 days ago" and played[b.id] == ""
    tips = {win.list.item(i).data(ENTRY_ROLE)[1]: win.list.item(i).toolTip() for i in range(win.list.count())}
    assert "Played 2h 0m · last played 3 days ago" in tips[linked.id]
    win.grab()


def test_sort_by_last_played(app, three):
    a, b, linked = three
    app.activity.started(b.id, time.time() - HOUR)  # Alpha: an hour ago; Prism pack: 3 days ago; Beta: never
    for layout in ("rail", "classic"):
        win = window(app, layout)
        win.shell.sort.setCurrentIndex(win.shell.sort.findData("played"))
        assert ids(win) == [b.id, linked.id, a.id], layout
        win.close()


def test_pins(app, three, monkeypatch):
    a, b, linked = three
    win = window(app)
    order = ids(win)
    win.refresh_instances(select_id=linked.id)
    texts = [x.text() for x in win.instance_menu(linked).actions()]
    assert "Pin to Top" in texts
    next(x for x in win.instance_menu(linked).actions() if x.text() == "Pin to Top").trigger()
    assert ids(win)[0] == linked.id and win.list.item(0).data(PIN_ROLE)
    assert "Unpin" in [x.text() for x in win.instance_menu(linked).actions()]
    assert "Pinned to the top" in win.list.item(0).toolTip()
    for layout in ("classic", "rail"):  # pinned first everywhere, whatever the sort
        app.settings.layout = layout
        win.apply_layout()
        assert ids(win)[0] == linked.id
        win.grab()
    win.toggle_pin(linked)
    assert sorted(ids(win)) == sorted(order) and not app.activity.pinned(linked.id)
    # deleting forgets it
    app.activity.set_pinned(a.id, True)
    win.refresh_instances(select_id=a.id)
    monkeypatch.setattr(mw.QMessageBox, "question", lambda *x, **k: mw.QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(mw.QFile, "moveToTrash", lambda path: True)
    win.delete_instance()
    assert a.id not in Activity(app.home).entries


def test_play_last(app, three, monkeypatch):
    a, b, linked = three
    win = window(app)
    launched = []
    monkeypatch.setattr(win, "launch", lambda inst=None: launched.append(inst.id))
    assert win.play_last_instance().id == linked.id  # Prism played it 3 days ago
    assert win.play_last_btn.isVisible() and win.play_last_btn.text() == "▶ My Prism Pack"
    app.activity.started(b.id)
    win.refresh_instances()
    assert win.play_last_btn.text() == "▶ Alpha Pack" and "Ctrl+L" in win.play_last_btn.toolTip()
    win.play_last_btn.click()
    assert launched == [b.id] and win.current().id == b.id
    win.running[b.id] = FakeGame(b, time.time())
    win._update_play_last()
    assert not win.play_last_btn.isEnabled() and win.play_last_btn.text() == "Playing Alpha Pack"
    win.running.clear()
    for layout in ("classic", "rail"):
        app.settings.layout = layout
        win.apply_layout()
        spin()
        b = win.play_last_btn
        assert b.isVisible(), (layout, b.isHidden(), b.parent() is win.parking, b.parent(), win.isVisible())


def test_no_play_last_before_playing(app):
    app.manager.create("Fresh", "26.3", "vanilla")
    win = window(app)
    assert win.play_last_instance() is None and not win.play_last_btn.isVisible()


# ---- keyboard shortcuts ---------------------------------------------------------------------------------------
def test_window_shortcuts(app, three, monkeypatch):
    a, b, linked = three
    win = window(app, "rail")
    calls = []
    monkeypatch.setattr(win, "new_instance", lambda *x: calls.append("new"))
    monkeypatch.setattr(win, "open_settings", lambda *x: calls.append("settings"))
    monkeypatch.setattr(win, "launch", lambda inst=None: calls.append(("launch", inst.id)))
    QTest.keyClick(win, Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(win, Qt.Key.Key_Comma, Qt.KeyboardModifier.ControlModifier)
    assert "new" in calls and "settings" in calls
    win.shell.instance_clicked(a)
    assert win.shell.page == "instance"
    QTest.keyClick(win, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)  # Ctrl+F: back to the cards, searching
    assert win.shell.page == "instances" and win.search.hasFocus()
    QTest.keyClicks(win.search, "alpha")
    assert ids(win) == [b.id]
    QTest.keyClick(win, Qt.Key.Key_Escape)  # Esc clears the search
    assert win.search.text() == "" and len(ids(win)) == 3
    win.shell.instance_clicked(a)
    QTest.keyClick(win, Qt.Key.Key_Escape)  # …and leaves an instance's page
    assert win.shell.page == "instances"
    app.activity.started(linked.id)
    win.refresh_instances()
    QTest.keyClick(win, Qt.Key.Key_L, Qt.KeyboardModifier.ControlModifier)
    assert ("launch", linked.id) in calls


def test_grid_shortcuts(app, three, monkeypatch):
    a, b, linked = three
    folder = app.folders.create("Old ones")
    app.folders.move(b.id, folder.id)
    win = window(app)
    calls = []
    monkeypatch.setattr(win, "launch_or_stop", lambda inst=None: calls.append(("play", inst.id)))
    monkeypatch.setattr(win, "rename_instance", lambda: calls.append("rename"))
    monkeypatch.setattr(win, "remove_instance", lambda: calls.append("remove"))
    win.list.setFocus()
    win.refresh_instances(select_id=a.id)
    QTest.keyClick(win.list, Qt.Key.Key_Return)
    QTest.keyClick(win.list, Qt.Key.Key_F2)
    QTest.keyClick(win.list, Qt.Key.Key_Delete)
    assert calls == [("play", a.id), "rename", "remove"]
    row = next(n for n, e in enumerate(win.entries) if e[0] == "folder")
    win.list.setCurrentRow(row)
    QTest.keyClick(win.list, Qt.Key.Key_Return)  # Enter on a folder opens it
    assert win.open_folder_id == folder.id
    QTest.keyClick(win, Qt.Key.Key_Escape)  # Esc: back out
    assert win.open_folder_id is None
    win.search.setFocus()  # typing elsewhere doesn't trigger them
    QTest.keyClick(win.search, Qt.Key.Key_Delete)
    assert calls.count("remove") == 1


def test_ctrl_f_in_the_craftd_layout(app, three):
    win = window(app)
    QTest.keyClick(win, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert "Classic and Rail" in win.statusBar().currentMessage()


def test_grid_keys_stay_with_the_grid(app, three, monkeypatch):
    """Delete or Esc in the Mods list is the Mods list's, even while the grid had the focus last (it once deleted
    the whole instance)."""
    from fake_modrinth import make_jar
    a, *_ = three
    (a.mods_dir / "x-1.0.jar").write_bytes(make_jar("x", "X", "1.0"))
    win = window(app)
    win.refresh_instances(select_id=a.id)
    end = time.time() + 10
    while (win.runner.active or not win.mods_tab.table.mods) and time.time() < end:  # the Mods list loads
        spin()
        time.sleep(0.01)
    calls = []
    monkeypatch.setattr(win, "remove_instance", lambda: calls.append("remove"))
    monkeypatch.setattr(win, "go_back", lambda: calls.append("back"))
    win.list.setFocus()
    table = win.mods_tab.table
    QTest.keyClick(table, Qt.Key.Key_Delete)
    table.set_checked([0], True)
    QTest.keyClick(table, Qt.Key.Key_Escape)  # the Mods list's Esc: clear the checks
    assert calls == [] and a.root.exists() and not table.checked
    QTest.keyClick(table, Qt.Key.Key_Escape)  # nothing left for it there: the window's Esc
    assert calls == ["back"]
    calls.clear()
    QTest.keyClick(win.list, Qt.Key.Key_Delete)  # sent to the grid itself: its Delete
    assert calls == ["remove"]
