# Changelog

All notable changes to Craftd. Newest first.

## [1.9.1] - 2026-12-28 · Your order

### Added
- **Move instances around.** Drag a tile between two others, like apps on a phone: a green bar shows where it goes. Folders
  move too, and so do instances inside a folder. In Classic and Rail the sort box has **My order**, which it switches to
  when you drag something. Right-click an empty spot → **Reset Order** undoes it all
- **Sort the mod list** by clicking **Mod**, **Version**, **Source** or **On** at the top of it; click again to turn it
  around. Turned-off mods come first until you choose something else. Version puts mods with an update first
- **Ignore** on the compatibility warning: those problems don't come up again for that instance, before launch either. New
  ones still do. **36 problems ignored** next to the number of mods shows them again

### Fixed
- **Mods for Minecraft 1.21 aren't called a problem on 1.21.1.** NeoForge and Forge load them, although the mods' own
  files say otherwise; Craftd follows the same list of exceptions now. It also reads the rules a modpack turned off in
  NeoForge's or Fabric's settings
- No compatibility warning when the game already ran fine with exactly the mods that are on
- **Dragging an instance onto a folder works.** Nothing happened before
- With Large text, the compatibility warning was squeezed next to its buttons

### Changed
- **Less waiting with big modpacks.** Craftd remembers each mod's rules instead of reading every jar again, resource packs
  and shaders are only read when you open their tab (in the background), and sorting, searching or moving instances
  doesn't read the open one's mods again

## [1.9.0] - 2026-12-28 · Checks, badges and CurseForge worlds

### Added
- **A check before launch.** Craftd looks your mods over first, and if something would stop the game it says so before it
  crashes, with a button for each problem: add a missing mod (and what that one needs), change one to a version that
  fits, turn on one that's only off, or turn off one that can't run. **Fix All and Launch** does the lot, except turning
  mods off: that can remove a mod's blocks from your worlds, so it's always your click. Mods the game already ran fine
  with aren't checked again. Settings → General → Launching turns it off
- **Update badges.** Instances with updates get a small green block with an arrow and how many. Craftd looks in the
  background when it starts and every few hours. An instance made from a modpack gets one when the pack itself has a
  newer version. Pick the instance and **Update All** is ready in its Mods tab
