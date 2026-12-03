# MVP05-Plus 3.0: plan

3.0 is **owner mode save imports**, once everything in Beta 2.5 tests out (the mod manager went into Beta 2.5). Everything else that was planned for Beta 3
has moved to *Future* below. Beta 2 was released on 2026-11-13.

## Owner mode imports (3.0): built 2026-11-17, being tested
Import and export owner mode saves for the PS2, GameCube, PC and Xbox, as dynasties are (`tools/saves/owner05.py`;
the format in tools/saves/mvp05/FORMAT_NOTES.md 3.8, from spy_jam's matched Yankees owner mode saves). The bank balance
(section 4 + 0x12B80, the game's [[[0x657288]+0x34]+4]+0x12B7C) is in the Launcher's Payroll Budget tool too.
Still to see: a played owner mode from the GameCube (the long finance table is empty in a new one, so its byte order
there is assumed), and each export loaded on its console.

# Future

## Stats editor
EA's Stat Pumper from their debug menu (constructor 0x4E5FF0, Execute 0x4B64E0; setters on 0x657288: 0x1ACBC0,
0x1AC250, 0x1AC210, 0x1AC310, 0x1ACC50, 0x1AC390, 0x1AC350; is-pitcher 0x1B8150): 7 stat categories, 0..10000.

## More Game Tweaks
- **Free camera.**
- **Sky and time of day:** the stadium loader 0x130250 has overrides at 0x653F24/28 (field, 0..2) and 0x653F2C/30
  (sky, 0..4).
- **Other datafile.big visuals:** fog, shadow alpha, fireworks.

## Draft class from MVP 06 (to look into)
Requested by a player: the college players from an MVP 06 dynasty become the draft class of an MVP 2005 dynasty, as
EA's NCAA Football draft classes went into Madden. In use: choose an 06 dynasty save (end of season) and one of your
05 dynasty saves in the Launcher; the draft-eligible players (juniors and seniors, or a pick) are converted to 2005's
player format and put in the 05 dynasty's draft pool. To work out first:
- **06 players:** where an 06 save keeps each player's name, position, year, ratings and appearance (the saves
  already convert between platforms, but the player records aren't decoded).
- **05 draft pool:** where an 05 dynasty keeps its draft prospects, and whether they're made from the disc's
  `database/rookie.big` or kept in the save. Needs 05 dynasty saves from just before and just after a draft.
- **Translation:** 06 and 05 ratings and looks don't line up one to one; each needs a rule (and how many players
  the pool takes).

## Box scores: runners, outs and the count (to look into)
The Launcher already reads the box score of the game you're playing and notes each scoring play (`boxwatch05.Moments`,
FORMAT_NOTES 3.12). Where the game keeps the runners on base, the outs and the count isn't decoded. With them, each
scoring play could carry the outs and runners ("a two-out RBI single", "with the bases loaded"), and each club its
runners left on base. Needs captures with Capture-Memory.cmd mid-game, paused between pitches, the situation in the
label, each different in runners, outs and count:
1. `empty-0out-0-0`: nobody on, no outs, 0-0.
2. `on1-1out-1-0`: a runner on first only, one out, 1-0.
3. `on13-2out-2-2`: runners on first and third, two outs, 2-2.
4. `loaded-1out-3-1`: bases loaded, one out, 3-1.
Not wanted: pitch counts (the game's don't behave like real ones).

## League News follow-ups
- **Windows test session:** the live box score reader, key plays, the doubleheader keys and the Launcher thread have
  only been tested here. Play a few games through the Launcher (one a walk-off if possible), simulate a day, and
  build League News.
- **Faster opening on phones:** an issue opens in about 0.35 s on a PC and 1.5 s on a slow phone, mostly laying out
  its hidden pages (30 team pages, every article and box score). Building those pages only when opened would cut it.
- **Season errors per player:** the defense story lists your club's errors by fielder once two of three of its games
  have box scores; league-wide fielder errors would need most games read.

## Also open
- **GameCube dynasty converter (Beta 2.5, untested against real saves here):** history merged by overlap rather than by
  year (`postconv.hist_merge`; FORMAT_NOTES 3.6). Tested on made-up rows only: the reference saves weren't on hand,
  so run tools/saves/mvp05/tests/run_tests.py; t1 may come out DIFFERENT (history bytes) and then needs a load in the game.
- **Dynasty export to GameCube (Beta 2.5):** right-click a dynasty in *Saves > Your saves* > *Export to GameCube...*
  or *Export to PS2...* (`export_dynasty` in install.py, over `dynasty05.xbox_to_gc` and `ps2dynasty05.to_ps2`; built
  on a save of the user's own from that console, which names it). The PS2 side is `convert_body` run the other way
  (`convert_body_to_ps2`): on the matched Yankees pair, PS2 -> Xbox -> PS2 gives back the PS2 save byte for byte up to
  the history, whose rows match and whose link words (runtime pointers, 4,513 non-zero in the real save) are written
  as zero, as the Xbox import does. **Not loaded on a PS2 or PCSX2 yet:** the zero links are the thing to watch.
  *Export to PC...* is `pcdynasty05.to_pc` (`convert_body_to_pc`): the PC's 14 settings ints, platform words and
  object records from the user's PC save, everything else the Xbox's bytes (history included, all 16 seasons). On
  RESOX_Dynasty.sav, PC -> Xbox -> PC is byte for byte the PC save, and Xbox -> PC -> Xbox gives back the Xbox
  dynasty. **Not loaded in the PC game yet.** The PC game names a save's file "<name>_<Type>.sav" (RESOX_Dynasty.sav,
  Ownerpctest_Owner_Mode.sav), so an export is named <name>2 inside and in its file name (`pcdynasty05.pc_renamed`).
