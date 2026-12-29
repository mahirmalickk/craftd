"""1.9.0, second half: old Forge, CurseForge packs and worlds, log sharing and Discord."""

import json
import os
import socket
import struct
import threading
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from craftd.discord import DiscordStatus, activity
from craftd.forge import ForgeInstalls, installer_urls
from craftd.launch import LaunchError
from craftd.mods import read_jar_metadata
from fake_mojang import zip_of
from test_launch import fake_java, signed_in


@pytest.fixture
def qt_window(app):
    from PySide6.QtWidgets import QApplication
    from craftd.gui.main_window import MainWindow
    QApplication.instance() or QApplication([])
    win = MainWindow(app)
    yield win
    win.close()


# ---- Forge for Minecraft 1.12.2 and older ---------------------------------------------------------------------------
@pytest.mark.parametrize("build,new_style", [("14.23.5.2847", False), ("14.23.5.2860", True)])
def test_launch_old_forge(app, mojang, tmp_path, build, new_style):
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    mojang.add_old_forge("1.12.2", build, new_style=new_style)
    inst = app.manager.create("RLCraft", "1.12.2", "forge", build)
    said, steps = [], []
    plan = app.launcher.prepare(inst, progress=said.append, step=lambda d, t: steps.append(d))
    assert steps == sorted(steps) and steps[-1] == 1000
    cmd = plan.command
    assert "net.minecraft.launchwrapper.Launch" in cmd
    assert cmd[cmd.index("--tweakClass") + 1] == "net.minecraftforge.fml.common.launcher.FMLTweaker"
    assert cmd.count("--username") == 1  # Forge's arguments replace Minecraft's, they don't add to them
    cp = cmd[cmd.index("-cp") + 1]
    for part in (f"forge-1.12.2-{build}.jar", "launchwrapper-1.12.jar", "akka-actor_2.11-2.3.3.jar", "brigadier-1.0.jar"):
        assert cp.count(part) == 1, part
    assert "jline" not in cp  # only servers need it
    assert cp.rstrip().endswith("1.12.2.jar")
    jar = app.games.libraries_dir / f"net/minecraftforge/forge/1.12.2-{build}/forge-1.12.2-{build}.jar"
    assert jar.read_bytes() == f"forge-universal:1.12.2-{build}".encode()
    assert not any("Installing" in m for m in said)  # its installer never runs

    mojang.calls.clear()  # the next launch downloads nothing
    app.launcher.prepare(inst)
    assert not [c for c in mojang.calls if "maven" in c or "libraries" in c]
    jar.unlink()  # something was deleted: put back
    app.launcher.prepare(inst)
    assert jar.is_file()


def test_old_forge_only_downloads_from_forge_and_mojang(app, mojang):
    from craftd.modloader import LoaderError
    from craftd.oldforge import _repo
    assert _repo("http://files.minecraftforge.net/maven/") == "https://maven.minecraftforge.net/"
    assert _repo(None) == "https://libraries.minecraft.net/"
    with pytest.raises(LoaderError, match="isn't from Forge or Mojang"):
        _repo("https://minecraftforge.net.example.com/")


def test_old_forge_names_with_the_version_twice(app, mojang, tmp_path):
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    mojang.add_version("1.7.10", modern=False)
    mojang.add_old_forge("1.7.10", "10.13.4.1614", slug="1.7.10-10.13.4.1614-1.7.10")
    plan = app.launcher.prepare(app.manager.create("Old", "1.7.10", "forge", "10.13.4.1614"))
    assert "forge-1.7.10-10.13.4.1614-1.7.10.jar" in " ".join(plan.command)
    assert installer_urls("forge", "1.7.2", "10.12.2.1161")[2].endswith("/forge-1.7.2-10.12.2.1161-mc172-installer.jar")


def test_damaged_old_forge_is_refused(app, mojang, tmp_path):
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    mojang.add_old_forge("1.12.2", "14.23.5.2860", new_style=True, corrupt=True)
    with pytest.raises(LaunchError, match="didn't match its checksum"):
        app.launcher.prepare(app.manager.create("F", "1.12.2", "forge", "14.23.5.2860"))
    akka = "https://maven.minecraftforge.net/com/typesafe/akka/akka-actor_2.11/2.3.3/akka-actor_2.11-2.3.3.jar"
    mojang.add_old_forge("1.12.2", "14.23.5.2847")
    mojang.corrupt.add(akka)
    with pytest.raises(LaunchError, match="akka-actor"):
        app.launcher.prepare(app.manager.create("G", "1.12.2", "forge", "14.23.5.2847"))


