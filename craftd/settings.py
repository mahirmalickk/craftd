"""User preferences, saved as settings.json in Craftd's data folder.

The font isn't a setting: Craftd always uses Monocraft, a Minecraft-style pixel font."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

SYSTEM_THEME_LABEL = "Match Windows" if sys.platform.startswith("win") else "Match system"
SYSTEM_THEME_WHERE = {  # where the OS's own light/dark switch lives
    "win": "Settings → Personalization → Colors",
    "darwin": "System Settings → Appearance",
}.get("win" if sys.platform.startswith("win") else sys.platform, "your system's appearance setting")
THEMES = {"system": SYSTEM_THEME_LABEL, "light": "Light (Iron)", "dark": "Dark (Netherite)"}
TEXT_SIZES = {1.0: "Default", 1.5: "Large"}
SIDEBAR_SIDES = {"left": "Left", "right": "Right"}
# Settings → Layout (1.6.0): how the main window is arranged
LAYOUTS = {"craftd": "Craftd", "classic": "Classic", "rail": "Rail"}
LAYOUT_NOTES = {
    "craftd": "A sidebar with your instances; the selected one's details beside it",
    "classic": "A toolbar, a big grid and a side panel (like MultiMC and Prism)",
    "rail": "An icon rail and pages (like the Modrinth App)",
}
TILE_SIZES = {"small": "Small", "medium": "Medium", "large": "Large"}
SIDE_SETTING = {"craftd": "sidebar_side", "classic": "panel_side", "rail": "rail_side"}  # each layout's own side
MOD_SORTS = ("off", "on", "name", "name-back", "version", "version-back", "source", "source-back")
INSTANCE_SORTS = ("name", "mine", "played", "newest", "version")
MIN_MEMORY_MB, MAX_MEMORY_MB = 1024, 65536  # what Settings → Memory allows
PROXY_MODES = {"system": "Use system settings", "none": "None", "http": "HTTP proxy"}


@dataclass
class Settings:
    # Appearance
    theme: str = "system"  # "system", "light" or "dark"
    text_scale: float = 1.0
    sidebar_side: str = "left"  # "left" or "right": drag the smooth stone, or Settings → Layout
    # Layout (1.6.0)
    layout: str = "craftd"  # "craftd", "classic" or "rail"
    panel_side: str = "right"  # Classic: the side panel's side (like Prism's)
    rail_side: str = "left"  # Rail: the rail's side
    tile_size: str = "medium"  # instance tiles and cards: "small", "medium" or "large"
    status_bar: bool = True
    rail_labels: bool = False  # Rail: names under the icons
    # General
    check_waitlist_on_start: bool = True
    backup_worlds_on_version_change: bool = True  # 1.6.2: zip an instance's worlds before its version changes
    open_log_on_launch: bool = True  # 1.6.3: show Logs → Game Log when a game starts (like Prism's console)
    check_mods_before_launch: bool = True  # 1.9.0: find missing or mismatched mods before the game crashes
    # 1.9.0: Windows notifications, only while Craftd isn't in front
    notify_installs: bool = True
    notify_crashes: bool = True
    notify_updates: bool = True
    discord_status: bool = False  # 1.9.0: show the instance you're playing on Discord
    prism_folder: str = ""  # "" = find Prism's instances folder automatically
    multimc_folder: str = ""  # MultiMC is portable, so this is set by the user (Settings or Import from)
    last_launcher: str = "prism"  # the launcher picked last in "Move to Prism/MultiMC…"
    # Import from: folders picked for these launchers ("" = their usual place)
    official_folder: str = ""  # the Minecraft Launcher's .minecraft
    modrinth_folder: str = ""  # the Modrinth App's app folder (with app.db)
    curseforge_folder: str = ""  # CurseForge's Instances folder
    # Prism/MultiMC instance folders the "Found N instances… Import from" note was dismissed for
    dismissed_imports: list = field(default_factory=list)
    # 1.8.0: the first-start setup ("" = not offered yet, "started", "done") and the guide ("" = not seen yet,
    # "started" = its second half waits for your first instance, "done")
    setup: str = ""
    guide: str = ""
    # Mods
    stable_first: bool = True  # pick full releases over betas when both exist
    auto_dependencies: bool = True
    hide_installed: bool = True  # in Add from Modrinth
    check_updates_on_start: bool = True  # 1.9.0: the update badges on the instances
    mods_sort: str = "off"  # 1.9.1: the Mods list's order, one of MOD_SORTS ("off": turned-off mods first)
    instance_sort: str = "name"  # 1.9.1: Classic's and Rail's order, one of INSTANCE_SORTS ("mine": as you dragged them)
    # Carry Over defaults
    carry_copy_local: bool = False
    carry_packs: bool = True
    carry_config: bool = True
    carry_options_servers: bool = True  # only ever when the new instance has none yet
    # Java
    java_path: str = ""  # "" = Mojang's Java for each Minecraft version (downloaded automatically)
    jvm_args: str = ""  # extra Java arguments
    # Memory (MB)
    max_memory_mb: int = 4096
    min_memory_mb: int = 512
    # Skin editor: the model (True) or the flat skin (False) in the middle
    skin_editor_model_big: bool = False
    # Network
    proxy: str = "system"
    proxy_host: str = ""
    proxy_port: int = 8080
    timeout: int = 20  # seconds

    @classmethod
    def load(cls, home: Path) -> "Settings":
        try:
            data = json.loads((home / "settings.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        if not isinstance(data, dict):
            return cls()
        s = cls()
        for f in fields(cls):  # keep only known keys of the right type; older files just lack the new ones
            value = data.get(f.name)
            default = getattr(s, f.name)
            if isinstance(default, bool):
                if isinstance(value, bool):
                    setattr(s, f.name, value)
            elif isinstance(default, (int, float)):
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    setattr(s, f.name, type(default)(value))
            elif isinstance(default, list):
                if isinstance(value, list):
                    setattr(s, f.name, [v for v in value if isinstance(v, str)])
            elif isinstance(value, str):
                setattr(s, f.name, value)
        if s.theme not in THEMES:
            s.theme = "system"
        s.text_scale = 1.5 if s.text_scale >= 1.15 else 1.0  # older versions had more steps
        if s.sidebar_side not in SIDEBAR_SIDES:
            s.sidebar_side = "left"
        if s.layout not in LAYOUTS:
            s.layout = "craftd"
        if s.panel_side not in SIDEBAR_SIDES:
            s.panel_side = "right"
        if s.rail_side not in SIDEBAR_SIDES:
            s.rail_side = "left"
        if s.tile_size not in TILE_SIZES:
            s.tile_size = "medium"
        if s.mods_sort not in MOD_SORTS:
            s.mods_sort = "off"
        if s.instance_sort not in INSTANCE_SORTS:
            s.instance_sort = "name"
        if s.last_launcher not in ("prism", "multimc"):
            s.last_launcher = "prism"
        if s.proxy not in PROXY_MODES:
            s.proxy = "system"
        s.proxy_port = min(max(s.proxy_port, 1), 65535)
        s.timeout = min(max(s.timeout, 5), 120)
        s.max_memory_mb = min(max(s.max_memory_mb, MIN_MEMORY_MB), MAX_MEMORY_MB)
        s.min_memory_mb = min(max(s.min_memory_mb, 256), s.max_memory_mb)
        return s

    def save(self, home: Path) -> None:
        (home / "settings.json").write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
