"""1.6.3: per-instance settings, Launch As, joining a world or server at launch, commands, and the game log."""

import copy
import json
import os
import sys
import time
from pathlib import Path

import pytest

from craftd.accounts import Account
from craftd.instance_settings import InstanceSettings, InstanceSettingsStore, from_prism
from craftd.launch import (LaunchError, LaunchOptions, build_command, quick_play_support, run_command,
                           run_post_exit, split_address)
from tests.test_launch import ACC, fake_java, run, signed_in

QUICK = [{"rules": [{"action": "allow", "features": {"is_quick_play_singleplayer": True}}],
          "value": ["--quickPlaySingleplayer", "${quickPlaySingleplayer}"]},
         {"rules": [{"action": "allow", "features": {"is_quick_play_multiplayer": True}}],
          "value": ["--quickPlayMultiplayer", "${quickPlayMultiplayer}"]}]


def details_with_quick_play(app):
    app.games.download("26.3")
    d = copy.deepcopy(app.games.version_details("26.3"))
    d["arguments"]["game"] += QUICK
    return d


def command(app, details, tmp_path, join, version="26.3"):
    return build_command(details, version=version, java=Path("j"), game_dir=tmp_path, games=app.games,
                         natives_dir=tmp_path, account=ACC, options=LaunchOptions(), os_id="linux", arch="x86_64",
                         os_ver="6", join=join)


# ---- the store -------------------------------------------------------------------------------------------------
def test_settings_store_round_trip_and_cleanup(tmp_path):
    store = InstanceSettingsStore(tmp_path)
    s = InstanceSettings(memory=True, max_memory_mb=6144, join="server", join_server="play.example.net")
    store.set("a", s)
    again = InstanceSettingsStore(tmp_path)
    assert again.entries["a"] == s
    (tmp_path / "instance-settings.json").write_text(json.dumps(
        {"instances": {"b": {"memory": "yes", "max_memory_mb": 2048, "join": "moon", "width": 5, "nope": 1},
                       "c": "bad"}}))
    again.load()
    b = again.entries["b"]
    assert b.memory is False and b.max_memory_mb == 2048 and b.join == "" and b.width == 320
    assert "c" not in again.entries
    again.rekey("b", "z")
    assert "z" in InstanceSettingsStore(tmp_path).entries
    again.forget("z")
    assert "z" not in InstanceSettingsStore(tmp_path).entries


def test_removed_account_goes_back_to_the_active_one(tmp_path):
    store = InstanceSettingsStore(tmp_path)
    store.set("a", InstanceSettings(account="u1"))
    store.set("b", InstanceSettings(account="u2"))
    store.account_removed("u1")
    assert store.entries["a"].account == "" and store.entries["b"].account == "u2"


def test_prism_overrides_come_in(tmp_path):
    (tmp_path / "instance.cfg").write_text(
        "[General]\nOverrideMemory=true\nMaxMemAlloc=8192\nMinMemAlloc=1024\nOverrideJavaArgs=true\n"
        "JvmArgs=-XX:+UseZGC\nOverrideWindow=true\nMinecraftWinWidth=1600\nMinecraftWinHeight=900\n"
        "OverrideCommands=true\nPreLaunchCommand=echo hi\nPostExitCommand=\nJoinServerOnLaunch=true\n"
        "JoinServerOnLaunchAddress=mc.example.org\n")
    s = from_prism(tmp_path)
    assert (s.memory, s.max_memory_mb, s.min_memory_mb) == (True, 8192, 1024)
    assert s.java and s.jvm_args == "-XX:+UseZGC" and s.java_path == ""
    assert (s.width, s.height) == (1600, 900) and s.pre_launch == "echo hi"
    assert s.joining() == ("server", "mc.example.org")
    (tmp_path / "instance.cfg").write_text("[General]\nOverrideMemory=false\nMaxMemAlloc=8192\n")
    assert from_prism(tmp_path) is None