def test_forge_before_1_6_is_explained(app, mojang, tmp_path):
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    mojang.add_version("1.5.2", modern=False)
    mojang.add_old_forge("1.5.2", "7.8.1.738")
    with pytest.raises(LaunchError, match="1.6 and newer"):
        app.launcher.prepare(app.manager.create("F", "1.5.2", "forge", "7.8.1.738"))


def test_1_6_only_takes_what_forge_added(app):
    from craftd.oldforge import OldForge
    vanilla = {"libraries": [{"name": "org.lwjgl.lwjgl:lwjgl:2.9.0"}, {"name": "net.sf.jopt-simple:jopt-simple:4.5"}]}
    info = {"id": "1.6.4-Forge9.11.1.1345", "mainClass": "x", "libraries": [
        {"name": "net.minecraftforge:minecraftforge:9.11.1.1345", "url": "https://maven.minecraftforge.net/"},
        {"name": "net.sf.jopt-simple:jopt-simple:4.5", "serverreq": True},
        {"name": "org.lwjgl.lwjgl:lwjgl:2.9.1-nightly"}, {"name": "org.lwjgl.lwjgl:lwjgl-platform:2.9.0", "natives": {"linux": "x"}},
        {"name": "lzma:lzma:0.0.1", "serverreq": True}]}
    out, libs = OldForge(app.games).version_json("1.6.4", {"install": {"minecraft": "1.6.4"}, "versionInfo": info}, None, vanilla)
    assert [lib["name"].split(":")[1] for lib in libs] == ["minecraftforge", "lzma"]
    assert out["inheritsFrom"] == "1.6.4"


def test_old_mods_say_their_name(tmp_path):
    jar = tmp_path / "jei.jar"
    jar.write_bytes(zip_of({"mcmod.info": json.dumps([{"modid": "jei", "name": "Just Enough Items", "version": "${version}"}])}))
    assert read_jar_metadata(jar) == {"id": "jei", "name": "Just Enough Items", "version": None}
    jar.write_bytes(zip_of({"mcmod.info": json.dumps({"modListVersion": 2, "modList": [
        {"modid": "a", "name": "A", "version": "1.0"}]})}))
    assert read_jar_metadata(jar) == {"id": "a", "name": "A", "version": "1.0"}
    jar.write_bytes(zip_of({"mcmod.info": "[1"}))
    assert read_jar_metadata(jar) == {}


# ---- Discord ------------------------------------------------------------------------------------------------------------
class FakeDiscord:
    """Discord's side of the connection, on a real socket. heard: every (kind, message) Craftd sent."""

    def __init__(self, folder, ping=False, refuse=False):
        self.path = folder / "discord-ipc-0"
        self.heard, self.ping, self.refuse = [], ping, refuse
        self.connections = []
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(str(self.path))
        self.server.listen()
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            self.connections.append(conn)
            threading.Thread(target=self._talk, args=(conn,), daemon=True).start()

    @staticmethod
    def _send(conn, op, data):
        body = json.dumps(data).encode()
        conn.sendall(struct.pack("<II", op, len(body)) + body)

    def _talk(self, conn):
        try:
            while head := conn.recv(8, socket.MSG_WAITALL):
                op, n = struct.unpack("<II", head)
                msg = json.loads(conn.recv(n, socket.MSG_WAITALL))
                self.heard.append((op, msg))
                if op == 0 and self.refuse:
                    self._send(conn, 2, {"code": 4000, "message": "Invalid Client ID"})
                elif op == 0:
                    self._send(conn, 1, {"cmd": "DISPATCH", "evt": "READY", "data": {}})
                elif op == 1:
                    if self.ping:
                        self._send(conn, 3, {"hi": 1})
                    self._send(conn, 1, {"cmd": "SET_ACTIVITY", "nonce": msg["nonce"], "evt": None, "data": {}})
        except (OSError, struct.error):
            pass

    def stop(self):
        self.server.close()
        self.path.unlink()
        for c in self.connections:
            c.shutdown(socket.SHUT_RDWR)
            c.close()

    @property
    def shown(self):
        told = [m["args"]["activity"] for op, m in self.heard if op == 1]
        return told[-1] if told else None


def until(check, seconds=5):
    end = time.time() + seconds
    while not check() and time.time() < end:
        time.sleep(0.01)
    assert check()


@pytest.fixture
def discord_folder(monkeypatch):
    import shutil
    import tempfile
    if not hasattr(socket, "AF_UNIX") or os.name == "nt":
        pytest.skip("this test's pretend Discord needs a Unix socket")
    folder = tempfile.mkdtemp(prefix="dc")  # short: socket paths can't be long
    monkeypatch.setattr("craftd.discord.socket_folders", lambda: [Path(folder)])
    yield Path(folder)
    shutil.rmtree(folder, ignore_errors=True)


