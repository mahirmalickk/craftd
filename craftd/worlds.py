"""Worlds (the saves folder) for Carry Over.

A world can go to the same Minecraft version or a newer one: Minecraft upgrades it when it's opened.
Going to an older version can corrupt it, so Craftd never offers that. Worlds are always copied, never
moved, so the original stays playable in the old instance.

Each world's version comes from its level.dat (gzip-compressed NBT): Data.Version.Name, e.g. "1.21.1".
Worlds from before 1.9 have no version there; those are old enough that any newer instance is fine.
"""

from __future__ import annotations

import gzip
import os
import shutil
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

Progress = Callable[[str], None]


def _noop(_: str) -> None:
    pass


# ---- reading level.dat (craftd/nbt.py does the NBT) -----------------------------------------
from .nbt import NBTError  # noqa: E402  (kept here: older code catches worlds.NBTError)
from . import nbt  # noqa: E402


def read_nbt(path: Path) -> dict:
    """A whole NBT file as plain Python values."""
    return nbt.plain(nbt.load(path)[1])


# ---- worlds ------------------------------------------------------------------------------------
GAME_MODES = {0: "Survival", 1: "Creative", 2: "Adventure", 3: "Spectator"}


@dataclass
class World:
    path: Path
    name: str  # the name shown in Minecraft (LevelName), else the folder name
    version: str | None  # Minecraft version it was last played in, e.g. "1.21.1"
    data_version: int | None
    size: int | None  # None: not measured (a big world has thousands of files)
    last_played: float | None = None  # a timestamp (level.dat keeps milliseconds)
    mode: str = ""  # Survival, Creative, Adventure, Spectator, or Hardcore
    cheats: bool = False
    seed: int | None = None
    readable: bool = True  # False: level.dat couldn't be read (shown anyway, without details)

    @property
    def folder(self) -> str:
        return self.path.name

    @property
    def icon(self) -> Path | None:
        icon = self.path / "icon.png"
        return icon if icon.is_file() else None


def folder_size(path: Path) -> int:
    total, folders = 0, [str(path)]
    while folders:
        try:
            with os.scandir(folders.pop()) as entries:  # on Windows the sizes come with the listing itself
                for e in entries:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            folders.append(e.path)
                        elif e.is_file():
                            total += e.stat().st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return total


def read_world(path: Path, size: bool = True) -> World | None:
    level = path / "level.dat"
    if not level.is_file():
        return None
    world = World(path, path.name, None, None, folder_size(path) if size else None)
    try:
        data = read_nbt(level).get("Data", {})
        world.name = str(data.get("LevelName") or path.name)
        v = data.get("Version") or {}
        world.version = v.get("Name") or None
        dv = data.get("DataVersion", v.get("Id"))
        world.data_version = dv if isinstance(dv, int) else None
        last = data.get("LastPlayed")
        world.last_played = last / 1000 if isinstance(last, int) and last > 0 else None
        mode = data.get("GameType")
        world.mode = "Hardcore" if data.get("hardcore") else GAME_MODES.get(mode, "") if isinstance(mode, int) else ""
        world.cheats = bool(data.get("allowCommands"))
        gen = data.get("WorldGenSettings") or {}  # 1.16+; older worlds keep RandomSeed
        seed = gen.get("seed", data.get("RandomSeed"))
        world.seed = seed if isinstance(seed, int) else None
    except (OSError, EOFError, NBTError, gzip.BadGzipFile, struct.error, AttributeError, TypeError):
        world.readable = False  # unreadable level.dat: still listed, without details
    return world


def scan(inst, sizes: bool = True) -> list[World]:
    """sizes=False: quick enough for the window's own thread. Measure them in the background with folder_size()."""
    saves = inst.game_dir / "saves"
    if not saves.is_dir():
        return []
    worlds = [w for d in sorted(saves.iterdir()) if d.is_dir() and (w := read_world(d, sizes))]
    return sorted(worlds, key=lambda w: w.name.lower())


