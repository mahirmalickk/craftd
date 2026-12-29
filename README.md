# Craftd

A personal Minecraft launcher in the spirit of Prism and MultiMC. Its main feature is **Carry Over**:
Craftd detects the mods you use in one instance and finds the matching build of each one for another
instance, such as going from 26.2 to 26.3.

Craftd covers instances, the mod manager, the Modrinth browser (mods, resource packs, shaders), modpacks, sharing
instances with friends, and Carry Over (mods, packs, settings and worlds). Since **1.3.0** it launches Minecraft
itself, and since **1.3.1** it's its own launcher: sign in with your Microsoft account and press **▶ Launch** on a
vanilla, Fabric, Quilt, NeoForge or Forge instance. Your other launchers are optional: **Import from** brings
instances over from Prism, MultiMC, the Minecraft Launcher, the Modrinth App and CurseForge (linked, so both
launchers can use them).

## Just want to use it? (Windows)

1. Download `Craftd-windows.zip` from the [latest release](../../releases/latest) and extract it anywhere,
   e.g. `Documents\Craftd`.
2. Double-click `Craftd\Craftd.exe`. No Python needed. Keep it next to its `_internal` folder.
   If Windows SmartScreen says "Windows protected your PC", click **More info → Run anyway** (Craftd isn't
   code-signed).
3. The first time, a short setup signs you in, brings in your instances from Prism, MultiMC, the Minecraft Launcher, the
   Modrinth App or CurseForge, and offers a quick tour. You can skip any step, and run it again from
   **Settings → Guide**. Without it: sign in, then click **+ New Instance** or **Import from**.

You need a Microsoft account that owns Minecraft: Java Edition, and an internet connection for Modrinth (and
CurseForge) and the first download of each Minecraft version. To update Craftd, delete the old `Craftd` folder and extract the new zip
in its place: your instances and settings live in `%APPDATA%\Craftd`, so they stay.

The rest of this README is for running Craftd from source.

---

## Setup on Windows (one time)

**1. Unzip to a permanent folder**
Right-click `craftd.zip` → **Extract All…** → extract to `C:\Users\<you>\Projects`.
✅ *Checkpoint:* `C:\Users\<you>\Projects\craftd` contains `craftd`, `tests`, `README.md`, `requirements.txt`, `Craftd.bat`.

**2. Check Python (needs 3.11+)**
Open **Terminal** (Start → type "Terminal") and run `py --version`.
If it isn't 3.11+ or isn't found, install the latest Python from python.org and tick **"Add python.exe to PATH"** on the first installer screen, then reopen Terminal.
✅ *Checkpoint:* `Python 3.11.x` or higher.

**3. Create the environment and install dependencies**
```powershell
cd $HOME\Projects\craftd
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```
✅ *Checkpoint:* ends with `Successfully installed ...`, no red `ERROR`.

**4. (Optional) Run the tests:** `.venv\Scripts\python -m pytest -q` → `734 passed, 4 skipped` on Windows (four
Discord tests only run on macOS and Linux). The tests never use the real
CurseForge, even when you have a key.

