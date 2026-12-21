"""Skins: a library of skins kept in Craftd, and changing your Minecraft skin and cape.

The library lives in <home>/skins: one PNG per skin plus library.json with each skin's name and arm type.
Skins come from PNG files, other players (by name), the Minecraft Launcher's own saved skins, or the editor.
Changing your skin and cape goes through Mojang's official services with the signed-in account
(auth.MicrosoftAuth.upload_skin / set_cape).

Skin images are 64x64 (old skins are 64x32: they're converted when they come in, the way Minecraft does, so
the editor always has both arms and both legs). "classic" arms are 4 pixels wide, "slim" ones 3.
"""

from __future__ import annotations

import base64
import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint
from PySide6.QtGui import QImage, QPainter, QTransform

MAX_BYTES = 24 * 1024  # Mojang's limit for an uploaded skin


class SkinError(Exception):
    expected = True


@dataclass
class Skin:
    id: str
    name: str
    variant: str = "classic"  # "classic" or "slim"
    created: float = field(default_factory=time.time)
    source: str = ""  # where it came from: "file", "player:<name>", "launcher", "editor", "current"

    @property
    def slim(self) -> bool:
        return self.variant == "slim"


# ---- images ---------------------------------------------------------------------------------------------
def load_image(data: bytes) -> QImage:
    img = QImage.fromData(data)
    if img.isNull():
        raise SkinError("That isn't a PNG image Craftd can read.")
    if (img.width(), img.height()) not in ((64, 64), (64, 32)):
        raise SkinError(f"Minecraft skins are 64×64 pixels (or 64×32 for old ones). This one is "
                        f"{img.width()}×{img.height()}.")
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    return upgrade_legacy(img) if img.height() == 32 else img


def upgrade_legacy(img: QImage) -> QImage:
    """64x32 → 64x64 like Minecraft does: the left arm and leg are the right ones, mirrored."""
    out = QImage(64, 64, QImage.Format.Format_ARGB32)
    out.fill(0)
    p = QPainter(out)
    p.drawImage(0, 0, img)

    def mirror(sx, sy, w, h, dx, dy):
        p.drawImage(QPoint(dx, dy), img.copy(sx, sy, w, h).transformed(QTransform().scale(-1, 1)))

    # leg (source at 0,16) → left leg (16,48); arm (40,16) → left arm (32,48). Faces swap places like Minecraft.
    for (sx, sy), (dx, dy) in (((0, 16), (16, 48)), ((40, 16), (32, 48))):
        mirror(sx + 4, sy, 4, 4, dx + 4, dy)   # top
        mirror(sx + 8, sy, 4, 4, dx + 8, dy)   # bottom
        mirror(sx + 0, sy + 4, 4, 12, dx + 8, dy + 4)   # outside → inside
        mirror(sx + 4, sy + 4, 4, 12, dx + 4, dy + 4)   # front
        mirror(sx + 8, sy + 4, 4, 12, dx + 0, dy + 4)   # inside → outside
        mirror(sx + 12, sy + 4, 4, 12, dx + 12, dy + 4)  # back
    p.end()
    return out


def png_bytes(img: QImage) -> bytes:
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data)


def looks_slim(img: QImage) -> bool:
    """Slim skins leave the strip right of the 3-pixel arm empty (x 54–55, y 20–31)."""
    return all(img.pixelColor(x, y).alpha() == 0 for x in (54, 55) for y in range(20, 32))


def blank_image() -> QImage:
    img = QImage(64, 64, QImage.Format.Format_ARGB32)
    img.fill(0)
    return img


