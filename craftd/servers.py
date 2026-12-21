"""The multiplayer server list (<game folder>/servers.dat), edited the way Minecraft's own screen does (1.6.2).

servers.dat is uncompressed NBT: {"servers": [{"name", "ip", "icon"?, "acceptTextures"?, …}, …]}. Craftd keeps
every tag it doesn't edit (icons, hidden flags, anything a newer Minecraft adds), keeps the old file as
servers.dat_old like Minecraft does, and never writes while that instance's game is running (Minecraft rewrites
the list itself on the way out).
"""

from __future__ import annotations

import base64
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from . import nbt

# Server Resource Packs, as Minecraft's Edit Server screen offers them: acceptTextures 1 / 0 / missing
PACKS = {"prompt": "Prompt", "enabled": "Enabled", "disabled": "Disabled"}


@dataclass
class Server:
    name: str
    address: str
    packs: str = "prompt"  # "prompt", "enabled" or "disabled"
    icon: bytes | None = None  # the server's 64×64 PNG, as last seen by Minecraft
    extra: dict = field(default_factory=dict)  # the server's tags as read (order and unknown tags kept)

    def to_tag(self) -> dict:
        # start from the tags as they were (their order too), then put this server's values in
        tags = dict(self.extra) if "name" in self.extra else {"name": None, "ip": None, **self.extra}
        tags["name"] = nbt.Tag(nbt.STRING, self.name)
        tags["ip"] = nbt.Tag(nbt.STRING, self.address)
        if self.packs == "prompt":
            tags.pop("acceptTextures", None)
        else:
            tags["acceptTextures"] = nbt.Tag(nbt.BYTE, 1 if self.packs == "enabled" else 0)
        if self.icon:
            tags["icon"] = nbt.Tag(nbt.STRING, base64.b64encode(self.icon).decode("ascii"))
        return tags


def path_for(inst) -> Path:
    return inst.game_dir / "servers.dat"


def load(inst) -> list[Server]:
    """The servers in the list, in order. No file yet: an empty list."""
    path = path_for(inst)
    if not path.is_file():
        return []
    _name, root, _gz = nbt.load(path)
    lst = root.get("servers")
    if lst is None or lst.type != nbt.LIST:
        return []
    out = []
    for item in lst.value.items:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        ip = item.get("ip")
        accept = item.get("acceptTextures")
        packs = "prompt" if accept is None else "enabled" if accept.value else "disabled"
        icon = None
        if item.get("icon") is not None:
            try:
                icon = base64.b64decode(item["icon"].value, validate=False)
            except (ValueError, TypeError):
                icon = None
        out.append(Server(name.value if name else "", ip.value if ip else "", packs, icon, dict(item)))
    return out


def save(inst, servers: list[Server]) -> None:
    """Write the list back, keeping everything else in servers.dat as it was."""
    path = path_for(inst)
    if path.is_file():
        root_name, root, gz = nbt.load(path)
        shutil.copy2(path, path.with_name("servers.dat_old"))
    else:
        root_name, root, gz = "", nbt.Tag(nbt.COMPOUND, {}), False
        path.parent.mkdir(parents=True, exist_ok=True)
    root.value["servers"] = nbt.Tag(nbt.LIST, nbt.List(nbt.COMPOUND, [s.to_tag() for s in servers]))
    nbt.save(path, root, root_name, gz)


def clean_address(text: str) -> str:
    """What someone typed as a server address, tidied: no spaces, no "minecraft://" or "http(s)://"."""
    text = text.strip()
    for prefix in ("minecraft://", "https://", "http://"):
        if text.lower().startswith(prefix):
            text = text[len(prefix):]
    return text.strip().strip("/")