**4b. (Optional) CurseForge (1.7.0):** CurseForge mods and modpacks need a CurseForge API key (from
[console.curseforge.com](https://console.curseforge.com) → **API keys**). Create a file named `curseforge.key` in the
`craftd` project folder (next to `README.md`) with the key as its only line. It's in `.gitignore`: **never commit it
or paste it anywhere public**. Without it, Craftd works with Modrinth only and hides the CurseForge switches.
People who download `Craftd.exe` from Releases don't need this: the key is built into the exe. Only people running
Craftd from the source code need their own key.
✅ *Checkpoint:* after a restart, **Add Mods…** shows a **Modrinth | CurseForge** switch.

**5. Start Craftd:** `.venv\Scripts\python -m craftd` — afterwards just double-click `Craftd.bat`.
If SmartScreen warns, click **More info → Run anyway**.
✅ *Checkpoint:* a dark window titled **Craftd** opens.

Data lives in `%APPDATA%\Craftd`; Prism instances are found in `%APPDATA%\PrismLauncher\instances`.

## Building Craftd.exe (Windows)

This packages Craftd with PyInstaller so testers can run it without installing Python. It's a one-folder app:
`Craftd.exe` plus an `_internal` folder that holds Python, Qt, the fonts and the logo.

**1. Install the build tools (once, after the Windows setup above)**
```powershell
.venv\Scripts\python -m pip install -r requirements-build.txt
```

**2. Build:** double-click `build_exe.bat` (or run it in Terminal). It takes a minute or two. If `curseforge.key` is in
the project folder, the build bakes the key into `Craftd.exe` (through `craftd\_baked.py`, which it deletes again
right after); without it the exe works with Modrinth only.
✅ *Checkpoint:* it ends with `Done: dist\Craftd\Craftd.exe and dist\Craftd-windows.zip`, and says whether the
CurseForge key was baked in.

**3. Share `dist\Craftd-windows.zip`.** Testers extract it and double-click `Craftd\Craftd.exe`. Keep `Craftd.exe` next
to its `_internal` folder, because it won't start on its own. The exe isn't code-signed, so SmartScreen may warn:
**More info → Run anyway**.

The exe uses the same data folder (`%APPDATA%\Craftd`) as `python -m craftd`, so instances and settings are shared.
`build\` and `dist\` are build output and can be deleted at any time.

## Setup on macOS (one time)

**1. Put the folder somewhere permanent**
Unzip `craftd.zip` into something like `~/Projects/craftd`. (Renamed from Blockn? Delete the old `blockn` folder; any Blockn data in Application Support moves over automatically on first launch.)
✅ *Checkpoint:* the folder has `craftd/`, `tests/`, `README.md` and `Craftd.command` in it.

**2. Check your Python version (it must be 3.11 or newer)**
```bash
python3 --version
```
If it's older than 3.11, or the command isn't found, run `brew install python@3.12` or get the installer from python.org.
✅ *Checkpoint:* the output reads `Python 3.11.x` or higher.

**3. Create a virtual environment and install the dependencies**
```bash
cd ~/Projects/craftd
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```
✅ *Checkpoint:* your prompt starts with `(.venv)`, and `python -c "import PySide6; print('ok')"` prints `ok`.

**4. (Optional) Run the test suite**
```bash
pytest -q
```
✅ *Checkpoint:* `734 passed, 4 skipped` on Windows. The tests use a fake Modrinth, Mojang and Microsoft/Xbox/Minecraft servers, so they don't need internet.

**5. Start Craftd**
```bash
python -m craftd
```
After this first run you can double-click `Craftd.command` in Finder instead. If macOS blocks it,
right-click it, choose **Open**, and if that doesn't work, run `chmod +x Craftd.command` once.
✅ *Checkpoint:* a dark window titled **Craftd** opens, with **+ New Instance** at the bottom left.

---

## Using Carry Over (the 26.2 → 26.3 example)

1. **Import your existing instances.** Click **Import from** and pick your launcher:
   - **Prism Launcher:** Craftd finds its instances folder on its own (`%APPDATA%\PrismLauncher\instances` on Windows).
   - **MultiMC:** it runs from wherever you unzipped it, so choose its `instances` folder once (in MultiMC:
     **Folders → View Instance Folder**). Craftd remembers it in **Settings → General**.
   - **Modpack file (.mrpack):** a file from **Share Instance** or Modrinth (see below).
   - **Minecraft Launcher** (the official one), **Modrinth App** and **CurseForge** (1.4.0): found in their usual
     place (`%APPDATA%\.minecraft`, `%APPDATA%\ModrinthApp`, `C:\Users\you\curseforge\minecraft\Instances`), or
     choose the folder once if you moved it. Every installation, instance or modpack is listed with its Minecraft
     version and loader. Ones Craftd can't play (OptiFine, LiteLoader) are shown greyed out with the reason.
     Craftd plays them with its own official game files, so those launchers don't need to be open. Craftd never
     writes their own records: **Rename** and **Edit Instance** change only how Craftd plays them, and they're
     unlinked rather than deleted (delete them in their own launcher). **Copy Instance…** makes a Craftd copy.
     Mods that are on Modrinth can be updated in Craftd, and since 1.7.0 so can CurseForge-only mods (they show as
     *CurseForge*; without a CurseForge key they show as *Local file*). Each one shows the picture its launcher shows (a modpack's logo,
     for example).

   Click **Next**, tick your 26.2 instance and click **Link Selected**. Linked instances stay where they are, and
   **Unlink from Craftd** never deletes anything.
2. **Make the new instance.** Click **+ New Instance**, pick 26.3 and Fabric (the loader starts on Vanilla). It's a
   Craftd instance, kept in Craftd's data folder with the recommended loader version, ready to **▶ Launch**. Craftd
   **pre-selects the best source to carry over from**: same loader, closest older Minecraft version, and it has mods.
3. **Review.** Open the 26.3 instance's **Carry Over** tab. Detection runs as soon as the tab opens. Each mod is marked:
   | Status | Meaning | Default |
   |---|---|---|
   | **Ready** | Modrinth has a build for 26.3 + your loader | ticked |
   | **No build yet** | The mod exists, but nothing for 26.3 yet | ticked → goes on the **waitlist** |
| **Not for NeoForge** (etc.) | The mod isn't made for this loader at all | not offered, never waitlisted |
   | **Not on Modrinth** | Craftd can't verify the jar (e.g. CurseForge-only) | unticked; enable "Also copy jars…" to copy it as-is |
   | **Already installed** | Already in 26.3 | hidden (tick "Show already installed") |
4. **Carry Over Selected.** Craftd downloads each file, checks its SHA-1 checksum, and pulls in any
   **required dependencies** that are missing (YACL needing Fabric API, for example).
5. **Waitlist.** Every time Craftd starts, it rechecks waitlisted mods. When a 26.3 build of YACL comes out,
   the instance shows "● 1 ready" and the Carry Over tab offers **Install Now**.

Source options: one instance, or **All my other instances** to merge your mods from every instance into one list.

### Bringing packs and settings too
Under the mod list, **Also bring from <source>** offers the rest of what makes an instance feel like yours:

| Option | What's copied | Default |
|---|---|---|
| **Packs** | `resourcepacks` and `shaderpacks`. Use **Choose Packs…** to pick individual ones | ticked, except ones it already has (“already copied”) |
| **Mod settings** | the `config` folder | ticked if it has new files (“3 new of 40 files”) |
| **Options & keybinds** | `options.txt` (graphics, controls, selected packs) | ticked only if the new instance has none yet* |
| **Server list** | `servers.dat` | ticked only if the new instance has none yet |
| **Worlds** | worlds from `saves`. **Choose Worlds…** shows each world's version and size | never ticked for you |
| **Replace what's already there** | overwrite settings the new instance already has | off |

\*Not ticked if the source is a **newer** Minecraft version, because older versions can misread newer option files.

Nothing is ever lost. Packs the new instance already has are left alone. With **Replace** off, Craftd only fills in
missing config files and skips `options.txt` / `servers.dat` if they exist. With **Replace** on, Craftd first copies
what it's about to overwrite to `config.craftd-backup-<date>` (or `options.txt.craftd-backup-<date>`). You can carry
packs and settings even with no mods ticked. With **All my other instances**, they come from the newest one.
Change what's ticked by default in **Settings → Carry Over**.

**Worlds** are always copied, never moved, so the original stays playable in the old instance. A world can only go
to the **same or a newer** Minecraft version (e.g. 1.21 → 26.1): Craftd reads the version each world was last played
in from its `level.dat`, and greys out worlds from a newer version, since opening those in an older one can corrupt
them. If the old instance has mods the new one won't have, Craftd warns you first: blocks and items from missing
mods disappear from a world when it's opened without them.

### Command line (same engine)
```bash
python -m craftd.cli list
python -m craftd.cli link-prism                       # link every Prism instance found
python -m craftd.cli detect "Fabric 26.3"             # auto-picks the source
python -m craftd.cli carry  "Fabric 26.3" --from "Survival 26.2"
python -m craftd.cli waitlist "Fabric 26.3" --install
```

---

## Adding mods from Modrinth (and CurseForge)

On an instance's **Mods** tab, click **Add from Modrinth…** (**Add Mods…** when Craftd has a CurseForge key):
- The badge at the top (e.g. **26.3 · NeoForge**) shows what you're browsing for. Only mods with a build for that
  Minecraft version and loader appear.
- Search, sort (Relevance, Most downloaded, Most followed, Recently updated, Newest), and filter with the category chips.
  Mods you already have are hidden. Untick **Hide installed** to see them.
- Click **+ Add** on any card to queue it. Click a card to see its description and pick a specific version
  (the recommended one is the newest stable release).
- **Install N mods** installs the queue plus anything those mods require.
- **Modrinth | CurseForge** (1.7.0, top right): search CurseForge instead. The queue keeps mods from
  both, and Install installs them all. CurseForge results show the author and a **CurseForge ↗** link.
  Some CurseForge authors only allow downloads from their website: those open in a **Download from CurseForge**
  window instead. Click **Open Page**, download the file there, and Craftd picks it up from your Downloads folder by
  itself (it checks the file's SHA-1), or drop the file on that window.

Jars Craftd finds in an instance are matched to Modrinth by their SHA-1, and the ones Modrinth doesn't know to
CurseForge by its fingerprint, so **Check for Updates**, **Change Version** and **Carry Over** work for both. The
**Source** column says which.

**Mods from anywhere else:** click **Add File…**, or drag `.jar` files onto the mod list.

**The mod list:**
- **Sorting:** click **Mod**, **Version**, **Source** or **On** at the top of the list, and again to turn it around.
  Turned-off mods come first until you choose something else; **Version** puts mods with an update first. A mod you just
  turned on or off keeps its place until the list is opened again, so rows don't jump under your mouse.
- **The switch** on each row turns a mod on or off (it renames the jar to `.jar.disabled`, like Prism and MultiMC).
- **The trash can** on each row deletes that mod (Craftd asks first).
- **Select mods** with the checkboxes, or click anywhere on a row; **Shift-click** selects a range, the box in the
  header selects all, **Ctrl+A** too. With mods selected, the buttons at the top become **Enable**, **Disable**,
  **Update**, **Remove** and **Clear** (**Esc**). **Delete** removes the selected mods.
- **Version** shows the mod's version with its file name under it. After **Check for Updates**, the newer version
  shows in green in place of the file name.

**Right-click a mod** for: **Enable / Disable**, **Update to …** (after **Check for Updates**), **Change Version…**
(pick any build, including older ones), **View on Modrinth ↗** (or **View on CurseForge ↗**), **Show in Folder**, **Copy Name**, and **Remove…**.
Right-click a selected mod to act on all the selected ones. If another mod needs one exact version of a mod (like
Iris needs a specific Sodium), **Change Version** says so and asks before you install a different one.

## Resource packs and shaders

The same window has tabs for **Mods | Resource Packs | Shaders**, and **Worlds** when Craftd has a CurseForge key. They
work the same way (search, sort, category chips, a queue), each tab keeps its own queue, and the **Modrinth | CurseForge**
switch is on all of them except Worlds, which only CurseForge has (1.9.0). Resource packs go in the instance's `resourcepacks` folder
and shaders in `shaderpacks`. Only packs made for the instance's Minecraft version are shown.

**Shaders need Iris** (on Fabric, Quilt and NeoForge; Oculus on Forge). If the instance doesn't have it, the Shaders
tab offers **Also Install Iris + Sodium**. Iris doesn't start without Sodium, so both are added. In Minecraft, pick a
shader under **Options → Video Settings → Shader Packs**.

The **Packs & Shaders** tab lists what an instance has, with **Browse…** (**Add from Modrinth…** without a CurseForge key), **Add File…** (or drag `.zip`
files onto the list) and **Open Folder**. Each pack has a **trash can**; select several (click rows, Shift-click for a
range) to **Remove** them together. Right-click a pack for **Show in Folder**. Unzipped pack folders are listed too. Vanilla instances can use resource packs; shaders need a mod loader.

**Worlds from CurseForge** (1.9.0) are unpacked into the instance's `saves` folder. A world made for an older Minecraft
works: the game updates it when you open it. Worlds for a newer version are hidden, since opening one would break it.
**+ Add World…** in the Worlds tab opens the list, or adds a world from a zip on your computer.

## Modpacks

Click **Browse Modpacks** in the sidebar to search Modrinth's modpacks, or CurseForge's with the **Modrinth |
CurseForge** switch (1.7.0) (filter by loader and Minecraft version, sort by downloads, follows, updates). Pick a version and a name, then **Install**: Craftd downloads the pack, every mod in
it (each checked against its SHA-1), and its settings into a new Craftd instance, ready to launch, with the pack's
logo as its icon. A window shows the progress (with Cancel, which removes the half-installed instance). Packs for every loader (Fabric, Quilt, NeoForge, Forge) are listed.

A **CurseForge modpack zip** (from curseforge.com or the CurseForge app's export) installs the same way: drop it on
Craftd, or **Import from → Modpack file**. Craftd looks up each of its mods on CurseForge. Mods whose authors only
allow downloads from the website go to the **Download from CurseForge** window.

### Updating a modpack

Right-click a modpack instance → **Update Modpack…**. Pick a newer version, read the changelog of every version in
between, and check **What changes** before pressing **Update**. New builds of the pack's mods are downloaded, mods
it dropped are removed and its new settings are copied in; if the pack moves to a new Minecraft or loader version,
the instance does too (with your worlds backed up first). What's yours stays yours: mods you added, files you
changed, mods you deleted or turned off. Anything replaced or removed is copied to the instance's
`craftd-update-backup` folder first. This works for modpacks installed with Craftd 1.6.4 or newer, and for older ones
whose download Craftd still has, and for CurseForge modpacks installed with 1.7.0 or newer.

## Sharing an instance

Right-click an instance → **Share Instance…** saves it as a small `.mrpack` file to send to a friend. Mods go in as
Modrinth links rather than files, so the file is usually a few KB and your friend gets exactly the same builds.
Choose what else to include: mod settings, resource and shader packs, options & keybinds, the server list (off by
default), jars that aren't on Modrinth (put in as files), and worlds (off unless you tick them). Turned-off mods,
logs and screenshots are left out. Your friend opens it with **Import from → Modpack file (.mrpack)**, or in Prism or
the Modrinth App.

## The instance grid and folders

The sidebar shows your instances as icons, three to a row, like Prism and MultiMC. Hover a tile to see its full name,
Minecraft version, loader and launcher.

- **Moving the sidebar:** click, hold and drag the smooth stone block next to the Craftd logo to the other side of the
  window. The side it can go to lights up green; let go there. Esc cancels. Craftd remembers the side, and
  **Settings → Appearance → Sidebar** does the same.

- **Folders:** right-click an empty spot → **New Folder…**, or right-click an instance → **Move to Folder**. You can
  also drag an instance onto the middle of a folder. Click a folder to open it and **←** to go back. Folders only tidy Craftd's
  grid: no files move, and Prism's own groups aren't touched. **Delete Folder…** puts the instances back.
- **Your own order:** drag an instance or folder between two others. A green bar shows where it goes. It works inside
  folders too, but not while searching. Pinned instances stay at the top. In Classic and Rail this switches the sort box
  to **Sort: My order**. To undo it, right-click an empty spot → **Reset Order**.
- **Icons:** right-click an instance or folder → **Change Icon…** and pick a picture (PNG, JPG, GIF, BMP, ICO or
  WebP). Small pixel art (64 px or less) is scaled up with sharp pixels. Linked instances use their Prism/MultiMC
  icon when it's a custom picture; the rest get a pixel grass block.
- **Redrawing the defaults:** the grass block and folder are `craftd/assets/icons/instance.png` and `folder.png`
  (16×16). Edit them in any pixel-art editor (Aseprite, Piskel, LibreSprite...), keep the transparent background,
  and restart Craftd. Rebuild with `build_exe.bat` to put them in Craftd.exe.

## Editing an instance

Right-click an instance in the sidebar for **Edit Instance…**, **Rename…**, **Open Folder**, **Copy Instance…**,
**Share Instance…**, **Unlink from Craftd** and **Delete…** (sends it to the Recycle Bin, and it disappears from
Prism/MultiMC too). Renaming keeps the folder name, like Prism and MultiMC do. Close Prism/MultiMC first when
renaming or deleting: Craftd checks and asks.

**Move to Prism… / Move to MultiMC…** (right-click a Craftd instance) makes the same instance in that launcher and
moves its mods, settings, worlds and waitlist into it. It stays in Craftd too, linked, so you can play it from
either.

**Other launchers:** when Prism, MultiMC, the Minecraft Launcher, the Modrinth App or CurseForge has instances that
aren't in Craftd yet, a note at the top says so ("Found 8 instances in Prism and 2 instances in CurseForge…") with
**Import from…** and **Not Now**. Not Now hides it until new ones appear.

**Edit Instance…** changes its name, Minecraft version, loader
(Vanilla, Fabric, Quilt, NeoForge, Forge) or loader version, e.g. turn **26.3 Vanilla** into **26.3 Fabric**.

- Loader versions come from the launcher's own version list (Prism's for Prism and Craftd instances, MultiMC's
  for MultiMC ones), so they're named exactly the way that launcher expects. The recommended build (or newest
  stable) is picked for you.
- For Prism/MultiMC instances, Craftd edits the launcher's own `mmc-pack.json` (the file it changes when you edit
  an instance there) and saves a backup next to it first (`mmc-pack.json.craftd-backup-<date>`). Close
  Prism/MultiMC before saving: Craftd checks and asks, since an open launcher can overwrite the change.
- Changing the Minecraft version backs up the instance's worlds first (see below).
- Mods aren't touched. Switching between loader families (e.g. Fabric → NeoForge) or Minecraft versions shows a
  warning first; afterwards, the compatibility check marks mods that won't load, and Carry Over or **Check for
  Updates** gets the right builds.

## Accounts

**Settings → Accounts → Add Account…** (or click **Sign In** at the bottom of the sidebar):

1. Craftd shows a code like `ABCD-EFGH`. Click **Open Sign-In Page**: the code is copied for you.
2. Paste it at microsoft.com/link and sign in with the Microsoft account that owns Minecraft: Java Edition.
3. Come back to Craftd. It signs in to Xbox Live and Minecraft on its own and shows your name and skin.

You sign in on Microsoft's own page, so Craftd never sees your password. Sign-ins are saved in `accounts.json` in
Craftd's data folder, encrypted with your Windows user account, and tokens are never written to the log. Add as many
accounts as you like; **Play as This Account** picks which one Craftd uses, **Refresh** checks a sign-in still works
(and picks up a new name or skin), and **Remove** signs one out. Your face and name show at the bottom of the sidebar.

If sign-in can't finish, Craftd says why: e.g. the account has no Xbox profile yet, it's a child account that needs a
Microsoft Family group, or it doesn't own Minecraft: Java Edition.

Craftd uses this account to launch Minecraft (see Launching Minecraft below).

## Skins

**Settings → Skins** shows the skin you wear in 3D (drag to spin it), with your cape. The **Cape** list changes
your cape right away (only capes your account owns; nobody can upload one).

The **Library** keeps skins in Craftd's data folder:
- **Add** → From a File… (64×64 or old 64×32 PNG) · From a Player… (anyone's skin, by name) · From the Minecraft
  Launcher (the skins saved in its Skins tab)
- **Save to Library** keeps the one you're wearing now
- **Use** makes the selected skin yours, with its arm width (Classic or Slim). It shows in game the next time you join
  a world
- **More** or right-click → Rename, Duplicate, Export PNG…, Delete

**New Skin…** or **Edit…** opens the editor: paint the skin's flat layout and watch it on the 3D model beside it.

| Key | Tool |
|---|---|
| B | Pencil |
| E | Eraser |
| G | Fill (stays inside one face) |
| I or right-click | Pick a color |
| S | Shade (left-click darker, right-click or Shift+click lighter) |
| M | Mirror: paint left and right together |
| Ctrl+Z / Ctrl+Y | Undo / Redo |

You can also paint straight on the model: **left-click** paints, **right-drag** turns it, a right-click picks a
color, **scroll** zooms and **middle-drag** moves it (**Reset View** puts it back). The pixel under the mouse is
outlined on both views. Like Skindex, the model is a see-through wireframe while you edit, so even a blank skin
shows the whole body. **Swap Views** puts the model in the big middle area instead of the flat skin.

Choose **Body** or **Outer layer** to paint the hat, jacket, sleeves and pants. While you paint the body, the outer
layer is see-through on the model, so you can reach the head under a hat. Steve and Alex come from Minecraft's
own files, so download any version in Craftd first to start from them. **Save && Use** saves and puts it on.

## Game files

Right-click an instance → **Download Game Files** gets what Minecraft itself needs for that version, from Mojang's
official servers (the same ones the official launcher and Prism use):

| What | From |
|---|---|
| Version list and each version's details | `piston-meta.mojang.com` |
| The game jar | `piston-data.mojang.com` |
| Libraries (LWJGL for your system, Mojang's own) | `libraries.minecraft.net` |
| Assets (sounds, languages, textures) | `resources.download.minecraft.net` |

They're kept in Craftd's data folder under `game` (**Settings → Storage → Open Game Files Folder**), shared by every
instance. Each file is checked against Mojang's SHA-1, only missing files are downloaded, and files that Prism or the
official launcher already have on your PC are copied instead. Downloads only ever come from Mojang's servers.
The bar starts empty and fills to 100%: files already there or copied from another launcher count too.

## Launching Minecraft

Select an instance (vanilla, Fabric, Quilt, NeoForge or Forge) and press **▶ Launch** (or double-click its tile, or right-click → **▶ Launch**). The first
time, sign in under **Settings → Accounts**. Craftd then:

1. refreshes your sign-in if it's about to expire (offline, it starts with the saved one; servers may not work),
2. checks the game files and downloads anything missing (like **Download Game Files**),
   and for Fabric or Quilt, the loader's files from Fabric's or Quilt's own servers (`meta.fabricmc.net` and
   `maven.fabricmc.net`, `meta.quiltmc.org` and `maven.quiltmc.org`), each checked against its SHA-1,
3. gets the right **Java** from Mojang the first time a version needs it (Java 8, 17, 21 or 25: the same ones the
   official launcher uses), kept in Craftd's data folder under `java`,
4. for NeoForge or Forge, the first time you launch a loader build: downloads its **official installer** from
   `maven.neoforged.net` or `maven.minecraftforge.net` (checked against its SHA-1) and runs it, without its window,
   with Mojang's Java. It builds the loader's files into Craftd's game folder, and later launches reuse them (the
   installer's log is in `game/loaders/`). Forge for Minecraft 1.6 to 1.12.2 (like RLCraft) has nothing to build:
   Craftd takes Forge's jar out of the official installer and gets its libraries from Forge's and Mojang's servers.
   (Forge for 1.6.4 to 1.7.2 can crash with Java 8 unless the instance also has the LegacyJavaFixer mod),
5. starts Minecraft in the instance's folder, so its saves, settings and logs stay with the instance.

The Launch window shows one bar from 0 to 100% and closes when the game starts. While it runs, the button says
**⏹ Stop** (quitting from the game's menu is safer). Craftd can be closed: the game keeps going. If Minecraft closes
with an error, Craftd says so, shows the end of the game log, and offers **Open Crash Help** and **Open Game Log**
(both in the **Logs** tab). Game logs are in Craftd's data folder under `logs` (your access token is never written to
them).

**Settings → Java** picks Automatic (recommended) or your own Java, and extra Java arguments. **Settings → Memory**
sets the most memory Minecraft may use (4 GB by default) and shows how much your computer has.

### The game log

The **Logs** tab has two views: **Game Log** and **Crash Help**. The Game Log shows what Minecraft prints, live while
it runs (turned from Minecraft's log4j XML into readable lines), with warnings in amber and errors (and their stack
traces) in red. Long lines wrap to the window. It opens by itself when a game starts (Settings → General → Launching
turns that off). Search it, show **Only Problems**, copy it,
or open the file. The list at the top switches between Craftd's last launch and Minecraft's own `latest.log` and older
logs in the instance's `logs` folder.

**Share Log…** (1.9.0) uploads the log to [mclo.gs](https://mclo.gs), a free site for Minecraft logs, and copies the link.
Nothing is sent until you click **Upload and Copy Link** in a window that shows exactly what will be. Your user name in
folder names, IP addresses and sign-in details are taken out first. Anyone with the link can read the log. **Delete From
Site** removes it again, while that window is open; otherwise the site deletes it 90 days after someone last opened it.

### Discord status

**Settings → General → Show what I'm playing on Discord** (1.9.0, off until you tick it) shows "Playing Craftd" with the
instance's name, its version and the time played. Discord's app has to be open on the same computer. The line under the checkbox
says whether Craftd found it. It goes away when the
game or Craftd closes.

### Instance Settings, Launch As and joining a world

**⚙** next to Launch (or right-click → **Instance Settings…**) sets this instance's own:

| Section | What it does |
|---|---|
| Java | Its own Java and Java arguments, instead of Settings → Java |
| Memory | Its own maximum and minimum memory |
| Game window | The size Minecraft opens at (default: Minecraft's own) |
| Commands | Before launch (Minecraft waits; a failure stops the launch) and after it closes. `$INST_NAME`, `$INST_DIR`, `$INST_MC_DIR`, `$INST_JAVA`, `$INST_MC_VERSION`, and `$INST_EXIT_CODE` after it closes; their output goes in the game log |
| Account | Who this instance plays as |
| When it starts, open | The title screen, a world or a server |

Each of the first four has **Use Craftd's settings**, like Prism's overrides. Linked Prism/MultiMC instances start with
Prism's overrides (Craftd keeps its own copy). With more than one account, right-click → **Launch As** plays as
someone else just once. In the Worlds tab, **▶ Play** starts the instance straight into a world (Minecraft 1.20 and
newer) and **▶ Join** straight into a server (any version).

## The first start and the guide

The first time Craftd starts, a short **setup** covers the window: sign in, bring in instances from your other launchers,
pick a layout and theme, and make a new instance on the newest Minecraft with the mods you already use. Every step can be
skipped, and nothing happens until you press that step's green button. Close Craftd halfway and it's offered again next
time.

The **guide** then lights up one part of Craftd at a time, in whichever layout you use. **Settings → Guide** starts it
again, jumps to one part (**Show Me**), or runs the setup again.

To see a first start without touching your own data, point Craftd at an empty folder for one run (PowerShell):
```powershell
$env:CRAFTD_HOME = "$env:TEMP\craftd-first-start"; .venv\Scripts\python -m craftd; Remove-Item Env:CRAFTD_HOME
```

## Layouts

**Settings → Layout** picks how the window is arranged. Everything works the same in each; only where things are
changes.

| Layout | What it's like |
|---|---|
| **Craftd** | The sidebar with your instances; the selected one's details and tabs beside it |
| **Classic** | Like MultiMC and Prism: a toolbar on top, a big grid of instances with search, and a side panel with Launch, Edit Instance…, Instance Settings…, Carry Over…, Game Log, Crash Help and the rest. Edit Instance… opens the tabs in their own window |
| **Rail** | Like the Modrinth App: an icon rail, instances as cards (▶ to play; filters, search and sort), each instance on its own page, and Browse Modpacks and Skins as pages |

**Fine-tune:** which side the sidebar / side panel / rail is on (each layout remembers its own), the size of the
instance tiles (Small, Medium, Large), the status bar, and names under the rail icons.

## Playtime and shortcuts

Craftd keeps track of how long you play each instance and when you last played it, like Prism. The status bar
shows the selected instance's playtime and your **Total playtime**. Instances linked from Prism or MultiMC
include the time those launchers recorded. **Sort: Last played** (Classic and Rail) puts recent ones first, the
**▶ Play Last** button (or Ctrl+L) starts the one you played last, and **Pin to Top** (right-click) keeps
favorites first.

| Keys | Does |
|---|---|
| Ctrl+N | New Instance |
| Ctrl+F | Search (Classic and Rail) |
| Ctrl+L | Play the instance you played last |
| Ctrl+, | Settings |
| Enter | Launch the selected instance (or open the selected folder) |
| F2 | Rename it |
| Delete | Delete or unlink it |
| Esc | Back: out of a search, a folder, or an instance's page (Rail) |

## Dropping files, desktop shortcuts and the mod list

Drag files onto Craftd's window. A dashed panel says what will happen:

| Drop | What happens |
|---|---|
| A modpack (`.mrpack`) | Installed as a new instance |
| A Prism or MultiMC instance export (`.zip`) | A new Craftd instance with its mods, worlds and settings |
| Mods (`.jar`) | Added to the selected instance |
| Resource packs or shaders (`.zip`) | Added to the selected instance |
| A world (`.zip` or folder) | Added to the selected instance's worlds |

Right-click an instance → **Create Desktop Shortcut** puts a shortcut with its icon on your desktop: double-click it
to launch that instance. If Craftd is already open, that window launches it (starting Craftd twice never opens two).

In the Mods tab, **Export List…** gives the mod list as Markdown (Discord, GitHub), plain text, HTML or CSV, to copy
or save.

## Worlds, servers, screenshots and notes

Each instance has a **Worlds** tab, a **Screenshots** tab and a **Notes** tab. They load the first time you open
them.

- **Worlds** shows every world with its game mode, the version it was last played in, when you last played it and
  its size. **Back Up** zips it into the instance's `backups` folder, where Minecraft puts its own backups, and
  **Backups…** lists them. **Restore** adds a backup back as a new "… (restored)" world, so it never overwrites
  anything. **Copy…**, **Rename…** (keeps the folder) and **Delete…** (Recycle Bin) are there too.
- **Before a version change:** Edit Instance backs up the instance's worlds before changing its Minecraft version
  ("before 26.x"), keeping the newest 3 automatic backups per world. Opening a world in a newer version upgrades it
  for good, so this is your way back. Settings → General → Worlds turns it off.
- **Servers** (under the worlds) is the multiplayer list Minecraft shows: add, edit, remove and reorder servers,
  and choose whether to accept their resource packs. Craftd keeps a `servers.dat_old` copy like Minecraft does.
- **Screenshots:** thumbnails, newest first. Open, Copy Image, Show in Folder, Delete.
- **Notes:** a notepad per instance that saves as you type.

Renaming, deleting and server edits wait while that instance's game is running, since Minecraft would overwrite
them.

## Settings

Click **⚙ Settings** at the bottom of the sidebar. Pages are listed on the left, like Prism's settings:

| Page | What's there |
|---|---|
| **General** | Check the waitlist when Craftd starts · Prism's instances folder (for portable Prism or a moved folder) · MultiMC's instances folder · Open Craftd's data folder. Both folders are used by **Import from**, **+ New Instance** and modpacks |
| **Accounts** | Sign in, switch and remove accounts (see Accounts above) |
| **Skins** | Your skin and cape, the skin library and the skin editor (see Skins above) |
| **Appearance** | Match Windows (default; "Match system" on macOS), Light (styled after the block of iron) or Dark (the block of netherite) · Text size Default or Large (both preview instantly) |
| **Layout** | Craftd, Classic or Rail (see Layouts above) · each one's side · tile size · status bar · names under the rail icons |
| **Java** | Automatic (Mojang's Java for each version, recommended) or a Java you pick · the Javas Craftd has downloaded · extra Java arguments |
| **Memory** | Maximum and minimum memory for Minecraft (4 GB / 512 MB by default), with how much this computer has |
| **Mods** | Stable builds first (recommended) or newest even if beta · Install required dependencies automatically · Hide installed mods in **Add from Modrinth** |
| **Carry Over** | What the Carry Over tab ticks by default: jars not on Modrinth, packs, mod settings, options & server list |
| **Storage** | What Craftd uses on this computer, the biggest instances, and **Clean Up**: Minecraft versions no instance uses, old logs, the cache, and old world backups (to the Recycle Bin). Worlds, mods and settings are never touched |
| **Network** | Proxy: system settings (default), none, or an HTTP proxy · request timeout · **Test Connection**. Only Craftd's own Modrinth downloads use these |
| **Guide** | Start the guide, jump to one part of it, or run the first-start setup again |
| **About** | Version, credits, the font license, and **Open Log Folder** (`craftd.log`, to attach to bug reports) |

**Save** applies everything; **Cancel** reverts (including the live theme preview). Clearing the cache happens right
away. Settings are saved to `settings.json` in Craftd's data folder; files from older versions load fine.

### Font
Craftd uses **[Monocraft](https://github.com/IdreesInc/Monocraft)** by Idrees Hassan, a Minecraft-style pixel font
(`craftd/fonts/monocraft/`, the official no-ligatures file, unmodified). It's drawn on a 9-pixel grid, so Craftd sizes
text at 18px / 36px (or 27px / 45px on Large) with smoothing off to keep it crisp, and uses only its Regular
weight (no bold). The few symbols Monocraft doesn't have (`⚠ ✓ ⚙ ↗ ▣`) come from `craftd/fonts/craftd-pixel-extras.ttf`,
drawn for Craftd on the same grid (rebuild with `python tools/make_pixel_extras.py`).

> **License:** Monocraft is under the **SIL Open Font License 1.1** (`craftd/fonts/monocraft/OFL.txt`), which allows
> bundling it with Craftd, including in a public repo, as long as the license file travels with it.

**Logo:** Craftd's official logo is `craftd/assets/craftd-logo-16.png`, a 16×16 pixel C·d mark with a grass
block inside. It's the window and taskbar icon, the sidebar logo and the About page logo. The icon files
(`craftd.png`, 256×256, and `craftd.ico`, 16–256 px, for Windows and `Craftd.exe`) are built from it at
whole-number sizes so every pixel stays sharp. After editing the logo, rebuild them with
`.venv\Scripts\python tools\make_icon.py`. Colors live in `craftd/gui/theme.py` (`PALETTES`).

## Staying crash-free

- **Loader version:** for linked Prism instances Craftd shows the exact loader (e.g. *NeoForge 26.3.0.110*) next to
  the Minecraft version.
- **Compatibility check:** every time the Mods tab loads, Craftd reads the rules each mod declares in its own files
  (`fabric.mod.json`, `quilt.mod.json`, `neoforge.mods.toml`, `mods.toml`, including mods bundled inside other mods):
  required mods, Minecraft and loader version ranges, and versions it breaks with. Problems show as a yellow bar
  (**Show Problems** lists each one with what to do), and the affected mods are marked ⚠ in red.
  Craftd makes the same exceptions as the loaders (NeoForge runs 1.21 mods on 1.21.1) and follows the rules a modpack
  turned off in `config/fml.toml` or `config/fabric_loader_dependencies.json`. There's no warning when the game already
  ran fine with exactly these mods.
- **Ignore:** if the problems don't matter, click **Ignore** on the yellow bar. They don't come up again for that instance,
  before launch either, but new ones do. Click **… problems ignored** at the top right to see them or to stop ignoring.
- **Picks a build that fits:** when Craftd downloads a mod whose file says it won't run on your loader version, it
  tries other builds of the same mod (stable first) and installs one that fits, then tells you which it picked.
- **Crash Help (Logs tab):** reads the newest crash report (or `latest.log` when Fabric/NeoForge refused to start) and explains
  it: mods that conflict, missing or wrong-version dependencies, mods built for another loader version (failed mixin
  hooks), out of memory, wrong Java. A ● on the Logs tab means there's a crash you haven't looked at.
- **Waitlisted:** mods already on the waitlist show as *Waitlisted* in Carry Over instead of being offered again.
- **Log file:** Craftd writes what it does, and any error, to `craftd.log` in its data folder (1 MB, plus two older
  copies). **Settings → About → Open Log Folder** opens it.

Limits: mods that don't declare their rules (Sodium 0.9.2 didn't) can't be checked ahead of time. Crash Help
explains those after the fact.

## How detection works

1. Every jar in the source instance gets a SHA-1 fingerprint. One batched call to Modrinth's `POST /version_files`
   tells Craftd which project each file belongs to, whether Craftd, Prism, or you put it there. Results are cached
   in `cache/modrinth.json`, so rescans don't hit the network.
2. Jars are grouped by project, so `sodium-0.6.jar` (26.1) and `sodium-0.7.jar` (26.2) count as **one** mod.
3. One call to `POST /version_files/update` with the target's Minecraft version and loader returns the newest
   build of every project in a single batch. That also works across loaders (Sodium from a Fabric instance into a
   NeoForge one), and Quilt targets accept Fabric builds.
4. **Picking the build:** stable releases win over betas/alphas (a beta is only used when nothing else exists,
   and is labeled "beta"). If a mod requires one exact version of another (Iris 1.11.7 for 26.3 requires
   Sodium mc26.3-0.9.2), Craftd installs that version and marks it 📌. "Check for Updates" follows the same rules.
5. Jars Modrinth doesn't know are identified from their own metadata (`fabric.mod.json`, `quilt.mod.json`,
   `mods.toml`, `neoforge.mods.toml`), so they still show up with their real names, even offline.

## Project layout
```
craftd/
  modrinth.py     Modrinth API client (User-Agent, rate-limit handling, verified downloads)
  curseforge.py   CurseForge API client (1.7.0): fingerprints, search, files, all turned into Modrinth's shapes
  sources.py      Modrinth and CurseForge behind one client: "cf:" ids go to CurseForge
  cfpack.py       CurseForge modpack zips (manifest.json) read into the same index an .mrpack becomes
  manual.py       CurseForge files to download by hand: picked up from Downloads, checked by SHA-1
  instances.py    Linked Prism/MultiMC instances (+ Craftd-only ones from before 1.1): rename, copy, delete, move
  launchers.py    Prism/MultiMC on disk: each launcher's game-folder rule, creating instances inside them
  mrpack.py       Modrinth modpacks (.mrpack) and CurseForge zips: installing, and Share Instance
  packupdate.py   Update Modpack: what the pack put in an instance (craftd-modpack.json), planning and updating
  modlist_export.py  Export List: the mod list as Markdown, text, HTML or CSV
  dropped.py      Files dropped on the window: what each one is; Prism/MultiMC instance zips
  shortcuts.py    Desktop shortcuts (.lnk, .desktop, .command) and --launch
  nbt.py          Minecraft's NBT format: reads and writes level.dat and servers.dat exactly
  worlds.py       Worlds: details from level.dat, rename, copy, backups and restore; Carry Over's same-or-newer rule
  servers.py      The multiplayer server list (servers.dat)
  screenshots.py  An instance's screenshots
  log.py          craftd.log
  auth.py         Microsoft sign-in: device code → Xbox Live → XSTS → Minecraft token and profile
  accounts.py     Saved accounts (accounts.json; tokens encrypted with Windows DPAPI)
  gamefiles.py    Minecraft's own files from Mojang: version list, game jar, libraries, assets
  java.py         Java runtimes from Mojang (the official launcher's), per Minecraft version
  modloader.py    Fabric and Quilt for launching: their official profiles and Maven libraries
  forge.py        NeoForge and Forge for launching: their official installers, run once per build
  oldforge.py     Forge for Minecraft 1.6 to 1.12.2, put in place without its installer's window (1.9.0)
  discord.py      What you're playing on Discord, through its app on this computer (1.9.0)
  logshare.py     Share Log: hides what's private, uploads to mclo.gs, deletes again (1.9.0)
  skins.py        Skins: the library (skins/), Mojang's skin and cape service, Steve/Alex from the game
  activity.py     Playtime, last played, pins and notes (activity.json)
  launch.py       Launching: the command line from the version JSON, natives, Quick Play, commands, the running game
  instance_settings.py  Each instance's own Java, memory, window, commands, account, world/server (instance-settings.json)
  gamelog.py      The game log: which logs an instance has, reading them live, warning/error levels
  folders.py      Sidebar folders and custom icons (folders.json, icons/)
  mods.py         Mod folder scanning, jar fingerprinting, the hash cache, jar metadata
  installer.py    Install with dependencies, update, remove, enable/disable
  packs.py        Resource packs, shaders and worlds: what's installed, installing them, Iris/Oculus
  sync.py         Carry Over: source suggestion, detection, waitlist  ← the core feature
  compat.py       Compatibility check: reads mod metadata, version ranges, conflicts
  crash.py        Crash Help: explains crash reports and failed starts
  preflight.py    the check before launch: what would stop the game, and a fix for each problem
  updates.py      which instances have updates (the green badges)
  storage.py      what Craftd uses on this computer, and what can be cleaned up
  extras.py       Carry Over for packs, config, options.txt and servers.dat (with backups)
  firststart.py   The first-start setup: finding other launchers' instances, and moving mods to the newest Minecraft
  core.py         Wires everything together
  cli.py          Command line
  settings.py     Saved preferences (the Settings pages)
  fonts/          Monocraft (SIL OFL) + Craftd's pixel symbols font
  assets/         Craftd's official logo (16×16) and the icons built from it (.png, .ico); ui/ small interface art;
                  rail/ Mahir's rail icons
  gui/            PySide6 window, tabs, dialogs, theme (palettes + type scale), sidebar rows, workers;
                  modlist.py is the Mods list, pixelart.py the switch, trash can and gear art;
                  skinview.py the 3D skin model, skinpage.py and skineditor.py the Skins page and editor;
                  layouts.py the Craftd, Classic and Rail layouts; worldtabs.py the Worlds, Screenshots and Notes tabs;
                  logtab.py the Logs tab; instsettings.py Instance Settings; packupdate.py Update Modpack;
                  exportlist.py Export List; dropzone.py dropping files; single.py one Craftd at a time;
                  blocks.py the stone, quartz and green buttons; frames.py the frames around lists and panels,
                  checkboxes and radio buttons (their pictures and the text boxes' are in assets/ui, drawn by
                  tools/make_field_art.py); setup.py the first-start setup and reveal.py its animation;
                  guide.py the guide; cover.py what both of them are built on
tests/            Fake Modrinth + fake sign-in servers + 738 tests (engine and GUI)
```
Craftd's data (instances list, settings, cache, waitlists) lives in `%APPDATA%\Craftd` on Windows and
`~/Library/Application Support/Craftd` on macOS. Set `CRAFTD_HOME` to use a different folder.

Build tooling: `build_exe.bat` + `requirements-build.txt` (PyInstaller) and `tools/craftd_exe_entry.py` (the exe's entry
point); `tools/make_icon.py` and `tools/make_pixel_extras.py` rebuild the icons and the symbols font;
`tools/bake_key.py` puts the CurseForge key into a build and takes it out again (1.7.0);
`tools/benchmark.py` times scanning, update checks, launch checks and switching with fake servers (1.7.0).

## Roadmap
**v2**
- ✅ Microsoft account sign-in and Settings → Accounts (1.2)
- ✅ Downloading Minecraft's game files: jar, libraries, assets (1.2.1)
- ✅ Launching vanilla Minecraft: Java from Mojang, the Launch button, Java and Memory settings (1.3.0)
- ✅ Launching Fabric and Quilt; Craftd as its own launcher (new instances and modpacks live in Craftd) (1.3.1)
- ✅ Launching NeoForge and Forge with their official installers (1.3.2)
- ✅ Instances as an icon grid, with folders and custom icons (1.2.2)
- ✅ Movable sidebar; resource packs and shaders from Modrinth, with Iris + Sodium (1.2.4)
- ✅ A new mod list: select boxes, on/off switches and a trash can on every row (1.3.3)
- ✅ Crash Help points at Craftd's own settings; Packs & Shaders get the new list (1.3.4)
- ✅ Import from the Minecraft Launcher, the Modrinth App and CurseForge (1.4.0)
- ✅ Skins: a skin library, capes and a skin editor with a 3D preview (1.5.0)
- ✅ Painting skins straight on the 3D model (1.5.1); a see-through wireframe like Skindex (1.5.2)
- ✅ Layouts: Craftd, Classic (like MultiMC/Prism) and Rail (like the Modrinth App) (1.6.0)
- ✅ Playtime, Play Last, pins and keyboard shortcuts (1.6.1)
- ✅ Worlds with backups, servers, screenshots and notes (1.6.2)
- ✅ The game log, Instance Settings, Launch As, and playing a world or server straight away (1.6.3)
- ✅ Modpack updates, Export List, dropping files on the window, desktop shortcuts (1.6.4)
- ✅ CurseForge as a second source: mods and modpacks (1.7.0)
- ✅ A first-start setup, a guide, and Minecraft-style buttons (1.8.0)
- ✅ A check before launch, update badges, storage cleanup, notifications, Discord status, log sharing, old Forge, and
  CurseForge packs, shaders and worlds (1.9.0)
- Update notifications for new Craftd versions

**Later**
- An optional auto mode: carry over without asking whenever every mod is Ready
- A macOS app (`Craftd.app`); for now macOS runs from source

## License

Craftd's code is released under the [MIT License](LICENSE). See [CHANGELOG.md](CHANGELOG.md) for the version history.

Bundled third-party files keep their own licenses: the Monocraft font is under the SIL Open Font License 1.1
(`craftd/fonts/monocraft/OFL.txt`).

Craftd is a personal project. It is not an official Minecraft product and is not approved by or associated with
Mojang or Microsoft. Mod data comes from [Modrinth](https://modrinth.com).
