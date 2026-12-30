# A dynasty's games played in MVP 2006

MVP06-Plus's Launcher starts the dynasty (*MLB Dynasty*): it sets `MVP05_FROM_06` to its folder. Then its menus
(`mlb dynasty/menus`, made by its `tools/mlb/menus06.py`) are in front of the mods (`src/common/mods.cpp`), and PLAY on *Play or
Sim* plays a big league game there (`src/game/play06.cpp`). Farm club games, MANAGE and SIM are as before. Started any other
way, nothing of this is on.

1. PLAY (menu event through 0x20E330, returning to 0x4D3D87): the match is written to `mvp06/game.txt`: the date, whose side
   the player has, and for both clubs the places, the batting order and 25 men with every field MVP 05 has of them.
2. `MVP06-Plus-Launcher.exe --dynasty-game <mvp06 folder>` makes a small mod of the match, starts MVP 06 on it and waits
   (MVP06-Plus's `docs/DYNASTY-05.md`). This window is minimized without its sound.
3. MVP 06 writes `played.bin`, the box score. The PLAY becomes a SIM, and the first step of the simulation (0x1A92A0) copies the
   box score into the match and says it's over. *Final Score*, *Box Score*, the standings, season stats, tiredness and goals
   are the game's from there.

`error.txt` has why a game couldn't be played there: the player is told, and it's played here. Neither file: he quit before the
end, and *Play or Sim* stays up.

## The match (0x65727C, +8), +0x14: home at 0, away at +0xE4C

| At | What |
|---|---|
| 0x174 | places: P, C, 1B, 2B, 3B, SS, LF, CF, RF, DH, as numbers in the roster; FF for none |
| 0x184 | the batting order, 9 |
| 0x190 | the club's key |
| 0x1A4 | runs by inning, 128 |
| 0x225, 0x226 | how many pitched, how many batted |
| 0x228 | who pitched, 8 bytes each: key, inning he came in after, inning he left in, the lead then |
| 0x2A8 | who batted, 12 bytes each: key, 0, position (0 is P, 9 is DH, -1 none) |
| 0x3D8 | roster, 25 of 0x34: key, +4 state (0 on the bench, 1 taken out, 2 in), +12 innings by position |
| 0x514 from the roster | seven stat tables, 12, 4, 4, 12, 12, 12 and 12 bytes a man: bit for bit the same in MVP 06 |
| 0x1C98 | inning, outs, +0x1C9E top half |

`[0x6572A0]+0x68` says there's a game to show on *Final Score*. The sim's step sets it only if the game isn't already over.

MVP 06 puts a new pitcher over the old one in its list of batters when pitchers bat; the starter is put back from the lineup.

What stays behind: injuries in MVP 06 and its umpires. MVP 06's own innings and difficulty settings are used; a short game counts as it is.