def test_instance_options_win_over_craftds(app):
    inst = app.manager.create("Big", "26.3", "vanilla")
    app.settings.max_memory_mb, app.settings.jvm_args = 4096, "-Dglobal=1"
    assert app.launcher.options(inst).max_memory_mb == 4096
    app.instance_settings.set(inst.id, InstanceSettings(memory=True, max_memory_mb=8192, min_memory_mb=9000,
                                                        window=True, width=1600, height=900))
    o = app.launcher.options(inst)
    assert (o.max_memory_mb, o.min_memory_mb, o.width, o.height) == (8192, 8192, 1600, 900)
    assert o.jvm_args == "-Dglobal=1"  # Java wasn't overridden
    app.instance_settings.set(inst.id, InstanceSettings(java=True, jvm_args=""))
    assert app.launcher.options(inst).jvm_args == ""  # overridden with nothing


# ---- joining ---------------------------------------------------------------------------------------------------
def test_addresses():
    assert split_address("play.example.net") == ("play.example.net", "25565")
    assert split_address(" play.example.net:25566 ") == ("play.example.net", "25566")
    assert split_address("[::1]:25570") == ("::1", "25570")
    assert split_address("minecraft://mc.example.org") == ("mc.example.org", "25565")


def test_quick_play_world_and_server(app, tmp_path):
    d = details_with_quick_play(app)
    assert quick_play_support(d) == {"world", "server"}
    cmd = command(app, d, tmp_path, ("world", "My World"))
    assert cmd[cmd.index("--quickPlaySingleplayer") + 1] == "My World" and "--quickPlayMultiplayer" not in cmd
    cmd = command(app, d, tmp_path, ("server", "mc.example.org:25566"))
    assert cmd[cmd.index("--quickPlayMultiplayer") + 1] == "mc.example.org:25566" and "--server" not in cmd
    assert "--quickPlaySingleplayer" not in command(app, d, tmp_path, None)


def test_older_versions_join_servers_with_server_and_port(app, tmp_path):
    app.games.download("26.3")
    d = app.games.version_details("26.3")  # no Quick Play here
    assert quick_play_support(d) == set()
    cmd = command(app, d, tmp_path, ("server", "mc.example.org:25570"))
    assert cmd[-4:] == ["--server", "mc.example.org", "--port", "25570"]
    app.games.download("1.12.2")
    old = command(app, app.games.version_details("1.12.2"), tmp_path, ("server", "mc.example.org"), "1.12.2")
    assert old[-4:] == ["--server", "mc.example.org", "--port", "25565"]
    assert "--server" not in command(app, d, tmp_path, ("world", "W"))  # a world needs Quick Play


def test_prepare_joins_and_explains_when_it_cant(app, tmp_path):
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    inst = app.manager.create("V", "26.3", "vanilla")
    app.instance_settings.set(inst.id, InstanceSettings(join="world", join_world="Base"))
    plan = app.launcher.prepare(inst)
    assert plan.joining is None and "isn't in this instance" in plan.notes[0]
    (inst.game_dir / "saves" / "Base").mkdir(parents=True)
    (inst.game_dir / "saves" / "Base" / "level.dat").write_bytes(b"x")
    plan = app.launcher.prepare(inst)
    assert plan.joining is None and "1.20" in plan.notes[0]  # the fake 26.3 has no Quick Play
    plan = app.launcher.prepare(inst, join=("server", "mc.example.org"))  # this once
    assert plan.joining == ("server", "mc.example.org") and "--server" in plan.command and not plan.notes


# ---- accounts --------------------------------------------------------------------------------------------------
def test_launch_as_another_account_keeps_the_active_one(app, tmp_path):
    signed_in(app)
    alt = Account(uuid="22" * 16, name="MahirAlt", refresh_token="r2", mc_token="ALT", mc_expires=time.time() + 86400)
    app.accounts.add(alt, make_active=False)
    app.settings.java_path = str(fake_java(tmp_path))
    inst = app.manager.create("V", "26.3", "vanilla")
    assert app.launcher.prepare(inst).account_name == "Mahir"
    plan = app.launcher.prepare(inst, account=alt.uuid)
    assert plan.account_name == "MahirAlt" and app.accounts.active().name == "Mahir"
    app.instance_settings.set(inst.id, InstanceSettings(account=alt.uuid))
    assert app.launcher.prepare(inst).account_name == "MahirAlt"
    app.instance_settings.set(inst.id, InstanceSettings(account="33" * 16))
    with pytest.raises(LaunchError, match="isn't in Craftd anymore"):
        app.launcher.prepare(inst)


