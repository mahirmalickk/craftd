"""Bakes the CurseForge API key into the build (1.7.0), and removes it again.

    python tools/bake_key.py          writes craftd/_baked.py from curseforge.key (or $CRAFTD_CURSEFORGE_KEY)
    python tools/bake_key.py --clean  deletes craftd/_baked.py

build_exe.bat runs both around PyInstaller, so Craftd.exe can reach CurseForge while the key never sits in the
source tree for longer than a build. Both files are in .gitignore: never commit them. The key is only obfuscated
in the file, not encrypted: someone determined could dig it out of Craftd.exe (as with every launcher that ships
a key). Ask CurseForge before a public release if you're unsure that's allowed for your key.
"""

from __future__ import annotations

import base64
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEY_FILE = ROOT / "curseforge.key"
BAKED = ROOT / "craftd" / "_baked.py"


def read_key() -> str:
    key = os.environ.get("CRAFTD_CURSEFORGE_KEY", "").strip()
    if not key and KEY_FILE.is_file():
        lines = KEY_FILE.read_text(encoding="utf-8").strip().splitlines()
        key = lines[0].strip() if lines else ""
    return key


def bake(key: str) -> None:
    hidden = base64.b64encode(key[::-1].encode()).decode()
    BAKED.write_text('"""Written by tools/bake_key.py for one build. Never commit this file."""\n\nimport base64\n\n'
                     f'CURSEFORGE_KEY = base64.b64decode("{hidden}").decode()[::-1]\n', encoding="utf-8")


def main(argv: list[str]) -> int:
    if "--clean" in argv:
        BAKED.unlink(missing_ok=True)
        return 0
    key = read_key()
    if not key:
        print("No curseforge.key in the project folder: this build of Craftd works with Modrinth only.")
        BAKED.unlink(missing_ok=True)
        return 0
    bake(key)
    print("CurseForge key baked into this build (craftd/_baked.py, removed after the build).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
