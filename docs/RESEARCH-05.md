# Notes from 2026-12-29

## Batting stances and windups (data/anims/anims.big)
- A stance is a bank SIGB0000-SIGB0065 (.ord + .orl one EAGL object, .axt its list), a windup SIGP0000-SIGP0058. The
  names inside are the players they were made from (b_sheffieldwiggle, p_schillingpitch; .axt lists them).
- A stance: wiggle, tostance, topreswing, stepback, stepfwd, practice, some a home run trot. A windup: pitch, stretch.
- The save's fields are 7 bits each, 128 values: 62 stances and 69 windups free (not tried).
- Edit Player's lists: windups 0x5C7868 (59), stances 0x5C7760 (66), each a list position's bank.
- The game finds a clip by its name, hashed: another windup in a slot has to carry that slot's names, in the same order,
  and SIGPnnnn in the object. Tested in Untimed Pitching (its pitcher uses 32, Schilling's): cooperstown02 and
  hernandez play in slot 32.
- 06's are the same object with 0x1558 for 0x0443 after each part's type; same bones. The last joint
  has to change too, 62 to 61 (05 has no 62): then they play. Solved: tools/installer/windups06.py, src/game/deliveries.cpp. 06's
  stances have other parts (walkin, stepouttowiggle, cockwiggle, kcocot, tocock, topreswing, wiggle).
- 06's 36 stances (SIGB0000-0035: generic, back, upright, wide, each normal/open/closed 01-03) are all new to 05: banks 66
  to 101. walkin goes in as practice, stepouttowiggle as tostance, wiggle also as stepback and stepfwd (06 has none).
- In datafile.txt a stance is a record in batting.Practice, ToStance, BatterWiggle, Preswing, AdjustStanceBack and
  AdjustStanceFwd: the group's clip list is field 5, each one's _Signature list gives the clip its number.
- The stance is player attribute 0x21, read for a game by 0x1A16A0; the database's getter 0x1AC890, setter 0x1AC970 (Edit
  Player at 0x5287B0). A pitcher's (delivery 0x1A): getter 0x1ACAB0, setter 0x1ACB10.
- Settled: the game stopped once (0x1192D0) in a test that changed every player's stance from 66 to 67 with a batter up,
  whose bank wasn't loaded. The game doesn't do that. With every player given one of 66 to 101 in the database, a CPU
  against CPU game went its 11 innings (30 Dec 2026).

## Rookies' deliveries and stances (rookie_06)
- The rookie maker (0x472510) gives everyone stance 0-3 at random (0x4732DD) and pitchers delivery 0-3 (0x473BB2): one
  kind 0 20%, 2 10%, 3 5%, the rest 1; the other 0 5%, 2 30%, 3 5%, the rest 1. No side-armers, submariners or a knuckleballer's.
- rookie_06 (hooks.cpp, Rookies06) after it, winters only, before the draft class. Tested on a KCR save, 2007 playoffs to
  spring 2008, at 50: 370 rookies, 157 stances, 30 of 62 pitchers' deliveries, the same in the save; nobody else changed.
  (By chance no knuckleballer came up.) A test build has to be given season_games: at 162 on a 64-game season, a
  one-game playoff is announced over and over.

## Draft class from 06
- 0x4842F0 makes the class in the Retirements step (call at 0x49CA06, maker 0x472510); nothing saves before the draft, so
  it has to be done in the running game, after 0x49CA06. The records in memory are the save's. Tested: 379 of an 06
  save's juniors and seniors on the Draft Player screen, one drafted.
- A typical 06 upperclassman has 68 contact, 05's rookies 29-36: contact, power, speed and pitching have to be fitted.
  Name, number, hands, height, weight, stamina and fastball carry (tested). No DH as a main position in 05.

# MVP 05 Xbox default.xbe: map

Built from 26,943 function starts, their strings, calls and link order. "Placed" means placed in a system by address, not understood one by one.