def test_discord_shows_and_clears(discord_folder):
    discord = FakeDiscord(discord_folder, ping=True)
    status = DiscordStatus(look_again=0.05)
    status.show("ATM10", "NeoForge 1.21.1", 1_800_000_000.7)
    until(lambda: status.shown)
    assert discord.heard[0] == (0, {"v": 1, "client_id": "1587034753394016321"})
    assert discord.shown == {"details": "ATM10", "state": "NeoForge 1.21.1", "timestamps": {"start": 1_800_000_000},
                             "instance": False}
    assert discord.heard[1][1]["args"]["pid"] == os.getpid()
    until(lambda: (4, {"hi": 1}) in discord.heard)  # a ping is answered
    status.clear()
    until(lambda: status.shown is None and discord.shown is None)
    status.show("Again", "Vanilla 26.3", 5)  # and once more after clearing
    until(lambda: status.shown)
    assert discord.shown["details"] == "Again"
    status.close()
    assert not status._thread.is_alive()
    assert discord.shown is None


def test_discord_opened_later_or_restarted(discord_folder):
    status = DiscordStatus(look_again=0.05, say_again=0.05)
    status.show("ATM10", "NeoForge 1.21.1", 5)
    time.sleep(0.15)
    assert status.shown is None  # not open: no error, no fuss
    first = FakeDiscord(discord_folder)
    until(lambda: first.shown)
    first.stop()
    until(lambda: status.shown is None)
    second = FakeDiscord(discord_folder)
    until(lambda: second.shown)
    status.close()


def test_discord_that_says_no(discord_folder):
    discord = FakeDiscord(discord_folder, refuse=True)
    status = DiscordStatus(look_again=30)
    status.show("ATM10", "NeoForge 1.21.1", 5)
    until(lambda: discord.heard)
    status.close()
    assert not status._thread.is_alive()


def test_discord_lines_fit():
    assert activity("A", "Fabric 26.3", 1)["details"] == "Instance A"  # Discord wants at least 2 letters
    assert len(activity("x" * 300, "Fabric 26.3", 1)["details"]) == 128


def test_window_tells_discord_only_when_its_on(app, qt_window):
    from types import SimpleNamespace
    win = qt_window
    told = []
    app.discord = SimpleNamespace(show=lambda *a: told.append(a), clear=lambda: told.append(None), close=lambda: told.append("closed"))
    inst = app.manager.create("ATM10", "1.21.1", "neoforge", "21.1.1")
    game = SimpleNamespace(started=5.0, plan=SimpleNamespace(inst=inst))
    win.running = {inst.id: game}
    assert app.settings.discord_status is False
    win._update_discord()
    app.settings.discord_status = True
    win._update_discord()
    win.running = {}
    win._update_discord()
    assert told == [None, ("ATM10", "NeoForge 1.21.1", 5.0), None]
    win.close()
    assert told[-1] == "closed"


# ---- Sharing a log ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("line,expected", [
    (r"Game folder: C:\Users\mahir\craftd\ATM10", r"Game folder: C:\Users\*****\craftd\ATM10"),
    (r'"C:\\Users\\Mary Ann\\AppData\\x.jar"', r'"C:\\Users\\*****\\AppData\\x.jar"'),
    ("file:///C:/Users/mahir/mods/a.jar", "file:///C:/Users/*****/mods/a.jar"),
    ("/home/mahir/.craftd and /Users/mahir", "/home/*****/.craftd and /Users/*****"),
    (r"D:\Games\mahir\ATM10", r"D:\Games\*****\ATM10"),
    ("USERNAME=mahir", "USERNAME=*****"),
    ("Connecting to 203.0.113.9, 25565", "Connecting to **.**.**.**, 25565"),
    ("/203.0.113.9:25565 lost connection", "/**.**.**.**:25565 lost connection"),
    ("[2001:db8::7334]:25565", "[****:****]:25565"),
    ("Server on 127.0.0.1 and ::1", "Server on 127.0.0.1 and ::1"),
    ("--accessToken eyJhbGciOi.abcdefghijk.xyz-123 --version 1.21.1", "--accessToken ***** --version 1.21.1"),
    ("--accessToken, abc123def, --version", "--accessToken, *****, --version"),
    ("(Session ID is token:abcdef123456:0123456789abcdef0123456789abcdef)", "(Session ID is *****"),
    ("Authorization: Bearer abcdefgh12345678", "Authorization: Bearer *****"),
    ('{"access_token": "abcdefgh1234", "expires": 5}', '{"access_token": "*****", "expires": 5}'),
    # these stay: versions, times, class names and ordinary words
    ("[12:04:31] [main/INFO] Loading NeoForge 21.1.77", "[12:04:31] [main/INFO] Loading NeoForge 21.1.77"),
    ("forge-14.23.5.2860.jar, lib-1.2.3.4.jar, v1.2.3.4", "forge-14.23.5.2860.jar, lib-1.2.3.4.jar, v1.2.3.4"),
    ("std::runtime_error at a.b.C::run(C.java:12)", "std::runtime_error at a.b.C::run(C.java:12)"),
    ("mahir joined the game", "mahir joined the game"),
])
def test_hiding_private_things(line, expected):
    from craftd.logshare import hide
    assert hide(line, user="mahir") == expected