def why_not(world: World, target, order) -> str | None:
    """Why this world can't go to the target instance, or None when it can."""
    if (target.game_dir / "saves" / world.folder).exists():
        return "Already in this instance"
    if world.version and world.version != target.game_version and order.newer(world.version, target.game_version):
        return (f"Played in {world.version}, which is newer than {target.game_version}. "
                "Opening it in an older version can break it.")
    return None


@dataclass
class WorldsReport:
    copied: list[str]
    skipped: list[str]

    def summary(self) -> str:
        parts = []
        if self.copied:
            parts.append(f"Worlds copied: {', '.join(self.copied)}")
        if self.skipped:
            parts.append(f"Worlds skipped: {'; '.join(self.skipped)}")
        return "\n".join(parts)


def copy_worlds(worlds: list[World], target, order, progress: Progress = _noop) -> WorldsReport:
    """Copy worlds into the target's saves folder. The originals are never touched."""
    report = WorldsReport([], [])
    saves = target.game_dir / "saves"
    for w in worlds:
        reason = why_not(w, target, order)
        if reason:
            report.skipped.append(f"{w.name}: {reason}")
            continue
        progress(f"Copying the world {w.name}…")
        tmp = saves / (w.folder + ".craftd-copying")
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            shutil.copytree(w.path, tmp, ignore=shutil.ignore_patterns("session.lock"))
            tmp.rename(saves / w.folder)  # only shows up in Minecraft once it's complete
        except OSError as exc:
            shutil.rmtree(tmp, ignore_errors=True)
            report.skipped.append(f"{w.name}: {exc}")
            continue
        report.copied.append(w.name)
    return report


# ---- managing worlds (1.6.2: the Worlds & Servers tab) ----------------------------------------
def in_use(world: World) -> bool:
    """Minecraft has this world open (it holds session.lock while playing)."""
    lock = world.path / "session.lock"
    if not lock.exists():
        return False
    try:  # Windows refuses to open a file Minecraft is holding; elsewhere the game being open is checked instead
        with open(lock, "a"):
            return False
    except OSError:
        return True


def _free_folder(saves: Path, wanted: str) -> Path:
    """saves/<wanted>, or <wanted> (2), (3)… if that's taken. Folder names avoid characters Windows forbids."""
    clean = "".join("_" if c in '<>:"/\\|?*' or ord(c) < 32 else c for c in wanted).strip(" .") or "World"
    path, n = saves / clean, 2
    while path.exists():
        path = saves / f"{clean} ({n})"
        n += 1
    return path


def rename(world: World, new_name: str) -> None:
    """Rename it the way Minecraft does: the name shown in the world list (LevelName). The folder stays."""
    new_name = new_name.strip()
    if not new_name:
        raise ValueError("A world needs a name.")
    level = world.path / "level.dat"
    name, root, gz = nbt.load(level)
    data = root.get("Data")
    if data is None or data.type != nbt.COMPOUND:
        raise NBTError("level.dat has no Data")
    data.value["LevelName"] = nbt.Tag(nbt.STRING, new_name)
    shutil.copy2(level, world.path / "level.dat_old")  # what Minecraft keeps too
    nbt.save(level, root, name, gz)
    world.name = new_name


def duplicate(world: World, new_name: str | None = None) -> Path:
    """Copy a world in the same instance: a new folder, and its name ("<name> copy")."""
    saves = world.path.parent
    new_name = (new_name or f"{world.name} copy").strip()
    target = _free_folder(saves, new_name)
    tmp = saves / (target.name + ".craftd-copying")
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        shutil.copytree(world.path, tmp, ignore=shutil.ignore_patterns("session.lock"))
        tmp.rename(target)
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    copy = read_world(target, size=False)
    if copy is not None and copy.readable:
        rename(copy, new_name)
    return target


def backups_dir(inst) -> Path:
    """Where backups go: <game folder>/backups, the same place Minecraft's own "Make Backup" uses."""
    return inst.game_dir / "backups"


