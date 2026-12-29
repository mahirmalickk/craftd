"""Which instances have updates (1.9.0): the badges on the instance tiles.

Every few hours, in the background, each instance's mods are checked the same way "Check for Updates" does it. An
instance made from a modpack counts as one update when the pack has a newer version: updating a pack's mods one by one
is a good way to break it. What's found is kept in the cache, so the badges are there right away next time.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Callable

from .instances import Instance
from .log import log
from .mods import LocalMod, mod_files

UPDATES_FILE = "updates.json"
CHECK_EVERY = 6 * 3600  # seconds
KEEP = ("id", "project_id", "version_number", "name", "version_type", "date_published", "files", "dependencies",
        "game_versions", "loaders", "source", "page_url")  # what installing an update needs


def folder_state(inst: Instance) -> list:
    """Changes when a mod is added, removed or replaced (turning one on or off doesn't matter), or on Edit Instance."""
    names = sorted(p.name.removesuffix(".disabled") for p in mod_files(inst.mods_dir))
    return [inst.game_version, inst.loader, len(names), hash_of(names)]


def hash_of(names: list[str]) -> str:
    import hashlib
    return hashlib.sha1("|".join(names).encode()).hexdigest()


class Updates:
    def __init__(self, home: Path):
        self.path = home / "cache" / UPDATES_FILE
        self._lock = threading.Lock()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self.found: dict[str, dict] = {k: v for k, v in data.items() if isinstance(v, dict)} \
            if isinstance(data, dict) else {}

    # ---- what's known ----------------------------------------------------------------------------------------------
    def count(self, inst_id: str) -> int:
        entry = self.found.get(inst_id) or {}
        return 1 if entry.get("pack") else len(entry.get("mods") or {})

    def mods(self, inst_id: str) -> dict[str, dict]:
        """{sha1 of the installed jar: the newer version}"""
        return dict((self.found.get(inst_id) or {}).get("mods") or {})

    def text(self, inst_id: str) -> str:
        """For the tile's tooltip."""
        pack = (self.found.get(inst_id) or {}).get("pack")
        if pack:
            return f"{pack.get('name', 'The modpack')} {pack.get('version', '')}".strip() + " is available"
        n = self.count(inst_id)
        return f"{n} mod update{'' if n == 1 else 's'}" if n else ""

    # ---- keeping it up to date -------------------------------------------------------------------------------------
    def put(self, inst: Instance, mods: dict[str, dict], pack: dict | None = None) -> None:
        slim = {sha1: {k: v[k] for k in KEEP if k in v} for sha1, v in mods.items()}
        entry = {"at": time.time(), "state": folder_state(inst), "mods": slim, "pack": pack}
        with self._lock:
            self.found[inst.id] = entry
        self.save()

    def keep_only(self, inst: Instance, installed: set[str]) -> bool:
        """Mods were updated or removed: forget their updates. True if that changed anything."""
        entry = self.found.get(inst.id)
        if not entry or not entry.get("mods"):
            return False
        left = {sha1: v for sha1, v in entry["mods"].items() if sha1 in installed}
        if len(left) == len(entry["mods"]):
            return False
        with self._lock:
            entry["mods"], entry["state"] = left, folder_state(inst)
        self.save()
        return True

    def forget(self, inst_id: str) -> None:
        with self._lock:
            gone = self.found.pop(inst_id, None)
        if gone is not None:
            self.save()

    def clear(self) -> None:
        with self._lock:
            self.found.clear()

    def save(self) -> None:
        with self._lock:
            text = json.dumps(self.found)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(self.path)
        except OSError as exc:  # only the badges: they're found again
            log.warning("Couldn't save %s: %s", self.path.name, exc)

    # ---- looking ----------------------------------------------------------------------------------------------------
    def fresh(self, inst: Instance, now: float | None = None) -> bool:
        entry = self.found.get(inst.id)
        return bool(entry) and (now or time.time()) - entry.get("at", 0) < CHECK_EVERY \
            and entry.get("state") == folder_state(inst)

    def look(self, app, inst: Instance) -> None:
        """Check one instance now."""
        from .packupdate import load_record, newer_versions
        rec = load_record(inst)
        if rec is None:
            mods: list[LocalMod] = app.scanner.scan(inst)
            if app.scanner.offline:
                return
            self.put(inst, app.installer.check_updates(inst, mods) if mods else {})
            return
        pack = None
        if rec.updatable:
            newer, installed = newer_versions(app.client, rec)
            on_beta = installed is not None and installed.get("version_type", "release") != "release"
            if app.installer.stable_first and not on_beta:
                newer = [v for v in newer if v.get("version_type", "release") == "release"]
            if newer and installed is not None:  # not sure what's installed: don't guess
                pack = {"name": rec.name, "version": newer[0].get("version_number") or newer[0].get("name") or ""}
        self.put(inst, {}, pack)

    def look_everywhere(self, app, cancel: threading.Event | None = None,
                        changed: Callable[[str], None] = lambda _id: None) -> dict[str, int]:
        """Check every instance that's due. Returns {instance id: updates} for those with more than before."""
        more: dict[str, int] = {}
        instances = app.manager.list()
        ids = {i.id for i in instances}
        for gone in [k for k in self.found if k not in ids]:
            self.forget(gone)
        for inst in instances:
            if cancel is not None and cancel.is_set():
                break
            if inst.loader == "vanilla" or not inst.mods_dir.is_dir() or self.fresh(inst):
                continue
            before = self.count(inst.id)
            try:
                self.look(app, inst)
            except Exception as exc:  # offline, or one site is down: tried again next time
                log.warning("Couldn't check %s for updates: %s", inst.name, exc)
                continue
            now = self.count(inst.id)
            if now != before:
                changed(inst.id)
            if now > before:
                more[inst.id] = now
        return more
