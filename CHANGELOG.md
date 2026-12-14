# Changelog

All notable changes to Craftd. Newest first.

## [1.4.0] - 2026-12-07 · Import from the Minecraft Launcher, the Modrinth App and CurseForge

### Added
- **Import from → Minecraft Launcher, Modrinth App and CurseForge** (they were "Coming soon"). Craftd finds each
  one in its usual place, or you choose its folder once (Craftd remembers it). Pick the instances to bring over
  and click Link. Like Prism instances, they're linked in place: the files stay where that launcher keeps them,
  and Craftd plays them with its own official game files, so the other launcher doesn't need to be open
  - **Minecraft Launcher:** every installation in launcher_profiles.json (and the Microsoft Store launcher's), with
    its own game folder if it has one. Vanilla, Fabric, Quilt, NeoForge and Forge installations are recognized from
    their version files; "Latest release" follows the newest version
  - **Modrinth App:** read from the app's database, in both the current layout and the one from before mid-2026,
    including a moved app folder. If the app is open and busy, Craftd reads a copy
  - **CurseForge:** every profile and modpack in the Instances folder
  - Instances Craftd can't play (OptiFine, LiteLoader…) are listed greyed out with the reason
- **The "Found N instances…" note** counts these launchers too
- **Modpacks show their logo.** A modpack installed from Browse Modpacks, or from an .mrpack file downloaded
  from Modrinth, gets the pack's logo as its icon (Craftd looks the file up on Modrinth). Linked instances show
  the picture their own launcher shows: the Modrinth App's instance icon, CurseForge's modpack logo (or a picture
  you chose in CurseForge), or the Minecraft Launcher's own picture for an installation. Web logos are kept in
  Craftd's cache, so they show offline too. Change Icon… still wins over all of them

### How linked instances from these launchers behave
- Craftd only reads their records and never writes them. **Rename** and **Edit Instance** change how Craftd plays
  the instance; the other launcher keeps its own settings. A rename or version change made in the other launcher
  shows up in Craftd
- They're **unlinked**, not deleted: delete them in their own launcher. If one disappears there, it disappears here
- **Copy Instance…** makes a Craftd instance from one (without that launcher's own files, like the Minecraft
  Launcher's shared versions and assets)
- When the other launcher didn't say which loader build an instance uses, Craftd keeps the one it picks on first
  launch

## [1.3.4] - 2026-12-05 · Cleanup after the NeoForge test

### Added
- **Change Version warns about mods that need one exact version.** When another mod needs exactly the
  version you have (Iris 1.11.7 needs exactly Sodium 0.9.2), a warning says so at the top, the needed build is
  marked "needed by Iris", and picking a different one asks first ("Install Anyway" / Cancel)
- **Packs & Shaders get the new list look**: a select box and a trash can on every pack. Click rows (or
  Shift-click) to select; the buttons give way to "N selected · Remove · Clear". Right-clicking a selected pack
  acts on all the selected ones

### Changed
- **Crash Help points at Craftd, not Prism**: to change the loader version it says Edit Instance (right-click
  the instance → Edit Instance… → Loader version); for memory and Java it points at Settings → Memory and
  Settings → Java; to remove a mod, its trash can
- The on/off switch uses the same green in both themes (Netherite's), so its black slider square is easy to see in
  Iron too
- Update All now refreshes the other tabs like the other update buttons do

### Fixed
- **Exit codes show as Windows shows them**: "exit code -1" instead of "exit code 4294967295" (also in the NeoForge
  and Forge installer message)
- **Crash Help uses real mod names** ("Sodium 0.9.2+mc26.3", not "sodium  " with a double space). It now reads the
  mod table in NeoForge/Forge crash reports, and falls back to the names inside the instance's jars
- Long version names in Change Version wrap instead of running off the edge
- The selection bar in the Mods list is exactly as tall as the buttons it replaces

## [1.3.3] - 2026-12-04 · A new mod list (and a Settings icon)

### Added
- **An on/off switch on every mod** (pixel art by Mahir). Flipping it slides the knob across one pixel at a time
  while the green fills in behind it. With Windows' *Animation effects* turned off, it just switches
- **A trash can on every mod**: click it to delete that mod (Craftd asks first). It turns red when you point at it
- **A new Settings icon** (pixel art by Mahir) on the Settings button, in place of the ⚙ symbol. It grows with
  Large text so its pixels always match the font's
- **Select several mods** with the new checkbox column, or by clicking a row. Shift-click selects a range; the
  header box, or Ctrl+A, selects all. While mods are selected, the buttons at the top become **Enable**,
  **Disable**, **Update**, **Remove** and **Clear**. Esc clears the selection and Delete removes the selected mods

### Changed
- **Version and File are one column**: the version, with the file name under it. After Check for Updates, the
  newer version shows in green on the second line
- The **Remove** button at the top is gone. Use the trash can, the selection bar or the right-click menu
- Right-clicking a selected mod acts on every selected mod; right-clicking any other row acts on just that one

### Fixed
- Turning a mod on and off quickly could show a "file not found" error, or leave it in the wrong state.
  Refreshes of the mod list now wait their turn, and a scan skips a jar renamed while it's being read

## [1.3.2] - 2026-12-03 · NeoForge and Forge

### Added
- **▶ Launch for NeoForge and Forge instances**, mods included. The first launch of a loader build downloads its
  **official installer** (from maven.neoforged.net or maven.minecraftforge.net, checked against its SHA-1) and runs
  it without its window, using Mojang's Java. Later launches reuse what it built, and work offline. If something
  is deleted, the installer simply runs again. Works for Minecraft 1.13 and newer (older Forge isn't supported yet)
- Linked Prism/MultiMC NeoForge and Forge instances launch from Craftd with the build they already use

### Changed
- **+ New Instance** offers NeoForge and Forge again (it still starts on Vanilla), and **Browse Modpacks** lists
  packs for every loader again
- Launching gets Java before the loader, since NeoForge's and Forge's installers need it

## [1.3.1] - 2026-12-03 · Fabric and Quilt, and Craftd as its own launcher

### Added
- **▶ Launch for Fabric and Quilt instances**, your mods included (Iris + Sodium shaders too). Craftd gets the
  loader from Fabric's and Quilt's own servers, the same ones Prism uses, checks every file, and keeps it for
  offline launches. Linked Prism/MultiMC instances launch with the loader build they already use
- **"Found N instances in Prism…"**: when another launcher has instances that aren't in Craftd yet, a note at the
  top offers **Import from…** (they stay linked, so both launchers can use them). **Not Now** hides it until new
  ones appear

### Changed
- **Craftd is its own launcher.** **+ New Instance** and modpacks (Browse Modpacks and .mrpack files) make Craftd
  instances, kept in Craftd's data folder. There's no more "Create in", and Prism or MultiMC don't need to be
  installed. Right-click → **Move to Prism/MultiMC…** still puts one there if you want
- **+ New Instance starts on Vanilla.** NeoForge and Forge are hidden until Craftd can launch them (1.3.2);
  Browse Modpacks lists Fabric and Quilt packs for now
- Craftd instances no longer show the "can't be launched yet" banner
- **Add from Modrinth at Large text:** the list and the details panel split evenly, the details scroll when the
  window is short, the buttons fit their text, and "View on Modrinth ↗" is now "Modrinth ↗"

## [1.3.0] - 2026-12-01 · Launching Minecraft (v2, step 3)

### Added
- **▶ Launch**: Craftd starts Minecraft itself, with your Microsoft account. Select a vanilla instance and press
  Launch, double-click its tile, or right-click → Launch. Fabric/Quilt (1.3.1) and NeoForge/Forge (1.3.2) come
  next; their Launch button says so for now
- **Java from Mojang**: the right Java for each Minecraft version (8, 17, 21 or 25), the same ones the official
  launcher uses, downloaded the first time it's needed, checked file by file, and kept up to date. Works offline
  once downloaded
- The **Launch window**: one bar from 0 to 100% while Craftd refreshes your sign-in, checks the game files, gets
  Java and starts the game, then it closes by itself. Not signed in? It offers **Sign In…**
- While the game runs, the button becomes **⏹ Stop**. Craftd can be closed and the game keeps going
- If Minecraft closes with an error, Craftd shows the end of the game log with **Open Crash Help** and **Open Game
  Log**. Game logs are kept in Craftd's data folder under `logs`, without your access token
- **Settings → Java**: Automatic (recommended) or your own Java, the Javas Craftd has downloaded, and extra Java
  arguments
- **Settings → Memory**: how much memory Minecraft may use (4 GB by default), with how much your computer has

## [1.2.6] - 2026-12-01

### Fixed
- **Add from Modrinth:** the list no longer changes size when you click **+ Add**. The empty details panel was
  narrower than a filled one (so the first mod you picked squeezed the list), and the queue text at the bottom
  wrapped onto more lines as it grew, making the bar taller. The panel now keeps one width, and the queue bar is
  always two lines: what's queued, then a hint. Hover it for the full list

## [1.2.5] - 2026-12-01

### Fixed
- **Add from Modrinth:** clicking **+ Add** on a mod sometimes did nothing the first time. Picking a mod that was
  already queued made the details panel wider (its button says "Remove from queue"), which squeezed the list and
  moved the + Add button out from under the mouse. The panel now keeps the same width

## [1.2.4] - 2026-11-30 · Movable sidebar, resource packs and shaders

### Added
- **Movable sidebar**: click, hold and drag the smooth stone block next to the Craftd logo to the other side of the
  window. The side it can go to lights up green; let go there and the sidebar moves (Esc cancels). Craftd remembers
  the side, and **Settings → Appearance → Sidebar** (Left / Right) does the same
- **Add from Modrinth has tabs: Mods | Resource Packs | Shaders.** Each tab has its own categories (Realistic,
  Potato PC… for shaders; Vanilla-like, 16x, 32x… for resource packs) and its own queue. Resource packs go in the
  instance's `resourcepacks` folder and shaders in `shaderpacks`
- **Shaders need Iris**: when an instance doesn't have it, the Shaders tab offers **Also Install Iris + Sodium**
  (Oculus on Forge). Iris always comes with Sodium, since it doesn't start without it
- **Packs & Shaders tab**: the resource packs and shaders in an instance, with Add from Modrinth, Add File… (or drag
  .zip files onto the list), Open Folder and Remove. It says when shaders are missing Iris, with a button to add it.
  Vanilla instances can add resource packs here too

### Changed
- **New default icons**, drawn by Mahir: a grass block for instances and a folder that lines up with them
- The Download Game Files bar **starts empty and fills to 100%**, with a percentage. Files that are already there or
  copied from Prism/MultiMC move it too, not just downloads, so it never sits on a bouncing "busy" bar
- Tile names only break between words: a word too long for its tile ends in "…" (hover for the full name) instead
  of breaking mid-word ("Skybloc" / "k")
- The sidebar keeps its width when you make the window bigger; the rest of the window grows instead

## [1.2.3] - 2026-11-25

### Changed
- The default icons are now PNG files you can redraw: `craftd/assets/icons/instance.png` (grass block) and
  `folder.png`, both 16×16. Edit them and restart Craftd to see your versions (any size up to 64×64 stays sharp)

## [1.2.2] - 2026-11-25 · Icon grid and folders

### Added
- **Instances are icons now**, like Prism and MultiMC: the sidebar shows tiles (icon + name) three to a row. Long
  names end in "…"; hover a tile for its full name, version and launcher
- **Folders**: right-click an empty spot → **New Folder…**, or right-click an instance → **Move to Folder**. You can
  also drag an instance onto a folder. Click a folder to open it, and **←** to go back. Folders are Craftd's own:
  they don't move any files or change Prism's groups. Deleting a folder puts its instances back
- **Custom icons**: right-click an instance or a folder → **Change Icon…** and pick any picture. Small pixel art
  (64 px or less) stays sharp, so you can draw your own. **Reset Icon** goes back to the default
- Linked instances show their **Prism/MultiMC icon** when it's a custom picture; everything else gets Craftd's pixel
  grass block (and a pixel folder for folders)

### Changed
- The Download Game Files bar now fills up as files arrive

## [1.2.1] - 2026-11-25 · Game files (v2, step 2)

### Added
- **Download Game Files** (right-click an instance): gets everything Minecraft needs for that instance's version, from
  Mojang's official servers: the game jar, libraries (including LWJGL for your system) and assets (sounds,
  languages, textures). This is what the Launch button will use
- Every file is checked against Mojang's SHA-1, and only what's missing is downloaded. Versions share libraries and
  assets, so each file is downloaded once. A damaged file is noticed and fetched again
- Files Prism or the official launcher already have on this PC are **copied instead of downloaded** (and checked)
- Works offline for versions already downloaded; Cancel stops right away, and running it again picks up where it
  stopped
- **Settings → Storage → Minecraft game files** shows which versions are downloaded and how much space they use

### Fixed
- Clicking an instance with a long name squeezed the instance list in the sidebar. The name at the top now shortens
  with "…" (hover it to see the whole name), and Carry Over's "Also bring from …" heading wraps instead of widening
  the window

## [1.2.0] - 2026-11-25 · Accounts (v2, step 1)

### Added
- **Sign in with Microsoft**: **Settings → Accounts → Add Account…** shows a code; click **Open Sign-In Page** (the
  code is copied for you), sign in on Microsoft's own page, and Craftd finishes signing in to Xbox Live and
  Minecraft. Craftd never sees your password. Mojang approved Craftd's app for this in November 2026
- **Settings → Accounts**: everyone signed in, with their skin's face. **Play as This Account**, **Refresh** (checks the
  sign-in still works and picks up a new name or skin) and **Remove**
- **Your face and name in the sidebar**, under Settings. Click it to switch accounts or sign in
- Clear messages for sign-in problems: no Xbox profile yet, child accounts, Xbox not available in your country,
  doesn't own Minecraft: Java Edition, hasn't picked a Minecraft name, code expired, cancelled
- Sign-ins are saved in `accounts.json`, encrypted with your Windows user account (DPAPI), so a copied file is no
  use to anyone else. Tokens are never written to `craftd.log`

Launching the game with your account comes in the next v2 steps (game files, Java, Launch button).

## [1.1.2] - 2026-11-21

### Changed
- Browse Modpacks: pick the **Minecraft** version first, then the pack **Version** for it (newest first, the newest
  full release picked for you, betas and alphas labeled). No more giant list of every build ever made
- Drop-down lists open as a short scrolling list under the box (12 items at a time) instead of filling the screen

## [1.1.1] - 2026-11-20

### Fixed
- Browse Modpacks: the right side no longer runs past the window when both Prism and MultiMC are set up (the
  **Create in** box showed Prism's whole folder path). The divider between the list and the details now drags freely,
  and everything fits at any window size
- **Create in** boxes show just "Prism" or "MultiMC"; hover an item to see its folder

## [1.1.0] - 2026-11-20 · Import from, modpacks, worlds and sharing

### Added
- **Import from**: one button that asks which launcher your instances are in. Prism is found automatically, MultiMC's
  folder is picked once and remembered, and the Official Launcher, Modrinth App and CurseForge App are marked
  *Coming soon*
- **Browse Modpacks**: search Modrinth's modpacks and install one as a new Prism or MultiMC instance
- **Share Instance** (right-click): saves a small `.mrpack` to send to a friend; mods go in as Modrinth links. Open
  one with **Import from → Modpack file (.mrpack)**
- **Worlds in Carry Over**: copy worlds to the same or a newer Minecraft version only, with each world's version and
  size shown, and a warning when the new instance is missing mods the world uses. Never ticked for you
- **Instance right-click menu**: Rename, Open Folder, Copy Instance, Share Instance, Unlink from Craftd, Delete (to
  the Recycle Bin)
- **Mod right-click menu**: Enable/Disable, Update, Change Version, View on Modrinth, Show in Folder, Copy Name,
  Remove. Works on several mods at once
- **Add File…** and drag-and-drop for `.jar` files that aren't on Modrinth (e.g. from CurseForge)
- **craftd.log** in Craftd's data folder, plus **Settings → About → Open Log Folder** for bug reports

### Changed
- **+ New Instance creates the instance inside Prism or MultiMC** (**Create in**), with the recommended loader version,
  so it can be launched right away. Instances made with it before 1.1 show a **Move to Prism/MultiMC** banner
- The sidebar has **+ New Instance**, **Browse Modpacks**, **Import from** and **Settings**

### Fixed
- Mods carried into a MultiMC instance that had never been launched went into a folder MultiMC doesn't read
  (`minecraft` instead of `.minecraft`). Craftd now follows each launcher's own folder rule
- Errors in background tasks are logged instead of printed to a console Craftd.exe doesn't have
- Instance names with commas saved by Prism are read correctly

## [1.0.0] - 2026-11-18 · First full release

Craftd now comes as a regular Windows app: no Python or setup needed.

### Installing
1. Download `Craftd-windows.zip` from this release and extract it anywhere (e.g. `Documents\Craftd`).
2. Open `Craftd\Craftd.exe`. Keep it next to its `_internal` folder.
3. If Windows says "Windows protected your PC", click **More info → Run anyway** (Craftd isn't code-signed yet).
4. Click **Import from Prism…** or **Import from MultiMC…** to link your instances.

To update later, delete the old `Craftd` folder and extract the new zip in its place. Instances and settings live in
`%APPDATA%\Craftd`, so nothing is lost. You still need Prism Launcher or MultiMC to play; launching from Craftd comes in v2.

### Added
- `Craftd.exe`: a one-folder Windows app built with PyInstaller (`build_exe.bat`)
- "Match system" theme option on macOS

## [0.8.6] · Official logo
- The official Craftd logo is now the app icon, sidebar logo and About page logo

## [0.8.5] · Edit Instance
- Right-click an instance → **Edit Instance…** to change its name, Minecraft version, loader or loader version
- Works on Prism and MultiMC instances, with a backup of the launcher's file saved first
- Warns when installed mods won't fit the new loader or Minecraft version

## [0.8.4]
- Instance names and details wrap onto new lines instead of being cut off, at any window size
- Hovering any cell in the mod tables shows its full text

## [0.8.3] · MultiMC support
- **Import from MultiMC…**, with the MultiMC instances folder set in Settings → General
- MultiMC instances are labeled in the sidebar and work exactly like Prism ones

## [0.8.2] · Netherite & Iron
- Dark mode uses block of netherite colors; Light mode uses block of iron colors
- Every text color checked for readability (4.5:1 contrast)

## [0.8.1]
- All text is regular weight (no bold)

## [0.8.0] · Settings & new font
- New font: Monocraft (SIL Open Font License)
- Settings window with pages: General, Appearance, Mods, Carry Over, Storage, Network, About
- Stable-vs-beta builds, automatic dependencies, Carry Over defaults, cache cleanup, proxy and connection test
- Packs and settings already copied show as "already copied"
- New app icon

## [0.7.1]
- Changing "Copy mods from" re-detects automatically, so the mod list and packs always match

## [0.7.0] · Packs & settings
- Carry Over can bring resource packs, shader packs, mod settings, options & keybinds and the server list
- **Choose Packs…** to pick individual packs
- Nothing is overwritten unless **Replace** is on, and anything replaced is backed up first

## [0.6.1] – [0.6.2]
- Fixed false compatibility warnings from mods that bundle other mods (WorldEdit, LambDynamicLights)

## [0.6.0] · Reliability update
- Shows each instance's exact loader version
- Compatibility check: missing dependencies, version mismatches and mods made for another loader
- Crash Help tab: explains crash reports and suggests fixes
- Waitlisted label for mods with no build yet; rechecked every time Craftd starts
- Stable builds preferred over betas; exact versions that mods require are respected

## [0.1] – [0.5] · Early builds
- First version, called Blockn: link instances, detect the mods in one and find the right builds for another (Carry Over)
- Renamed to Craftd
- Light / Dark / Match Windows themes
- Add from Modrinth: a store-style browser with search, categories, sorting and a version picker
- Support for Fabric, Quilt, NeoForge and Forge
- Easier-to-see scrollbars and a resizable window that fits small screens
- Minecraft-style pixel font
