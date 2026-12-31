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
  has to change too, 62 to 61 (05 has no 62): then they play. Solved (held for a later version). 06's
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
