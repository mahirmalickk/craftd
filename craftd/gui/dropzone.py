"""Dropping files onto Craftd's window (1.6.4): a hint over the window while dragging, then the right action for
each file (see craftd/dropped.py)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QWidget

from ..dropped import Dropped
from . import theme

NEEDS_INSTANCE = {"mod", "resourcepack", "shaderpack", "world"}


def dropped_paths(event) -> list[Path]:
    data = event.mimeData()
    if not data.hasUrls():
        return []
    return [Path(u.toLocalFile()) for u in data.urls() if u.isLocalFile() and u.toLocalFile()]


def hint(items: list[Dropped], inst, curseforge: bool = True) -> tuple[str, bool]:
    """(what dropping will do, whether it can). curseforge: this copy of Craftd can reach CurseForge."""
    kinds = {d.kind for d in items}
    if not items or kinds == {"unknown"}:
        return "Craftd doesn't know what to do with this file", False
    if len(items) == 1:
        d = items[0]
        if d.kind == "modpack":
            return "Drop to install this modpack as a new instance", True
        if d.kind == "instance":
            return "Drop to bring in this instance", True
        if d.kind == "curseforge":
            if not curseforge:
                return "This copy of Craftd has no CurseForge key, so it can't install CurseForge modpacks", False
            return "Drop to install this CurseForge modpack as a new instance", True
        if d.kind == "datapack":
            return "Data packs go inside a world: put it in the world's datapacks folder", False
    if kinds & NEEDS_INSTANCE and inst is None:
        return "Select an instance first, then drop it here", False
    if len(items) == 1:
        return f"Drop to add this {items[0].label} to {inst.name}", True
    if len(kinds - {"unknown"}) == 1:
        label = items[0].label if items[0].kind != "unknown" else next(d.label for d in items if d.kind != "unknown")
        plural = {"mod": "mods", "resource pack": "resource packs", "shader": "shaders", "world": "worlds",
                  "modpack": "modpacks", "instance": "instances"}.get(label, label + "s")
        where = f" to {inst.name}" if inst is not None and items[0].kind in NEEDS_INSTANCE else ""
        return f"Drop to add {len(items)} {plural}{where}", True
    return f"Drop to add {len(items)} files", True


class DropOverlay(QLabel):
    """A dashed panel over the window while files are dragged over it."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def show_hint(self, text: str, ok: bool) -> None:
        accent = theme.color("accent") if ok else theme.color("danger")
        bg = theme.color("surface")
        self.setStyleSheet(f"QLabel {{ background: {bg}; color: {accent}; border: 4px dashed {accent}; "
                           f"font-size: 22px; padding: 40px; }}")
        self.setText(text)
        self.setGeometry(self.parentWidget().rect().adjusted(24, 24, -24, -24))
        self.raise_()
        self.show()
