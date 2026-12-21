"""Per-instance activity (1.6.1): how long you've played each instance, when you last played it, and pins.

Kept in <home>/activity.json, by instance id:
    {"format": 1, "instances": {"<id>": {"seconds": 1234, "last_played": 1765.0, "pinned": true, "notes": "…"}},
     "last": "<id>"}

Craftd counts a session from launch to the game closing. Instances linked from Prism or MultiMC also carry the
time those launchers recorded (instance.cfg: totalTimePlayed in seconds, lastLaunchTime in milliseconds), so the
total is what you've played there plus what you've played through Craftd. Craftd never writes their files.
"""

from __future__ import annotations

import json
import time
from datetime import date, datetime
from pathlib import Path

from .instances import Instance, _cfg_value

FILE = "activity.json"


def _prism_times(root: Path, cache: dict) -> tuple[int, float | None]:
    """(seconds played, last launch as a timestamp) from a Prism/MultiMC instance.cfg; cached by mtime."""
    cfg = root / "instance.cfg"
    try:
        mtime = cfg.stat().st_mtime
    except OSError:
        return 0, None
    hit = cache.get(cfg)
    if hit and hit[0] == mtime:
        return hit[1]
    seconds, last = 0, None
    try:
        for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, value = line.partition("=")
            key, value = key.strip(), _cfg_value(value)
            try:
                if key == "totalTimePlayed":
                    seconds = max(0, int(float(value)))
                elif key == "lastLaunchTime":
                    ms = float(value)
                    last = ms / 1000 if ms > 0 else None
            except ValueError:
                pass
    except OSError:
        pass
    cache[cfg] = (mtime, (seconds, last))
    return seconds, last


def _prism_notes(root: Path) -> str:
    """The notes Prism/MultiMC keep in instance.cfg (notes=…, with \\n for line breaks)."""
    try:
        for line in (root / "instance.cfg").read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "notes":
                return _cfg_value(value).replace("\\n", "\n")
    except OSError:
        pass
    return ""


