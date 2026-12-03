"""v2 step 2: downloading Minecraft's own files (game jar, libraries, assets) from Mojang."""

import threading

from test_gui import qapp  # noqa: F401

import pytest

from craftd.gamefiles import DownloadCancelled, GameFiles, GameFilesError, rules_allow
from fake_mojang import sha1


def names(plan, kind):
    return sorted(j.path.name for j in plan.jobs if j.kind == kind)


def test_rules():
    assert rules_allow(None, "windows")
    assert rules_allow([{"action": "allow", "os": {"name": "windows"}}], "windows")
    assert not rules_allow([{"action": "allow", "os": {"name": "osx"}}], "windows")
    everything_but_mac = [{"action": "allow"}, {"action": "disallow", "os": {"name": "osx"}}]
    assert rules_allow(everything_but_mac, "windows") and not rules_allow(everything_but_mac, "osx")
    assert not rules_allow([{"action": "allow", "os": {"name": "windows", "arch": "arm64"}}], "windows", "x86_64")


def test_plan_modern_windows(app):
    plan = app.games.plan("1.21.1", os_id="windows")
    assert names(plan, "client") == ["1.21.1.jar"]
    assert names(plan, "library") == ["brigadier-1.0.jar", "lwjgl-3.3.3-natives-windows.jar", "lwjgl-3.3.3.jar"]
    assert plan.count("asset") == 4 and names(plan, "logging") == ["client-1.12.xml"]
    assert plan.details["javaVersion"]["majorVersion"] == 21
    assert names(app.games.plan("1.21.1", os_id="linux"), "library")[1] == "lwjgl-3.3.3-natives-linux.jar"


def test_plan_old_version_natives(app):
    plan = app.games.plan("1.12.2", os_id="windows")
    assert names(plan, "native") == ["lwjgl-platform-2.9.4-natives-windows.jar"]
    assert "objc-bridge-1.0.0.jar" not in names(plan, "library")  # macOS only
    assert "jinput-2.0.5.jar" in names(plan, "library")  # everything except macOS
    mac = app.games.plan("1.12.2", os_id="osx")
    assert "objc-bridge-1.0.0.jar" in names(mac, "library") and "jinput-2.0.5.jar" not in names(mac, "library")


def test_download_everything_then_nothing(app, mojang):
    steps = []
    report = app.games.download("26.3", progress=steps.append)
    assert report.downloaded > 0 and report.already_here == 0
    assert app.games.client_jar("26.3").read_bytes() == b"client-26.3"
    for content in mojang.assets.values():
        h = sha1(content)
        assert (app.games.assets_dir / "objects" / h[:2] / h).read_bytes() == content
    assert (app.games.assets_dir / "indexes" / "17.json").is_file()
    assert any("Downloading Minecraft 26.3" in s for s in steps)
    assert "26.3" in app.games.installed_versions() and app.games.disk_usage() > 0
    assert not list(app.games.root.rglob("*.craftd-tmp"))

    mojang.calls.clear()
    again = app.games.download("26.3")
    assert again.downloaded == 0 and again.already_here == report.downloaded
    assert all("resources.download" not in c and "libraries.minecraft" not in c for c in mojang.calls)
    assert "files are here" in again.summary()

    # a damaged file is noticed and fetched again
    app.games.client_jar("26.3").write_bytes(b"broken!!!!!")
    assert app.games.download("26.3").downloaded == 1


def test_shared_files_downloaded_once(app, mojang):
    app.games.download("26.3")
    mojang.calls.clear()
    report = app.games.download("1.21.1")  # same libraries and assets: only its own jar + JSON
    assert report.downloaded == 1
    assert [c for c in mojang.calls if "client.jar" in c] == ["https://piston-data.mojang.com/v1/objects/1.21.1/client.jar"]


