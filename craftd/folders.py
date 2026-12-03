"""Folders in the sidebar, and custom icons for folders and instances (folders.json + the icons folder).

Folders are Craftd's own way of tidying the instance grid: putting an instance in a folder never moves its files
and never changes Prism's or MultiMC's groups. Deleting a folder puts its instances back in the main grid.

Custom icons are copied into Craftd's data folder (icons/), so the picture you chose can be moved or deleted
afterwards without the icon disappearing.
"""

from __future__ import annotations

import json
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .log import log

FOLDERS_FILE = "folders.json"
ICON_TYPES = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp")


@dataclass
class Folder:
    id: str
    name: str
    icon: str = ""  # file name in the icons folder, or "" for the default folder icon
    instances: list[str] = field(default_factory=list)  # instance ids, in the order they were added


class FolderStore:
    def __init__(self, home: Path):
        self.home = home
        self.path = home / FOLDERS_FILE
        self.icons_dir = home / "icons"
        self.folders: list[Folder] = []
        self.instance_icons: dict[str, str] = {}  # instance id → file name in the icons folder
        self.load()

    # ---- file --------------------------------------------------------------------------------------
    def load(self) -> None:
        self.folders, self.instance_icons = [], {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("Couldn't read %s (%s): starting with no folders", self.path.name, exc)
            return
        seen: set[str] = set()
        for raw in data.get("folders", []):
            if not isinstance(raw, dict) or not raw.get("id"):
                continue
            ids = [i for i in raw.get("instances", []) if isinstance(i, str) and i not in seen]
            seen.update(ids)
            self.folders.append(Folder(str(raw["id"]), str(raw.get("name") or "Folder"), str(raw.get("icon") or ""),
                                       ids))
        icons = data.get("instance_icons", {})
        self.instance_icons = {k: v for k, v in icons.items() if isinstance(k, str) and isinstance(v, str)} \
            if isinstance(icons, dict) else {}

    def save(self) -> None:
        data = {"format": 1, "folders": [vars(f) for f in self.folders], "instance_icons": self.instance_icons}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".craftd-tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    # ---- folders -----------------------------------------------------------------------------------
    def get(self, folder_id: str) -> Folder | None:
        return next((f for f in self.folders if f.id == folder_id), None)

    def folder_of(self, instance_id: str) -> Folder | None:
        return next((f for f in self.folders if instance_id in f.instances), None)

    def create(self, name: str) -> Folder:
        name = name.strip()
        if not name:
            raise ValueError("A folder needs a name")
        folder = Folder(uuid.uuid4().hex[:12], name)
        self.folders.append(folder)
        self.save()
        return folder

    def rename(self, folder_id: str, name: str) -> None:
        folder = self.get(folder_id)
        if folder and name.strip():
            folder.name = name.strip()
            self.save()

    def delete(self, folder_id: str) -> None:
        """Remove the folder. Its instances go back to the main grid; nothing is deleted from disk."""
        folder = self.get(folder_id)
        if folder:
            self._drop_icon(folder.icon)
            self.folders.remove(folder)
            self.save()

    def move(self, instance_id: str, folder_id: str | None) -> None:
        """Put an instance in a folder (or back in the main grid with None)."""
        for f in self.folders:
            if instance_id in f.instances:
                f.instances.remove(instance_id)
        target = self.get(folder_id) if folder_id else None
        if target:
            target.instances.append(instance_id)
        self.save()

    def forget_instance(self, instance_id: str) -> None:
        """An instance was deleted or unlinked: drop it from folders and its custom icon."""
        changed = False
        for f in self.folders:
            if instance_id in f.instances:
                f.instances.remove(instance_id)
                changed = True
        if instance_id in self.instance_icons:
            self._drop_icon(self.instance_icons.pop(instance_id))
            changed = True
        if changed:
            self.save()

    def rekey_instance(self, old_id: str, new_id: str) -> None:
        """An instance got a new id (e.g. moved from Craftd into Prism): keep its folder and icon."""
        for f in self.folders:
            f.instances = [new_id if i == old_id else i for i in f.instances]
        if old_id in self.instance_icons:
            self.instance_icons[new_id] = self.instance_icons.pop(old_id)
        self.save()

    # ---- icons -------------------------------------------------------------------------------------
    def _copy_icon(self, src: Path) -> str:
        src = Path(src)
        if src.suffix.lower() not in ICON_TYPES or not src.is_file():
            raise ValueError(f"{src.name} isn't a picture Craftd can use ({', '.join(ICON_TYPES)})")
        self.icons_dir.mkdir(parents=True, exist_ok=True)
        name = f"{uuid.uuid4().hex[:12]}{src.suffix.lower()}"
        shutil.copyfile(src, self.icons_dir / name)
        return name

    def _drop_icon(self, name: str) -> None:
        if name:
            (self.icons_dir / name).unlink(missing_ok=True)

    def set_folder_icon(self, folder_id: str, src: Path) -> None:
        folder = self.get(folder_id)
        if folder:
            new = self._copy_icon(src)
            self._drop_icon(folder.icon)
            folder.icon = new
            self.save()

    def set_instance_icon(self, instance_id: str, src: Path) -> None:
        new = self._copy_icon(src)
        self._drop_icon(self.instance_icons.get(instance_id, ""))
        self.instance_icons[instance_id] = new
        self.save()

    def reset_folder_icon(self, folder_id: str) -> None:
        folder = self.get(folder_id)
        if folder and folder.icon:
            self._drop_icon(folder.icon)
            folder.icon = ""
            self.save()

    def reset_instance_icon(self, instance_id: str) -> None:
        if instance_id in self.instance_icons:
            self._drop_icon(self.instance_icons.pop(instance_id))
            self.save()

    def icon_path(self, name: str) -> Path | None:
        return (self.icons_dir / name) if name and (self.icons_dir / name).is_file() else None


def launcher_icon(inst) -> Path | None:
    """The custom icon Prism/MultiMC shows for a linked instance, if it's an image file (their built-in icons
    like the grass block aren't files, so those get Craftd's own icon)."""
    if getattr(inst, "kind", "") != "prism":
        return None
    cfg = inst.root / "instance.cfg"
    key = ""
    try:
        for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("iconKey="):
                key = line.split("=", 1)[1].strip().strip('"')
                break
    except OSError:
        return None
    if not key or key == "default" or "/" in key or "\\" in key or ".." in key:
        return None
    icons = inst.root.parent.parent / "icons"  # next to the instances folder, for both Prism and MultiMC
    if not icons.is_dir():
        return None
    for f in icons.iterdir():
        if f.is_file() and f.stem == key and f.suffix.lower() in ICON_TYPES + (".svg",):
            return f
    return None