# ---- commands --------------------------------------------------------------------------------------------------
PY = f'"{sys.executable}"'


def test_run_command_fills_in_variables_and_times_out(tmp_path):
    code, out = run_command(f'{PY} -c "import os,sys; print(sys.argv[1], os.environ[\'INST_NAME\'])" $INST_NAME',
                            tmp_path, {"INST_NAME": "Survival"})
    assert code == 0 and out.split() == ["Survival", "Survival"]
    code, out = run_command(f'{PY} -c "import time; time.sleep(5)"', tmp_path, {}, timeout=0.5)
    assert code == -1 and "Stopped" in out


def test_commands_run_around_the_game(app, tmp_path):
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    inst = app.manager.create("Cmd", "26.3", "vanilla")
    before = f'{PY} -c "open(\'before.txt\', \'w\').write(\'$INST_MC_VERSION\'); print(\'getting ready\')"'
    after = f'{PY} -c "import os; open(\'after.txt\', \'w\').write(os.environ[\'INST_EXIT_CODE\'])"'
    app.instance_settings.set(inst.id, InstanceSettings(commands=True, pre_launch=before, post_exit=after))
    plan, game = run(app, inst)
    assert (inst.game_dir / "before.txt").read_text() == "26.3"
    assert run_post_exit(plan, game.poll()) == 0
    assert (inst.game_dir / "after.txt").read_text() == "0"
    log = plan.log_path.read_text()
    assert log.index("getting ready") < log.index("Setting user") < log.index("After-exit command")


def test_a_failing_before_command_stops_the_launch(app, tmp_path):
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    inst = app.manager.create("Cmd", "26.3", "vanilla")
    app.instance_settings.set(inst.id, InstanceSettings(
        commands=True, pre_launch=f'{PY} -c "import sys; print(\'no backup drive\'); sys.exit(3)"'))
    with pytest.raises(LaunchError, match="exit code 3") as err:
        app.launcher.prepare(inst)
    assert "no backup drive" in str(err.value)
    app.instance_settings.set(inst.id, InstanceSettings(commands=False, pre_launch="exit 3"))
    app.launcher.prepare(inst)  # off: not run


# ---- the game log ----------------------------------------------------------------------------------------------
from craftd import gamelog  # noqa: E402


def test_log_levels():
    lines = ["Craftd 1.6.3 starting Minecraft",
             "[12:00:01] [Render thread/INFO]: Setting user: Mahir",
             "[12:00:02] [Render thread/WARN]: Missing sound for event",
             "[12:00:03] [Render thread/ERROR]: Couldn't load mod",
             "java.lang.IllegalStateException: broken",
             "\tat net.minecraft.client.Main.main(Main.java:10)",
             "Caused by: java.lang.NullPointerException",
             "\t... 4 more",
             "[14Dec2026 12:00:04.100] [main/DEBUG] [net.neoforged/]: Loading",
             "plain text",
             ""]
    assert gamelog.levels(lines) == ["", "info", "warn", "error", "error", "error", "error", "error", "debug", "", ""]


def test_log_sources_and_reading(tmp_path):
    game = tmp_path / "game"
    (game / "logs").mkdir(parents=True)
    (game / "logs" / "latest.log").write_text("[12:00:00] [main/INFO]: hello\n")
    import gzip
    for n, name in enumerate(("2026-12-13-1.log.gz", "2026-12-14-1.log.gz")):
        with gzip.open(game / "logs" / name, "wt") as f:
            f.write(f"old {n}\n")
        os.utime(game / "logs" / name, (1000 + n, 1000 + n))
    ours = tmp_path / "game-X.log"
    ours.write_text("Craftd starting\n[12:00:00] [main/INFO]: hi\nhalf a li")
    found = gamelog.sources(ours, game)
    assert [s.label for s in found] == ["Last launch (Craftd)", "latest.log", "2026-12-14-1.log", "2026-12-13-1.log"]
    assert found[0].live and not found[1].live and found[2].zipped
    assert gamelog.read(found[2].path)[0] == "old 1\n"
    text, offset = gamelog.read(ours)
    assert text.endswith("hi\n") and "half" not in text
    follow = gamelog.Follower(ours, offset)
    assert follow.poll() == ""
    with open(ours, "a") as f:
        f.write("ne\nnext")
    assert follow.poll() == "half a line\n"
    with open(ours, "a") as f:
        f.write(" one\n")
    assert follow.poll() == "next one\n"
    ours.write_text("new launch\n")
    assert follow.poll() is None  # started over


