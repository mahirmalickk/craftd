import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_modrinth import FakeModrinth, make_jar  # noqa: E402

from craftd.auth import MicrosoftAuth
from craftd.core import Craftd  # noqa: E402


@pytest.fixture(autouse=True)
def no_real_launchers(tmp_path_factory, monkeypatch):
    """Tests must never see (or create instances in) the Prism Launcher installed on this computer.

    Prism's folder is found through APPDATA (Windows) or the home folder, so both point at an empty temp
    folder during tests. A test that wants a launcher sets one up itself."""
    fake_home = tmp_path_factory.mktemp("fake-user-home")
    for var in ("APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(var, str(fake_home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    # ...nor the real CurseForge: a curseforge.key on a developer's PC must not send tests to the real API
    monkeypatch.delenv("CRAFTD_CURSEFORGE_KEY", raising=False)
    import craftd.curseforge
    monkeypatch.setattr(craftd.curseforge, "load_key", lambda: "")


@pytest.fixture
def mojang():
    """Fake Mojang download servers: game files tests never download the real game."""
    from fake_mojang import FakeMojang
    return FakeMojang()


@pytest.fixture
def servers():
    """Fake Microsoft / Xbox Live / Minecraft sign-in servers: tests never touch the real ones."""
    from fake_auth import FakeAuthServers
    return FakeAuthServers()


@pytest.fixture
def fake():
    """A catalogue that mirrors the 26.2 -> 26.3 example."""
    f = FakeModrinth()
    f.v = {}
    f.v["api262"], _ = f.add_version("fabric-api", "Fabric API", "0.120+26.2", ["26.2"], ["fabric"])
    f.v["sodium262"], _ = f.add_version("sodium", "Sodium", "0.7.0+26.2", ["26.2"], ["fabric", "neoforge"])
    f.v["lithium262"], _ = f.add_version("lithium", "Lithium", "0.16+26.2", ["26.2"], ["fabric"])
    f.v["yacl262"], _ = f.add_version("yacl", "YetAnotherConfigLib", "3.7+26.2", ["26.2"], ["fabric"], deps=("fabric-api",))
    # 26.3 builds exist for everything except YACL
    f.v["api263"], _ = f.add_version("fabric-api", "Fabric API", "0.125+26.3", ["26.3"], ["fabric"])
    f.v["sodium263"], _ = f.add_version("sodium", "Sodium", "0.7.2+26.3", ["26.3"], ["fabric", "neoforge"])
    f.v["lithium263"], _ = f.add_version("lithium", "Lithium", "0.17+26.3", ["26.3"], ["fabric"])
    f.v["modmenu263"], _ = f.add_version("modmenu", "Mod Menu", "16.0+26.3", ["26.3"], ["fabric"], deps=("fabric-api",))
    return f


@pytest.fixture
def app(tmp_path, fake, servers, mojang):
    from craftd.gamefiles import GameFiles
    a = Craftd(home=tmp_path / "home", client=fake, auth=MicrosoftAuth(session=servers),
               games=GameFiles(tmp_path / "home" / "game", session=mojang, reuse_roots=[], workers=4))
    a.refresh_game_versions()
    return a


@pytest.fixture
def setup_262(app, fake):
    """Instance 26.2 with Fabric API, Sodium, Lithium, YACL and one jar that isn't on Modrinth."""
    src = app.manager.create("Survival 26.2", "26.2", "fabric")
    for key in ("api262", "sodium262", "lithium262", "yacl262"):
        fake.place(fake.v[key], src.mods_dir)
    (src.mods_dir / "my-private-mod-1.0.jar").write_bytes(make_jar("privatemod", "My Private Mod", "1.0"))
    return src


@pytest.fixture
def install_windows(monkeypatch):
    """ModpackInstallDialog.exec() without blocking: show it, wait for the install to finish, then press Done.
    Each window is kept in the returned list."""
    import time
    from PySide6.QtWidgets import QApplication
    from craftd.gui.dialogs import ModpackInstallDialog
    seen = []

    def run(self):
        seen.append(self)
        self.show()
        end = time.time() + 20
        while self.installed is None and self.bar.format() != "Stopped" and time.time() < end:
            QApplication.processEvents()
            time.sleep(0.01)
        QApplication.processEvents()
        if self.installed is not None:
            self.accept()
            return 1
        return 0

    monkeypatch.setattr(ModpackInstallDialog, "exec", run)
    return seen


@pytest.fixture(autouse=True, scope="module")
def no_leftover_windows():
    """Delete a test file's windows when it's done. Closed windows still get restyled on every theme switch, so
    hundreds of them made the later tests several times slower (1.8.3)."""
    yield
    if "PySide6.QtWidgets" not in sys.modules:
        return
    import shiboken6
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        return
    QThreadPool.globalInstance().waitForDone(5000)
    app.processEvents()
    for window in app.topLevelWidgets():
        if shiboken6.isValid(window) and window.parent() is None:
            shiboken6.delete(window)