def test_hides_the_accounts_own_tokens():
    from craftd.logshare import hide
    assert hide("x opaque-token-value y", ["opaque-token-value", ""], user="") == "x ***** y"


def test_long_logs_keep_their_start_and_end():
    from craftd.logshare import fit
    assert fit("a\nb") == "a\nb"
    out = fit("\n".join(f"line {n}" for n in range(30_000))).splitlines()
    assert len(out) == 25_000 and out[0] == "line 0" and out[-1] == "line 29999"
    assert out[5000] == "[Craftd] 5,001 lines left out here: the log was too long to share."
    big = fit("é" * 4000, max_bytes=1000)
    assert len(big.encode()) <= 1000 and "too big to share" in big


class FakeLogSite:
    trust_env = True

    def __init__(self, **answer):
        self.answer = {"success": True, "id": "AbC123x", "url": "https://mclo.gs/AbC123x", "token": "del-me"} | answer
        self.status, self.asked, self.proxies = 200, [], {}

    def request(self, method, url, headers=None, json=None, **kw):
        from fake_curseforge import FakeResponse
        self.asked.append((method, url, headers, json))
        return FakeResponse(self.status, self.answer)


def test_share_window_uploads_only_when_asked(app, qt_window):
    from PySide6.QtGui import QGuiApplication
    from craftd.gui.sharelog import ShareLogDialog
    site = app.log_share.session = FakeLogSite()
    signed_in(app)
    token = app.accounts.active().mc_token = "a-very-secret-token"
    dlg = ShareLogDialog(app, f"Loading Minecraft\ntoken {token}\nIP 203.0.113.9\n", qt_window)
    dlg.show()
    assert not site.asked
    seen = dlg.preview.toPlainText()
    assert token not in seen and "203.0.113.9" not in seen
    dlg.upload_btn.click()
    until_qt(lambda: dlg.shared)
    method, url, headers, body = site.asked[0]
    assert (method, url) == ("POST", "https://api.mclo.gs/1/log")
    assert body == {"content": dlg.content, "source": "Craftd"} and body["content"].rstrip() == seen.rstrip()
    assert dlg.link.text() == "https://mclo.gs/AbC123x" == QGuiApplication.clipboard().text()
    assert dlg.heading.text() == "Link copied" and dlg.delete_btn.isVisible() and not dlg.upload_btn.isVisible()
    dlg.delete_btn.click()
    until_qt(lambda: dlg.heading.text() == "Log deleted")
    method, url, headers, _ = site.asked[1]
    assert (method, url, headers["Authorization"]) == ("DELETE", "https://api.mclo.gs/1/log/AbC123x", "Bearer del-me")
    dlg.accept()


def until_qt(check, seconds=5):
    from PySide6.QtWidgets import QApplication
    end = time.time() + seconds
    while not check() and time.time() < end:
        QApplication.processEvents()
        time.sleep(0.01)
    assert check()


def test_share_window_says_what_went_wrong(app, qt_window):
    from craftd.gui.sharelog import ShareLogDialog
    app.log_share.session = FakeLogSite(success=False, error="Required POST argument 'content' is empty.")
    dlg = ShareLogDialog(app, "hello", qt_window)
    dlg.show()
    dlg.upload_btn.click()
    until_qt(lambda: "didn't take it" in dlg.status.text())
    assert dlg.upload_btn.isEnabled() and dlg.shared is None
    app.log_share.session = FakeLogSite(url="https://evil.example/AbC123x")  # only mclo.gs links are handed out
    dlg.upload_btn.click()
    until_qt(lambda: "doesn't understand" in dlg.status.text())
    dlg.reject()


