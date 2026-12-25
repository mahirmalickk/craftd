"""Modrinth modpacks (.mrpack): installing them, and Share Instance (making one from an instance).

An .mrpack is a zip with:
    modrinth.index.json   Minecraft + loader versions, and every mod as a download link with its hashes
    overrides/            files copied into the game folder as-is (config, resource packs, ...)
    client-overrides/     same, for the game only (server-overrides/ is for servers and is skipped)
Spec: https://support.modrinth.com/en/articles/8802351-modrinth-modpack-format-mrpack

Because mods are links rather than jars, a shared instance is usually only a few KB, and whoever
opens it gets exactly the same builds.
"""

from __future__ import annotations

import hashlib
import json
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable
from urllib.parse import urlparse

from .instances import LOADER_LABELS, Instance

Progress = Callable[[str], None]
INDEX = "modrinth.index.json"
# The spec only allows downloads from these hosts, so a pack can't point a launcher anywhere else
ALLOWED_HOSTS = {"cdn.modrinth.com", "github.com", "raw.githubusercontent.com", "gitlab.com"}
PACK_LOADERS = {"fabric-loader": "fabric", "quilt-loader": "quilt", "neoforge": "neoforge", "forge": "forge"}
LOADER_KEYS = {v: k for k, v in PACK_LOADERS.items()}


def _noop(_: str) -> None:
    pass


class PackError(ValueError):
    """The file isn't a usable .mrpack."""


@dataclass
class PackFile:
    path: str
    url: str
    sha1: str
    size: int = 0


@dataclass
class PackIndex:
    name: str
    version: str
    summary: str
    game_version: str
    loader: str
    loader_version: str | None
    files: list[PackFile]
    skipped_server_only: int = 0

    @property
    def loader_text(self) -> str:
        label = LOADER_LABELS.get(self.loader, self.loader)
        return f"{label} {self.loader_version}" if self.loader_version else label


def safe_path(rel: str) -> PurePosixPath:
    """A path inside the instance. Anything that could escape it (.., C:\\, /etc) is refused."""
    rel = rel.replace("\\", "/")
    p = PurePosixPath(rel)
    if not rel or p.is_absolute() or ".." in p.parts or ":" in rel or rel.startswith("/"):
        raise PackError(f"The modpack has a file path that isn't allowed: {rel}")
    return p


