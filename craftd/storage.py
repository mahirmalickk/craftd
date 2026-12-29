"""What Craftd uses on this computer, and what can go (Settings → Storage, 1.9.0).

Only Craftd's own data folder is counted: linked instances live in their own launcher's folder. Nothing here ever
offers a world, a mod or a setting. What it offers is either downloaded again when it's needed (Minecraft versions,
the cache), old (logs, crash reports), or moved to the Recycle Bin (world backups, and never a world's newest one).
"""

from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .log import log
from .worlds import folder_size, list_backups

Progress = Callable[[str], None]
DAY = 24 * 3600
OLD_BACKUP_DAYS = 30
OLD_LOG_DAYS = 7
KEEP_LOGS = {"latest.log", "debug.log"}  # the newest ones, whatever their age


@dataclass
class CleanUp:
    key: str  # "versions", "backups", "logs" or "cache"
    label: str
    size: int
    paths: list[Path] = field(default_factory=list)
    ticked: bool = True  # ticked to begin with
    to_trash: bool = False  # to the Recycle Bin instead of gone


@dataclass
class InstanceSize:
    id: str
    name: str
    mods: int
    total: int


@dataclass
class Usage:
    parts: list[tuple[str, int]] = field(default_factory=list)  # (label, bytes), as shown in the bar
    instances: list[InstanceSize] = field(default_factory=list)  # biggest first
    cleanups: list[CleanUp] = field(default_factory=list)

    @property
    def total(self) -> int:
        return sum(size for _label, size in self.parts)


def _size(path: Path) -> int:
    if path.is_dir():
        return folder_size(path)
    try:
        return path.stat().st_size
    except OSError:
        return 0