- **Settings → Storage** shows what Craftd uses on this computer, the biggest instances, and what can go: Minecraft
  versions no instance uses, old logs and crash reports, the cache, and world backups older than 30 days (those go to
  the Recycle Bin, never a world's newest one, and only if you tick them)
- **Windows notifications** when mods or a modpack finished installing, when Minecraft crashed, and when updates are
  ready. Only while Craftd is minimized or behind another window. Each one can be turned off in Settings → General
- **Forge for Minecraft 1.6 to 1.12.2 launches**, so older modpacks like RLCraft can be played from Craftd. Old mods show
  their real names too
- **Resource packs, shaders and worlds from CurseForge.** The **Modrinth | CurseForge** switch is on every tab of Add Mods,
  with CurseForge's own categories, and there's a **Worlds** tab. Worlds for an older Minecraft are fine (Minecraft
  updates them when you open them); ones for a newer version are hidden, because opening those would break them
- **+ Add World…** in the Worlds tab: from CurseForge, or a zip on your computer
- **Share Log…** in the Logs tab (and **Share Report…** in Crash Help) uploads a log to mclo.gs and copies the link. You see
  exactly what's uploaded first, with your user name in folder names, IP addresses and sign-in details taken out. You can
  delete it from the site again while that window is open
- **Discord status**: friends see the instance's name, its version and how long you've played. Off until you turn it on
  in Settings → General, which also says whether Discord was found

### Changed
- **The download and install windows have a minimize button.** It minimizes all of Craftd, and Windows tells you when it's
  done
- Packs & Shaders: **Add from Modrinth…** is **Browse…** when Craftd has a CurseForge key
- A world zip with a read-me or an extra folder around the world works now, and so does one with several worlds

## [1.8.3] - 2026-12-27 · Blocky everything

### Changed
- **Lists, panels and menus are blocky too.** No more rounded corners anywhere: lists look sunken in, while panels, cards
  and menus stand out a little, in both themes. Whatever you've picked gets a green frame
- **Checkboxes are pixel art with a white tick on green.** Before, a ticked one was only a filled green square. Radio
  buttons are pixel circles, so "pick one" and "tick any" are still easy to tell apart
- **+ Add** in Add Mods and the play buttons on Rail's cards are blocks like every other button. A mod you've added turns
  its button green
- Scroll bars, progress bars, mod icons, the guide and the Layout page's little pictures are square as well
- The lists in Import from Prism, MultiMC and the other launchers have a frame, like Craftd's other lists

### Fixed
- **Share Instance** cut off the text at the top and squeezed the list of worlds. It now makes itself tall enough
- A checkbox that's ticked but grayed out looked empty. It shows its tick now
- Checkboxes in lists were so close together that they touched
- With **Large** text: the import windows cut off text, and checkboxes stayed small. They grow with the text now
- In Light, a gray strip showed behind the buttons in Add Mods' details

## [1.8.2] - 2026-12-27 · Blocky text boxes and green arrows

### Changed
- **Text boxes, dropdowns and number boxes are blocky too**: square pixel frames that look sunken, to go with the
  buttons, in both themes. The one you're typing in gets a green frame
- **Their arrows are easy to see**: dark arrows on bright green buttons, like the ones in the skin editor's color
  window (which are squared off now too). An arrow turns gray when the number can't go any higher or lower
- **Search bars stop growing in a wide window**: Instances (Rail and Classic), Browse Modpacks, Add Mods and the Game Log

### Fixed
- New Instance could squeeze its rows and cut off the bottom of the name. It now makes itself tall enough
- In Light, the hints in empty boxes ("Search instances") were nearly black, like something you'd typed. They're gray now
- With **Large** text: Settings' page names, New Instance's **Show snapshots** and Browse Modpacks' filters were cut off
- The skin editor's color code box was too narrow for see-through colors, which have two more characters

## [1.8.1] - 2026-12-26 · Faster with big modpacks

### Faster
- **Long mod lists no longer freeze the window.** Craftd measured the Source column again for every row it added, so
  turning a mod on or off, Refresh and switching themes took seconds in instances with hundreds of mods. With 450 mods,
  turning one off went from 1.9 s to about 0.04 s. Packs & Shaders and Carry Over's lists got the same fix
- **World sizes are measured in the background.** Opening Carry Over or Instance Settings no longer waits for them; the
  window for picking worlds shows "measuring…" until they're in
- **Recent searches are remembered for five minutes**, so switching between Modrinth and CurseForge, or a filter on and
  off, shows the same results right away. **Settings → Storage → Clear Cache** forgets them

### Changed
- No more shadow behind the text on buttons

### Fixed
- The square next to **Sign In** kept the old theme's color after switching themes

## [1.8.0] - 2026-12-26 · Setup, a guide, and Minecraft-style buttons

### Added
- **Setup, the first time Craftd starts.** Six steps, and you can skip any of them: **Welcome**, **Sign in**, **Your
  launchers**, **Your look**, **Carry Over** and **All set**. Nothing is brought in, made or changed until you press
  that step's green button
  - **Your launchers** finds your instances in Prism, MultiMC, the Minecraft Launcher, the Modrinth App and CurseForge,
    with how many mods they have. Tick whole launchers, or press **Choose…** to pick instances. They're linked where
    they are, like with Import from. Ones you leave out don't show up in the "Found N instances" note afterwards
  - **Your look** picks a layout and a theme, and shows the theme right away
  - **Carry Over** checks which of your mods have a build for the newest Minecraft, then makes a new instance with them,
    your packs and your settings. Mods without a build yet go on its waitlist. It can bring copies of the worlds too:
    ticked only when every mod is coming, since the others' blocks would disappear from the copies. This step is left
    out when there's nothing to carry over
  - The steps come in one row at a time. With Windows' **Animation effects** off, they just change
- **A guide** that lights up one part of Craftd at a time, in nine short steps: the account button, Settings, adding an
  instance, your instances, Play, the tabs, Mods and Carry Over. It works in all three layouts. Use the buttons or the
  arrow keys; Esc stops it. With no instances yet it shows the first four steps, and offers the rest once you have one
- **Settings → Guide**: start the guide again, jump to one part with **Show Me**, or **Run Setup Again**
- Updating from an older version? You won't see the setup; a note offers the tour once instead

### Changed
- **Minecraft-style buttons everywhere**: stone in Dark (Netherite), quartz in Light (Iron), and green for main buttons
  and switched-on ones. The textures are Craftd's own, drawn to look like the blocks. They're sharp at 125% and 150%
  Windows scaling too

### Faster
- **Closing Settings no longer restyles all of Craftd** when the theme and text size didn't change (about 0.3 s each
  time)
