# MVP05-Plus

MVP Baseball 2005 on Windows, and on SteamOS (Linux) through Proton, built on [Mad Dog's](#credits) PC port of the Original Xbox game. spy_jam's MVP05-Plus keeps Xbox controller support and adds GameCube and PlayStation controller support with full control layouts and button labels. Includes a launcher for easy installation, a save editor, save imports/exports, season schedules and a schedule creator, a console patcher, save backups and updates, plus mods, custom soundtracks, game adjustments, League News, and [Ari Karate's](#credits) graphics upgrades.

> **Downloading to play?** Get the zip from [Releases](https://github.com/spy-jam/mvp05-plus/releases). GitHub's green *Code → Download ZIP* button gives you the source code, which has no Launcher and needs Visual Studio to build.

> **You need your own copy of the Xbox game.** No game files or game art are included. The Launcher builds what's needed from your own discs.

## Features

* **GameCube controllers** through a Wii U / Switch adapter: all 4 ports and rumble, with the GameCube release's full control layout, stick deadzones, C-stick and analog trigger handling.
* **PlayStation controllers** with the PS2 release's full control layout and stick handling, analog button pressure and rumble.
* **Button art to match your controller**: GameCube or PS2 buttons in menus and in-game, made from your own discs (optional).
* **Dynasty/Roster/Owner Save Editor**: trades with the CPU's own answer and a Trade Finder, free agents, call-ups and send-downs, lineups and the pitching staff, created players, contracts and happiness, ratings, pitches, positions, player info and looks, injuries, retired players brought back, payroll budgets, an owner's books and the team you control. Works on dynasties, owner modes and roster saves, and backs up the save first.
* **Import and export saves**: rosters, dynasties and owner modes to and from the PS2, GameCube, PC and Xbox versions of MVP 2005, straight from and onto PCSX2 and Dolphin memory cards too.
* **Custom season schedules**: the real 2005 season, or its 162 games shuffled each time you play. Create your own at any length, or import one. A 64-game season made for MVP05-Plus balances division, league and interleague games, and basic 60, 30 and 15-game schedules are included. Shorter seasons end on their own and go on to the playoffs.
* **MVP05-Plus Launcher**: install from your discs, launch the game, import and restore saves, pick the season schedule, run the tools, adjust display settings, and update MVP05-Plus.
* **League News**: your dynasty as a 2000s-style baseball website, with full stories, box scores, standings, leaders, pennant and award races, the All-Star vote, a Trade Machine, dynasty history, and team and player pages.
* **Custom soundtracks**: import your own music files, or the soundtrack from any MVP game and any PS2 MLB The Show game (PS3 Show games are experimental).
* **Save library**: keep more than the game's 4 saves of each type, and choose which are active with a checkbox.
* **Mods**: add mods from a folder, files or a zip, and turn each on or off with a checkbox.
* **Dynasty and Gameplay Adjustments**: optional changes to how a dynasty and the games play, on sliding bars: pitchers' rest, injuries, player development and aging, energy, contract prices, CPU budgets, contact and power, repeated pitches, blown calls and more. Everything starts at MVP 05 Default except short-season awards, which count at a 162-game pace.
* **Fixes**: a shader cache to prevent mid-game stutter, SteamOS support through Proton, and a fix for a crash during stolen bases, found while testing the original recomp.
* **Save backups**: a full save backup menu in the Launcher. Your saves are backed up automatically when the game starts, keeping the latest 30 backups by default, and you can view and restore them in the Launcher.
* **Console Patcher**: your season schedule, adjustments and mods in your own GameCube, Xbox or PS2 copy of the game, saved as a new image beside it, with an optional patch file to share.
* **Graphics upgrades by Ari Karate (kccitystar)**, all off by default:
  * **Anti-aliasing**: smooths the field and players while the scoreboard and other lettering stay sharp.
  * **AMD FSR 1**: draws the game smaller and sharpens it up to your screen's size, for slower PCs and the Steam Deck.
  * **Ultrawide**: more of the field at the sides, on 21:9 screens and wider.
  * **Faster rendering**: the menus' and stadium's graphics are made ready at startup, for fewer hitches.
* **More graphics and sound options**: the GameCube and PS2 versions' stadium lighting and closer camera view, the GameCube's black bars and louder sound, rain at every outdoor park, day games in daylight, more detail on umpires and distant fielders, low res pixels, and improved stereo or 5.1 surround (test).
* **Tools**: the Save Editor, Dynasty and Gameplay Adjustments and a Console Patcher, in the Launcher's Tools tab. The Save Editor's budget, Team Changer, Playoffs Editor and Standings Projector are in the game too (F10, or hold Back + Start / Z + Start).

## Compatible controllers

* **GameCube controllers** (official adapter, or a third-party adapter in Wii U mode) — GameCube button art and controls
* **Nintendo Switch 2's GameCube controller** (test) — the same, where SDL supports it; not tried on a real one yet
* **DualSense, DualShock 4** — PS2 button art and controls
* **DualShock 3** — PS2 button art and controls, with pressure-sensitive buttons (on Windows, through [DsHidMini](https://github.com/nefarius/DsHidMini) in SDL mode)
* **Xbox 360, Xbox One and Xbox Series controllers** — Xbox button art and controls, as the original
* **Other controllers** (Switch Pro and most others SDL supports) — Xbox button art and controls

Button icons match the controller connected when the game starts. Without the art sets, PlayStation and GameCube controllers still use their own control layouts, with Xbox buttons shown.

## Coming from Beta 1 or Mad Dog's MVP05

Unzip MVP05-Plus into a new folder and open the Launcher. It asks to bring over your game, saves and settings, so you don't need your discs again. Said no? Press **Ctrl+Shift+B** in the Launcher to be asked again.

## Install

1. Download the newest `MVP05-Plus` zip from [Releases](../../releases) and unzip it anywhere. Everything stays in that folder: nothing goes into Program Files or the registry, and desktop shortcuts are only made if you ask.
2. Run `MVP05-Plus-Launcher.exe` and choose your discs:

   * **Xbox** (required): a Redump `.iso`, `.xiso`, or a folder of extracted files.
   * **GameCube** (optional, for GameCube art): `.iso`, `.gcm`, `.gcz` or `.ciso`, or `.rvz` with Dolphin (the Launcher finds it, or asks where it is).
   * **PS2** (optional, for PS2 art): `.iso`, or `.chd` with MAME's `chdman` (found or asked for the same way).
   * Already have a `gc_icons` or `ps2_icons` set? Choose its folder or `.zip` instead of the disc.

   Only the files the art needs are read from the GameCube and PS2 discs.

3. Press **Launch MVP 05**. From then on, the Launcher opens on what's installed, with Launch. To quit the game, press **Esc** (it asks first).

Windows may warn that the Launcher is from an unknown publisher: choose *More info → Run anyway*.

## Setting up controllers

* **GameCube adapter on Windows:** give it the WinUSB driver with [Zadig](https://zadig.akeo.ie/), as for Dolphin (select *WUP-028*, *WinUSB*, *Replace Driver*). Third-party adapters: set the switch to *Wii U*.
* **PlayStation and Xbox controllers:** connect by USB or Bluetooth as usual.

### SteamOS (Proton)

Add `MVP05.exe` to Steam as a non-Steam game, run with Proton.

For the GameCube adapter, turn off Steam's own GameCube adapter support, then set up the bridge once. In desktop mode, open a terminal in the game's folder and run:

```
chmod +x gcbridge && ./gcbridge --install
```

It then starts with the system and waits: it takes the adapter when the game starts and gives it back when the game closes, so Dolphin still works in between. `~/.local/share/gcbridge/gcbridge --uninstall` takes it out. After a new release, run the install line again.

Or, without installing anything, start it from the game's Steam launch options (with your folder's path):

```
sh -c 'B="/home/deck/Games/MVP05-Plus/gcbridge"; chmod +x "$B"; "$B" & exec "$@"' sh %command%
```

## Adding to Steam (optional)

The easy way: *Add* beside Steam in the Launcher's *Settings* (close Steam first). It adds the game with artwork made from your disc, and on SteamOS sets up Proton and the GameCube adapter's launch option.

By hand:

1. In Steam: *Games → Add a Non-Steam Game to My Library*, and choose `MVP05.exe`.
2. Playing with a PlayStation or Switch controller? In the game's *Properties → Controller*, choose *Disable Steam Input*. Otherwise Steam passes it to the game as an Xbox controller, with the Xbox layout and buttons.
3. On SteamOS, also follow the Proton steps above.

## MVP05-Plus Launcher

* **Install**, which becomes **Play** once the game's installed (coming from an older MVP05-Plus or Mad Dog's MVP05? The Launcher offers to bring its game, saves and settings over the first time it opens; **Ctrl+Shift+B** offers it again): your discs in, then what's installed (checked each start), **Launch MVP 05**, and which controllers Windows sees right now, including whether the GameCube adapter has the WinUSB driver it needs. At the bottom, the **Player of the Day**: an MLB player from the game's 2005 rosters, with his picture and 2004 season, the same for everyone each day.
* **Saves**: *Your saves*, with *Import a save…* for saves from the PS2 (`.max` too), GameCube, PC or another Xbox, and *Export…* to send one of yours there (built on a save of yours from that console: a .psu or PCSX2 card, a .gci or Dolphin card, or a PC .sav); a checkbox on each save to keep more than the game's 4 of a type and swap them in and out; and *Backups* by date. Restore single saves or a whole date; your saves become a backup first, so a restore can be undone.
* **League News**: the button at the bottom right of *Play*, or right-click a save in *Saves*.
* **Mods**: *Add a mod…*, then turn each on or off with its checkbox.
* **Music** (custom soundtracks): *Import…* your own music files (or drag them in), or *Import from a game…* for the soundtrack from any MVP game or PS2 MLB The Show game (PS3 Show games are experimental). Every song has its own Jukebox row, up to 100. Turn any on or off here or there.
* **Schedule**: the season schedule new seasons play; *Create a schedule…* (any even number of games from 12 to 162, interleague as in 2005, matchups you choose, a new matchup each year or none, natural rivals, the All-Star Game's host, a different season each dynasty year, previewed team by team before you save it); and *Import a schedule…*.
* **Tools**: Dynasty Adjustments (pitchers' rest, energy, injuries, trainers, playing time, team chemistry, short-season awards, development, aging, retirement, rookies, contract prices, re-signing, CPU budgets, simulated games); Gameplay Adjustments (contact, power, hot and cold zones, CPU pitchers' pace, repeated pitches, tired pitchers' injuries, blown calls, arguments); the Console Patcher (a schedule, your adjustments and mods into your own GameCube, Xbox or PS2 copy); the Dynasty/Roster/Owner Save Editor, for the players of a saved dynasty or roster save (ratings, pitching, positions, player info and names, details and looks, lineups and the pitching staff, contracts and status, trades, free agents signed, call-ups, ratings to and from a spreadsheet; in a dynasty also injuries and retired players brought back), its payroll budget (and an owner mode's bank balance) and the team you control (tywiggins' Team Changer), and its Playoffs Editor and Standings Projector. The budget, Team Changer, Playoffs Editor and Standings Projector work in the running game too (F10).
* **Settings**: display mode, aspect ratio (16:9, ultrawide from 21:9 to 16:3, or 4:3 with black bars at the sides), resolution (default: fullscreen at your desktop's resolution), frame rate cap, VSync, low latency, Xbox video mode, render scale, texture filtering, anti-aliasing, AMD FSR 1; *Graphics* (stadium lighting, rain and more) and *Audio* (stereo or surround, the GameCube version's loudness and stereo); desktop shortcuts for the game ("MVP 05 Plus") and the Launcher, if you want them; adding the game to Steam; and *Updates*: check for a new release, install it, or go back to the version before.

For the least delay between a button and the screen, as on a console: turn on *Low latency* in Settings (turn it back off if the game stutters), and use your monitor's G-Sync / FreeSync or your TV's game mode if it has one.

Everything is also in `mvp05-settings.toml`. Plus adds `gamecube_layout`, `gamecube_icons`, `playstation_layout`, `playstation_icons` (all on) and `save_backups` (30).

## Reporting a problem

Send `mvp05.log` (the game's) and, for a Launcher problem such as a save import or export, `MVP05-Plus-Launcher.log`. Both are beside `MVP05.exe`.

## Building from source

Windows x64 with Visual Studio's C++ tools and Windows SDK, LLVM Clang, CMake 3.25+ and Ninja. Put your Xbox files in `assets/` and run `Build-Source.cmd` from an *x64 Native Tools Command Prompt*. Details: [`docs/MVP05-HANDOFF.md`](docs/MVP05-HANDOFF.md); making a release: [`docs/RELEASING.md`](docs/RELEASING.md).

Button art by hand (Python 3 with `pip install pillow numpy`):

```
python tools/gc_layout/make_icons.py assets/data <GameCube disc's data folder> gc_icons
python tools/ps2_layout/make_ps2_icons.py assets/data <PS2 disc's DATA folder> ps2_icons
```

## Credits

* [**Mad Dog**](https://github.com/maddog847): the MVP Baseball 2005 PC port this is built on, and the MVP Roster Toolkit, whose roster conversion the save import uses.
* [**TGP482**](https://github.com/TGP482): [XboxXBERecomp](https://github.com/TGP482/XboxXBERecomp), the static recompiler for original Xbox games that the port is made with.
* **tywiggins**: the MVP 2005 Team Changer and Playoffs Creator (2006, for the PC game), ported here.
* **Ari Karate (kccitystar)**: the graphics upgrades in Beta 4.2. He designed and wrote the anti-aliasing, AMD FSR 1, ultrawide and Faster rendering, and explains how they work in [`docs/GRAPHICS.md`](docs/GRAPHICS.md) and [`docs/RENDERING.md`](docs/RENDERING.md).
* **AI_Farmer**: notes on the PS2's `.max` saves and on season mods' rosters, which the save import uses.
* **MVP05-Plus**: spy_jam, including the GameCube save conversion.
* Third-party libraries: see `THIRD_PARTY.txt`.

## Special Thanks

* Special thanks to Mad Dog and Ari Karate (kccitystar) for their help in the MVP community and consultation on this project.
* Also RIP to MVPmods.com and a shout out to all the community members that had done valuable work on there over the years.

## Legal

MIT licensed (`SDK-LICENSE.txt`); MVP05-Plus's additions are Copyright 2026 spy_jam under the same license. MVP Baseball 2005 and its art belong to EA; none of it is included. The game's icon is made from your own Xbox disc by the Launcher. Not affiliated with or endorsed by EA, Nintendo, Sony or Microsoft. Microsoft's runtime DLLs and shader compiler are Microsoft's redistributable components, under their own terms. The Launcher's holiday emoji are from Google's Noto Color Emoji (SIL Open Font License 1.1). This is an llm assisted recompilation project.