# ---- what can go ----------------------------------------------------------------------------------------------------
def unused_versions(app, running: set[str] = frozenset()) -> tuple[list[str], list[Path]]:
    """Downloaded Minecraft versions that no instance uses, and the files only they need: (versions, paths)."""
    games = app.games
    used = {i.game_version for i in app.manager.list()} | set(running)
    unused = [v for v in games.installed_versions() if v not in used and (games.versions_dir / v / f"{v}.json").is_file()]
    if not unused:
        return [], []
    paths: list[Path] = []
    kept_indexes: set[str] = set()
    old_indexes: set[str] = set()
    sure = True  # every version that stays could be read, so what's left over really isn't used
    for d in sorted(p for p in games.versions_dir.iterdir() if p.is_dir()):
        try:
            info = json.loads((d / f"{d.name}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            sure = False
            continue
        gone = d.name in unused or info.get("inheritsFrom") in unused  # a loader's own version of an unused one
        if gone:
            paths.append(d)
        index = (info.get("assetIndex") or {}).get("id")
        if index:
            (old_indexes if gone else kept_indexes).add(index)
    for v in unused:
        paths += [p for p in (games.root / "natives" / v, *(games.root / "loaders").glob(f"*/{v}")) if p.exists()]
    if sure:
        paths += _unused_assets(games.assets_dir, old_indexes - kept_indexes, kept_indexes)
    return unused, paths


def _unused_assets(assets: Path, old: set[str], kept: set[str]) -> list[Path]:
    """Sounds, languages and so on that only the old versions' lists mention."""
    def hashes(index: str) -> set[str]:
        data = json.loads((assets / "indexes" / f"{index}.json").read_text(encoding="utf-8"))
        return {o.get("hash", "") for o in (data.get("objects") or {}).values()}

    try:
        needed = set().union(*(hashes(i) for i in kept)) if kept else set()
    except (OSError, ValueError):
        return []  # can't tell what's still needed: leave them all
    out: list[Path] = []
    gone: set[str] = set()
    for index in sorted(old):
        try:
            gone |= hashes(index) - needed
        except (OSError, ValueError):
            continue
        out.append(assets / "indexes" / f"{index}.json")
    objects = assets / "objects"
    return out + [p for h in sorted(gone) if len(h) == 40 and (p := objects / h[:2] / h).is_file()]


def old_backups(app, now: float) -> list[Path]:
    """World backups older than 30 days, but never a world's newest one."""
    out = []
    for inst in _own(app):
        seen: set[str] = set()
        for b in list_backups(inst):  # newest first
            if b.folder in seen and now - b.made > OLD_BACKUP_DAYS * DAY:
                out.append(b.path)
            seen.add(b.folder)
    return out


def old_logs(app, now: float, running: set[str] = frozenset()) -> list[Path]:
    """Logs and crash reports older than a week. Not the newest log, and not an instance that's being played."""
    out = []
    folders = [(app.home / "logs", (".log", ".gz"))]  # Craftd's own copy of each instance's last game log
    for inst in _own(app):
        if inst.id not in running:
            folders += [(inst.game_dir / "logs", (".log", ".gz")), (inst.game_dir / "crash-reports", (".txt",))]
    for folder, endings in folders:
        try:
            with os.scandir(folder) as entries:
                out += [Path(e.path) for e in entries if e.is_file(follow_symlinks=False)
                        and e.name.lower().endswith(endings) and e.name not in KEEP_LOGS
                        and now - e.stat().st_mtime > OLD_LOG_DAYS * DAY]
        except OSError:
            continue
    return sorted(out)


def _own(app) -> list:
    return [i for i in app.manager.list() if i.kind == "craftd"]


# ---- measuring -------------------------------------------------------------------------------------------------------
def measure(app, progress: Progress = lambda _m: None, running: dict[str, str] | None = None,
            now: float | None = None) -> Usage:
    """Add everything up (slow: run it in the background). running: {instance id: Minecraft version} being played."""
    running, now = running or {}, now or time.time()
    home, use = app.home, Usage()
    backups = logs = instances = 0
    for inst in _own(app):
        progress(f"Measuring {inst.name}…")
        total, b = folder_size(inst.root), folder_size(inst.game_dir / "backups")
        saved = folder_size(inst.game_dir / "logs") + folder_size(inst.game_dir / "crash-reports")
        use.instances.append(InstanceSize(inst.id, inst.name, folder_size(inst.mods_dir), total))
        backups, logs, instances = backups + b, logs + saved, instances + total - b - saved
    use.instances.sort(key=lambda i: (-i.total, i.name.lower()))
    progress("Measuring Minecraft's files…")
    game = folder_size(app.games.root) + folder_size(app.java.root)
    cache = folder_size(home / "cache")
    logs += folder_size(home / "logs") + sum(_size(p) for p in home.glob("craftd.log*"))
    everything = folder_size(home)
    if home not in app.games.root.parents:  # (tests keep the game files somewhere else)
        everything += game
    other = max(everything - instances - backups - logs - game - cache, 0)  # skins, icons, settings, notes
    use.parts = [("Instances", instances), ("Minecraft and Java", game), ("World backups", backups), ("Logs", logs),
                 ("Cache", cache), ("Other", other)]

    progress("Looking for things to clean up…")
    versions, paths = unused_versions(app, set(running.values()))
    if versions:
        shown = ", ".join(versions[:4]) + (f" and {len(versions) - 4} more" if len(versions) > 4 else "")
        use.cleanups.append(CleanUp("versions", f"Minecraft versions no instance uses ({shown})",
                                    sum(map(_size, paths)), paths))
    for key, label, paths, ticked, trash in (
            ("backups", f"World backups older than {OLD_BACKUP_DAYS} days", old_backups(app, now), False, True),
            ("logs", "Old logs and crash reports", old_logs(app, now, set(running)), True, False)):
        if paths:
            use.cleanups.append(CleanUp(key, label, sum(map(_size, paths)), paths, ticked, trash))
    size = sum(size for _label, size in app.cache_usage())
    if size:
        use.cleanups.append(CleanUp("cache", "Cache", size))
    return use


# ---- cleaning up ------------------------------------------------------------------------------------------------------
def clean(app, chosen: list[CleanUp], trash: Callable[[Path], bool], progress: Progress = lambda _m: None
          ) -> tuple[int, list[str]]:
    """Do it. trash(path) puts a file in the Recycle Bin and says if it could. Returns (bytes freed or binned, what
    couldn't be removed)."""
    freed, problems = 0, []
    for item in chosen:
        progress(f"Cleaning up: {item.label}…")
        if item.key == "cache":
            app.clear_cache()
            freed += item.size
            continue
        for path in item.paths:
            size = _size(path)
            try:
                if item.to_trash:
                    if path.exists() and not trash(path):
                        raise OSError("the Recycle Bin didn't take it")
                elif path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink(missing_ok=True)
            except OSError as exc:
                log.warning("Couldn't clean up %s: %s", path, exc)
                problems.append(path.name)
                continue
            freed += size
    log.info("Cleaned up %d bytes (%s)", freed, ", ".join(i.key for i in chosen))
    return freed, problems