- Settings windows are thrown away after use. Each one used to stay in memory and slow down every later theme change

### Fixed
- Text on some buttons was cut off: the Modrinth | CurseForge switch in Browse Modpacks (it moved up next to the title,
  like in Add Mods), and with **Large** text the Classic layout's side panel, Browse Modpacks' **View on Modrinth** and
  the Skins page's **Save to Library**

## [1.7.1] - 2026-12-25 · Logos for CurseForge modpacks

### Added
- **CurseForge modpacks show their own logo** in the Instances area, like Modrinth modpacks do, instead of the grass
  block. It works for packs from Browse Modpacks and for CurseForge zips you drop or open
- **Packs you already installed get their logo too**: Craftd looks for it once, in the background, the next time it
  starts. It never replaces an icon you picked, and Reset Icon stays reset. If you're offline it tries again next time
- Copy Instance keeps the instance's icon

### Fixed
- Craftd now remembers exactly which modpack you picked in Browse Modpacks instead of working it out from the file
  afterwards. If CurseForge doesn't recognize a zip by its fingerprint, Craftd finds it by name and checks its SHA-1.
  Update Modpack relies on this too, so it now appears for packs that weren't recognized before
- A logo that can't be downloaded is noted in `craftd.log`

## [1.7.0] - 2026-12-25 · CurseForge mods and modpacks

### Added
- **CurseForge as a second source.** Craftd now finds, installs and updates mods and modpacks from CurseForge as
  well as Modrinth (it needs a CurseForge API key: see the README; without one Craftd works with Modrinth only)
  - **Add Mods…** (it was Add from Modrinth…) has a **Modrinth | CurseForge** switch on the Mods tab. One queue holds
    mods from both, and their required dependencies come along. CurseForge results show the author and a
    **CurseForge ↗** link
  - **Browse Modpacks** has the same switch, and installs CurseForge modpacks as new instances
  - **CurseForge modpack zips** install too: drop one on the window, or **Import from → Modpack file**
  - **Update Modpack…** works for CurseForge modpacks, with each version's changelog from CurseForge
- **Jars from CurseForge are recognized**: ones Modrinth doesn't know are looked up on CurseForge by their
  fingerprint. The **Source** column says **CurseForge**, and **Check for Updates**, **Update**, **Change Version…**,
  **View on CurseForge ↗**, **Carry Over** and its waitlist all work for them
- **Download from CurseForge** window: some CurseForge authors only allow downloads from their website, so Craftd
  never downloads those files itself. It opens each file's page (**Open Page**, or **Open All Pages**); you download it
  there, and Craftd picks it up from your Downloads folder by itself, checking its SHA-1 (or drop the file on the
  window, or **Add File…**). It works for new mods, updates and modpacks
- **Export List** links CurseForge mods to their CurseForge page
- Downloads from CurseForge's file servers (`*.forgecdn.net`) send the API key, which CurseForge requires since July
  2026. The key goes only to CurseForge's own servers, also when a download is redirected

### Faster
- **Rescanning mods is about 50× faster.** Craftd remembers each jar's SHA-1 (and its name, version and CurseForge
  fingerprint) by its size and modified time, so only new or changed jars are read again. This runs on every instance
  switch, install and on/off toggle: 240 mods went from 711 ms to 13 ms. Resource packs and shaders too
- **Launching checks Minecraft's files without re-hashing them.** The client jar and every library (about 110 MB, more
  with Forge) were hashed on every launch; now only files that changed are (180 ms → 1 ms here, more on slower disks)