def test_cancelling_an_upload_takes_it_back(app, qt_window):
    from craftd.gui.sharelog import ShareLogDialog
    site = app.log_share.session = FakeLogSite()
    dlg = ShareLogDialog(app, "hello", qt_window)
    dlg.show()
    dlg.upload_btn.click()
    dlg.reject()
    until_qt(lambda: [a[0] for a in site.asked] == ["POST", "DELETE"])


def test_logs_tab_and_crash_help_share(app, qt_window):
    win = qt_window
    inst = app.manager.create("ATM10", "26.3", "vanilla")
    logs = inst.game_dir / "logs"
    logs.mkdir(parents=True)
    (logs / "latest.log").write_text("[12:00:00] [main/INFO] Hi\n[12:00:01] [main/ERROR] Oh no\n")
    win.refresh_instances(select_id=inst.id)
    win.show()
    win.show_logs()
    view = win.logs_tab.game_log
    until_qt(lambda: view.lines)
    view.problems.setChecked(True)
    view.share_btn.click()
    assert view._share_dialog.content.splitlines() == ["[12:00:00] [main/INFO] Hi", "[12:00:01] [main/ERROR] Oh no"]
    view._share_dialog.reject()
    from types import SimpleNamespace
    crash = win.logs_tab.crash
    report = inst.game_dir / "crash.txt"
    report.write_text("---- Minecraft Crash Report ----\nC:\\Users\\mahir\\x\n")
    crash.diag = SimpleNamespace(source=report)
    crash.share_btn.click()
    assert "Crash Report" in crash._share_dialog.content and "mahir" not in crash._share_dialog.content
    crash._share_dialog.reject()


def test_discord_says_how_its_going(discord_folder):
    status = DiscordStatus(look_again=0.05)
    assert status.state == "idle"
    status.show("ATM10", "NeoForge 1.21.1", 5)
    until(lambda: status.state == "not found")
    FakeDiscord(discord_folder)
    until(lambda: status.state == "shown")
    status.clear()
    assert status.state == "idle"
    status.close()


def test_settings_say_whether_discord_was_found(app, qt_window):
    from types import SimpleNamespace
    from craftd.gui.dialogs import SettingsDialog
    dlg = SettingsDialog(app, qt_window.themer, qt_window, page="General")
    assert dlg.discord_state.text() == "Off."
    dlg.discord_status.setChecked(True)
    assert "Save" in dlg.discord_state.text()
    app.settings.discord_status = True
    real, seen = app.discord, []
    for state in ("idle", "connecting", "shown", "not found", "refused"):
        app.discord = SimpleNamespace(state=state)
        dlg._show_discord_state()
        seen.append(dlg.discord_state.text())
    app.discord = real
    assert len(set(seen)) == 5 and seen[2].startswith("Connected") and "isn't open" in seen[3]
    dlg.reject()


# ---- minimizing Craftd while something downloads --------------------------------------------------------------------------
def test_download_windows_minimize_all_of_craftd(app, qt_window, monkeypatch):
    from PySide6.QtCore import Qt
    from craftd.gui import dialogs
    from craftd.gui.modpacks import ModpacksDialog
    win = qt_window
    win.show()
    stop = threading.Event()

    def get_pack(_progress):
        stop.wait(10)
        raise ValueError("stop")
    dlg = dialogs.ModpackInstallDialog(app, win.runner, "RLCraft", get_pack, parent=win)
    dlg.setWindowModality(Qt.WindowModality.ApplicationModal)
    dlg.show()
    flags = dlg.windowFlags()
    for part in (Qt.WindowType.WindowMinimizeButtonHint, Qt.WindowType.WindowCloseButtonHint, Qt.WindowType.WindowTitleHint):
        assert flags & part
    dlg.setWindowState(Qt.WindowState.WindowMinimized)  # its button
    until_qt(lambda: win.isMinimized() and not dlg.isMinimized())
    assert dlg.isVisible() and not dlg.cancel.is_set()  # still installing
    assert not win.notifier.in_front()
    win.notifier.bring_back()
    assert not win.isMinimized()
    dlg.reject()
    stop.set()
    until_qt(lambda: not win.runner.active)

    # from Browse Modpacks it belongs to the main window too, so Windows hides it along with Craftd
    made = []
    monkeypatch.setattr(dialogs.ModpackInstallDialog, "__init__", lambda self, *a, parent=None, **k: made.append(parent) or
                        (_ for _ in ()).throw(RuntimeError("enough")))
    browse = ModpacksDialog(app, win.runner, win)
    browse.shown_versions = [{"id": "v"}]
    browse.version.clear()
    browse.version.addItem("1")
    with pytest.raises(RuntimeError, match="enough"):
        browse.install()
    assert made == [win]
    until_qt(lambda: not win.runner.active)
    browse.close()