# ---- the library ----------------------------------------------------------------------------------------
class SkinLibrary:
    def __init__(self, home: Path):
        self.dir = home / "skins"
        self.index = self.dir / "library.json"
        self.skins: list[Skin] = []
        self.load()

    def load(self) -> None:
        try:
            data = json.loads(self.index.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self.skins = []
        for s in data.get("skins", []):
            try:
                skin = Skin(**{k: v for k, v in s.items() if k in Skin.__dataclass_fields__})
            except TypeError:
                continue
            if self.path(skin).is_file():
                self.skins.append(skin)

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.index.with_suffix(".tmp")
        tmp.write_text(json.dumps({"skins": [asdict(s) for s in self.skins]}, indent=2), encoding="utf-8")
        tmp.replace(self.index)

    def path(self, skin: Skin) -> Path:
        return self.dir / f"{skin.id}.png"

    def get(self, skin_id: str) -> Skin | None:
        return next((s for s in self.skins if s.id == skin_id), None)

    def image(self, skin: Skin) -> QImage:
        return load_image(self.path(skin).read_bytes())

    def _unique_name(self, name: str) -> str:
        taken = {s.name.lower() for s in self.skins}
        if name.lower() not in taken:
            return name
        n = 2
        while f"{name} ({n})".lower() in taken:
            n += 1
        return f"{name} ({n})"

    def add(self, data: bytes | QImage, name: str, variant: str | None = None, source: str = "") -> Skin:
        """A new skin from PNG bytes (or an image). variant None = tell from the picture."""
        img = data if isinstance(data, QImage) else load_image(data)
        if img.height() == 32:
            img = upgrade_legacy(img)
        skin = Skin(id=uuid.uuid4().hex[:12], name=self._unique_name(name.strip() or "Skin"),
                    variant=variant or ("slim" if looks_slim(img) else "classic"), source=source)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path(skin).write_bytes(png_bytes(img))
        self.skins.append(skin)
        self.save()
        return skin

    def add_file(self, path: Path) -> Skin:
        return self.add(path.read_bytes(), path.stem.replace("_", " "), source="file")

    def update_image(self, skin: Skin, img: QImage) -> None:
        self.path(skin).write_bytes(png_bytes(img))

    def rename(self, skin: Skin, name: str) -> None:
        others = [s for s in self.skins if s is not skin]
        name = name.strip() or skin.name
        if name.lower() != skin.name.lower() and any(s.name.lower() == name.lower() for s in others):
            raise SkinError(f"There's already a skin called {name}.")
        skin.name = name
        self.save()

    def set_variant(self, skin: Skin, variant: str) -> None:
        skin.variant = "slim" if variant == "slim" else "classic"
        self.save()

    def duplicate(self, skin: Skin) -> Skin:
        return self.add(self.path(skin).read_bytes(), f"{skin.name} copy", skin.variant, source=skin.source)

    def delete(self, skin: Skin) -> None:
        self.skins = [s for s in self.skins if s.id != skin.id]
        try:
            self.path(skin).unlink()
        except OSError:
            pass
        self.save()

    def export(self, skin: Skin, dest: Path) -> None:
        dest.write_bytes(self.path(skin).read_bytes())

    def find_same(self, data: bytes) -> Skin | None:
        """A skin already in the library with exactly this picture."""
        try:
            target = png_bytes(load_image(data))
        except SkinError:
            return None
        for s in self.skins:
            try:
                if png_bytes(self.image(s)) == target:
                    return s
            except (OSError, SkinError):
                continue
        return None


# ---- the Minecraft Launcher's saved skins ----------------------------------------------------------------
def launcher_skins(mc_dir: Path | None) -> list[tuple[str, bytes, str]]:
    """(name, PNG bytes, variant) for each skin saved in the Minecraft Launcher (launcher_custom_skins.json)."""
    if not mc_dir:
        return []
    try:
        data = json.loads((mc_dir / "launcher_custom_skins.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    out = []
    for entry in (data.get("customSkins") or {}).values():
        uri = entry.get("skinImage") or ""
        if not uri.startswith("data:image/png;base64,"):
            continue
        try:
            png = base64.b64decode(uri.split(",", 1)[1])
            load_image(png)
        except (ValueError, SkinError):
            continue
        out.append((entry.get("name") or "Launcher skin", png, "slim" if entry.get("slim") else "classic"))
    return out


# ---- your Minecraft skin and cape ------------------------------------------------------------------------
@dataclass
class Cape:
    id: str
    name: str  # Mojang's name for it ("Migrator", "Vanilla"…)
    url: str
    active: bool


@dataclass
class Profile:
    """What your account wears right now."""
    name: str
    skin_url: str
    variant: str  # "classic" or "slim"
    capes: list[Cape]

    @property
    def cape(self) -> Cape | None:
        return next((c for c in self.capes if c.active), None)


def read_profile(data: dict) -> Profile:
    skins = data.get("skins") or []
    skin = next((s for s in skins if s.get("state") == "ACTIVE"), None) or (skins[0] if skins else {})
    capes = [Cape(c.get("id", ""), (c.get("alias") or "Cape").replace("_", " ").title(), c.get("url", ""),
                  c.get("state") == "ACTIVE") for c in data.get("capes") or []]
    return Profile(data.get("name", ""), skin.get("url", ""),
                   "slim" if (skin.get("variant") or "").upper() == "SLIM" else "classic", capes)


class SkinService:
    """Changes the active account's skin and cape. Refreshes its sign-in first, like launching does."""

    def __init__(self, app):
        self.app = app

    def _account(self):
        from .auth import AuthError
        store = self.app.accounts
        acc = store.active()
        if not acc:
            raise SkinError("Sign in with your Microsoft account first: Settings → Accounts → Add Account.")
        if acc.needs_sign_in:
            raise SkinError(f"{acc.name} needs to sign in again: Settings → Accounts.")
        try:
            fresh = self.app.auth.refresh(acc)
        except AuthError as exc:
            if exc.needs_sign_in:
                acc.needs_sign_in = True
                store.save()
            raise SkinError(str(exc)) from exc
        if fresh is not acc:
            store.add(fresh, make_active=True)
        return fresh

    def _remember(self, acc, profile: Profile) -> Profile:
        """Keep the account's skin in step (the account list's face icon, the Skins page)."""
        if profile.skin_url and (acc.skin_url != profile.skin_url or acc.skin_variant.lower() != profile.variant):
            acc.skin_url, acc.skin_variant = profile.skin_url, profile.variant.upper()
            self.app.accounts.save()
        return profile

    def current(self) -> Profile:
        from .auth import AuthError
        acc = self._account()
        try:
            return self._remember(acc, read_profile(self.app.auth.profile(acc.mc_token)))
        except AuthError as exc:
            raise SkinError(str(exc)) from exc

    def current_png(self, profile: Profile) -> bytes | None:
        """Your current skin's picture (kept in the cache)."""
        acc = self.app.accounts.active()
        if not acc or not profile.skin_url:
            return None
        path = self.app.auth.download_skin(profile.skin_url, self.app.skin_file(acc))
        return path.read_bytes() if path else None

    def use(self, png: bytes, variant: str) -> Profile:
        from .auth import AuthError
        img = load_image(png)
        data = png_bytes(img)
        if len(data) > MAX_BYTES:
            raise SkinError("This skin's file is bigger than Minecraft allows (24 KB).")
        acc = self._account()
        try:
            return self._remember(acc, read_profile(self.app.auth.upload_skin(acc.mc_token, data, variant)))
        except AuthError as exc:
            raise SkinError(str(exc)) from exc

    def set_cape(self, cape_id: str | None) -> Profile:
        from .auth import AuthError
        acc = self._account()
        try:
            return self._remember(acc, read_profile(self.app.auth.set_cape(acc.mc_token, cape_id)))
        except AuthError as exc:
            raise SkinError(str(exc)) from exc

    def player(self, name: str) -> tuple[str, bytes, str]:
        """(their name, PNG bytes, variant) for another player's skin."""
        from .auth import AuthError
        try:
            real, url, variant = self.app.auth.player_skin(name)
            return real, self.app.auth.download_png(url), variant
        except AuthError as exc:
            raise SkinError(str(exc)) from exc


# ---- Steve and Alex, from the game you already downloaded ------------------------------------------------
DEFAULT_SKINS = {
    # since 1.19.3: textures/entity/player/{wide,slim}/<name>.png; before: textures/entity/{steve,alex}.png
    "Steve": (("assets/minecraft/textures/entity/player/wide/steve.png", "assets/minecraft/textures/entity/steve.png"),
              "classic"),
    "Alex": (("assets/minecraft/textures/entity/player/slim/alex.png", "assets/minecraft/textures/entity/alex.png"),
             "slim"),
}


def default_skin(games_dir: Path, name: str) -> tuple[bytes, str] | None:
    """Steve's or Alex's skin from a Minecraft jar Craftd downloaded (Craftd doesn't ship Mojang's art itself).
    None when no game has been downloaded yet."""
    import zipfile
    paths, variant = DEFAULT_SKINS[name]
    jars = sorted((games_dir / "versions").glob("*/*.jar"), key=lambda p: p.stat().st_mtime, reverse=True) \
        if (games_dir / "versions").is_dir() else []
    for jar in jars:
        try:
            with zipfile.ZipFile(jar) as zf:
                names = set(zf.namelist())
                for entry in paths:
                    if entry in names:
                        data = zf.read(entry)
                        load_image(data)
                        return data, variant
        except (OSError, zipfile.BadZipFile, SkinError):
            continue
    return None