def test_huge_logs_keep_their_end(tmp_path, monkeypatch):
    monkeypatch.setattr(gamelog, "MAX_BYTES", 100)
    big = tmp_path / "big.log"
    big.write_text("".join(f"line {n}\n" for n in range(200)))
    text, offset = gamelog.read(big)
    assert text.startswith("(Only the last") and text.endswith("line 199\n") and "line 5\n" not in text
    assert offset == big.stat().st_size


# ---- in the window ---------------------------------------------------------------------------------------------
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from craftd.gui.instsettings import InstanceSettingsDialog  # noqa: E402
from craftd.launch import game_log_path  # noqa: E402
from test_launch_gui import non_blocking_exec, qapp, wait, window  # noqa: E402

LOG = ("Craftd 1.6.3 starting Minecraft 26.3\n"
       "[12:00:01] [Render thread/INFO]: Setting user: Mahir\n"
       "[12:00:02] [Render thread/WARN]: Missing sound\n"
       "[12:00:03] [Render thread/ERROR]: Failed to load shader pack\n"
       "java.lang.IllegalStateException: shader option\n"
       "\tat net.irisshaders.Iris.load(Iris.java:1)\n"
       "[12:00:04] [Render thread/INFO]: Sound engine started\n")


def logs_window(app, inst):
    qapp()
    win = window(app, inst)
    win.show_logs()
    wait(lambda: win.logs_tab.game_log.isVisible())
    return win


def test_logs_tab_shows_follows_and_searches(app):
    inst = app.manager.create("Logged", "26.3", "vanilla")
    path = game_log_path(app.home, inst)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(LOG)
    win = logs_window(app, inst)
    view = win.logs_tab.game_log
    assert [win.tabs.tabText(i) for i in range(win.tabs.count())][-1] == "Logs"
    assert view.source_box.currentText() == "Last launch (Craftd)"
    assert "Sound engine started" in view.text.toPlainText()
    with open(path, "a") as f:
        f.write("[12:00:05] [Server thread/INFO]: Mahir joined the game\n[12:00:06] half")
    view.poll()
    assert view.text.toPlainText().endswith("Mahir joined the game")  # the half line waits
    view.search.setText("shader")  # "shader pack", "shader option", "irisshaders"
    assert view.count.text() == "3 of 3"  # starts at the newest
    view.previous_match()
    assert view.count.text() == "2 of 3"
    view.next_match()
    view.next_match()
    assert view.count.text() == "1 of 3"  # wraps around
    view.search.setText("nothing like this")
    assert view.count.text() == "No matches"
    view.search.clear()
    view.problems.setChecked(True)
    shown = view.text.toPlainText().splitlines()
    assert shown == ["[12:00:02] [Render thread/WARN]: Missing sound",
                     "[12:00:03] [Render thread/ERROR]: Failed to load shader pack",
                     "java.lang.IllegalStateException: shader option", "\tat net.irisshaders.Iris.load(Iris.java:1)"]
    view.copy()
    assert QApplication.clipboard().text().startswith("[12:00:02]")
    view.problems.setChecked(False)
    path.write_text("Craftd 1.6.3 starting Minecraft 26.3\n")  # a new launch starts the log over
    view.poll()
    assert view.text.toPlainText() == "Craftd 1.6.3 starting Minecraft 26.3"