- **Low latency for MVP06-Plus;** MVP 2004.

# Done

## Player of the day
Done in Beta 2.1 (tools/installer/potd.py): local date, counted from 2026-11-13 through a SHA-256 shuffle of all the players (each once per round of 731 days); the 30 franchises' default rosters in database/database.big with a picture in frontend/portrait.big (named by playerattrib_audioid), 731 players. The notes below were the plan.

A card across the empty bottom of the *Play* tab: a player's picture, name, team and position (maybe a line of ratings or 2004 stats), a different player each day and the same one for everyone.
- **Pick:** take a fixed hash of the date (for example SHA-256 of `2027-03-14`), modulo the number of eligible players. Don't use a random generator, whose output can change between Python versions. Decide whether the date is local (changes at each player's midnight) or UTC (changes for everyone at the same moment).
- **Players:** the disc's default MLB rosters (the same for everyone), sorted by player id. Never the player's own saves, which drift with trades, imports and edits. Only MLB rosters, and only players with a picture.
- **Picture:** read from the player's own installed game files at run time, like the title art. EA's art is never shipped. First, find where MVP 2005 keeps player headshots in its `.big` files and in what texture format, and whether every MLB player has one. That needs a listing of `assets\data` and a few `.big` files from a real install.
- **Layout:** the dog easter egg uses the bottom-right corner, so leave room for it or let it sit on top of the card.

## Create a schedule (Beta 2.5)
The Schedule tab's *Create a schedule…* (a window like *Import a schedule…*; the seasons from tools/installer/
schedgen.py): any even length from 12 to 162 games (30 or more with interleague, so every team plays some);
interleague shared out evenly as in 2005, chosen division matchups, a new matchup each
dynasty year, or none; natural rivals every year (or not); the All-Star Game hosted by the AL, the NL, or each in
turn; a different season for each of the three dynasty years, shown team by team and year by year, with Regenerate
for another one. *Save* adds it to the list under a name ("created by you"), kept with the imported ones in
schedules/imported/ (updates and Bring it over keep them), used and removed the same way. Every team plays the same
number of games in 2- to 4-game series, exactly half at home, with the disc's proportions of division, league and
interleague games, on 2005's calendar (opening day April 4, the All-Star Game July 12; 100+ games fill the
calendar, shorter seasons play a first half from opening day and a second half from August 1, after the trade
deadline). Our own code: nothing from Dylan Bradbury's Random Schedule Generator, whose readme forbids
redistributing or editing it.
**To test in the game:** a dynasty through a full created season into year 2, at 162 and at a short length (64), and
with interleague off; the All-Star Game hosted by the NL. Then Beta 3, or a 2.5.

## Short seasons end on their own (built, tested by spy_jam)
The game measures a season against its league's length (0x19D190: 162 for the majors, 144 AAA, 142 AA, 140 A;
asked from db_sec at 0x466692, 0x467008, 0x49174D and through 0x1AEC10). src/game/hooks.cpp gives the majors
the schedule's length, counted from the installed schedule.big when the game starts (src/common/season_length.cpp;
season_games from the Launcher only if it can't be counted), so a short season goes on to the playoffs by itself. The Short Season Advancer is now
the Standings Projector (not needed; for dynasties stuck from an older version). Ctrl+Shift+F9 in the game saves a
memory capture to logs (the menu button is gone). A schedule switched mid-season: the hooks now take the length of the season in memory
(the majors' schedule at [[[0x6572A0]+0x28]], 28-byte records, team ids at +4 and +0x10; checked against memory captures
of 46- and 64-game dynasties), so the old season is played out at its own length and the new schedule starts with the next
season. Spring training's schedule (30 teams, 22 games each, in the same slot) isn't taken for a season: it only counts
when AAA's schedule has games too (the spring loader, 0x477500, empties the minors'). Limit: a dynasty loaded during the playoffs has only the series in memory, so the installed schedule's length is
used there (as before); the dynasty goals: their counting targets are now
scaled while the game reads them (hooks.cpp: the goal object, vtable 0x5B8BCC, 32 records of on/X/Y; readers 0x1DC8C0
met?, 0x1DC960 progress, 0x1DCB10 text, 0x1F63E0 screen line, 0x1F6650 progress figure; WinPct checked as X * 486 =
3 x 162 at 0x5B8C30). The per-player goals (XHRsYplayers, XWinsbyYP) are counted in the goal
tracker (0x499730, cases 27 and 28) against the goal's X read straight from the object, so there the player's own
home runs and wins are scaled instead (hooks.cpp).

## Player detail: why the pools can't grow (found from spy_jam's crash, 2026-11-16)
*More detail* crashed in the first load screen. The body pools' table (0x59B358: 6, 10, 20, 25) was made 40 and 55,
but the game builds every body at boot from its level's model file, taking the file's next body each time (0x12D640
and 0x12DA10, 0x3001A0 with a running index), and the files hold exactly 6, 10, 20 and 25: a body past the last gets
nothing and the game crashes on it. The option now leaves the pools alone and only asks for level 1 where the game
asks for 2 or 3 (the game's own call for the next level down, returning to 0x12D9A9, left as it is: turning that
one back to 1 would never end). More bodies would mean loading a model file again for each extra set (a second model
object from 0x300D20, its bodies taken with 0x3001A0, finished with 0x300380), and at level 0 the face slots too
(the 40-body code is in git before this note, at 0d91a65: src/game/hooks.cpp).