def test_reuse_from_other_launchers(tmp_path, mojang):
    """Assets and libraries already in Prism's / the official launcher's folders are copied, not downloaded."""
    prism = tmp_path / "PrismLauncher"
    for content in mojang.assets.values():
        h = sha1(content)
        (prism / "assets" / "objects" / h[:2]).mkdir(parents=True, exist_ok=True)
        (prism / "assets" / "objects" / h[:2] / h).write_bytes(content)
    lib = prism / "libraries" / "com/mojang/brigadier/1.0/brigadier-1.0.jar"
    lib.parent.mkdir(parents=True)
    lib.write_bytes(b"not the right file")  # wrong copies are ignored, not trusted
    games = GameFiles(tmp_path / "game", session=mojang, reuse_roots=[prism], workers=2)
    games.step_interval = 0
    mojang.calls.clear()
    steps = []
    report = games.download("26.3", step=lambda done, total: steps.append(done))
    assert report.reused == 4
    jobs = report.reused + report.downloaded + report.already_here
    assert len(steps) >= 2 + report.reused  # copied files move the bar too, not just downloads
    assert steps == sorted(steps) and steps[-1] == 1000 and jobs > 0
    assert not any("resources.download" in c for c in mojang.calls)
    assert (games.libraries_dir / "com/mojang/brigadier/1.0/brigadier-1.0.jar").read_bytes().startswith(b"jar:")


def test_bad_checksum_fails_cleanly(app, mojang):
    mojang.corrupt.add("https://piston-data.mojang.com/v1/objects/26.3/client.jar")
    with pytest.raises(GameFilesError, match="checksum"):
        app.games.download("26.3")
    assert not app.games.client_jar("26.3").exists()
    assert not list(app.games.root.rglob("*.craftd-tmp"))


def test_unknown_version_and_offline(app, mojang):
    with pytest.raises(GameFilesError, match="doesn't list"):
        app.games.download("9.9.9")
    app.games.download("26.3")
    mojang.calls.clear()
    app.games.download("26.3")
    assert not any("/v1/packages/26.3/" in c for c in mojang.calls)  # the saved version details are reused
    # Mojang unreachable later: the saved version list still works for what's downloaded
    games = GameFiles(app.games.root, session=type("Down", (), {"headers": {}, "request": lambda *a, **k: (_ for _ in ()).throw(
        __import__("requests").ConnectionError("offline"))})(), reuse_roots=[])
    assert games.download("26.3").already_here > 0


def test_only_mojang_hosts(app, mojang):
    import json
    vid = "26.3"
    url = f"https://piston-meta.mojang.com/v1/packages/{vid}/{vid}.json"
    details = json.loads(mojang.files[url])
    details["downloads"]["client"]["url"] = "https://evil.example/client.jar"
    mojang.files[url] = json.dumps(details).encode()
    for v in mojang.versions:
        if v["id"] == vid:
            v["sha1"] = sha1(mojang.files[url])
    with pytest.raises(GameFilesError, match="isn't from Mojang"):
        app.games.download(vid)


def test_cancel(app):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(DownloadCancelled):
        app.games.download("26.3", cancel=cancel)


def test_download_window(qapp, app, mojang):
    import time
    from craftd.gui.dialogs import GameDownloadDialog
    from craftd.gui.main_window import MainWindow
    win = MainWindow(app)
    dlg = GameDownloadDialog(app, win.runner, "1.21.1", win)
    assert (dlg.bar.value(), dlg.bar.maximum()) == (0, 1000)  # starts empty, not a bouncing "busy" bar
    seen = []
    dlg.bar.valueChanged.connect(seen.append)
    end = time.time() + 10
    while dlg.report is None and time.time() < end:
        qapp.processEvents()
        time.sleep(0.02)
    assert dlg.report and "All of Minecraft 1.21.1's files are here" in dlg.status.text()
    assert dlg.bar.value() == dlg.bar.maximum() == 1000 and dlg.bar.text() == "100%"
    assert seen == sorted(seen) and seen[-1] == 1000  # filled up, never backwards
    assert app.games.client_jar("1.21.1").is_file()
    assert "Download Game Files (26.3)" in [a.text() for a in win.instance_menu(
        app.manager.create("X", "26.3", "fabric")).actions()]


def test_download_steps_fill_steadily_and_count_reused_files(app, mojang, tmp_path, monkeypatch):
    monkeypatch.setattr(type(app.games), "step_interval", 0)
    steps = []
    app.games.download("1.21.1", step=lambda done, total: steps.append((done, total)))
    assert steps[0] == (0, 1000) and steps[-1] == (1000, 1000)
    values = [d for d, _ in steps]
    assert values == sorted(values) and len(set(values)) > 3
    # second run: everything is already here, and the bar still goes from empty to full
    again = []
    report = app.games.download("1.21.1", step=lambda done, total: again.append(done))
    assert report.downloaded == 0 and again[0] == 0 and again[-1] == 1000 and again == sorted(again)
