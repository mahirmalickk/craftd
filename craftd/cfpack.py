"""CurseForge modpacks (1.7.0): the .zip the CurseForge app makes and curseforge.com hands out.

A CurseForge modpack zip has:
    manifest.json   {"manifestType": "minecraftModpack", "minecraft": {"version": "1.20.1",
                     "modLoaders": [{"id": "forge-47.2.0", "primary": true}]}, "name": ..., "version": ...,
                     "files": [{"projectID": 238222, "fileID": 4712345, "required": true}, ...],
                     "overrides": "overrides"}
    overrides/      files copied into the game folder as-is (config, resource packs, ...)

Unlike an .mrpack, files are only ids: Craftd asks CurseForge's API for each file's name, hash and download link,
then turns the pack into the same PackIndex an .mrpack becomes, so installing and Update Modpack work the same way.
Files whose authors don't let apps download them have no link: those go to the Download from CurseForge window.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path, PurePosixPath

from .curseforge import CLASS_MODS, CLASS_RESOURCEPACKS, CLASS_SHADERS, CLASS_WORLDS, CurseForgeError, page_url
from .mrpack import PackError, PackFile, PackIndex, safe_path

MANIFEST = "manifest.json"
FOLDERS = {CLASS_MODS: "mods", CLASS_RESOURCEPACKS: "resourcepacks", CLASS_SHADERS: "shaderpacks"}
LOADER_PREFIXES = {"forge": "forge", "neoforge": "neoforge", "fabric": "fabric", "quilt": "quilt"}


def read_manifest(pack: Path) -> dict:
    try:
        with zipfile.ZipFile(pack) as zf:
            data = json.loads(zf.read(MANIFEST).decode("utf-8-sig"))
    except KeyError as exc:
        raise PackError(f"{pack.name} isn't a CurseForge modpack (no {MANIFEST} inside)") from exc
    except (zipfile.BadZipFile, json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        raise PackError(f"Couldn't read {pack.name}: {exc}") from exc
    if not isinstance(data, dict) or data.get("manifestType") != "minecraftModpack":
        raise PackError(f"{pack.name} isn't a CurseForge Minecraft modpack")
    if not (data.get("minecraft") or {}).get("version"):
        raise PackError(f"{pack.name} doesn't say which Minecraft version it's for")
    return data


def is_cf_pack(pack: Path) -> bool:
    try:
        read_manifest(pack)
        return True
    except PackError:
        return False


def overrides_prefix(manifest: dict) -> str:
    folder = str(manifest.get("overrides") or "overrides").strip("/\\")
    safe_path(folder)  # never a path that leaves the zip's own folders
    return folder + "/"


def loader_of(manifest: dict) -> tuple[str, str | None]:
    """("forge", "47.2.0") from {"id": "forge-47.2.0"}; ("vanilla", None) when it names none."""
    loaders = (manifest.get("minecraft") or {}).get("modLoaders") or []
    chosen = next((x for x in loaders if x.get("primary")), loaders[0] if loaders else None)
    if not chosen or not chosen.get("id"):
        return "vanilla", None
    name, _, version = str(chosen["id"]).partition("-")
    loader = LOADER_PREFIXES.get(name.lower())
    if loader is None:
        raise PackError(f"Craftd can't run modpacks made for {chosen['id']}")
    return loader, version or None


def read_index(cf, pack: Path) -> PackIndex:
    """The pack as a PackIndex, its files looked up on CurseForge. cf: a CurseForgeClient (None: no key)."""
    manifest = read_manifest(pack)
    if cf is None:
        raise PackError("This is a CurseForge modpack, and this copy of Craftd has no CurseForge key.")
    loader, loader_version = loader_of(manifest)
    wanted = [(int(f["projectID"]), int(f["fileID"])) for f in manifest.get("files") or []
              if f.get("required", True) and f.get("projectID") and f.get("fileID")]
    try:
        raw_files = {f["id"]: f for f in cf.files([fid for _m, fid in wanted])} if wanted else {}
        mods = {m["id"]: m for m in cf.mods(sorted({m for m, _f in wanted}))} if wanted else {}
    except CurseForgeError as exc:
        raise PackError(f"Couldn't look up the modpack's files on CurseForge: {exc}") from exc
    files, missing = [], []
    for mod_id, file_id in wanted:
        f, mod = raw_files.get(file_id), mods.get(mod_id) or {}
        if not f:
            missing.append(mod.get("name") or str(mod_id))
            continue
        class_id = mod.get("classId", CLASS_MODS)
        if class_id == CLASS_WORLDS:
            continue  # a world inside a pack is rare, and comes in its overrides when it matters
        folder = FOLDERS.get(class_id, "mods")
        name = PurePosixPath(str(f.get("fileName") or "")).name
        if not name:
            missing.append(mod.get("name") or str(mod_id))
            continue
        sha1 = next((h.get("value") for h in f.get("hashes") or [] if h.get("algo") == 1), "") or ""
        url = f.get("downloadUrl") if mod.get("allowModDistribution") is not False else None
        files.append(PackFile(path=str(safe_path(f"{folder}/{name}")), url=url or "", sha1=sha1,
                              size=int(f.get("fileLength") or 0), title=mod.get("name") or name,
                              page_url=f"{page_url(mod)}/files/{file_id}" if mod else ""))
    if missing:
        raise PackError("CurseForge doesn't have some of this modpack's files anymore: " + ", ".join(missing[:5])
                        + ("…" if len(missing) > 5 else ""))
    return PackIndex(name=str(manifest.get("name") or pack.stem), version=str(manifest.get("version") or ""),
                     summary=f"by {manifest['author']}" if manifest.get("author") else "",
                     game_version=str(manifest["minecraft"]["version"]), loader=loader, loader_version=loader_version,
                     files=files)
