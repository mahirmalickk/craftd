"""Per-instance settings (1.6.3): Java, memory, the game window, commands, the account and what to open.

Kept in <home>/instance-settings.json, by instance id:
    {"format": 1, "instances": {"<id>": {"memory": true, "max_memory_mb": 6144, ...}}}

Each section (Java, memory, game window, commands) has its own switch: off means "use Craftd's settings", the way
Prism's "override" checkboxes work. The account ("" = whoever is active in Craftd) and "when it starts" (title
screen, a world or a server) are always the instance's own.

Instances linked from Prism or MultiMC start with the overrides those launchers saved in instance.cfg (memory, Java,
Java arguments, window size, commands, join a server) until they're changed in Craftd. Craftd never writes their
files.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .instances import Instance, _cfg_value

FILE = "instance-settings.json"
JOIN = {"": "Title screen", "world": "A world", "server": "A server"}
MIN_SIZE, MAX_SIZE = 320, 7680  # game window, pixels


@dataclass
class InstanceSettings:
    # Java: on = this instance's own Java and arguments ("" Java = Mojang's for its version)
    java: bool = False
    java_path: str = ""
    jvm_args: str = ""
    # Memory (MB)
    memory: bool = False
    min_memory_mb: int = 512
    max_memory_mb: int = 4096
    # Game window: on = this size (off = Minecraft's own default)
    window: bool = False
    width: int = 1280
    height: int = 720
    # Commands: run before Minecraft starts (it waits; failing stops the launch) and after it closes
    commands: bool = False
    pre_launch: str = ""
    post_exit: str = ""
    # The account to play as ("" = the active one in Craftd)
    account: str = ""
    # When it starts: "" title screen, "world" (a save folder) or "server" (an address)
    join: str = ""
    join_world: str = ""
    join_server: str = ""

    @property
    def is_default(self) -> bool:
        """Nothing of its own turned on (values kept under a switch that's off don't count)."""
        return not (self.java or self.memory or self.window or self.commands or self.account or self.join)

    def joining(self) -> tuple[str, str] | None:
        """("world", folder) or ("server", address) to open at launch, or None for the title screen."""
        if self.join == "world" and self.join_world.strip():
            return "world", self.join_world.strip()
        if self.join == "server" and self.join_server.strip():
            return "server", self.join_server.strip()
        return None


def _clean(raw: dict) -> InstanceSettings:
    """Settings from JSON: unknown keys dropped, wrong types back to their defaults."""
    out = InstanceSettings()
    for f in fields(InstanceSettings):
        value = raw.get(f.name, getattr(out, f.name))
        default = getattr(out, f.name)
        if isinstance(default, bool):
            ok = isinstance(value, bool)
        elif isinstance(default, int):
            ok = isinstance(value, int) and not isinstance(value, bool)
        else:
            ok = isinstance(value, str)
        if ok:
            setattr(out, f.name, value)
    if out.join not in JOIN:
        out.join = ""
    out.width = min(max(out.width, MIN_SIZE), MAX_SIZE)
    out.height = min(max(out.height, MIN_SIZE // 2), MAX_SIZE)
    return out


def _true(value: str) -> bool:
    return value.strip().lower() == "true"


def from_prism(root: Path) -> InstanceSettings | None:
    """The overrides a Prism/MultiMC instance.cfg turns on, as Craftd settings. None when it has none."""
    try:
        text = (root / "instance.cfg").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    cfg = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            cfg[key.strip()] = _cfg_value(value)

    def number(key: str, default: int) -> int:
        try:
            return int(float(cfg.get(key, "")))
        except ValueError:
            return default

    s = InstanceSettings()
    if _true(cfg.get("OverrideMemory", "")):
        s.memory = True
        s.max_memory_mb = number("MaxMemAlloc", s.max_memory_mb)
        s.min_memory_mb = min(number("MinMemAlloc", s.min_memory_mb), s.max_memory_mb)
    if _true(cfg.get("OverrideJavaLocation", "")) or _true(cfg.get("OverrideJavaArgs", "")):
        s.java = True
        if _true(cfg.get("OverrideJavaLocation", "")):
            s.java_path = cfg.get("JavaPath", "")
        if _true(cfg.get("OverrideJavaArgs", "")):
            s.jvm_args = cfg.get("JvmArgs", "")
    if _true(cfg.get("OverrideWindow", "")):
        s.window = True
        s.width = number("MinecraftWinWidth", s.width)
        s.height = number("MinecraftWinHeight", s.height)
    if _true(cfg.get("OverrideCommands", "")):
        s.commands = True
        s.pre_launch = cfg.get("PreLaunchCommand", "")
        s.post_exit = cfg.get("PostExitCommand", "")
    if _true(cfg.get("JoinServerOnLaunch", "")) and cfg.get("JoinServerOnLaunchAddress", "").strip():
        s.join, s.join_server = "server", cfg["JoinServerOnLaunchAddress"].strip()
    if cfg.get("JoinWorldOnLaunch", "").strip():  # newer Prism: the world's folder
        s.join, s.join_world = "world", cfg["JoinWorldOnLaunch"].strip()
    s = _clean(asdict(s))
    return None if s.is_default else s


class InstanceSettingsStore:
    def __init__(self, home: Path):
        self.path = Path(home) / FILE
        self.entries: dict[str, InstanceSettings] = {}
        self.load()

    def load(self) -> None:
        self.entries = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        items = data.get("instances") if isinstance(data, dict) else None
        if isinstance(items, dict):
            for key, raw in items.items():
                if isinstance(key, str) and isinstance(raw, dict):
                    self.entries[key] = _clean(raw)

    def save(self) -> None:
        data = {"format": 1, "instances": {k: asdict(v) for k, v in sorted(self.entries.items())}}
        tmp = self.path.with_name(self.path.name + ".craftd-tmp")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def get(self, inst: Instance) -> InstanceSettings:
        """A copy: change it, then set() it. Prism/MultiMC instances start with what that launcher had."""
        saved = self.entries.get(inst.id)
        if saved is not None:
            return _clean(asdict(saved))
        if inst.kind == "prism":
            imported = from_prism(inst.root)
            if imported:
                return imported
        return InstanceSettings()

    def has_own(self, inst: Instance) -> bool:
        """Whether this instance has anything of its own (saved in Craftd or brought in from Prism)."""
        return not self.get(inst).is_default

    def set(self, inst_id: str, settings: InstanceSettings) -> None:
        """Save an instance's settings. Default ones are still kept for Prism instances, so a cleared override
        stays cleared instead of coming back from instance.cfg."""
        self.entries[inst_id] = _clean(asdict(settings))
        self.save()

    def forget(self, inst_id: str) -> None:
        if self.entries.pop(inst_id, None) is not None:
            self.save()

    def rekey(self, old: str, new: str) -> None:
        if old in self.entries:
            self.entries[new] = self.entries.pop(old)
            self.save()

    def account_removed(self, uuid: str) -> None:
        """Signing an account out: its instances go back to the active account."""
        changed = False
        for s in self.entries.values():
            if s.account == uuid:
                s.account, changed = "", True
        if changed:
            self.save()