class Activity:
    """Playtime, last played and pins for every instance."""

    def __init__(self, home: Path):
        self.path = Path(home) / FILE
        self.entries: dict[str, dict] = {}
        self.last: str | None = None  # the instance played most recently through Craftd
        self._cfg_cache: dict = {}
        self.load()

    # ---- storage ---------------------------------------------------------------------------------------
    def load(self) -> None:
        self.entries, self.last = {}, None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        raw = data.get("instances") if isinstance(data, dict) else None
        if isinstance(raw, dict):
            for key, value in raw.items():
                if isinstance(key, str) and isinstance(value, dict):
                    try:
                        seconds = max(0, int(float(value.get("seconds") or 0)))
                    except (TypeError, ValueError):
                        seconds = 0
                    self.entries[key] = {
                        **({"notes_set": True} if value.get("notes_set") is True else {}),
                        **({"notes": value["notes"]} if isinstance(value.get("notes"), str) else {}),
                        "seconds": seconds,
                        "last_played": float(value["last_played"]) if isinstance(value.get("last_played"),
                                                                                  (int, float)) else None,
                        "pinned": value.get("pinned") is True,
                    }
        if isinstance(data.get("last"), str):
            self.last = data["last"]

    def save(self) -> None:
        data = {"format": 1, "instances": self.entries, "last": self.last}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def _entry(self, inst_id: str) -> dict:
        return self.entries.setdefault(inst_id, {"seconds": 0, "last_played": None, "pinned": False})

    # ---- playing ---------------------------------------------------------------------------------------
    def started(self, inst_id: str, when: float | None = None) -> None:
        """A game was launched: it's the last played now (like Prism's "last launched")."""
        self._entry(inst_id)["last_played"] = when if when is not None else time.time()
        self.last = inst_id
        self.save()

    def finished(self, inst_id: str, started: float, ended: float | None = None) -> int:
        """A game closed: add its session. Returns the session's seconds."""
        ended = ended if ended is not None else time.time()
        seconds = max(0, int(ended - started))
        entry = self._entry(inst_id)
        entry["seconds"] += seconds
        entry["last_played"] = max(entry["last_played"] or 0, started)
        self.save()
        return seconds

    def played(self, inst: Instance, running_since: float | None = None) -> int:
        """Seconds played: through Craftd, plus Prism's/MultiMC's own count for instances linked from them, plus
        the session running now (if any)."""
        seconds = self.entries.get(inst.id, {}).get("seconds", 0)
        if inst.kind == "prism":
            seconds += _prism_times(inst.root, self._cfg_cache)[0]
        if running_since:
            seconds += max(0, int(time.time() - running_since))
        return seconds

    def last_played(self, inst: Instance) -> float | None:
        mine = self.entries.get(inst.id, {}).get("last_played")
        theirs = _prism_times(inst.root, self._cfg_cache)[1] if inst.kind == "prism" else None
        times = [t for t in (mine, theirs) if t]
        return max(times) if times else None

    def total(self, instances: list[Instance], running: dict | None = None) -> int:
        running = running or {}
        return sum(self.played(i, getattr(running.get(i.id), "started", None)) for i in instances)

    # ---- pins ------------------------------------------------------------------------------------------
    def pinned(self, inst_id: str) -> bool:
        return self.entries.get(inst_id, {}).get("pinned", False)

    def set_pinned(self, inst_id: str, on: bool) -> None:
        self._entry(inst_id)["pinned"] = bool(on)
        self.save()

    # ---- notes (1.6.2) ---------------------------------------------------------------------------------
    def notes(self, inst: Instance) -> str:
        """This instance's notes. One linked from Prism/MultiMC starts with the notes written there."""
        mine = self.entries.get(inst.id, {}).get("notes")
        if mine or (inst.id in self.entries and "notes_set" in self.entries[inst.id]):
            return mine or ""
        if inst.kind == "prism":
            return _prism_notes(inst.root)
        return ""

    def set_notes(self, inst_id: str, text: str) -> None:
        entry = self._entry(inst_id)
        if entry.get("notes") == text and "notes_set" in entry:
            return
        entry["notes"] = text
        entry["notes_set"] = True  # even when emptied: don't bring Prism's back
        self.save()

    # ---- instances coming and going ---------------------------------------------------------------------
    def forget(self, inst_id: str) -> None:
        """Deleted or unlinked."""
        changed = self.entries.pop(inst_id, None) is not None
        if self.last == inst_id:
            self.last, changed = None, True
        if changed:
            self.save()

    def rekey(self, old_id: str, new_id: str) -> None:
        """Got a new id (moved into Prism or MultiMC): keep its playtime and pin."""
        if old_id in self.entries:
            self.entries[new_id] = self.entries.pop(old_id)
        if self.last == old_id:
            self.last = new_id
        self.save()


# ---- words -----------------------------------------------------------------------------------------------
def duration(seconds: int) -> str:
    """12h 40m · 45m · under a minute · "" for nothing yet."""
    if seconds <= 0:
        return ""
    if seconds < 60:
        return "under a minute"
    hours, minutes = divmod(seconds // 60, 60)
    return f"{hours}h {minutes}m" if hours else f"{minutes}m"


def when(timestamp: float | None, now: float | None = None) -> str:
    """today · yesterday · 3 days ago · on Dec 2 · on Dec 2, 2025 · "" for never."""
    if not timestamp:
        return ""
    today = date.fromtimestamp(now if now is not None else time.time())
    day = date.fromtimestamp(timestamp)
    days = (today - day).days
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    if days < 7:
        return f"{days} days ago"
    stamp = datetime.fromtimestamp(timestamp)
    return f"on {stamp:%b} {stamp.day}" + (f", {stamp.year}" if stamp.year != today.year else "")