def test_logs_tab_picks_the_newest_log(app):
    inst = app.manager.create("Prismy", "26.3", "vanilla")
    path = game_log_path(app.home, inst)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(LOG)
    os.utime(path, (1000, 1000))
    (inst.game_dir / "logs").mkdir(parents=True)
    (inst.game_dir / "logs" / "latest.log").write_text("[09:00:00] [main/INFO]: played somewhere else\n")
    win = logs_window(app, inst)
    view = win.logs_tab.game_log
    assert view.source_box.currentText() == "latest.log" and "somewhere else" in view.text.toPlainText()
    view.source_box.setCurrentIndex(0)
    assert "Sound engine" in view.text.toPlainText()


def test_logs_tab_without_a_log(app):
    inst = app.manager.create("Fresh", "26.3", "vanilla")
    win = logs_window(app, inst)
    view = win.logs_tab.game_log
    assert view.text.isHidden() and "No game log yet" in view.empty.text() and not view.copy_btn.isEnabled()
    win.logs_tab.show_crash_help()
    assert win.logs_tab.showing_crash_help() and view.source_box.isHidden()


def test_live_log_and_after_exit_command_in_the_window(app, tmp_path, monkeypatch):
    qapp()
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    inst = app.manager.create("Live", "26.3", "vanilla")
    after = f'{PY} -c "print(\'synced the worlds\')"'
    app.instance_settings.set(inst.id, InstanceSettings(commands=True, post_exit=after))
    win = logs_window(app, inst)
    non_blocking_exec(monkeypatch)
    win.launch()
    view = win.logs_tab.game_log
    wait(lambda: inst.id not in win.running)
    wait(lambda: (view.poll(), "synced the worlds" in view.text.toPlainText())[1])
    assert "Setting user: Mahir" in view.text.toPlainText()


def test_instance_settings_dialog(app):
    qapp()
    inst = app.manager.create("Tuned", "26.3", "vanilla")
    dlg = InstanceSettingsDialog(app, inst)
    assert not dlg.mem_box.isEnabled() and not dlg.java_box.isEnabled() and not dlg.cmd_box.isEnabled()
    dlg.mem_own.setChecked(False)
    dlg.max_mem.setValue(6144)
    dlg.window_default.setChecked(False)
    dlg.size_preset.setCurrentIndex(dlg.size_preset.findData("1920x1080"))
    dlg._preset_chosen(dlg.size_preset.currentIndex())
    dlg.join_server_radio.setChecked(True)
    dlg.server_box.setEditText("minecraft://play.example.net")
    dlg._save()
    s = app.instance_settings.get(inst)
    assert (s.memory, s.max_memory_mb, s.window, s.width, s.height) == (True, 6144, True, 1920, 1080)
    assert s.joining() == ("server", "play.example.net") and not s.java
    dlg = InstanceSettingsDialog(app, inst)
    assert dlg.max_mem.value() == 6144 and dlg.server_box.currentText() == "play.example.net"
    dlg.cmd_on.setChecked(True)  # but nothing typed
    dlg._save()
    assert not dlg.error.isHidden() and "Type a command" in dlg.error.text()
    dlg.reset()
    dlg._save()
    assert inst.id not in app.instance_settings.entries  # all back to Craftd's


def test_instance_settings_picks_worlds_servers_and_accounts(app):
    qapp()
    from tests.test_162 import level_dat, servers_dat
    inst = app.manager.create("Picky", "26.3", "vanilla")
    level_dat(inst.game_dir / "saves" / "Base", "Main Base")
    servers_dat(inst.game_dir / "servers.dat", [("Friends", "smp.example.net")])
    signed_in(app)
    alt = Account(uuid="22" * 16, name="MahirAlt", mc_token="x")
    app.accounts.add(alt, make_active=False)
    dlg = InstanceSettingsDialog(app, inst)
    assert [dlg.account.itemText(i) for i in range(dlg.account.count())] == \
        ["Craftd's active account (Mahir)", "Mahir", "MahirAlt"]
    dlg.account.setCurrentIndex(2)
    dlg.join_world_radio.setChecked(True)
    assert dlg.world_box.isEnabled() and dlg.world_box.currentText() == "Main Base (Base)"
    assert dlg.server_box.itemText(0) == "Friends · smp.example.net"
    dlg._save()
    s = app.instance_settings.get(inst)
    assert s.account == alt.uuid and s.joining() == ("world", "Base")


