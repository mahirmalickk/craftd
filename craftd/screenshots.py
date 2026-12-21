"""Screenshots (<game folder>/screenshots), newest first (1.6.2)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

KINDS = (".png", ".jpg", ".jpeg")


@dataclass
class Shot:
    path: Path
    taken: float  # the file's time: when Minecraft saved it
    size: int


def folder(inst) -> Path:
    return inst.game_dir / "screenshots"


def scan(inst) -> list[Shot]:
    d = folder(inst)
    if not d.is_dir():
        return []
    out = []
    for f in d.iterdir():
        if f.suffix.lower() in KINDS and f.is_file():
            try:
                st = f.stat()
            except OSError:
                continue
            out.append(Shot(f, st.st_mtime, st.st_size))
    return sorted(out, key=lambda s: (-s.taken, s.path.name))