- **CurseForge fingerprints are about 60× faster** with the `murmurhash2` package (now in `requirements.txt`). A first
  scan with 40 CurseForge mods went from 7.4 s to 0.9 s. Without the package Craftd still works, just slower
- **Check for Updates asks CurseForge about all its mods at once** (2 requests instead of one per mod: 40 mods went
  from 3.2 s to 0.24 s). Carry Over and its waitlist use the same lookup
- **Switching instances is about 5× faster** (106 ms → 19 ms): instance files are read again only when they change,
  other launchers' folders at most every 3 seconds, icons are made once, and the Carry Over tab fills in only when
  you open it (it used to scan the other instance's worlds and check the waitlist online on every click)
- A file changed in the last 2 seconds is always read again, so a cache can never miss a quick edit

### Fixed
- An error box ("'list' object has no attribute 'get'") after opening or closing some big modpacks, like All the
  Mods 10: one of its mods lists its dependencies as `[[dependencies]]` instead of `[[dependencies.<mod id>]]`, and
  the mod check didn't expect that. Both forms work now, and a jar Craftd can't read is skipped (and logged) instead of
  stopping the check for every other mod

### Changed
- The `curseforge.key` file and the key baked into a build (`craftd/_baked.py`) are in `.gitignore`. `build_exe.bat`
  bakes the key into `Craftd.exe` for one build and deletes the file again right after
- Export List's "Modrinth links" checkbox is now just "Links"

## [1.6.4] - 2026-12-21 · Modpack updates, export the mod list, drag and drop, desktop shortcuts

### Added
- **Update Modpack…** (right-click a modpack instance): pick a newer version of the Modrinth modpack it came from,
  read the changelog of every version in between, and see what the update will do before you press **Update**
  - New builds of its mods are downloaded, mods the pack dropped are removed, and its new settings are copied in.
    If the pack moves to a new Minecraft or loader version, the instance moves with it (worlds backed up first)
  - What's yours stays yours: mods you added, files you changed (your keybinds, mod settings), mods you deleted
    (they stay gone) and mods you turned off (the new build goes in turned off)
  - Everything it replaces or removes is copied to the instance's `craftd-update-backup` folder first
  - Works for modpacks installed from now on, and for older ones Craftd still has the download of (Browse
    Modpacks keeps them). The instance's subtitle shows the pack and its version
- **Export List…** in the Mods tab: the mod list as Markdown (with Modrinth links, good for Discord), plain text,
  HTML or CSV, with or without versions, file names and turned-off mods. Copy it or save it
- **Drop files onto Craftd's window** (a dashed panel says what dropping will do):
  - a modpack (.mrpack) → installs it as a new instance
  - an instance exported from Prism or MultiMC (.zip) → a new Craftd instance with its mods, worlds and settings
  - mods (.jar), resource packs and shaders (.zip) → added to the selected instance
  - worlds (a .zip or a world folder) → added to the selected instance's worlds (never overwriting one)
  - CurseForge modpacks and data packs get a note on what to do instead
- **Create Desktop Shortcut** (right-click an instance): double-click it to launch that instance straight away,
  with its icon. If Craftd is already open, that window launches it

### Changed
- Starting Craftd while it's already open brings the open window to the front instead of opening a second one
- Settings no longer cut text off on the right: long checkbox text wraps to the window, and pages never scroll
  sideways (Settings → General was the worst). Instance Settings and Share Instance wrap the same way

## [1.6.3] - 2026-12-16 · Game log, instance settings, Launch As, Play a world

### Added
- **Logs tab** (it replaces the Crash Help tab: a **Game Log | Crash Help** switch at the top, so there are still
  seven tabs, and the ● for a new crash is still on the tab)
  - **Game Log** shows everything Minecraft prints, live while it runs. Warnings are amber, errors and their stack
    traces red
  - **Search the log…** highlights every match; Enter / Shift+Enter (or Next / Previous) jump between them
  - **Only Problems** shows just the warnings and errors. **Follow** keeps the newest line in view. Long lines wrap
    to the window, with a thin bar beside the rows of one wrapped line
  - Minecraft prints its console output as log4j XML (like it does for the official launcher); Craftd turns it back
    into readable lines, the same as `latest.log`. The Crashed window's last lines are readable too
  - **Copy All** (or just the selection), **Open File**, **Show in Folder**
  - The list at the top picks the log: Craftd's last launch, or Minecraft's own `latest.log` and older logs in the
    instance's `logs` folder (handy for instances you play in Prism too)
  - **It opens by itself when a game starts**, so you can watch Minecraft load (like Prism's console). Turn that
    off in Settings → General → Launching
  - After a crash, **Open Game Log** goes to this tab instead of opening the file
- **Instance Settings** (⚙ next to Launch, or right-click → **Instance Settings…**): this instance's own
  - **Java** and Java arguments, **memory**, **game window size** (with 720p/1080p/1440p presets), each with "Use
    Craftd's settings" like Prism's overrides
  - **Commands** to run before launch (Minecraft waits, and doesn't start if it fails) and after it closes. They use
    Prism's names ($INST_NAME, $INST_DIR, $INST_MC_DIR, $INST_JAVA…), plus $INST_MC_VERSION and $INST_EXIT_CODE;
    what they print goes in the game log
  - **Account:** which account this instance plays as
  - **When it starts, open:** the title screen, a world, or a server
  - Linked Prism/MultiMC instances start with the overrides Prism has for them (memory, Java, window, commands,
    join a server). Craftd never changes Prism's files
  - **Reset All** goes back to Craftd's settings. Copy Instance keeps the instance's settings
- **Launch As:** right-click an instance → Launch As → another account, just this once (when you have more than
  one account). The account you normally use stays active
- **▶ Play** a world and **▶ Join** a server, from the Worlds tab (or right-click them): Minecraft starts and goes
  straight in. Opening a world needs Minecraft 1.20 or newer (Quick Play); servers work in every version

### Changed
- The Classic layout's side panel has **Instance Settings…** and **Game Log** buttons
- Signing an account out puts the instances that used it back on the active account

## [1.6.2] - 2026-12-15 · Worlds, servers, screenshots and notes

### Added
- **Worlds tab** with every world in the instance: name, game mode (and cheats), the version it was last played
  in, when you last played it, its size and its icon. Hover a world for its folder and seed
  - **Back Up** zips a world into the instance's `backups` folder, the same place and naming Minecraft uses
  - **Backups…** lists them, and **Restore** adds a backup back as a new world ("… (restored)"). Nothing is ever
    overwritten
  - **Copy…**, **Rename…** (changes the name Minecraft shows and keeps the folder), **Delete…** (to the Recycle
    Bin; its backups stay) and **Show in Folder**. Right-click a world for the same
- **Automatic backups before a version change.** Changing an instance's Minecraft version in Edit Instance backs
  up its worlds first, marked "before 26.x". The newest 3 automatic backups per world are kept; your own are
  never removed. Edit Instance also warns when you pick an older version than the worlds were played in. Turn it
  off in Settings → General → Worlds
- **Servers** (under the worlds): the instance's multiplayer list, same as in-game. **+ Add Server…**,
  **Edit…**, **Remove**, **Move Up** / **Move Down**, and the server resource packs setting (Prompt, Enabled,
  Disabled). Server icons show once Minecraft has pinged them
- **Screenshots tab:** thumbnails, newest first. **Open**, **Copy Image** (paste it straight into Discord),
  **Show in Folder** and **Delete…** (several at once, to the Recycle Bin)
- **Notes tab:** a notepad per instance for coordinates, seeds, to-dos. It saves by itself. Prism's own notes
  for linked instances show up here too

### Changed
- Worlds and servers can't be renamed, deleted or edited while that instance's game is running (Minecraft would
  overwrite the change); backing up and copying still work
- The tabs are a little tighter so all seven fit

## [1.6.1] - 2026-12-15 · Playtime, Play Last, pins and shortcuts

### Added
- **Playtime, like Prism's.** Craftd counts how long each game runs and when you last played
  - **Status bar** (right side): the selected instance ("played 12h 40m · last played today") and
    **Total playtime** across all your instances. It counts up while a game runs
  - Also in the instance's header line, Classic's side panel, a third line on Rail's cards
    ("12h 40m · today"), and every tile's tooltip
  - Instances linked from Prism or MultiMC include the time those launchers recorded, plus what you've played
    through Craftd (Craftd only reads their files)
  - If Craftd is closed while a game runs, the time up to then still counts
- **Sort: Last played** (and Name, Newest, Minecraft version) in the Classic and Rail layouts
- **Play Last:** a ▶ button with the instance you played last (Craftd's sidebar, next to Classic's search,
  Rail's top bar), or **Ctrl+L**
- **Pin to Top** in an instance's right-click menu: pinned instances come first in every layout and sort, with a
  little pin on their tile or card
- **Keyboard shortcuts**
  | Keys | Does |
  |---|---|
  | Ctrl+N | New Instance |
  | Ctrl+F | Search (Classic and Rail) |
  | Ctrl+L | Play the instance you played last |
  | Ctrl+, | Settings |
  | Enter | Launch the selected instance (or open the selected folder) |
  | F2 | Rename it |
  | Delete | Delete or unlink it |
  | Esc | Back: out of a search, a folder, or (Rail) an instance's page |

  Enter, F2 and Delete only work while the instances have the focus, so they never fire while you type

### Changed
- The status bar is one color all the way across (the playtime and the resize corner no longer sit on a lighter
  box)

## [1.6.0] - 2026-12-14 · Layouts

### Added
- **Settings → Layout: arrange Craftd the way you're used to.** Three layouts, each shown as a small picture.
  Everything works the same in each; only where things are changes
  - **Craftd:** the sidebar with your instances and the selected one's details beside it (as before)
  - **Classic**, like MultiMC and Prism: a toolbar (New Instance, Browse Modpacks, Import from, Folders, Skins,
    your account, Settings), a big grid of instances with search, and a side panel for the selected instance
    (Launch, Edit Instance…, Carry Over…, Crash Help, Open Folder, Share, Copy, Delete). **Edit Instance…** opens
    the instance's tabs in their own window, with **Version && Loader…** at the top
  - **Rail**, like the Modrinth App: an icon rail (Instances, Browse Modpacks, Skins, New Instance, Import from,
    Settings, your account) with Mahir's icons, a top bar showing where you are and whether a game is running,
    and pages:
    - **Instances** as cards with a ▶ button (⏹ while it's running), **All / Craftd / Linked** filters, search
      and **Sort** (name, newest, Minecraft version). Folders are cards too
    - **An instance's own page:** click its card. The same tabs, with ▶ Launch, Open Folder and **More** (the
      right-click menu). Click **Instances** in the top bar to go back
    - **Browse Modpacks** and **Skins** as pages instead of windows
- **Fine-tune** on the same page:
  - **Side:** each layout remembers its own: the sidebar (left), Classic's side panel (right) and the rail (left)
  - **Instance tiles:** Small, Medium or Large (tiles and cards). Medium is the size from before
  - **Status bar** on or off
  - **Names under the rail icons** (Rail)
- In Netherite, the rail icons' black lines are the theme's gray, like the Mods list's trash can

### Changed
- The sidebar's side moved from Appearance to Layout

### Fixed
- Saving Settings no longer resets the skin editor's Swap Views choice
- Settings → Layout: the layout pictures shrink to fit, so all three choices show at the size Settings opens
  (the Rail card was cut off)

## [1.5.2] - 2026-12-14 · The model as a wireframe, like Skindex

### Changed
- **In the skin editor, the model is see-through with a wireframe** instead of a checkerboard, the way Skindex
  (minecraftskins.com) draws it: unpainted pixels show nothing, and every face has a line between its pixels,
  including the faces turned away from you, so you see through to the back of the body. Lines on the far side
  are fainter. Painted pixels sit on top
  - Painting the **Outer layer** shows its wireframe around the body's; painting the **Body**, the outer
    layer's is faint
  - **Grid** off leaves just the edges of each face
  - You still paint only the side facing you; the far side can't be clicked through the wireframe
- The Skins page's model is unchanged

## [1.5.1] - 2026-12-14 · Paint on the 3D model

### Added
- **Paint straight on the model** in the skin editor. Every tool works there the same as on the flat skin:
  Pencil, Eraser, Fill, Pick, Shade and Mirror, with Undo
  - **Left-click** paints the pixel you click. A fast drag still fills every pixel on the way
  - **Right-drag** turns the model; a right-click without dragging picks the color (or lightens with Shade)
  - **Scroll** zooms in towards the mouse, **middle-drag** moves the model, **Reset View** puts it back
  - Painting the **Body**, the outer layer turns see-through on the model and clicks go through it, so you can
    reach the head under a hat. Choosing **Outer layer** shows the outer layer if it was hidden
- **The pixel under the mouse is outlined on both views** (and its mirror twin, with Mirror on), so you can see
  where a pixel of the flat skin lands on the model and the other way round
- **Swap Views** puts the model or the flat skin in the big middle area; Craftd remembers which
- **The model shows a checkerboard and a pixel grid** while you edit, like the flat skin, so a blank or
  half-painted skin still shows the whole body to paint on. **Grid** turns the lines off on both views. The
  Skins page's model stays plain
- Shade: **Shift** also lightens, on both views

### Changed
- Recent colors: old swatches disappear at once (one could flash over the Pencil button)
- The color window's up/down arrows are the switch's light green in both themes, so they stand out

## [1.5.0] - 2026-12-14 · Skins

### Added
- **Settings → Skins**, a page for your Minecraft skin and cape
  - **Your skin** turns in 3D (drag to spin it, double-click to face it front-on), with the cape you're wearing.
    The **Cape** list holds the capes your account owns; picking one (or **No cape**) changes it right away.
    Mojang doesn't let anyone upload capes, so only capes you already own are listed
  - **Library:** skins kept in Craftd's data folder (`skins/`), shown as small 3D figures. **Use** makes the
    selected one your skin, with its **arm width** (Classic 4 px or Slim 3 px). "✓ In use" marks the one you wear.
    **More** (or right-click) has Rename, Duplicate, Export PNG… and Delete
  - **Add:** From a File… (64×64 PNGs, and the old 64×32 ones, which Craftd upgrades the way Minecraft does),
    From a Player… (copies anyone's skin by their name, from Mojang), or From the Minecraft Launcher (the skins
    saved in its Skins tab). **Save to Library** keeps the skin you're wearing now
  - It works without signing in, except Use and the cape. Everything goes through Mojang's own skin service
- **Skin editor** (**New Skin…**, **Edit…**, or double-click a skin)
  - Start from blank, Steve or Alex (read from Minecraft's own files in a version you've downloaded, so Craftd
    doesn't ship Mojang's art), or the skin you wear now
  - The skin's flat layout, zoomed, with every part outlined. Hovering names the spot ("Head · front (body)") and
    highlights its mirror twin. Paint the **Body** or the **Outer layer** (hat, jacket, sleeves, pants); the
    other one is dimmed. The body is always solid; the outer layer can be see-through
  - Tools: Pencil (B), Eraser (E), Fill (G, stays inside one face), Pick (I, or right-click), Shade (S: left
    darkens, right lightens). **Mirror** (M) paints the left and right side together. Grid on/off, Undo/Redo
    (Ctrl+Z / Ctrl+Y)
  - Colors: the color button (with see-through for the outer layer), a hex box, a palette and recent colors
  - A live 3D preview beside it, with the outer layer and each body part switchable on and off
  - **Save to Library**, **Save && Use** and **Export PNG…**. Closing with unsaved changes asks first
- Toggle buttons (like the editor's tools) show clearly when they're on, in both themes

### Fixed
- The cape hung forward through the body, so from behind only its edges showed. It now hangs from the shoulders
  behind you, swung back a little, with its picture the right way round
- Dragging the 3D model now turns it the way you drag (it turned the opposite way), on the Skins page and in the
  editor
- No more underlined letters in Qt's own windows, like the color picker ("Hue", "Red"…). They mark Alt keyboard
  shortcuts, which still work; Craftd's style just doesn't underline them all the time any more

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
- **Installing a modpack opens its own window** with the pack's logo, a bar that fills as its mods download
  ("50 of 164 files"), the file it's on, and Cancel. Cancel stops it and removes what was installed so far. It
  ends with "Installed …" and Done. Before, the only sign was small text under the Install button
- Progress bars use the same lighter green as the on/off switch, so their text is readable in Iron too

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