def test_launch_as_and_play_this_world(app, monkeypatch):
    qapp()
    signed_in(app)
    app.accounts.add(Account(uuid="22" * 16, name="MahirAlt", mc_token="x"), make_active=False)
    inst = app.manager.create("Menus", "26.3", "vanilla")
    from tests.test_162 import level_dat
    level_dat(inst.game_dir / "saves" / "Base", "Main Base")
    win = window(app, inst)
    launches = []
    monkeypatch.setattr(win, "launch", lambda i=None, account=None, join=None: launches.append((account, join)))
    menu = win.instance_menu(inst)
    launch_as = next(a.menu() for a in menu.actions() if a.text() == "Launch As")
    assert [a.text() for a in launch_as.actions()] == ["Mahir (usual)", "MahirAlt"]
    launch_as.actions()[1].trigger()
    assert launches[-1] == ("22" * 16, None)
    assert any(a.text() == "Instance Settings…" for a in menu.actions())
    win.tabs.setCurrentWidget(win.worlds_tab)
    wait(lambda: win.worlds_tab.table.topLevelItemCount() == 1)
    tab = win.worlds_tab
    tab.table.setCurrentItem(tab.table.topLevelItem(0))
    assert tab.play_btn.isEnabled()
    tab.play_btn.click()
    assert launches[-1] == (None, ("world", "Base"))
    win.running[inst.id] = object()
    tab.update_buttons()
    assert not tab.play_btn.isEnabled()
    win.running.clear()


def test_copy_keeps_the_instance_settings(app, monkeypatch):
    qapp()
    inst = app.manager.create("Original", "26.3", "vanilla")
    app.instance_settings.set(inst.id, InstanceSettings(memory=True, max_memory_mb=8192))
    win = window(app, inst)
    from PySide6.QtWidgets import QInputDialog
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("Copied", True)))
    win.copy_instance()
    wait(lambda: any(i.name == "Copied" for i in app.manager.list()))
    wait(lambda: not win.runner.active)
    copy = next(i for i in app.manager.list() if i.name == "Copied")
    assert app.instance_settings.get(copy).max_memory_mb == 8192


def test_instance_settings_button_in_every_layout(app):
    qapp()
    inst = app.manager.create("Geared", "26.3", "vanilla")
    for name in ("craftd", "rail"):
        app.settings.layout = name
        win = window(app, inst)
        assert win.inst_settings_btn.parent() is not win.parking and not win.inst_settings_btn.icon().isNull(), name
        win.close()
    app.settings.layout = "classic"
    win = window(app, inst)
    assert any(b.text() == "Instance Settings…" for b in win.shell.actions)
    win.close()


XML_LOG = """Craftd 1.6.3 starting Minecraft 26.3 for Survival as Mahir

<log4j:Event logger="net.minecraft.client.Minecraft" timestamp="1797452892431" level="INFO" thread="Render thread">
  <log4j:Message><![CDATA[Setting user: Mahir]]></log4j:Message>
</log4j:Event>
<log4j:Event logger="Iris" timestamp="1797452892500" level="ERROR" thread="Render thread">
  <log4j:Message><![CDATA[Failed to load shader pack]]></log4j:Message>
  <log4j:Throwable><![CDATA[java.lang.IllegalStateException: Unsupported option
\tat net.irisshaders.iris.Iris.load(Iris.java:540)
]]></log4j:Throwable>
</log4j:Event>
[STDOUT]: a mod printing straight to the console
<log4j:Event logger="x" timestamp="1797452892600" level="WARN" thread="Worker &quot;Main&quot;">
  <log4j:Message><![CDATA[two
lines with ]]]]><![CDATA[> inside]]></log4j:Message>
</log4j:Event>
"""


