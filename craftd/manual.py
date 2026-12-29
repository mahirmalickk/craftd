"""Files Craftd isn't allowed to download (1.7.0).

Some CurseForge authors turn off downloads by other apps. Craftd never downloads those files: it opens each one's
CurseForge page, the user downloads it there, and Craftd picks the file up from the Downloads folder (or wherever
they drop it) by name and checks its SHA-1 before copying it into the instance.
"""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass
class ManualFile:
    title: str  # the mod's name
    filename: str
    page_url: str  # the file's CurseForge page
    sha1: str | None
    folder: Path  # where it goes (an instance's mods folder, ...)
    author: str = ""
    replaces: Path | None = None  # an update: the old jar to delete once the new one is in
    disabled: bool = False  # put it in turned off (an update of a turned-off mod)
    world_for: object | None = None  # a world: unpacked into this instance instead of copied (1.9.0)
    project_id: str = ""
    unpacked: bool = False

    @property
    def dest(self) -> Path:
        return self.folder / (self.filename + (".disabled" if self.disabled else ""))

    @property
    def done(self) -> bool:
        if self.world_for is not None:
            return self.unpacked
        base = self.folder / self.filename
        return base.is_file() or base.with_name(base.name + ".disabled").is_file()


def _sha1(path: Path) -> str | None:
    try:
        h = hashlib.sha1()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 16), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def matches(item: ManualFile, path: Path) -> bool:
    """Is this downloaded file the one wanted? Same SHA-1 (browsers rename duplicates: "x (1).jar"), or the same
    name when CurseForge gave no hash."""
    if not path.is_file():
        return False
    if item.sha1:
        return _sha1(path) == item.sha1
    return path.name == item.filename


def place(item: ManualFile, src: Path) -> None:
    if item.world_for is not None:
        from .worlds import import_zip, remember_source
        for world in import_zip(src, item.world_for, name=item.title):
            remember_source(world, item.project_id)
        item.unpacked = True
        return
    item.folder.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, item.dest)
    if item.replaces and item.replaces.resolve() != item.dest.resolve():
        item.replaces.unlink(missing_ok=True)


def pick_up(items: list[ManualFile], folders: list[Path]) -> list[ManualFile]:
    """Copy any wanted file found in these folders into place. Returns the ones newly put in."""
    found = []
    for item in items:
        if item.done:
            continue
        stem = Path(item.filename).stem
        for folder in folders:
            try:
                candidates = [p for p in folder.iterdir() if p.is_file() and p.name.startswith(stem)
                              and p.suffix.lower() == Path(item.filename).suffix.lower()]
            except OSError:
                continue
            hit = next((p for p in candidates if matches(item, p)), None)
            if hit:
                place(item, hit)
                found.append(item)
                break
    return found


def add_file(items: list[ManualFile], path: Path) -> ManualFile | None:
    """A file the user picked or dropped: put it in if it's one of the wanted ones."""
    for item in items:
        if not item.done and matches(item, path):
            place(item, path)
            return item
    return None
