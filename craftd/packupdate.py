"""Updating an installed Modrinth modpack (1.6.4).

When Craftd installs an .mrpack it writes <instance>/craftd-modpack.json:
    {"format": 1, "name": "Fabulously Optimized", "version": "6.2.0", "project_id": "1KVo5zza",
     "version_id": "abc123", "files": {"mods/sodium.jar": "<sha1>", ...}, "overrides": {"config/x.json": "<sha1>"}}
`files` are the pack's downloads and `overrides` the files it copied in, each with the hash the pack gave it. That's
how an update tells what the pack put there (and may change) from what you changed or added yourself:

- Mods and files you added yourself are never touched.
- A pack file you changed or replaced is kept as yours. One you deleted stays deleted; one you turned off
  (.disabled) stays off in its new version.
- Everything else moves to the new version: new builds downloaded, files the pack dropped removed, its new
  settings copied in.
- Whatever is replaced or removed goes to <instance>/craftd-update-backup/ first (the last update's only).

Modpacks installed before 1.6.4 have no record; adopt() rebuilds one from the .mrpack Craftd kept in its download
cache (Browse Modpacks), when it matches the instance's mods.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
import time
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable

from .instances import Instance
from .mrpack import PackFile, PackIndex, PackError, open_index, override_entries, override_hashes, read_index

RECORD = "craftd-modpack.json"
BACKUP = "craftd-update-backup"
STAGING = "craftd-update-staging"
DISABLED = ".disabled"
Progress = Callable[[str], None]


@dataclass
class PackRecord:
    name: str
    version: str
    project_id: str = ""
    version_id: str = ""
    files: dict[str, str] = field(default_factory=dict)  # path in the game folder → the pack's sha1
    overrides: dict[str, str] = field(default_factory=dict)
    installed: float = field(default_factory=time.time)
    adopted: bool = False  # rebuilt from the download cache for a pack installed before 1.6.4
    logo: bool = False  # the pack's logo was set as the instance's icon, or it has none (1.7.1: don't look again)

    @property
    def updatable(self) -> bool:
        return bool(self.project_id)


def record_path(inst: Instance) -> Path:
    return inst.root / RECORD


def load_record(inst: Instance) -> PackRecord | None:
    """The modpack this instance came from, if Craftd installed it."""
    if inst.kind != "craftd":
        return None
    try:
        data = json.loads(record_path(inst).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("name"), str):
        return None
    files = {k: v for k, v in (data.get("files") or {}).items() if isinstance(k, str) and isinstance(v, str)}
    over = {k: v for k, v in (data.get("overrides") or {}).items() if isinstance(k, str) and isinstance(v, str)}
    return PackRecord(name=data["name"], version=str(data.get("version") or ""),
                      project_id=str(data.get("project_id") or ""), version_id=str(data.get("version_id") or ""),
                      files=files, overrides=over, installed=float(data.get("installed") or 0),
                      adopted=bool(data.get("adopted")), logo=bool(data.get("logo")))


def save_record(inst: Instance, rec: PackRecord) -> None:
    path = record_path(inst)
    tmp = path.with_name(path.name + ".craftd-tmp")
    tmp.write_text(json.dumps({"format": 1, **asdict(rec)}, indent=2), encoding="utf-8")
    tmp.replace(path)


def sha1_of(path: Path) -> str | None:
    try:
        h = hashlib.sha1()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 16), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def identify(client, pack: Path) -> dict:
    """The Modrinth version an .mrpack file is (by its hash), or the CurseForge file a CurseForge modpack zip is (by
    its fingerprint); {} if neither site knows it or Craftd is offline."""
    try:
        sha1 = sha1_of(pack)
        from .mrpack import is_mrpack
        if not is_mrpack(pack) and getattr(client, "has_curseforge", False):
            return identify_cf_pack(client, pack, sha1)
        return (client.versions_from_hashes([sha1]) or {}).get(sha1) or {}
    except Exception:
        return {}


def identify_cf_pack(client, pack: Path, sha1: str, names: tuple[str, ...] = ()) -> dict:
    """The CurseForge file a modpack zip is ({}: CurseForge doesn't have it). By fingerprint first; if CurseForge
    doesn't know that, by the pack's name with its SHA-1 as the proof. Raises when CurseForge can't be asked."""
    from .cfpack import read_manifest
    found = (client.identify_cf({sha1: pack}) or {}).get(sha1)
    if found:
        return found
    manifest = read_manifest(pack)
    return client.find_modpack_file_cf((str(manifest.get("name") or ""), *names), sha1,
                                       manifest["minecraft"]["version"]) or {}


# ---- logos for CurseForge modpacks installed before 1.7.1 ------------------------------------------------------
def needs_logo(inst: Instance) -> bool:
    """A CurseForge modpack (or one that could be) whose logo hasn't been looked up yet."""
    rec = load_record(inst)
    return rec is not None and not rec.logo and (rec.project_id.startswith("cf:") or not rec.project_id)


def find_missing_logo(inst: Instance, client, pack_cache: Path, logo_cache: Path) -> Path | None:
    """The logo of a CurseForge modpack Craftd installed without one. When its record doesn't say which project it
    is, the zip in Craftd's download cache does, and the record is completed (so Update Modpack works too).
    Raises when CurseForge can't be reached: it's tried again next time Craftd starts."""
    from .cfpack import read_manifest
    from .mrpack import project_logo
    rec = load_record(inst)
    if rec is None or rec.logo:
        return None
    if not rec.project_id:
        for pack in sorted(pack_cache.glob("*.zip")):
            try:
                manifest = read_manifest(pack)
            except PackError:
                continue
            if (manifest.get("name"), str(manifest.get("version") or ""), manifest["minecraft"]["version"]) != \
                    (rec.name, rec.version, inst.game_version):
                continue
            sha1 = sha1_of(pack)
            origin = identify_cf_pack(client, pack, sha1, (inst.name,)) if sha1 else {}
            if origin:
                rec.project_id, rec.version_id = origin["project_id"], origin["id"]
                break
    logo = project_logo(client, rec.project_id, logo_cache) if rec.project_id else None
    rec.logo = True
    save_record(inst, rec)
    return logo


def logo_done(inst: Instance) -> None:
    """The logo question is settled: Reset Icon stays reset, and Craftd doesn't look it up again."""
    rec = load_record(inst)
    if rec is not None and not rec.logo:
        rec.logo = True
        save_record(inst, rec)


# ---- packs installed before 1.6.4 ------------------------------------------------------------------------------
def adopt(inst: Instance, client, cache_dir: Path) -> PackRecord | None:
    """Find the .mrpack this instance was installed from in Craftd's download cache (Browse Modpacks keeps them)
    and make a record from it. It has to be for the same Minecraft version, and most of its mods have to be in the
    instance exactly as the pack has them."""
    if inst.kind != "craftd" or not cache_dir.is_dir():
        return None
    best: tuple[float, Path, PackIndex] | None = None
    for pack in cache_dir.glob("*.mrpack"):
        try:
            index = read_index(pack)
        except PackError:
            continue
        if index.game_version != inst.game_version or not index.files:
            continue
        hits = 0
        for f in index.files:
            disk = inst.game_dir.joinpath(*PurePosixPath(f.path).parts)
            if sha1_of(disk) == f.sha1 or sha1_of(disk.with_name(disk.name + DISABLED)) == f.sha1:
                hits += 1
        score = hits / len(index.files)
        if score >= 0.6 and (best is None or score > best[0]):
            best = (score, pack, index)
    if best is None:
        return None
    _score, pack, index = best
    origin = identify(client, pack)
    if not origin:
        return None
    rec = PackRecord(name=index.name, version=index.version, project_id=origin.get("project_id", ""),
                     version_id=origin.get("id", ""), files={f.path: f.sha1 for f in index.files},
                     overrides=override_hashes(pack), installed=0, adopted=True)
    save_record(inst, rec)
    return rec


# ---- what's newer ------------------------------------------------------------------------------------------------
def newer_versions(client, rec: PackRecord) -> tuple[list[dict], dict | None]:
    """(the pack's versions newer than the installed one, newest first; the installed version or None)."""
    versions = client.project_versions(rec.project_id)
    installed = next((v for v in versions if v.get("id") == rec.version_id), None) or \
        next((v for v in versions if v.get("version_number") == rec.version), None)
    if installed is None:
        return versions, None
    when = installed.get("date_published", "")
    return [v for v in versions if v.get("date_published", "") > when and v.get("id") != installed.get("id")], \
        installed


def changelog(versions: list[dict], target: dict, client=None) -> str:
    """Markdown: what changed in each version up to `target` (versions newest first, all newer than installed).
    CurseForge versions carry no changelog: with a client, it's fetched for each."""
    parts = []
    started = False
    for v in versions:
        if v.get("id") == target.get("id"):
            started = True
        if not started:
            continue
        title = v.get("name") or v.get("version_number") or "?"
        date = (v.get("date_published") or "")[:10]
        text = (v.get("changelog") or "").strip()
        if not text and client is not None and v.get("source") == "curseforge":
            try:
                text = client.changelog(v).strip()
            except Exception:
                text = ""
        text = text or "_No changelog for this version._"
        parts.append(f"## {title}\n*{date}*\n\n{text}")
    return "\n\n".join(parts)


def download_pack(client, version: dict, cache_dir: Path) -> Path:
    """The version's .mrpack, from the cache or downloaded into it."""
    files = version.get("files") or []
    f = next((x for x in files if x.get("primary")), files[0] if files else None)
    if not f:
        raise PackError("That version of the modpack has no file to download")
    if not f.get("url"):
        raise PackError("The modpack's author only allows downloads from the CurseForge website: download it there "
                        f"({version.get('page_url') or 'curseforge.com'}) and drop the zip on Craftd")
    dest = cache_dir / f["filename"]
    sha1 = (f.get("hashes") or {}).get("sha1")
    if not dest.is_file() or (sha1 and sha1_of(dest) != sha1):
        client.download(f["url"], dest, sha1)
    return dest


# ---- planning --------------------------------------------------------------------------------------------------
@dataclass
class Fetch:
    file: PackFile
    disabled: bool = False  # you'd turned the old one off: the new one goes in turned off too


@dataclass
class UpdatePlan:
    index: PackIndex
    pack: Path
    fetch: list[Fetch] = field(default_factory=list)  # downloads (new or changed pack files)
    remove: list[str] = field(default_factory=list)  # paths on disk the pack doesn't have anymore
    write: list[str] = field(default_factory=list)  # override files to copy in
    kept_changed: list[str] = field(default_factory=list)  # yours: changed since the pack put them there
    kept_removed: list[str] = field(default_factory=list)  # you deleted them: they stay deleted
    yours: list[str] = field(default_factory=list)  # mods you added yourself
    updated: list[tuple[str, str]] = field(default_factory=list)  # (old file name, new file name)
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    manual: list = field(default_factory=list)  # ManualFile: CurseForge files to download by hand (after apply)
    game_change: tuple[str, str] | None = None  # Minecraft version (old, new)
    loader_change: tuple[str, str] | None = None  # "Fabric 0.17.2" → "Fabric 0.18.0"

    @property
    def nothing_to_do(self) -> bool:
        return not (self.fetch or self.remove or self.write or self.game_change or self.loader_change)

    def summary(self) -> list[str]:
        out = []
        if self.game_change:
            out.append(f"Minecraft {self.game_change[0]} → {self.game_change[1]}")
        if self.loader_change:
            out.append(f"{self.loader_change[0]} → {self.loader_change[1]}")
        for label, items in (("updated", self.updated), ("added", self.added), ("removed", self.removed)):
            if items:
                out.append(f"{len(items)} mod{'' if len(items) == 1 else 's'} {label}")
        if self.write:
            out.append(f"{len(self.write)} setting file{'' if len(self.write) == 1 else 's'} from the pack")
        if self.yours:
            out.append(f"Keeps the {len(self.yours)} mod{'' if len(self.yours) == 1 else 's'} you added")
        if self.kept_changed:
            out.append(f"Keeps your changes to {len(self.kept_changed)} file{'' if len(self.kept_changed) == 1 else 's'}")
        if self.kept_removed:
            out.append(f"Leaves out {len(self.kept_removed)} file{'' if len(self.kept_removed) == 1 else 's'} you "
                       "deleted")
        return out


def _on_disk(game_dir: Path, rel: str) -> tuple[Path | None, bool]:
    """(where the file is, whether it's turned off), or (None, False) if it's gone."""
    p = game_dir.joinpath(*PurePosixPath(rel).parts)
    if p.is_file():
        return p, False
    off = p.with_name(p.name + DISABLED)
    if off.is_file():
        return off, True
    return None, False


_STEM = re.compile(r"^(.*?)(?:[-_+ ]v?\d|$)")


def _stem(path: str) -> str:
    name = PurePosixPath(path).name.lower()
    for ext in (DISABLED, ".jar", ".zip"):
        name = name[:-len(ext)] if name.endswith(ext) else name
    return _STEM.match(name).group(1) or name


def _pairs(old_only: dict[str, str], new_only: dict[str, PackFile], client) -> dict[str, str]:
    """Old path → new path for a mod that just got a new file name (same Modrinth project, else same name stem)."""
    pairs: dict[str, str] = {}
    projects: dict[str, str] = {}
    if client is not None and old_only and new_only:
        try:
            found = client.versions_from_hashes(list(old_only.values()) + [f.sha1 for f in new_only.values()]) or {}
            projects = {h: v.get("project_id", "") for h, v in found.items()}
        except Exception:
            projects = {}
    by_project = {projects.get(f.sha1): p for p, f in new_only.items() if projects.get(f.sha1)}
    by_stem: dict[tuple[str, str], str] = {}
    for p in new_only:
        by_stem.setdefault((str(PurePosixPath(p).parent), _stem(p)), p)
    taken = set()
    for old, sha in old_only.items():
        new = by_project.get(projects.get(sha) or "\0") or by_stem.get((str(PurePosixPath(old).parent), _stem(old)))
        if new and new not in taken:
            pairs[old] = new
            taken.add(new)
    return pairs


def plan(inst: Instance, rec: PackRecord, pack: Path, client=None) -> UpdatePlan:
    """What updating to `pack` would do. Reads the instance; changes nothing."""
    index = open_index(client, pack)
    new_over = override_hashes(pack)
    gd = inst.game_dir
    out = UpdatePlan(index, pack)
    new_files = {f.path: f for f in index.files}
    old_only = {p: s for p, s in rec.files.items() if p not in new_files}
    new_only = {p: f for p, f in new_files.items() if p not in rec.files}
    pairs = _pairs(old_only, new_only, client)
    paired_new = {new: old for old, new in pairs.items()}

    for path, f in new_files.items():
        old_path = path if path in rec.files else paired_new.get(path)
        if old_path is None:  # new in this version
            disk, _off = _on_disk(gd, path)
            if disk is None or sha1_of(disk) != f.sha1:
                out.fetch.append(Fetch(f))
                out.added.append(PurePosixPath(path).name)
            continue
        disk, off = _on_disk(gd, old_path)
        if disk is None:
            out.kept_removed.append(old_path)
            continue
        have = sha1_of(disk)
        if have == f.sha1 and old_path == path:
            continue  # the same build
        if have != rec.files[old_path] and have != f.sha1:
            out.kept_changed.append(old_path)  # you put a different file there
            continue
        out.fetch.append(Fetch(f, disabled=off))
        if old_path != path:
            out.remove.append(str(PurePosixPath(disk.relative_to(gd).as_posix())))
        out.updated.append((PurePosixPath(old_path).name, PurePosixPath(path).name))

    for path, sha in old_only.items():
        if path in pairs:
            continue
        disk, _off = _on_disk(gd, path)
        if disk is None:
            continue
        if sha1_of(disk) == sha:
            out.remove.append(disk.relative_to(gd).as_posix())
            out.removed.append(PurePosixPath(path).name)
        else:
            out.kept_changed.append(path)

    for rel, new_sha in new_over.items():
        disk = gd.joinpath(*PurePosixPath(rel).parts)
        have = sha1_of(disk) if disk.is_file() else None
        old = rec.overrides.get(rel)
        if have == new_sha:
            continue
        if have is None:
            off = disk.with_name(disk.name + DISABLED)
            if rel.startswith("mods/") and (old is not None or off.is_file()):
                out.kept_removed.append(rel)  # a mod you deleted or turned off
            else:
                out.write.append(rel)
                if rel.startswith("mods/"):
                    out.added.append(PurePosixPath(rel).name)
        elif old is not None and have == old:
            out.write.append(rel)  # untouched since the pack put it there
            if rel.startswith("mods/"):
                out.updated.append((PurePosixPath(rel).name, PurePosixPath(rel).name))
        else:
            out.kept_changed.append(rel)  # you changed it (or made your own)
    for rel, old in rec.overrides.items():
        if rel in new_over or not rel.startswith("mods/"):
            continue  # settings the pack dropped stay: they're harmless, and might be yours now
        disk = gd.joinpath(*PurePosixPath(rel).parts)
        if disk.is_file() and sha1_of(disk) == old:
            out.remove.append(rel)
            out.removed.append(PurePosixPath(rel).name)

    known = set(rec.files) | set(new_files) | set(rec.overrides) | set(new_over)
    mods = gd / "mods"
    if mods.is_dir():
        for p in sorted(mods.iterdir()):
            rel = p.relative_to(gd).as_posix()
            base = rel[:-len(DISABLED)] if rel.endswith(DISABLED) else rel
            if p.is_file() and base not in known and base.endswith(".jar"):
                out.yours.append(p.name)

    if index.game_version != inst.game_version:
        out.game_change = (inst.game_version, index.game_version)
    old_loader = f"{inst.loader_label} {inst.loader_version or ''}".strip()
    if index.loader != inst.loader or (index.loader_version or None) != (inst.loader_version or None):
        out.loader_change = (old_loader, index.loader_text)
    return out


# ---- doing it --------------------------------------------------------------------------------------------------
class UpdateCancelled(Exception):
    expected = True


def apply(inst: Instance, rec: PackRecord, up: UpdatePlan, client, manager, version: dict,
          progress: Progress = lambda _m: None, step=None, cancel: threading.Event | None = None,
          before_version_change: Callable[[], None] | None = None) -> Instance:
    """Update the instance. Downloads everything first (cancel works until then, and nothing has changed yet);
    then backs up what it replaces, moves the new files in, and switches the Minecraft/loader version."""
    gd, root = inst.game_dir, inst.root
    staging = root / STAGING
    shutil.rmtree(staging, ignore_errors=True)
    try:
        total = len(up.fetch)
        for n, fetch in enumerate(up.fetch, 1):
            if cancel is not None and cancel.is_set():
                raise UpdateCancelled("Cancelled")
            if not fetch.file.url:
                continue  # a CurseForge file to download by hand: listed in up.manual below
            progress(f"Downloading {n}/{total}: {PurePosixPath(fetch.file.path).name}")
            client.download(fetch.file.url, staging.joinpath(*PurePosixPath(fetch.file.path).parts), fetch.file.sha1)
            if step:
                step(n, total)
        if cancel is not None and cancel.is_set():
            raise UpdateCancelled("Cancelled")
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    progress("Backing up what changes…")
    backup = root / BACKUP
    shutil.rmtree(backup, ignore_errors=True)

    def keep_copy(rel: str, move: bool) -> None:
        src = gd.joinpath(*PurePosixPath(rel).parts)
        if not src.is_file():
            return
        dest = backup.joinpath(*PurePosixPath(rel).parts)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if move:
            shutil.move(str(src), str(dest))
        else:
            shutil.copy2(src, dest)

    for rel in up.remove:
        keep_copy(rel, move=True)
    progress("Putting the new files in…")
    from .mrpack import manual_item
    up.manual = []
    for fetch in up.fetch:
        rel = fetch.file.path
        for candidate in (rel, rel + DISABLED):
            keep_copy(candidate, move=True)
        dest = gd.joinpath(*PurePosixPath(rel + (DISABLED if fetch.disabled else "")).parts)
        if not fetch.file.url:
            item = manual_item(fetch.file, gd.joinpath(*PurePosixPath(rel).parts))
            item.disabled = fetch.disabled
            up.manual.append(item)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staging.joinpath(*PurePosixPath(rel).parts)), str(dest))
    shutil.rmtree(staging, ignore_errors=True)
    if up.write:
        with zipfile.ZipFile(up.pack) as zf:
            entries = override_entries(zf)
            for rel in up.write:
                keep_copy(rel, move=False)
                dest = gd.joinpath(*PurePosixPath(rel).parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(entries[rel]) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)

    if up.game_change or up.loader_change:
        if before_version_change:
            before_version_change()
        progress(f"Switching to Minecraft {up.index.game_version} with {up.index.loader_text}…")
        inst = manager.edit(inst, inst.name, up.index.game_version, up.index.loader, up.index.loader_version)

    new_over = override_hashes(up.pack)
    save_record(inst, PackRecord(name=up.index.name, version=up.index.version or version.get("version_number", ""),
                                 project_id=rec.project_id or version.get("project_id", ""),
                                 version_id=version.get("id", ""), files={f.path: f.sha1 for f in up.index.files},
                                 overrides=new_over, logo=rec.logo))
    return inst