def read_index(pack: Path) -> PackIndex:
    try:
        with zipfile.ZipFile(pack) as zf:
            data = json.loads(zf.read(INDEX).decode("utf-8"))
    except KeyError as exc:
        raise PackError(f"{pack.name} isn't a Modrinth modpack (no {INDEX} inside)") from exc
    except (zipfile.BadZipFile, json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        raise PackError(f"Couldn't read {pack.name}: {exc}") from exc
    if data.get("game") != "minecraft":
        raise PackError(f"{pack.name} isn't a Minecraft modpack")
    deps = data.get("dependencies") or {}
    if not deps.get("minecraft"):
        raise PackError(f"{pack.name} doesn't say which Minecraft version it's for")
    loader, loader_version = "vanilla", None
    for key, name in PACK_LOADERS.items():
        if deps.get(key):
            loader, loader_version = name, deps[key]
            break
    files, server_only = [], 0
    for f in data.get("files") or []:
        if (f.get("env") or {}).get("client") == "unsupported":
            server_only += 1
            continue
        path = str(safe_path(f.get("path", "")))
        urls = [u for u in f.get("downloads") or [] if urlparse(u).scheme == "https" and urlparse(u).hostname in ALLOWED_HOSTS]
        sha1 = (f.get("hashes") or {}).get("sha1")
        if not urls or not sha1:
            raise PackError(f"The modpack's download for {path} isn't from Modrinth or GitHub, so Craftd won't use it")
        files.append(PackFile(path, urls[0], sha1, int(f.get("fileSize") or 0)))
    return PackIndex(name=data.get("name") or pack.stem, version=str(data.get("versionId") or ""),
                     summary=data.get("summary") or "", game_version=deps["minecraft"], loader=loader,
                     loader_version=loader_version, files=files, skipped_server_only=server_only)


def override_entries(zf: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    """{path in the game folder: zip entry} for the pack's overrides; client-overrides win over overrides."""
    out: dict[str, zipfile.ZipInfo] = {}
    for prefix in ("overrides/", "client-overrides/"):
        for info in zf.infolist():
            if info.filename.startswith(prefix) and not info.is_dir() and info.filename[len(prefix):]:
                out[str(safe_path(info.filename[len(prefix):]))] = info
    return out


def override_hashes(pack: Path) -> dict[str, str]:
    """{path: sha1} of every override file in a pack, without unpacking it."""
    with zipfile.ZipFile(pack) as zf:
        out = {}
        for rel, info in override_entries(zf).items():
            h = hashlib.sha1()
            with zf.open(info) as src:
                for chunk in iter(lambda: src.read(1 << 16), b""):
                    h.update(chunk)
            out[rel] = h.hexdigest()
        return out


def _extract_overrides(zf: zipfile.ZipFile, game_dir: Path) -> dict[str, str]:
    """Copy the overrides into the game folder; {path: sha1} of what was written."""
    written = {}
    for rel, info in override_entries(zf).items():
        dest = game_dir.joinpath(*PurePosixPath(rel).parts)
        dest.parent.mkdir(parents=True, exist_ok=True)
        h = hashlib.sha1()
        with zf.open(info) as src, open(dest, "wb") as out:
            for chunk in iter(lambda: src.read(1 << 16), b""):
                h.update(chunk)
                out.write(chunk)
        written[rel] = h.hexdigest()
    return written


class InstallCancelled(Exception):
    """Cancel was pressed while a modpack was installing."""
    expected = True  # not a crash: logged as one line


def install(manager, client, pack: Path, name: str | None = None, progress: Progress = _noop,
            step=None, cancel=None) -> Instance:
    """Create a Craftd instance from an .mrpack: download every mod, then copy the overrides.
    step(done, total) reports files done; cancel (a threading.Event) stops between files.
    If anything fails or it's cancelled, the half-made instance is removed again."""
    index = read_index(pack)
    inst = manager.create(name or index.name, index.game_version, index.loader, index.loader_version)
    try:
        total = len(index.files)
        if step:
            step(0, total)
        for n, f in enumerate(index.files, 1):
            if cancel is not None and cancel.is_set():
                raise InstallCancelled("Cancelled")
            progress(f"Downloading {n}/{total}: {PurePosixPath(f.path).name}")
            client.download(f.url, inst.game_dir.joinpath(*PurePosixPath(f.path).parts), f.sha1)
            if step:
                step(n, total)
        if cancel is not None and cancel.is_set():
            raise InstallCancelled("Cancelled")
        progress("Copying the modpack's settings and files…")
        with zipfile.ZipFile(pack) as zf:
            overrides = _extract_overrides(zf, inst.game_dir)
    except BaseException:
        manager.delete(inst)
        raise
    from .packupdate import PackRecord, identify, save_record
    origin = identify(client, pack)  # which Modrinth project and version, for Update Modpack (1.6.4)
    save_record(inst, PackRecord(name=index.name, version=index.version, project_id=origin.get("project_id", ""),
                                 version_id=origin.get("id", ""), files={f.path: f.sha1 for f in index.files},
                                 overrides=overrides))
    return manager.get(inst.id) or inst


def find_logo(client, pack: Path, cache_dir: Path) -> Path | None:
    """The modpack's logo from Modrinth, saved in cache_dir. Modrinth knows every .mrpack it hosts by its hash,
    so this works for packs from Browse Modpacks and for .mrpack files downloaded from modrinth.com. None for a
    pack that isn't on Modrinth (like one made with Share Instance), or when offline."""
    import hashlib
    try:
        sha1 = hashlib.sha1(pack.read_bytes()).hexdigest()
        version = client.versions_from_hashes([sha1]).get(sha1)
        project = client.project(version["project_id"]) if version and version.get("project_id") else None
        url = (project or {}).get("icon_url")
        if not url:
            return None
        suffix = PurePosixPath(url.split("?")[0]).suffix.lower()
        dest = cache_dir / (hashlib.sha1(url.encode()).hexdigest() + (suffix if suffix in (".png", ".jpg", ".jpeg",
                                                                                            ".webp", ".gif") else ".png"))
        if not dest.is_file():
            client.download(url, dest)
        return dest
    except Exception:  # a logo is a nice extra: never fail an install over it
        return None


# ---- Share Instance ------------------------------------------------------------------------------
@dataclass
class ShareOptions:
    config: bool = True
    resourcepacks: bool = True
    shaderpacks: bool = True
    options: bool = True  # options.txt: keybinds, video settings
    servers: bool = False  # servers.dat: the multiplayer list
    local_jars: bool = True  # jars that aren't on Modrinth go in as files
    worlds: list[str] = field(default_factory=list)  # world folder names


@dataclass
class ShareReport:
    path: Path
    linked: list[str] = field(default_factory=list)
    included_jars: list[str] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)
    files: int = 0

    def summary(self) -> str:
        size = self.path.stat().st_size if self.path.exists() else 0
        from .extras import human_size
        parts = [f"Saved {self.path.name} ({human_size(size)})",
                 f"{len(self.linked)} mod(s) as Modrinth links"]
        if self.included_jars:
            parts.append(f"{len(self.included_jars)} jar(s) not on Modrinth included as files: "
                         + ", ".join(self.included_jars))
        if self.files:
            parts.append(f"{self.files} other file(s): config, packs and settings")
        if self.left_out:
            parts.append("Left out: " + "; ".join(self.left_out))
        return "\n".join(parts)


def _hashes(path: Path) -> tuple[str, str, int]:
    s1, s512 = hashlib.sha1(), hashlib.sha512()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            s1.update(chunk)
            s512.update(chunk)
    return s1.hexdigest(), s512.hexdigest(), path.stat().st_size


def export(scanner, client, inst: Instance, dest: Path, options: ShareOptions, loader_version: str | None,
           progress: Progress = _noop) -> ShareReport:
    """Write an .mrpack of this instance that Craftd, Prism and the Modrinth App can open."""
    report = ShareReport(dest)
    progress("Looking up the mods on Modrinth…")
    mods = scanner.scan(inst)
    enabled = [m for m in mods if m.enabled]
    disabled = [m for m in mods if not m.enabled]
    if disabled:
        report.left_out.append(f"{len(disabled)} turned-off mod(s)")
    versions = client.versions_from_hashes([m.sha1 for m in enabled if m.on_modrinth]) if enabled else {}

    files, jar_overrides = [], []
    for m in enabled:
        version = versions.get(m.sha1) if m.on_modrinth else None
        url = next((f.get("url") for f in (version or {}).get("files", [])
                    if (f.get("hashes") or {}).get("sha1") == m.sha1), None)
        if url and urlparse(url).hostname in ALLOWED_HOSTS:
            sha1, sha512, size = _hashes(m.path)
            files.append({"path": f"mods/{m.base_name}", "hashes": {"sha1": sha1, "sha512": sha512},
                          "env": {"client": "required", "server": "required"}, "downloads": [url],
                          "fileSize": size})
            report.linked.append(m.title)
        elif options.local_jars:
            jar_overrides.append(m.path)
            report.included_jars.append(m.title)
        else:
            report.left_out.append(f"{m.title} (not on Modrinth)")

    deps = {"minecraft": inst.game_version}
    if inst.loader in LOADER_KEYS:
        if not loader_version:
            raise PackError(f"Craftd doesn't know which {inst.loader_label} version {inst.name} uses")
        deps[LOADER_KEYS[inst.loader]] = loader_version
    index = {"formatVersion": 1, "game": "minecraft", "versionId": time.strftime("%Y.%m.%d"),
             "name": inst.name, "summary": f"Shared from Craftd · Minecraft {inst.game_version} · {inst.loader_label}",
             "files": files, "dependencies": deps}

    gd = inst.game_dir
    extra: list[tuple[Path, str]] = []  # (file on disk, path inside overrides/)

    def add_tree(folder: Path, rel_root: str) -> None:
        if folder.is_dir():
            for f in sorted(folder.rglob("*")):
                if f.is_file() and not f.name.endswith((".craftd-tmp", ".lock")) and "craftd-backup" not in f.name:
                    extra.append((f, f"{rel_root}/{f.relative_to(folder).as_posix()}"))

    if options.config:
        add_tree(gd / "config", "config")
    if options.resourcepacks:
        add_tree(gd / "resourcepacks", "resourcepacks")
    if options.shaderpacks:
        add_tree(gd / "shaderpacks", "shaderpacks")
    if options.options and (gd / "options.txt").is_file():
        extra.append((gd / "options.txt", "options.txt"))
    if options.servers and (gd / "servers.dat").is_file():
        extra.append((gd / "servers.dat", "servers.dat"))
    for world in options.worlds:
        add_tree(gd / "saves" / world, f"saves/{world}")
    report.files = len(extra)

    progress(f"Writing {dest.name}…")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".craftd-tmp")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(INDEX, json.dumps(index, indent=2))
            for jar in jar_overrides:
                zf.write(jar, f"overrides/mods/{jar.name}")
            for path, rel in extra:
                zf.write(path, f"overrides/{rel}")
        tmp.replace(dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return report