def backup(world: World, inst, reason: str = "", progress: Progress = _noop) -> Path:
    """Zip a world like Minecraft's "Make Backup": backups/<date>_<folder>.zip, the folder inside.
    reason: "before 26.3" marks an automatic backup (kept to the newest few)."""
    from datetime import datetime
    import zipfile
    out_dir = backups_dir(inst)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    stem = f"{stamp}_{world.folder}" + (f" ({reason})" if reason else "")
    target, n = out_dir / f"{stem}.zip", 2
    while target.exists():
        target, n = out_dir / f"{stem} {n}.zip", n + 1
    tmp = target.with_name(target.name + ".craftd-tmp")
    progress(f"Backing up {world.name}…")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for f in sorted(world.path.rglob("*")):
                if f.is_file() and f.name != "session.lock":
                    zf.write(f, f"{world.folder}/{f.relative_to(world.path).as_posix()}")
        tmp.replace(target)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
    return target


@dataclass
class Backup:
    path: Path
    folder: str  # the world folder it holds
    made: float  # when, from the name (else the file's time)
    automatic: bool
    reason: str

    @property
    def size(self) -> int:
        try:
            return self.path.stat().st_size
        except OSError:
            return 0


def list_backups(inst, world: World | None = None) -> list[Backup]:
    """Backups in <game folder>/backups (Craftd's and Minecraft's), newest first; just one world's if given."""
    import re
    from datetime import datetime
    out = []
    d = backups_dir(inst)
    if not d.is_dir():
        return out
    pattern = re.compile(r"^(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})_(.+?)(?: \((before [^)]+)\))?(?: \d+)?\.zip$")
    for f in d.iterdir():
        m = pattern.match(f.name)
        if not m or not f.is_file():
            continue
        try:
            made = datetime.strptime(m.group(1), "%Y-%m-%d_%H-%M-%S").timestamp()
        except ValueError:
            made = f.stat().st_mtime
        b = Backup(f, m.group(2), made, bool(m.group(3)), m.group(3) or "")
        if world is None or b.folder == world.folder:
            out.append(b)
    def newest_first(b: Backup):  # names only go to the second: the file's own time breaks ties
        try:
            return (-b.made, -b.path.stat().st_mtime)
        except OSError:
            return (-b.made, 0.0)
    return sorted(out, key=newest_first)


def prune_automatic(inst, world: World, keep: int = 3) -> list[Path]:
    """Keep only the newest `keep` automatic backups of a world; your own backups are never touched."""
    removed = []
    for b in [b for b in list_backups(inst, world) if b.automatic][keep:]:
        try:
            b.path.unlink()
            removed.append(b.path)
        except OSError:
            pass
    return removed


def restore(backup_path: Path, inst, progress: Progress = _noop, suffix: str = " (restored)") -> Path:
    """Unzip a backup as a new world next to the others ("<name> (restored)"); nothing is overwritten."""
    import zipfile
    saves = inst.game_dir / "saves"
    saves.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(backup_path) as zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
        tops = {n.split("/", 1)[0] for n in names}
        if any(n.startswith("/") or ".." in n.split("/") or ":" in n for n in zf.namelist()):
            raise ValueError("This backup has unsafe file paths in it.")
        if len(tops) == 1 and any(n.split("/", 1)[-1] == "level.dat" for n in names if "/" in n):
            top = tops.pop()
            strip = len(top) + 1
        elif "level.dat" in names:
            top, strip = backup_path.stem, 0
        else:
            raise ValueError("This zip isn't a world backup (there's no level.dat in it).")
        target = _free_folder(saves, f"{top}{suffix}")
        tmp = saves / (target.name + ".craftd-restoring")
        shutil.rmtree(tmp, ignore_errors=True)
        progress(f"Restoring {top}…")
        try:
            for n in names:
                rel = n[strip:]
                if not rel:
                    continue
                dest = tmp / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(n) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
            tmp.rename(target)
        except OSError:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
    world = read_world(target, size=False)
    if suffix and world is not None and world.readable:
        rename(world, f"{world.name}{suffix}")
    return target


