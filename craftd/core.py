"""One object that wires Craftd's pieces together (used by the GUI and the CLI)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from .installer import Installer
from .packs import PackInstaller
from .java import JavaRuntimes
from .launch import Launcher
from .instances import InstanceManager
from .modrinth import ModrinthClient, ModrinthError
from .mods import HashCache, ModScanner
from .paths import data_dir
from .settings import Settings
from .sync import CarryOver
from .versions import VersionOrder


class Craftd:
    def __init__(self, home: Path | None = None, client=None, auth=None, games=None, curseforge="auto"):
        self.home = home or data_dir()
        from .curseforge import CurseForgeClient, load_key
        from .sources import Sources
        if curseforge == "auto":  # Craftd's CurseForge key, if this copy has one (curseforge.py)
            key = load_key()
            curseforge = CurseForgeClient(key) if key else None
        self.modrinth = client or ModrinthClient()
        self.curseforge = curseforge
        self.client = Sources(self.modrinth, curseforge)  # Modrinth, and CurseForge for "cf:" ids (1.7.0)
        self.manager = InstanceManager(self.home)
        self.cache = HashCache(self.home / "cache" / "modrinth.json")
        self.scanner = ModScanner(self.client, self.cache)
        self.installer = Installer(self.client, self.scanner, self.cache)
        self.packs = PackInstaller(self.client, self.cache)  # resource packs and shaders
        self.order = self.packs.order = VersionOrder()
        self.carry = CarryOver(self.manager, self.scanner, self.installer, self.order)
        self.game_versions: list[dict] = []
        self._load_cached_versions()
        self.settings = Settings.load(self.home)
        self._loader_cache: dict = {}
        from .accounts import AccountStore
        from .auth import MicrosoftAuth
        self.accounts = AccountStore(self.home)
        self.auth = auth or MicrosoftAuth()
        from .gamefiles import GameFiles
        self.games = games or GameFiles(self.home / "game")
        self.java = JavaRuntimes(self.home / "java", self.games)  # Mojang's Java runtimes
        self.launcher = Launcher(self)
        from .folders import FolderStore
        self.folders = FolderStore(self.home)
        from .activity import Activity
        self.activity = Activity(self.home)  # playtime, last played, pins (1.6.1)
        from .instance_settings import InstanceSettingsStore
        self.instance_settings = InstanceSettingsStore(self.home)  # each instance's own settings (1.6.3)
        from .preflight import LaunchChecks
        from .updates import Updates
        self.launch_checks = LaunchChecks(self.home)  # mods that ran fine, so they aren't checked again (1.9.0)
        self.updates = Updates(self.home)  # which instances have updates (1.9.0)
        self.notify = lambda kind, title, text: False  # the window shows Windows notifications (gui/notify.py)
        from .logshare import LogShare
        self.log_share = LogShare()  # Logs → Share Log… (mclo.gs)
        from .discord import DiscordStatus
        self.discord = DiscordStatus()  # what you're playing, once it's turned on in Settings (1.9.0)
        from .skins import SkinLibrary, SkinService
        self.skins = SkinLibrary(self.home)  # the skin library (Settings → Skins)
        self.skin_service = SkinService(self)  # your Minecraft skin and cape
        self.apply_settings()

    def apply_settings(self, settings: Settings | None = None) -> None:
        """Hand the engine-side preferences (builds, dependencies, network) to the pieces that use them."""
        if settings is not None:
            self.settings = settings
        s = self.settings
        self.installer.stable_first = s.stable_first
        self.installer.auto_dependencies = s.auto_dependencies
        self.packs.stable_first = s.stable_first
        if hasattr(self.client, "configure_network"):
            self.client.configure_network(s.proxy, s.proxy_host, s.proxy_port, s.timeout)
        for part in (getattr(self, "auth", None), getattr(self, "games", None),
                     getattr(self, "log_share", None)):
            if hasattr(part, "configure_network"):
                part.configure_network(s.proxy, s.proxy_host, s.proxy_port, s.timeout)

    def skin_file(self, account) -> Path:
        """Where an account's skin PNG is cached (named after the skin, so a new skin is a new file)."""
        import hashlib
        tag = hashlib.sha1(account.skin_url.encode()).hexdigest()[:12] if account.skin_url else "none"
        return self.home / "cache" / "skins" / f"{account.uuid}-{tag}.png"

    # ---- Edit Instance ----------------------------------------------------------------------------
    def loader_versions(self, loader: str, game_version: str, launcher: str = "prism"):
        """Builds of a loader for a Minecraft version, newest first, named the way the launcher names them."""
        from .loaders import fetch_loader_versions
        key = (loader, game_version, launcher)
        if key not in self._loader_cache:
            session = getattr(self.client, "session", None)
            if session is None:
                import requests
                session = requests.Session()
            self._loader_cache[key] = fetch_loader_versions(session, loader, game_version, launcher,
                                                            timeout=self.settings.timeout)
        return self._loader_cache[key]

    def default_loader_version(self, loader: str, game_version: str, launcher: str = "prism") -> str | None:
        """The loader build the launcher itself would pick (recommended, else newest stable)."""
        from .loaders import default_version
        if loader == "vanilla":
            return None
        try:
            versions = self.loader_versions(loader, game_version, launcher)
        except Exception as exc:  # network or a launcher that doesn't list this loader
            raise ValueError(f"Couldn't get the {loader} versions for Minecraft {game_version}: {exc}") from exc
        pick = default_version(versions)
        if not pick:
            raise ValueError(f"There's no {loader} build for Minecraft {game_version} yet")
        return pick.version

    def new_instance(self, name: str, game_version: str, loader: str):
        """+ New Instance: a Craftd instance (in Craftd's data folder, launched by Craftd). It isn't added to
        Prism or MultiMC; right-click → Move to Prism/MultiMC… does that if wanted.

        The loader build is the one Prism would pick. Offline, Fabric and Quilt instances are still made:
        Launch picks the newest stable build the first time."""
        version = None
        if loader != "vanilla":
            try:
                version = self.default_loader_version(loader, game_version)
            except ValueError:
                if loader not in ("fabric", "quilt"):
                    raise
        return self.manager.create(name, game_version, loader, version)

    def move_to_launcher(self, inst, launcher: str):
        """Move a Craftd instance into Prism or MultiMC (it stays in Craftd, linked)."""
        from .launchers import LAUNCHERS, instances_dir
        parent = instances_dir(self.settings, launcher)
        if not parent:
            raise ValueError(f"Craftd doesn't know where {LAUNCHERS.get(launcher, launcher)}'s instances are.")
        version = inst.loader_version or self.default_loader_version(inst.loader, inst.game_version, launcher)
        new = self.manager.move_to_launcher(inst, launcher, parent, version)
        self.folders.rekey_instance(inst.id, new.id)  # keep its folder and custom icon
        self.activity.rekey(inst.id, new.id)  # and its playtime and pin
        self.instance_settings.rekey(inst.id, new.id)  # and its own settings
        return new

    # ---- storage ---------------------------------------------------------------------------------
    CACHE_ITEMS = {"modrinth.json": "Mod lookups (which jar is which Modrinth mod)",
                   "icons": "Mod icons from Add from Modrinth",
                   "game_versions.json": "Minecraft version list",
                   "fit-check": "Leftover build checks",
                   "modpacks": "Downloaded modpack files",
                   "skins": "Account skins (for the face icons)",
                   "updates.json": "Mod updates found"}

    def cache_usage(self) -> list[tuple[str, int]]:
        """(description, bytes) for each thing in the cache folder that exists."""
        out = []
        for name, label in self.CACHE_ITEMS.items():
            path = self.home / "cache" / name
            if path.is_file():
                out.append((label, path.stat().st_size))
            elif path.is_dir():
                out.append((label, sum(f.stat().st_size for f in path.rglob("*") if f.is_file())))
        return out

    def clear_cache(self) -> None:
        """Delete everything Craftd can download again. Instances, settings and waitlists stay."""
        cache = self.home / "cache"
        for name in self.CACHE_ITEMS:
            path = cache / name
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            elif path.is_file():
                path.unlink(missing_ok=True)
        self.cache.hashes.clear()
        self.cache.projects.clear()
        self.updates.clear()
        self.client.forget_searches()

    @property
    def _versions_file(self) -> Path:
        return self.home / "cache" / "game_versions.json"

    def _load_cached_versions(self) -> None:
        if self._versions_file.is_file():
            try:
                self.game_versions = json.loads(self._versions_file.read_text(encoding="utf-8"))
                self.order.update(self.game_versions)
            except (OSError, json.JSONDecodeError):
                pass

    def refresh_game_versions(self) -> list[dict]:
        """Fetch the Minecraft version list from Modrinth (falls back to the cached copy offline)."""
        try:
            versions = self.client.game_versions()
        except ModrinthError:
            return self.game_versions
        if versions:
            self.game_versions = versions
            self.order.update(versions)
            self._versions_file.parent.mkdir(parents=True, exist_ok=True)
            self._versions_file.write_text(json.dumps(versions), encoding="utf-8")
        return self.game_versions
