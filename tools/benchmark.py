"""Times Craftd's everyday operations (1.7.0).

    .venv\\Scripts\\python tools\\benchmark.py                  this copy of Craftd
    .venv\\Scripts\\python tools\\benchmark.py --root ..\\other   another copy (an older version, to compare)
    .venv\\Scripts\\python tools\\benchmark.py --small          a quicker run with less data

Everything happens in a temporary folder with the fake Modrinth, CurseForge and Mojang servers the tests use: it
never touches your instances, your accounts or the internet, and needs no CurseForge key. CurseForge requests wait
80 ms each, like a real connection. The temporary folder (about 0.5 GB, or 0.1 GB with --small) is deleted at the
end. Run it twice: the first run can be slower while Windows (and its antivirus) sees the files for the first time.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent,
                    help="the Craftd folder to time (the one with craftd\\ and tests\\ in it)")
    ap.add_argument("--small", action="store_true", help="less data, quicker")
    args = ap.parse_args()
    root = args.root.resolve()
    if not (root / "craftd").is_dir() or not (root / "tests" / "fake_modrinth.py").is_file():
        print(f"{root} doesn't look like a Craftd folder (it needs craftd\\ and tests\\fake_modrinth.py)")
        return 1
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no windows pop up
    sys.path[:0] = [str(root), str(root / "tests")]
    work = Path(tempfile.mkdtemp(prefix="craftd-benchmark-"))
    try:
        return run(root, work, args.small)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run(root: Path, work: Path, small: bool) -> int:
    from PySide6.QtWidgets import QApplication

    import craftd
    from craftd.auth import MicrosoftAuth
    from craftd.core import Craftd
    from craftd.gamefiles import FileJob, GameFiles
    from fake_auth import FakeAuthServers
    from fake_modrinth import FakeModrinth, make_jar
    from fake_mojang import FakeMojang

    try:  # CurseForge came in 1.7.0: older versions are timed without it
        import craftd.curseforge as cfm
        from fake_curseforge import FakeCurseForge
        cfm.load_key = lambda: ""  # never your real key
    except ImportError:
        cfm = FakeCurseForge = None

    from PySide6.QtCore import qInstallMessageHandler
    qInstallMessageHandler(lambda *_: None)  # Qt's notes about the hidden screen aren't results
    qa = QApplication.instance() or QApplication([])
    print(f"Craftd {craftd.__version__} from {root}")
    n_mods, mod_mb, n_cf = (60, 0.5, 10) if small else (200, 1.5, 40)

    def jar(pid: str, size: int) -> bytes:
        buf = io.BytesIO(make_jar(pid, pid, "1.0"))
        with zipfile.ZipFile(buf, "a") as z:  # padding, so jars are a realistic size
            z.writestr("assets/blob.bin", os.urandom(size), compress_type=zipfile.ZIP_STORED)
        return buf.getvalue()

    def age(p: Path) -> None:  # look like files from earlier, not ones written a moment ago
        t = time.time() - 600
        os.utime(p, (t, t))

    print("Setting up fake data…")
    fake = FakeModrinth()
    versions = [fake.add_version(f"mod{i}", f"Mod {i}", "1.0", ["26.2"], ["fabric"],
                                 content=jar(f"mod{i}", int(mod_mb * 1_000_000)))[0] for i in range(n_mods)]
    cf, cf_files = None, []
    if FakeCurseForge is not None:
        cf = FakeCurseForge(fake.blobs)
        real_request = cf.request

        def slow(method, url, **kw):
            time.sleep(0.08)  # a typical round trip to api.curseforge.com
            return real_request(method, url, **kw)
        cf.request = slow
        for i in range(n_cf):
            cf.add_mod(5000 + i, f"CF Mod {i}", f"cf-mod-{i}")
            cf_files.append(cf.add_file(5000 + i, "1.0", ["26.2"], ["fabric"], content=jar(f"cf{i}", 2_000_000)))
            cf.add_file(5000 + i, "1.1", ["26.2"], ["fabric"])
    extra = {"curseforge": cf.client()} if cf is not None else {}
    home = work / "home"
    app = Craftd(home=home, client=fake, auth=MicrosoftAuth(session=FakeAuthServers()),
                 games=GameFiles(home / "game", session=FakeMojang(), reuse_roots=[], workers=2), **extra)
    app.refresh_game_versions()
    for n in range(40):
        app.manager.create(f"Instance {n}", "26.2", "fabric")
    inst = app.manager.create("Big pack", "26.2", "fabric")
    for v in versions:
        fake.place(v, inst.mods_dir)
    for f in cf_files:
        fid = f["id"]
        url = f"https://edge.forgecdn.net/files/{fid // 1000}/{fid % 1000}/{f['fileName']}"
        (inst.mods_dir / f["fileName"]).write_bytes(cf.blobs[url])
    for p in list(inst.mods_dir.iterdir()) + list((home / "instances").rglob("instance.json")):
        age(p)
    libs = []  # a Minecraft's worth of libraries for the launch check
    for i in range(30 if small else 90):
        p = home / "game" / "libraries" / f"lib{i}.jar"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(os.urandom((10_000_000 if small else 27_000_000) if i == 0 else 950_000))
        age(p)
        libs.append(p)
    jobs = [FileJob(p, "https://libraries.minecraft.net/x", hashlib.sha1(p.read_bytes()).hexdigest(),
                    p.stat().st_size, "library") for p in libs]
    total_mb = sum(p.stat().st_size for p in inst.mods_dir.iterdir()) / 1e6
    libs_mb = sum(p.stat().st_size for p in libs) / 1e6
    n_all = n_mods + len(cf_files)

    results: list[tuple[str, float]] = []
    clock = time.perf_counter
    print("Timing…\n")

    t = clock()
    mods = app.scanner.scan(inst)
    results.append((f"First scan of {n_all} mods ({total_mb:.0f} MB)", clock() - t))
    t = clock()
    mods = app.scanner.scan(inst)
    results.append(("Rescan (every switch, install and on/off)", clock() - t))
    if cf is not None:
        t = clock()
        app.installer.check_updates(inst, mods)
        results.append((f"Check for Updates ({len(cf_files)} CurseForge mods)", clock() - t))
    times = []
    for _ in range(2):
        g = GameFiles(home / "game", session=FakeMojang(), reuse_roots=[])
        t = clock()
        assert all(g._have(j) for j in jobs)
        times.append(clock() - t)
        if hasattr(g, "save_checked"):
            g.save_checked()
    results.append((f"Launch: checking game files, 2nd launch ({libs_mb:.0f} MB)", times[1]))

    import craftd.gui.main_window as mw
    t = clock()
    win = mw.MainWindow(app)
    win.show()
    qa.processEvents()
    results.append(("Opening the main window (41 instances)", clock() - t))
    end = clock() + 30
    while win.runner.active and clock() < end:
        qa.processEvents()
        time.sleep(0.005)
    ids = [i.id for i in app.manager.list()][:20]
    t = clock()
    for i in ids:
        win.refresh_instances(select_id=i)
        qa.processEvents()
    results.append(("Switching instances (average of 20)", (clock() - t) / len(ids)))
    if cfm is not None:
        data = os.urandom(10_000_000)
        t = clock()
        cfm.fingerprint_bytes(data)
        results.append(("CurseForge fingerprint of a 10 MB file", clock() - t))
    win.close()

    width = max(len(name) for name, _ in results)
    for name, seconds in results:
        shown = f"{seconds * 1000:7.0f} ms" if seconds < 10 else f"{seconds:7.1f} s "
        print(f"  {name:<{width}}  {shown}")
    print("\nLower is better. Network time isn't included except the 80 ms CurseForge wait.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