| from | to | functions | in our notes | system | how sure |
|---|---|---|---|---|---|
| 0x11000 | 0x22fff | 278 | 17 | Game: batter AI (batterai.cpp, batteraicpu.cpp: the CPU's swing decision, timing and aim) | sure |
| 0x23000 | 0x7542f | 812 | 6 | Game: fielders and live play (fielderai, liveplay*) | sure |
| 0x75430 | 0x7f53f | 170 | 7 | Game: pitcher AI (pitcherai, pitcheraicpu) | sure |
| 0x7f540 | 0x94bff | 446 | 26 | Game: player object, ratings in play, injuries (player*.cpp) | sure |
| 0x94c00 | 0xa2fff | 219 | 0 | Game: baserunners (runner*.cpp) | sure |
| 0xa3000 | 0xa5fff | 49 | 0 | Game: tunable registration for fielding, contact, difficulty | likely |
| 0xa6000 | 0xe07ff | 940 | 32 | Game: manager, team strategy, substitutions, bullpen, bench, umpires, stadium, ball and bat physics, scenes | sure |
| 0xe0800 | 0x10ffff | 860 | 4 | Animation: tunables, choosers, goals | sure |
| 0x110000 | 0x1181ff | 135 | 0 | Online lobby glue (Apt, EASO) | sure |
| 0x118200 | 0x133fff | 360 | 9 | Assets: fonts, skeletons, uniforms, heads, asset manager | sure |
| 0x134000 | 0x179fff | 1772 | 0 | Audio: effects, crowd, PA, play by play, event trackers | sure |
| 0x17a000 | 0x18afff | 204 | 4 | Cameras, scouting/mini-game set-up | likely |
| 0x18b000 | 0x196fff | 237 | 3 | Online play, desync checks, controllers | sure |
| 0x197000 | 0x1cffff | 1319 | 116 | Database, saved tables, settings, box scores, pitch log | sure |
| 0x1d0000 | 0x1f7fff | 1249 | 33 | Front end framework and shared game rules (flow, meters, momentum, owner tunables) | sure |
| 0x1f8000 | 0x24bfff | 1264 | 16 | In-game screens and overlays | sure |
| 0x24c000 | 0x25afff | 327 | 1 | Geometry library (collisions) | sure |
| 0x25b000 | 0x26bfff | 230 | 0 | Batting/pitching cursors and meters, debug menus | sure |
| 0x26c000 | 0x26ffff | 47 | 3 | Main loop, game creation, crash handler, debug text | sure |
| 0x270000 | 0x28bfff | 578 | 11 | Stadium, lighting, crowd, weather and model rendering | sure |
| 0x28c000 | 0x2a3fff | 554 | 10 | Cutscene scripts and demo loop | sure |
| 0x2a4000 | 0x2c6fff | 607 | 12 | Debug menu library, scenario launcher | sure |
| 0x2c7000 | 0x2cffff | 247 | 1 | Data file reader (tunables), animation library | sure |
| 0x2d0000 | 0x2e3fff | 573 | 6 | Library: Xbox start-up, EA files, archives, textures | sure |
| 0x2e4000 | 0x2f3fff | 326 | 6 | Library: maths, codecs | guess |
| 0x2f4000 | 0x32ffff | 1419 | 8 | Library: EAGL graphics and animation, speech | sure |
| 0x330000 | 0x33afff | 171 | 2 | Camera path tool (Mudlark), saving | likely |
| 0x33b000 | 0x347fff | 264 | 0 | Library: online connection | likely |
| 0x348000 | 0x373fff | 640 | 0 | Library: sound or movie code, no strings | guess |
| 0x374000 | 0x3bffff | 1028 | 0 | Library: Apt (Flash) menus | sure |
| 0x3c0000 | 0x3e7fff | 551 | 2 | EA Sports Online screens' code | sure |
| 0x3e8000 | 0x3f2fff | 324 | 5 | C runtime | sure |
| 0x3f3000 | 0x40bfff | 557 | 1 | Library: movie player, web, messenger | sure |
| 0x40c000 | 0x4436bf | 2262 | 5 | Compiler clean-up stubs and static set-up | sure |
| 0x4436c0 | 0x49cf3f | 1413 | 137 | Dynasty: progression, rookies, retirement, budgets, trades, awards, happiness (db_sec) | sure |
| 0x49cf40 | 0x533f3f | 2476 | 33 | Front-end screens (fe_sec) | sure |
| 0x533f40 | 0x58db1f | 1792 | 0 | Library: Direct3D, DirectSound, Xbox Live, network | sure |

Total 26943: 26700 in the table, 9185 of them libraries and stubs, 966 a guess. 516 functions were in our notes or code before.

## Game types (game object +0x6F0)
0 any real game, 1 Create a Player, 2 Home Run Showdown, 3 Pitcher Showdown (from the code that tests it; no creation case left), 4 Batter/Pitcher Duel, 5 batting practice, 7 batting mini game, 8 pitching mini game, 9 fielding mini game, 10 pitching practice, 11 scouting report, 12 stadium preview. Made at 0x26ECC0 from setup +0x78; mode to setup type table 0x635818. FORMAT_NOTES is wrong that a dynasty game is type 12 and that type 1 is Exhibition.

## Cut modes
feflow.txt (datafile.big) holds the front end's 288 screens and 801 transitions, igflow.txt the in-game 83 and 354. GameModes transitions 07 (PSHOW) and 08 (BPD) are intact; the Game Modes menu shows no row for them. Reached here by swapping their control names with SCENARIO and MANAGER.

## CPU batter
Entry 0x22720; swing or not 0x21C70; 0x1D570 for one group of pitches (0x768D0 true, probably fastballs, not checked), 0x21BA0 for the rest; timing and aim 0x1E070, 0x1DE00. Repeat pitches 0x1BAF50 (flag +0x1950), read at 0x18370, 0x1E070, 0x1EA70.

## 05 against 06
sem.py, sem2.txt: matched functions whose constants or tests differ.
Paired 8,960 functions by shape; 0x78910 distance squared 144 (05), 1296 (06); 0x1DE00 CPU timing bands .3/.6/.8 (05), .35/.7/.95 (06); 0xE7D40 .1, .2.

## Batter Pitcher Duel and Pitcher Showdown (tried, taken out)
Both were made to play whole on 29 Dec 2026 (commits 870c9e9 to 93b9866, src/game/cut_modes.cpp) and dropped: Game Modes
has room for eight rows, and ten ran out of its box with the highlight off the rows.
Game type 4. Its screens (INGAMEBPD), scoreboard, options page and transition (event BPD) are on the disc; the game's making
(0x26ECC0) has no case for it, nothing keeps the score, and its ball has no flight table (0xD3060's second argument), so the
first ball hit stopped the game. A screen's layout is text and goes through 0x1F0FF0.
Pitcher Showdown (type 3, event PSHOW, screen INGAMEPRS): two games of that type, made by Home Run Showdown's case
(setup type 1, two halves and a copied setup) under the plain scoreboard code (0x2026B0). They play whole; only the
score, the names and the end were missing. Its option, 3, 6 or 9 strikeouts, is the setup's +0x160 (0 to 2).

## Limits
datafile.txt's table: 22,000 records (0x66F4A8, set at 0x26E5E0), the game's own 21,548; raised at 0x2C89C0.