def import_world(src: Path, inst, progress: Progress = _noop) -> Path:
    """Add a world to the instance from a zip or a world folder (dropped onto Craftd). Never overwrites: a name
    that's taken gets (2), (3)…"""
    if src.is_dir():
        if not (src / "level.dat").is_file():
            raise ValueError(f"{src.name} isn't a world (there's no level.dat in it).")
        saves = inst.game_dir / "saves"
        saves.mkdir(parents=True, exist_ok=True)
        target = _free_folder(saves, src.name)
        progress(f"Copying {src.name}…")
        shutil.copytree(src, target, ignore=shutil.ignore_patterns("session.lock"))
        return target
    return import_zip(src, inst, progress)[0]


MOST_WORLDS = 20  # in one zip


def import_zip(src: Path, inst, progress: Progress = _noop, name: str = "") -> list[Path]:
    """Add the world in a zip (or each of them, when a download has several). Maps are zipped in all kinds of ways: the
    world at the top, in a folder, or in a folder inside a folder next to a read-me. name: for a world at the top."""
    import zipfile
    saves = inst.game_dir / "saves"
    saves.mkdir(parents=True, exist_ok=True)
    try:
        zf = zipfile.ZipFile(src)
    except zipfile.BadZipFile as exc:
        raise ValueError(f"{src.name} isn't a zip file that can be opened.") from exc
    with zf:
        files = [(i.filename.replace("\\", "/"), i) for i in zf.infolist() if not i.is_dir()]
        if any(n.startswith("/") or ".." in n.split("/") or ":" in n for n, _ in files):
            raise ValueError("This zip has unsafe file paths in it.")
        files = [(n, i) for n, i in files if not n.startswith("__MACOSX/") and not n.endswith("/")]
        roots = sorted({n[:-len("level.dat")] for n, _ in files if n == "level.dat" or n.endswith("/level.dat")})
        roots = [r for r in roots if not any(r != other and r.startswith(other) for other in roots)]  # not one inside another
        if not roots:
            raise ValueError("This zip isn't a world (there's no level.dat in it).")
        if len(roots) > MOST_WORLDS:
            raise ValueError(f"This zip has {len(roots)} worlds in it. Unzip it and add the ones you want.")
        made: list[Path] = []
        for root in roots:
            wanted = root.rstrip("/").rsplit("/", 1)[-1] or name or src.stem
            target = _free_folder(saves, wanted)
            tmp = saves / (target.name + ".craftd-restoring")
            shutil.rmtree(tmp, ignore_errors=True)
            progress(f"Unpacking {target.name}…")
            try:
                for n, info in files:
                    rel = n[len(root):] if n.startswith(root) else ""
                    if not rel or rel == "session.lock":
                        continue
                    dest = tmp / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info) as s, open(dest, "wb") as out:
                        shutil.copyfileobj(s, out)
                tmp.rename(target)
            except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:  # damaged, or has a password
                shutil.rmtree(tmp, ignore_errors=True)
                if isinstance(exc, OSError):
                    raise
                raise ValueError(f"{src.name} is damaged or can't be unpacked: {exc}") from exc
            made.append(target)
    return made


# ---- where a downloaded world came from (1.9.0) ------------------------------------------------------------------------
SOURCE_FILE = "craftd-source.json"  # inside the world's folder: a world can't be recognized once it's been played


def remember_source(world: Path, project_id: str, version_id: str = "") -> None:
    import json
    try:
        (world / SOURCE_FILE).write_text(json.dumps({"project": project_id, "version": version_id}), encoding="utf-8")
    except OSError:
        pass


def downloaded(inst) -> set[str]:
    """Project ids of the downloaded worlds this instance still has."""
    import json
    out = set()
    try:
        folders = [f for f in (inst.game_dir / "saves").iterdir() if f.is_dir()]
    except OSError:
        return out
    for f in folders:
        try:
            pid = json.loads((f / SOURCE_FILE).read_text(encoding="utf-8")).get("project")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(pid, str):
            out.add(pid)
    return out


def backup_all(inst, reason: str, progress: Progress = _noop, keep: int = 3) -> list[Path]:
    """Back up every world in an instance (automatic: before changing its version), then prune old automatic
    backups."""
    made = []
    for w in scan(inst):
        made.append(backup(w, inst, reason, progress))
        prune_automatic(inst, w, keep)
    return made