def test_log4j_xml_becomes_plain_lines():
    stamp = time.strftime("%H:%M:%S", time.localtime(1797452892.431))
    lines = gamelog.plain(XML_LOG).splitlines()
    assert lines[2] == f"[{stamp}] [Render thread/INFO]: Setting user: Mahir"
    assert lines[3].endswith("[Render thread/ERROR]: Failed to load shader pack")
    assert lines[4:6] == ["java.lang.IllegalStateException: Unsupported option",
                          "\tat net.irisshaders.iris.Iris.load(Iris.java:540)"]
    assert lines[6] == "[STDOUT]: a mod printing straight to the console"
    assert lines[7].endswith('[Worker "Main"/WARN]: two') and lines[8] == "lines with ]]> inside"
    assert gamelog.levels(lines)[3:6] == ["error", "error", "error"]
    assert not any("log4j" in line for line in lines)


def test_log4j_events_split_across_reads():
    conv = gamelog.Log4jText()
    first, rest = XML_LOG[:XML_LOG.index("  <log4j:Message><![CDATA[Failed")], XML_LOG[
        XML_LOG.index("  <log4j:Message><![CDATA[Failed"):]
    a = conv.feed(first)
    assert a.endswith("Setting user: Mahir\n") and "Failed" not in a  # the error waits for its end
    b = conv.feed(rest)
    assert b.splitlines()[0].endswith("Failed to load shader pack")
    cut = XML_LOG[XML_LOG.index("  <log4j:Message><![CDATA[Setting"):]  # a big log's start cut mid-event
    assert gamelog.plain(cut).splitlines()[0].endswith("Failed to load shader pack")


def test_the_logs_tab_reads_minecrafts_xml(app):
    inst = app.manager.create("Xml", "26.3", "vanilla")
    path = game_log_path(app.home, inst)
    path.parent.mkdir(parents=True, exist_ok=True)
    head, tail = XML_LOG[:XML_LOG.index("[STDOUT]")], XML_LOG[XML_LOG.index("[STDOUT]"):]
    path.write_text(head + tail[:tail.index("  <log4j:Message><![CDATA[two")])
    win = logs_window(app, inst)
    view = win.logs_tab.game_log
    assert "<log4j" not in view.text.toPlainText() and "Setting user: Mahir" in view.text.toPlainText()
    assert view.text.lineWrapMode() == view.text.LineWrapMode.WidgetWidth
    with open(path, "a") as f:
        f.write(tail[tail.index("  <log4j:Message><![CDATA[two"):])
    view.poll()
    assert view.text.toPlainText().endswith("lines with ]]> inside") and "<log4j" not in view.text.toPlainText()


def test_the_game_log_opens_when_a_game_starts(app, tmp_path, monkeypatch):
    qapp()
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    first = app.manager.create("First", "26.3", "vanilla")
    other = app.manager.create("Other", "26.3", "vanilla")
    win = window(app, first)
    non_blocking_exec(monkeypatch)
    win.tabs.setCurrentWidget(win.mods_tab)
    win.logs_tab.show_crash_help()
    win.launch(other)  # e.g. a card's ▶ for an instance that isn't selected
    assert win.current().id == other.id
    assert win.tabs.currentWidget() is win.logs_tab and not win.logs_tab.showing_crash_help()
    view = win.logs_tab.game_log
    assert view.source_box.currentText() == "Last launch (Craftd)"
    wait(lambda: other.id not in win.running)
    wait(lambda: (view.poll(), "Setting user: Mahir" in view.text.toPlainText())[1])
    app.settings.open_log_on_launch = False  # Settings → General → Launching
    win.refresh_instances(select_id=first.id)
    win.tabs.setCurrentWidget(win.mods_tab)
    win.launch(first)
    assert win.tabs.currentWidget() is win.mods_tab and win.current().id == first.id
    wait(lambda: first.id not in win.running)


def test_the_setting_is_on_the_general_page(app):
    from craftd.gui.dialogs import SettingsDialog
    inst = app.manager.create("Any", "26.3", "vanilla")
    win = window(app, inst)
    dlg = SettingsDialog(app, win.themer, win)
    assert dlg.open_log.isChecked()
    dlg.open_log.setChecked(False)
    assert dlg.current().open_log_on_launch is False
