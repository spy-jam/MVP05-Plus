# MVP Baseball 2005 dynasty save: GameCube vs Xbox format notes

Notes behind `mvp_gc2xb.py` (GameCube `.gci` -> Xbox `data.dat`, mid-season dynasty saves). Written so a later
session can pick the work up without redoing the reverse engineering. Offsets are for a fresh Dodgers dynasty
(`MATCHED` GC save / its Xbox template) unless noted; sections after the rosters move with roster size.

Evidence used: the GameCube decomp (`mvp2005-decomp-main`, struct layouts and stream code), three fresh
GC/Xbox dynasty saves (Dodgers, Yankees, Red Sox), the KC dynasty at April 2007 (two copies) and at the start of
2008, and a native Xbox Houston dynasty in its 2006 season (the only Xbox save with game-generated history,
trades and injuries). In-game tests on the recomp: v3-v15 builds, v15/v16 confirmed working mid-season.

## 1. Containers

| | GameCube `.gci` | Xbox `data.dat` |
|---|---|---|
| payload offset / length | 0x2138 / 0x186C00 | 0x108 / 0x222C00 |
| byte order | big-endian | little-endian |
| bitfields | MSB-first | LSB-first, same field order |
| checks | file starts `GV4E`; s32 at file 0x2084 = sum of the signed bytes 0x40..0x2083 (comment/icon area, contains the dynasty name, so it changes on rename); EA CRCs at 0x2088 for header body and payload | header + payload signatures (`containers.build_xbox` / `verify_xbox`) |

The payload is one continuous stream. Seven `0xBEEFF00D` markers (each followed by a u32) split it:
0 and 1 in the header, 2 = schedules, 3/4 = user section, 5 = player history, 6 = stream end (its value is
rewritten when the stream length changes; the trailing `55 BB` filler absorbs the difference).

Conversion rule of thumb: a field converts by its declared type. u32 -> swap 4 bytes, u16 -> swap 2, u8 and
byte arrays -> copy, bitfields -> same field values re-packed LSB-first. Every bug found in testing was a
field converted with the wrong one of these (4-byte swap over bytes or u16 pairs, raw copy over u32 keys).

**Xbox save folders** (`hdd/E/UDATA/45410056/<12 hex>`): the folder's name is the Xbox library's hash of the
save's name as SaveMeta.xbx has it, "NAME (Type)" (default.xbe 0x3F36B5: for each UTF-16 character c,
h = (h * 65536 + c) mod (2^48 - 59); 12 upper-case hex digits). "KCRTEST (Dynasty)" -> 8D58821E7335. The roster
saves' Xbox header is laid out as the dynasties' (name at 0x68, type at 0x88, "name (type)" at 0xA8, the two
HMAC-SHA1s over 0x50..0x108 and 0x108..). MVP05-Plus `tools/saves/saves05.py` (`folder_id`, `renamed`, `new_save`).

## 2. Stream layout (GC offset / Xbox offset in the fresh pair)

| Section | GC | Xbox | Contents / conversion | Status |
|---|---|---|---|---|
| Settings header | 0x000-0x2D2 | 0x000-0x2CF | 72 ints (swap32); 2 flag bytes (GC has 3 pad bytes between); UTF-16 name buffer, 19 units (swap16); 2 ints; slider byte arrays (copy); 3 ints + marker 0 + value; 7 bytes (copy) | converted, exact on fresh pair |
| Org keylist | 0x2D2-0x47A | 0x2CF-0x477 | 34 x (key, idx, idx) | identical in every save, kept |
| Org records | 0x47A | 0x477 | 34 x 0x54 `Unk8052E9C4_Rec`: 14 ints, 16-bit bitfield group (1,5,3,1,2,3,1), 11 halfwords, last word (15,15,2) | converted (`structconv.ORG54`) |
| Team season records | 0xFA2 | 0xF9F | tag + 30 x 16 B `Unk8052F5CC_Rec` (7,7,7,7,4 / 7,7,7,7,4 / 7,7,7,11 / 11,21) + plain words + 1 byte-bitfield word + plain words | converted (that one word kept) |
| Team table | 0x1B42 | 0x1B3F | 126 x 60 B, 4 packed words | converted (`teamconv`, bit map learned on the fresh pair) |
| Roster blocks | 0x38CE- | 0x38CB- | 126 variable-length blocks, see 3.1 | converted |
| Post-roster tables | after rosters | | 3 per-team tables [tag][504 B]; keylist; 36 managers (48 B GC / 44 B Xbox) | converted, see 3.2 |
| Tagged tables | 25 tags `F58F3C1B` | | see 3.3 | converted |
| 1 KB block | tag 2 - 1056 | | zeros except: 80, 1, and one u32 that differs per dynasty and never changes during it (seed or creation stamp) | kept from template |
| 704 B block | before marker 2 | | identical in every save | kept |
| Schedules | marker 2 | | see 3.4 | converted |
| Trades / moves / injuries | after schedules (2870 B GC / 2798 B Xbox) | | see 3.5 | converted except 9 values |
| User section | marker 3, 4 | | m3 + u32 + 20 zero bytes; m4 + count (1) + **user team key** + UTF-16 profile name (swap16) | converted |
| Player history | marker 5 | | see 3.6 | converted |

## 3. Details

### 3.1 Roster block (per team, 126 teams: 30 MLB, 2 All-Star, minors, specials)
- 4 lineup units x 48 B: 10 bytes copy, u16, 9 x u32.
- 25 u32 player keys, u32 n, u32, then n u32 player keys.
- 5 "rings": [cap bytes of roster-slot indices][u32 count][u32 index]. The caps vary per team and are found by
  search; the block always ends in a 45-byte tail, which fixes the chain. All-Star teams 30/31 (fresh saves)
  and team 125 allow several chains, and all of them give byte-identical output.
- The rings (Xbox, MVP05-Plus): roster-slot numbers into the block's 25 keys, then the count used. Ring 1 is the
  five-man rotation (148 of 150 average four innings a game or more), ring 2 a part of it (meaning unknown), ring 3
  the long relievers (8.7 outs an outing, few of them), rings 4 and 5 one reliever each (not the closer: no club's
  saves leader is in any ring). League News reads rings 1 and 3 (`news05._staff`).
- 45-byte tail: u8, 3 x u32, then 4 x (player key u32, return date u16 day number in a u32). This is the
  injured list. Copying it raw broke 21 players (they turned into free agents, with "D. Default" in their slots).

### 3.2 Per-team tables after the rosters (126 x 4 B each)
- Table 0: current record, bytes [W][L][0][0], same byte order on both platforms -> copy. (A 4-byte swap
  showed 10-0 as 0-10.) This is also the table the standings patcher edits in memory.
  In the Xbox game's memory it's 0xCAA4 before the loaded attrib.dat's name (23 captures of two builds); the minors' follow.
- Table 1: byte pairs -> copy.
- Table 2: last season's record as u16 W, u16 L -> swap16 each.

### 3.3 Tagged tables (tag `F58F3C1B` / Xbox `1B3C8FF5`, 25 of them)
- The tag is the blank player's key ("Default Default", row 0), so three of the 25 (0, 7 and 17) are only his entries in
  the managers', the players' and the pitchers' stats lists. A save made from a modded database may not have him there
  (the 2001 season mod: 24 or fewer found). Don't count the tags: `tablesconv.tags` finds the tables by how far apart
  they are, the same on every platform from tag 2 on.
- Tables 2-5: plain ints. Region 6-8: 404 B preamble + player keylist [n=3250][n][3250 x (key, row, row)];
  keys are sorted as signed ints.
- Table 8: 3250 player rows of 60 B (`Unk8008CE64_PackE`, `player_conv`). The row frame starts 23 bytes (GC) /
  24 bytes (Xbox) into the table and the last row wraps to the table start. That frame is the converters' (bytes
  are only moved); a player's own record is 60 * row on (Xbox), its words 0-5 first: the frame's words 0-5 are the
  next player's (MVP05-Plus, from re-signings seen in the game). Word 3's f18 is the salary in $100,000 steps from
  $100,000 (37 = $3.80M), word 4's f19 the contract's years left; f1E/f1F (injury) match the injured lists.
- Tables 9-15: per-player packs (PackF 16 B, 4 B words, `Unk80070004_Rec` 12 B), bit-permuted from the decomp
  structs (`bitconv`, `tablesconv.PM`).
- Tables 9 and 10 (Xbox, MVP05-Plus): each player's hitting ratings against left-handed (9) and right-handed (10)
  pitchers, 3250 records of 16 B after the tag, by the key list's first row number. Bits 0-6 are contact and 7-13
  power, as the database's lhattrib/rhattrib columns 2 and 3 (0.84 alike; Uribe 72/96 and 90/74 on the game's
  screen). The same all season (April and September saves); they change between seasons. The player record's f0C-f15
  follow the database's columns 19-28: f0D speed on its 0-100 scale, the rest on a 0-15 one (the fielding and
  running ratings: see "Fielding / Running ratings" below).
- Pitching ratings (Xbox, MVP05-Plus): after the 1800-entry stats key list in region 16-17 (header (1800, used),
  then (key, row, row) a player), 1800 records of 20 B by that row: bits 32-38 stamina, 45 and 52 the fastball's
  control and velocity, then pitches 2-5 each 25 bits on from 64 (movement, control +7, velocity +14), each pitch's
  type in the four bits at 59, 85, 110, 135 (0 none, 1 changeup, 2 curveball, 6 slider, 8 two-seam, 10 circle
  change). Checked on the game's Edit Player screen (Carpenter, Greinke) and against pitcher.dat (0.72-0.88 alike
  two seasons in). `news05._pitch_ratings`. League News's scouting reports compare them with a backup from before the
  season.
  The table is a 4-byte head, then the 1800 records (the decomp's `Unk80089894_PackD`, five words), so "by that row"
  above is 4 bytes early: those bit numbers count from the record before's last word, and the pitcher's own last word
  comes after his 20 bytes. Its bits 7-13 are his current stamina (the hooks' field 27): equal to the stamina rating
  for all 1,464 pitchers on Opening Day, below it for those who've pitched, never above. A save with one above (Greinke
  100 over a lowered 70, 142% on the Edit Player screen) crashed the game when the day was simmed.
- Region 16-18 (fixed 0x34288 B): Rec70004 table, 5 x 4 B word tables, 16 B `Unk80071170_Rec` table, an
  1800-entry stats keylist, PackD table (20 B).
- Tables 18-24: 1800 x 12 B season-stat packs (PackC/PackB/Pack). Player stats show correctly in game.

### 3.4 Schedules (marker 2) and the current date
- Four tables, MLB + three minor leagues, with fixed capacities 2442, 2172, 2140, 2112. Each is a u32 count
  followed by **all** capacity entries (the game streams the whole array, so the section size never changes;
  shortening it crashed the game).
- Entry 28 B: u16 day number (days since 1948-01-01, +1); 16-bit bitfield (10, 1, 5: the 5-bit field is
  non-zero once the game is played); 2 x side, the **home team first** (+4), the visitors second (+16):
  team key u32, runs u8, hits u8, then 4 + 6 four-bit inning
  scores and a u8. The inning nibbles swap within each byte (MSB-first vs LSB-first).
  On the Xbox (MVP05-Plus, League News): side byte +10 low nibble = errors, high nibble = inning 1; +11..+14 =
  innings 2-8 and then the **last inning played**, low nibble first; +15 = 0. The innings of an extra-inning game
  between the 9th and the last aren't kept by inning: they're the runs less all nine (checked: every one of 22
  extra-inning games is tied going into its last inning; the nine slots sum to the runs in 994 of 1024 sides, the
  30 others all extra-inning). Home first: a home team ahead after the top of the 9th has an empty 9th
  slot in 270 of 270 games (read the other way round, 204 of 283), and in the playoffs the higher seed hosts
  games 1, 2 and 5 (as playoffs05's notes, from tywiggins, have it).
  No pitchers of record are kept per game: only the season totals (tables 18-24).
- **The game has no stored "current date".** It uses the first unplayed game across the four tables. Converting
  only the MLB table left the minors at 2005, so the game showed April 7, 2005 and crashed on game start.

- In the postseason the schedule holds only the playoff games (41 at most: four Division Series of 5, two LCS of 7,
  the World Series once the LCS are done), the earlier rounds' results kept. A game a series didn't need has both
  teams 0 and is marked played (KCR, after the Division Series). The standings (3.2 table 0) are then the playoffs'
  records.

### 3.5 After the schedules (2870 B GC / 2798 B Xbox)
- 0: u32 trade count, u32 roster-move count, u32 0.
- 12: 30 x 42 B trades: 2 x (3 player keys, u8 count + 3 pad bytes, team key) + u16 date.
- 1272: 60 x 10 B roster moves: player key, team key, u16 date.
- 1872: u32 count + 32 x 20 B injuries: player key, u32, u32, packed word (1,1,6,6,6,6,6), u16 date, u16 date.
- 2516: object records whose sizes differ per platform (GC entries hold GC pointers 0x8068xxxx), kept from
  the template, ending in 9 x u16 (GC +2840, Xbox +2777). Those 9 are zero in fresh dynasties and filled after a
  season (KC: 38,66,26,99,22,8,93,11,24; Houston 2006: 40,156,60,220,48,16,205,17,44). Meaning unknown; kept as
  the template's zeros at the user's request.

### 3.6 Player history (marker 5)
- Groups: player key u32, u8 n, n x 20 B rows. GC keeps the last 6 rows per player, Xbox up to 16.
- Row (`Unk80082248_Rec`): link u32 (zeroed by the loader), u16 year, u8 team, byte bitfield (2,2,3,1), then
  3 packed words. The packing is not in the decomp; it was read off game-generated rows by bit frequency on both
  platforms, and matches all 5757 shared rows in the fresh pair exactly:
  - batter: (10,8,7,7) (9,8,8,7) (9,8,8,7)
  - pitcher: (8,8,9,7) (9,2,6,6,9) (7,25). The last 25 bits look like filler on both platforms.
  - What they hold (MVP05-Plus League News, checked against the game's League Leaders screen on the KCR dynasty;
    the row of the current year is the season so far; flags & 3: 1 batter, 2 pitcher):
    batter (AB, G, SB, CS) (H, RBI, R, HR) (TB, SO, BB with HBP, SF); pitcher (ER, BB, SO, G) (IP, thirds, W, L, -)
    (SV, -). The batters' word 2 is zero in the real seasons before 2005. This season's big-league totals of H, R,
    HR, TB, SO, BB+HBP and SF equal the pitching tables' exactly (KCR, 421 games).
  - Tables 18-24 hold pitching too (21: this season, G / IP / thirds / W / L / - / R / ER / SV ...; 22-23 its
    splits, BB / - / SO / ... / 1B / 2B / 3B / HR / ... / BF; 18-20 last season; 24 career): this season's runs
    and hits allowed equal the schedule's exactly.
- The converter puts the GC rows after the template's rows that come before them, found by overlap: the longest run
  at the end of the template's list that the GC rows begin with (`postconv.hist_merge`). A list isn't always in year
  order, and a traded player has two rows for one year, which the earlier by-year rule could drop. Only when the two
  lists share no row does it fall back to that rule (template rows older than the oldest GC year; pre-2005 real
  history is the same in every dynasty). Template-only groups are appended. This can change a converted save's
  history bytes, so tests/test_vectors.json's t1 hash may need regenerating from a save checked in the game.

### 3.7 Team / budget / user identification
- User team: the key in the marker-4 section (only place that differs between fresh saves of different teams).
- Budget: org record halfword s21, in $100K units (KC 877 = $87.7M). CPU teams change by fixed or small steps,
  the user team by performance. Using the template's 2005 budget against a 2007 payroll showed -$20M.
- Org bitfield f15 (5 bits) is set only on the user org (KC: 2 in April 2007, 3 at the start of 2008; Houston 1
  in 2006); probably contract year. Halfwords s27/s28 are set only on the user org (KC 52/276, Houston 1/160;
  0 at the start of 2008), meaning unknown. All of these are converted as plain fields.

### 3.8 Owner mode (MVP05-Plus, from spy_jam's matched Yankees saves from all four consoles, 2026-11-17)
An owner mode body is a dynasty body 0x13800 bytes longer (Xbox payload and PC body 0x236400, PS2 and GameCube
0x19A400). Its stream has 9 markers: 0 to 3 as a dynasty's, then 4 the owner's finances (0x132C9 bytes on the Xbox),
5 the owner (0x140: his name in UTF-16, six records of u16s, the team key), then the dynasty's user section,
history and stream end. The managers' list has one slot fewer in use than its slots (the owner has no manager); the
tables are by slots (`_slots` in gc2xb_v0 / xb2gc, and the dynasty readers in MVP05-Plus). The two owner sections
are the same on every console but for: 4 bytes of padding on the PC and PS2 at 0x12B90, 15 bytes on the PS2 and
GameCube before a u32 at Xbox 0x1321F, 3 before the float at Xbox 0x132C4, a final flag kept in 1 byte (Xbox, PC) or
4 (PS2, GameCube), 82 more true/false fields kept the same ways (the last field of the 16-byte records from Xbox
0x12CD0), and in section 5, 2 bytes of GameCube padding at 0x2E and 6 (PS2) or 4 (GameCube) before the team key.
GameCube byte order: 4-byte values throughout section 4 (a byte or a u16 followed by padding stays one), u16s in
section 5. The owner's bank balance is the float at section 4 + 0x12B80 (the owner object +0x12B7C: the
section is that object from its +0 on, 4 bytes in); $2,000,000 in a new owner mode. MVP05-Plus `tools/saves/owner05.py`
converts it: the dynasty part as a dynasty, the two owner sections by those maps. Checked by round trips (PC exact;
PS2 and GameCube exact up to the history, whose link words are written as zero). The long table at the start of
section 4 is empty in a new owner mode, so its GameCube byte order is assumed (4-byte values). The Xbox game's
serializer for the owner object (0x451440, thiscall: stream, writer) writes section 4's first 0x12B90 bytes as
blobs in this order: +4 0x340, +0x344 0x100, +0x444 0x340, +0x784 0x100, +0x884 0xFC00, +0x109C4 0x2100, +0x10484
0x540 (these two swapped), +0x12AC4 0xB0, then seven u32 from +0x12B74 (+0x12B7C the bank balance), then the rest
from +0x12B90 elsewhere. The long table at +0x884 is 12-byte records read as (float, u32, int32) at 0x4515D0, and
+0x10484 and +0x12AC4 are 16-byte records starting with an int32 (0x451570): 4-byte values, as assumed. A new
owner mode sets +0x12B7C and +0x12B80 to the float 2,000,000.0 (0x46A6AA, from 0x5B1D84): the bank balance and,
beside it, most likely the starting one; income is added to +0x12B7C as a float (0x450755).

Owner mode's tuning (MVP05-Plus, 2026-12-17): datafile.big's datafile.txt record 0x399E921E "fintweak" (its
field names in record 0x6DB1A80F), loaded by 0x1EC9F0 into a static object at 0x65C828 (fields from +4, in this
order). Fan happiness bands 0-20, 21-30, 31-44, 45-55, 56-65, 66-75, 76-85, 86-94, 95-100: 0.20, 0.50, 0.90, 1.00,
1.10, 1.15, 1.20, 1.23, 1.26 (attendance multipliers, by the names); "game impact" 1-2, 3-4, 5, 6-8, 9-10, 11: 0.85,
0.92, 1.00, 1.30, 1.50, 1.85; draw power 9, 20, 28, 35, 45: 0.90, 0.95, 1.00, 1.20, 1.30; concession items (the share
of fans buying each): hot dogs 0.28, pizza 0.13, pop 0.50, pretzels 0.10, popcorn 0.25, peanuts 0.30, ice cream
0.10, chicken strips 0.20, hamburgers 0.35, Cracker Jacks 0.20, nachos 0.25, fries 0.14, signature item 0.35; store
items: lettered jersey 0.002, plain jersey 0.005, retro jersey 0.002, jacket 0.002, sweatshirt 0.01, T-shirt 0.04,
cap 0.04, bobblehead 0.02, bat 0.015, pennant 0.02, card 0.03, ball 0.02, retro cap 0.015, batting helmet 0.01;
happiness modifiers: performance 0.40, stadium 0.20, home team draw power 0.40; stadium score: concessions 0.20,
attractions 0.15, store venues 0.15, upgrades 0.50; sponsorship tiers 1-6: 0.70, 0.70, 0.40, 0.40, 0.30, 0.30;
increase 0.50, decrease 0.90. No code reads 0x65C828's fields by address (only its constructor and destructor use
it), so where they're used isn't found yet. The owner object's +0x12B84 is the season's length in days (0x4508A0:
the last game day less the first, plus 1), and 0x450930 spreads +4's 13 x 16 table of yearly amounts over those
days, into +0x444 and out of the bank balance each day (daily expenses).

Owner mode's money (MVP05-Plus, 2026-12-17; the owner object's offsets, section 4 = the object from +0, 4 bytes in):
- +4: 13 x 16 floats, the year's expected expenses by row (the Daily Finances screen's order, text 22707-22712:
  player salaries, staff salaries, ballpark attractions, promotional days, concession stands, store venues; rows 0
  and 1 checked by size: $223M and $8.3M for the Yankees). +0x444 the same, paid so far: 0x450930 pays each a 1/days
  share (+0x12B84, the season's length in days) every day, out of the bank (+0x12B7C).
- +0x344: 4 x 16 floats, the year's expected revenue by category (0 tickets, 1 concessions, 2 merchandise, 3 media
  and sponsorship: TV, radio, ad sales, $111.5M, $46.5M and $27.9M for the Yankees). +0x784 the same, taken in day
  by day.
- +0x884: each regular season home game's log, 84 games x 4 categories x 16 items of 12 bytes (price float, u32,
  count int), the game by +0x12B74 (the last one played, -1 before any); +0x109C4 spring training's (11 games, by
  +0x12B78). 0x450660 adds a sale: count x price into the bank and the log (its flag set: into +0x344 instead).
  Tickets are items 0-4 (the five seat sections), concessions 0-12 (the fintweak order: hot dogs ... signature item),
  merchandise 0-13 (lettered jersey ... batting helmet). The season so far (0x450D70) is the logs' price x count plus
  +0x784. `owner05.books`; the Save Editor's Owner tab.
- Attendance (0x494410), each of the five sections: its fill from the table at 0x5B04A8 (5 x 21 rows of (a, b): by
  how many price steps the ticket is over the section's base, a random 0-1 x a + b: 95-99% at the base price down to
  about 15-20% sixteen steps up; one row, section 1's 12th step, has 0.5, likely EA's typo for 0.05) x capacity, then
  x the game impact band (0x453520, an int of the game: 1-2 0.85 ... 11 1.85), x the fan happiness band (0x453450, fan
  happiness x 100: 0-20 0.20 ... 95-100 1.26), x (0x493F20 + 1), x the visitors' draw power band (0x453580: 9 0.90
  ... 45 1.30), x a game-type factor (0x453620: 1.0, another for some playoff days), each rounded, capped at the
  section's capacity.
- Concessions (0x46B2A0), each item: attendance x its share (the fintweak shares, copied to 0x6573D8 by 0x1ED0F0)
  at the default price; over it, less by a random amount per 50 cents over (rows at 0x5B0308: 5-20% for the first 50
  cents, 20-25% for a dollar ...); under it, more (rows at 0x5B0290: +5-20% for 50 cents under ...); capped at the
  stand's stock. Prices off the 50-cent steps land outside those rows (under 50 cents over gives a negative count,
  under 50 cents under reads a wild row and sells out the stock): the game's steps are presumably 50 cents.
- Fan happiness (0x485610, 0-1, kept in memory at 0x657478, not the save): 0.40 x performance (0x485440: the
  club's winning percentage in its expectation's row, the table the players' happiness uses (0x5AF138), x 0.05,
  blended from the expectation to the record as the season goes) + 0.20 x the stadium score (0x481000: concession
  stands 0.20, attractions 0.15, store venues 0.15, upgrades 0.50, capped at 1) + 0.40 x the home draw power against
  the league's (0x657438: (draw - it) / it + 0.5, 0-1), plus 0.2 x 0x45FD00's adjustment, capped at 1.

### 3.9 Memory card images (MVP05-Plus)
- **PCSX2 (.ps2, `tools/saves/ps2card.py`):** 512-byte pages, each followed by 16 error-correcting bytes in a full
  8 MB image (8,650,752 bytes): 3 per 128 bytes of the page (a column parity, starting 0x77, and two line parities,
  starting 0x7F; the Hamming code of mymc's ps2mc_ecc) and 4 zeros. Erased pages are all 0xFF, their code too.
  Checked on spy_jam's card: every written page's code matches. An export replaces the chosen save's file in a copy
  of the card, in its own clusters (the same length), and writes those pages' codes again.
- **Dolphin GameCube (.raw, `tools/saves/gccard.py`):** 8 KB blocks; the header's megabits at 0x22 (times 0x20000 is
  the image's length); blocks 1 and 2 the directory and its backup, 3 and 4 the block table and its backup (the
  higher update counter, at 0x1FFA and at 4, is the one in use); 127 directory entries of 64 bytes (first block at
  0x36, block count at 0x38); the table's map from 0xA gives the next block for each block from 5 (0xFFFF last). A
  .gci is the entry followed by the file's blocks. File blocks carry no card checksum, so an export writes the new
  .gci's blocks over the old save's in a copy of the card and leaves the directory and table alone. Checked on
  made-up cards only.

### 3.10 What League News reads (MVP05-Plus `tools/saves/news05.py`)
- **Player records** (tagged table 8: 3250 x 60 B from 24 bytes in, the last wrapping; found by the key list's row):
  Bits 341-344 are his position (0/10 SP/RP, 1 C ... 8 RF, 9 DH) and 345-348 his secondary position, the player
  info's second slot (the database's column 6): 1-9 a position, 11 any outfield spot, 12 any infield spot, 13
  utility; the same code as his position for none, and for a pitcher the other role (all of them have it).
  The Edit Player screen's Second Position list (default.xbe 0x4BF930) is None (his position's own code), C ... RF
  but his own, then 11 OF (text 9674), 12 IF (9672), 13 UTIL (9675); a pitcher's is None only. It offers no DH
  (54 database players have it) and never adds 1B/3B, 2B/SS or LF/RF (texts 9670-9673: unused). A pitcher's
  position is 0 SP or 10 RP only (the database's 692 and 737): closer and the rest are bullpen jobs, not positions.
  Field f16 is the database's star power (column 42; the dynasty doesn't change it) and f17 the top-prospect flag
  (column 43); fields f0C-f15 follow columns 19-28 and do change over a dynasty.
  first name at 8 (12 B), last name at 20 (16 B), latin-1. Field 0x1E is the injury's kind, 0x1F its days left
  (`packe_decomp_layout`; the fields the in-game injury hook reads).
- **Injury names:** default.xbe 0x1E03A0 maps kind 0..49 to a text id: 0 none, 1..22 = 19700..19721, 23 = 23753
  ("a bruised ankle"), 24..48 = 19722..19746, 49 = 17990 ("suspension").
- **feeng.loc** (assets/data): LOCH (20 B), LOCI (u32 count at 8, then (id u16, index u16) pairs from 16), LOCL (u32
  count at 12, then u32 offsets from the section's start; UTF-16 strings ending in 00 00).
- **logos.big** (assets/data/frontend): l000..l125.xsh, a team each in the team table's order (l007 Kansas City),
  SHPX with 7 pictures (l, j wordmarks; i 64x64 and a 128x128 logos; g cap; e, d stripes), kind 0x61 = DXT3.
- **Roster blocks:** 30 big-league clubs first, in the franchises' order; their 25 player keys after the 4 lineup
  units.
- **Standings table 0:** [W][L] before the All-Star break, [W][L] after (0-0 until then); the record is the sum.
- **The news list** (32 x 20 B after the moves): the game's League News events, kind in bits 2..7 of the word
  (2..13 seen: 13 weekly, a batter and a pitcher: player of the week). Not read yet.

### 3.11 The four save slots of each kind (Xbox default.xbe, MVP05-Plus)
The game shows at most four saves of a kind (four dynasties, four owner modes ...). The four is built into the save
screen, not only checked:
- The save screen is one object, made once (constructor 0x28E080, called at 0x1EAA39). It holds four pointers to
  slot objects at +0x0C..+0x18 and the chosen slot's index at +0x1C. About 20 reads index them as
  `[obj + 0x0C + i*4]` (0x28D4F8, 0x28E474, 0x28F307 ...).
- The slots are filled by a job that is given the array and the count: `push 4; lea 0xC(esi)` at 0x28EF6B and
  0x28F036 (into 0x28D090 and 0x28BF30, which stores them at job+0x2C / +0x30).
- Before a save, 0x28EC40 walks the four slots (`mov [ebp-0x10], 4` at 0x28EC60). A slot object has an in-use
  byte at +4 and its name (UTF-16) at +0xC0. When all four are in use and the screen is saving (+0x58 == 1), it sets
  the "no slots" byte at +0x4E (`cmp dword [ebp-8], 4` at 0x28ED42).
- 0x28E7F0 turns that byte into error 8 (9 for type 0x200000); 0x28C0A0's jump table (0x28C218) sends 8 to
  0x28C0E3, which shows text 0x691 or 0x685: "No available %5 save slots remaining ..." (feeng.loc id 1681).
Raising the cap means a bigger slot array somewhere else (the object's fields run on from +0x1C, so it can't grow
in place), every indexed read and both counts changed to match, and a save screen list that scrolls past four; only
changing the compare at 0x28ED42 would let the game try to save with no free slot.

### 3.12 Box scores (MVP05-Plus)
The save keeps each game's line score (runs by inning, hits, errors: 3.4) and each player's season totals (3.6), not
who did what in a game. League News reads box scores from `<game>/league news/box scores/<save folder>.json`
(`news05.read_boxes`): `{"games": [{"day", "home", "away", "bat": {team: [[player, AB, R, H, RBI, HR, BB, SO]]},
"pit": {team: [[player, outs, H, R, ER, BB, SO, "W"|"L"|"S"|""]]}}]}`, the starter first.
- **From the saves** (`news05.boxes_from_saves`, `gather_boxes`): two saves of a dynasty a game day apart give
  every player's line for that day's games, simulated ones too: his season line in the newer less the older's.
  Checked on two real days (26 games): every game's players add up to its line score, and the user's game matches
  the game's box score screen exactly. The saves don't keep the batting order (League News lists the hitters by
  plate appearances), a pitcher's hits and runs allowed (None; earned runs are kept) or a pitcher's order (by outs).
  The older save is the game's backup from before the newest game (it backs up the saves when it starts) or League
  News' own snapshot of the last save it read (`box scores/<folder>-last.json`: this season's lines and game days);
  each new box is added to the file, so they pile up a game day at a time. Days simulated together get none.
- **From memory** (a capture on the box score screen, Xbox build; `boxscan05.py --box <capture>`, `xbox_box`): two
  team blocks 0xE4C apart in the 64 MB RAM, the HOME club first (the PC version has the away club first), found by
  their "IG Stat DB" objects (`xbox_blocks`); there only while the box score screen is up. In a block: the line score
  a byte an inning (+0); the pitchers in the order they pitched (+0x84, 8 bytes: key, then 4); the batting order
  (+0x104, 9 x 12 bytes: key, 4 bytes, the position: 1 C, 2 1B, 3 2B, 4 3B, 5 SS, 6 LF, 7 CF, 8 RF, 9 DH); the
  roster (+0x234, 25 x 0x34: the key, then 02 for a player who played and his innings at each position); then the
  "IG Stat DB" objects from +0x74C (and "IG Career DB"), each with a pointer 32 bytes past its name (an Xbox
  address: 0x80000000 + the RAM offset) to one stat for the 25 roster players in roster order, 12 or 4 bytes each
  (the heap block's size 12 bytes before it: 25 records). The first seven are the game, bit fields (bit, width):
  - 0, a pitcher's game: G (0, 8), whole innings (8, 8), thirds (17, 2), W (19, 6), L (25, 6), R (32, 8), ER (40, 8),
    GS (64, 6), CG (70, 6).
  - 1 (4 bytes), everyone who played: G (0, 8), SB (8, 8), CS (16, 7), R (23, 8).
  - 3 and 4, a pitcher's line against each side (added): BB (0, 7), SO (14, 7), 1B (32, 8), 2B (40, 8), 3B (48, 4),
    HR (52, 7), batters faced (69, 11).
  - 5 and 6, a hitter's line against each hand of pitcher (added): HR (0, 7), RBI (7, 8), 1B (15, 8), 2B (23, 8),
    3B (31, 8), SO (39, 8), BB (47, 8), unseen (55, 8), (63, 8), (71, 8) (hit by pitch, sacrifices?), plate
    appearances (85, 11); AB = PA - BB - the unseen ones.
  - The later objects are season lines and splits (games at bits 0-7 of a 4-byte one), not needed for a box.
  Checked on one game (Royals at Rangers, July 31, 2007): every hitter's and pitcher's line matches the save.
  Saves and the unseen fields need a game that has them. Read live by `boxwatch05.py`: the Launcher starts its
  `watch()` beside the game (Launcher option `box_scores`, on by default). Every 4 seconds it reads the block where
  the last box was (a few KB), else scans the 64 MB region; when a box leaves memory, or the game closes with one
  up, the last one seen with 9+ innings is kept, newest first, in `league news/box scores/live.json` (200 kept).
  `news05.live_boxes` matches each to a game of the save by roster keys (which club is which), the line score and
  the runs, so a quit or exhibition game never shows; `gather_boxes` merges saves-difference boxes, the kept
  snapshot `<sid>-last.json` and live boxes (live wins: it has the batting order) into `<sid>.json`. Stat 2 (4 bytes) is fielding: putouts (bits 0-10, about the outs: not
  checked closely), errors (bits 11-16: each fielder's add up to the line score's E, 3 games), assists (17 on, not
  checked); the reader keeps the errors (`err`: [[player, errors]] a side). There are three sets of the seven stats (then two
  "IG Career DB"): the game, the season so far (every field checked against the save's season totals: that fixed the
  triples, at bit 32, and the sacrifice flies, bit 64; the season set is refreshed only for a game you play) and
  another season. The pitching record has the saves at bit 48 (the reader marks an "S"); the pitcher splits a second
  walk at bit 23. The pitchers' entries (+0x84) hold, after the key, the inning he came in, the inning he left (0:
  finished) and his club's lead as he left, a byte each (`pen`: exact blown leads, mid-inning changes too). No pitch
  counts anywhere in the block. The watcher keeps a box when another game takes its place (a simulated day) as well
  as when it leaves memory. While you play, the watcher also sets each look at the box against the one before
  (`boxwatch05.Moments`): when a club's runs go up, the inning, the score before and after, and the one hitter whose
  RBI went up (his play from his line: HR, 3B, 2B, 1B, walk, sacrifice fly, out); a run with no RBI waits one look for
  it, then stands with no hitter. Each look is compared only with the one before, so a play is never counted twice; a
  watcher started mid-game has the plays from then on. Kept with the box as `moments`; League News reads the walk-off
  hit, the hit that put the winners ahead for good (sixth inning on) and grand slams from them. Simulated games go by
  too fast for it. League News also keeps `<folder>-ledger.json` beside the box scores: each month's newest
  season lines ("months", for Players of the Month), the players of the week and month named ("honors", for the
  player pages), the season's preseason picks ("predictions", graded after the season) and who the form story listed
  ("form", for its callbacks). It's also the dynasty's archive of what the game lets go of (`archive_season`):
  "seasons" ({year: standings {club: [W, L, division]} (the last regular-season ones; in the postseason from the
  regular season's backup), postseason [series: name, round, league, top, other, wins, winner, mvp], champion,
  runner_up, champion_roster, awards {league: {prize: [player, club, why]}}, feats (the big games' heads), injuries
  (big-league, 15 days or more), h2h {"a-b" (the clubs, a < b): [a's wins, b's wins]}, the regular season's meetings
  for the head-to-head history in previews, norms {league: {obp, slg, era}} (the league's lines that season, for OPS+
  and ERA+ once the history has lost players)}), "lines" ({player: {year: {"b<club>" / "p<club>": the season's line
  with that club, in news05.LINE_BAT / LINE_PIT's order}}}: every player in an archived trade or a recorded deal, so
  the look-back stories outlast the player history's 16 seasons), "trades" (every one seen) "names" (each archived player's name, for when the
  database no longer has him) "fa_picks" ({year: {player: the club the free agent board picked}}, graded once
  he signs) and "contracts" ({player: [deal]}, `record_contracts`: each deal's first season, club, pay, years and kind
  ("signed", "re-signed", "extended", "renewed"; null for one already running when League News first saw it), and
  "now" when a trade moved it; a new deal also keeps "old" [the pay, seasons left and club of the deal it replaced],
  "svc" and "live" (seen during the season), for its story). "edits" ({player: {day, contract [pay, years], ratings
  day}}): the Save Editor's changes. A contract set there is recorded once seen as a deal already running ("edited",
  no story), and the scouting reports leave out a player whose ratings it changed after the backup they compare with.
  "positions" ({player: the position code the save lists him at}), "seconds" ({player: his secondary position's
  code, null for none}) and "position_moves" ([{player, old, new, day, season, team, live}]; a new secondary position
  with the position unchanged adds kind "second", was_second, second): a change in the listed position (a move made in the game; left to center field doesn't
  count) is a move, told as a story; the first sighting is only recorded. A deal is new when the pay changes or it runs longer than the old one would; the save
  itself keeps only the current pay and the years left. "contracts_seen" is the newest [season, day] read, so an
  older save never rewrites it. League News' History page and the team pages' Through the years read it, and its
  callbacks (division-title runs, repeat award winners, postseason rematches). The second game of a doubleheader is keyed (day, home, away, 2) and stored with
  `dh: 2`. A box is used only
  when its runs add up to its game's score in the save being read (a game replayed from an older save, or boxes
  from a save since loaded over, never show; the file keeps them, and a fresh box that fits replaces a stale one).
- The PC version's layout, from tywiggins's BoxScoreExtractor v2.1 (2007; its .NET code read, not run): the box
  score hangs off EA's heap block named "attrib.dat", the game's state 0x231420 into it: line scores away
  +0x15A44, home +0x16890 (the Xbox build's team blocks have the same 0xE4C gap), 25 box lines a side (12 bytes,
  bit fields 8, 9, 2, 6, 6, 8, 8, 7, 7, then 6, 6, 6, 6 from byte 8), the at-bat history in 28-byte records,
  result codes 0 not completed, 1 reached on an error, 2 fouled out, 3 flied out, 4 grounded out, 5 fielder's choice,
  6 double play, 8-11 single to home run, 12 walk, 13 intentional walk, 14 hit by pitch, 15 strikeout, 16 sacrifice.
  The Xbox build's offsets from "attrib.dat" don't match: it's found by the stat objects instead.
- `memdump05.py` (`Capture-Memory.cmd`) copies MVP05.exe's emulated RAM and the newest save into one zip, read
  only. Captures: "before" (season screen, just saved), "boxscore" (your game's box score screen), "after" (season
  screen after that day, saved), "simday" (one more day simulated, saved).

## 4. Converter files (`lib/`)
`gc2xb_v0.py` (driver: replacement list applied back to front), `tablesconv.py` (tagged tables, header,
org/team-season records), `postconv.py` (schedules, user section, after-schedules section, history merge),
`histrow.py` (history row layout), `rosterblock.py`, `teamconv.py` + `team_bitmap.json`, `mgrconv.py` /
`manager_conv.py`, `player_conv.py` / `packe_decomp_layout.py`, `bitconv.py` / `fitstruct.py` +
`packstructs.json` / `allbitstructs.json`, `structconv.py`, `sched_conv.py`, `containers.py` /
`gc_checksums.py`. `hist_conv.py` is used only to parse history groups. Its learned bit map (`hist_maps.json`)
is superseded by `histrow.py`.

## 5. Xbox -> GameCube (`mvp_xb2gc.py`, `lib/xb2gc.py`)
Every section is converted with the inverse of the GC->Xbox rule. A GC dynasty `.gci` is the template for
the kept pieces (GC pad bytes, the per-dynasty word, the object block in 3.5) and for the memory card header.
History keeps the last 6 rows per player, as GameCube does. The stream-end marker value is its own offset + 4,
and the filler after it is `BB` at even and `55` at odd payload offsets. Checksums [0]/[1] are recomputed
(`gc_checksums`). Checks:
- Round trip GC -> Xbox -> GC on the three KC saves: identical up to the history section, except the
  template-kept pieces.
- History differs because GC->Xbox fills in older real-life seasons from the Xbox template. The GameCube save
  had already dropped them; KC had dropped them for 828 players.
- The fresh Xbox template, the native Houston 2006 dynasty and a converted save all built valid .gci files,
  and the GC->Xbox converter reads each one back.
- In-game test in Dolphin: works. The KC round trip, the Astros (native Xbox, 2006) dynasty and a renamed fresh save all load.
  Renaming needs the s32 at 0x2084 recomputed: without it the game says the file is corrupt.

## 6. Open items
- The 9 values in 3.5, s27/s28 and f15 in 3.7, and the per-dynasty word in the 1 KB block are unidentified.
- Only mid-season saves are tested. The game does not save in the offseason; playoff saves are untested.
- The team table map (`teamconv`) is learned, not from a struct: bits that were constant in the fresh pair
  are written as 0. No visible problem so far.

## Player mood (the Current Contract screen)

The screen's status ("MLB Everyday", "AA Ace" ...) is the player record's f32 (the game's player field 0x32, read for
the screen at 0x208A95): a hitter's is league * 4 + (0 Indispensable, 1 Everyday, 2 Situational, 3 Backup), a
pitcher's league * 5 + (0 Ace, 1 Starter, 2 Spot Starter, 3 Closer, 4 Relief), league 0 MLB, 1 AAA, 2 AA, 3 A (the
names are FEENG.LOC 0x3F47-0x3F4E, 0x4E3F; leagues 0x3FB7-0x3FB9, 0x5A1A). Checked against 86 of the 88 screens of the
2007-07-31 Royals save (the 86th, Harvey, f32 Situational, the screen Everyday). An earlier pass missed it.

Happiness (default.xbe 0x474BF0; the debug lines DBGHAPPY1-7 at 0x23E8E8 name the parts; news05.happiness has it
all): four parts, individual, team, role and contract, each scored out of 25 (24 for the first and the role).
- Weights: by the player's f1B (0-3), a row of 0x636098: individual, team, role, contract = 0.3/0.05/0.3/0.35,
  0.3/0.15/0.3/0.25, 0.25/0.3/0.25/0.2, 0.25/0.4/0.2/0.15. Before his club's 15th game the team, role and contract
  weights slide from 0.2/0.2/0.4 (0x6360DC) to his row. The individual weight is his row's times how much he's
  played at any level this season, full from 4 games pitched or 50 plate appearances (0x45F780).
- The role part scales the individual and team parts: times 0.5 + 0.5 x role / 25. The total is the weighted sum
  over its most, made 0-100. On his club's trading block (the team block's three keys at +0x1D4, 0x448400) it moves
  15 toward 50 (0x474EF2). Clamped 0-100.
- Role (0x45FBA0): the status he expects (f32) against the one his playing time earns, on the same scale. Before 15
  games, 13. A hitter's (0x45FA40) is from his plate appearances a team game (the game's stat 11, AB + BB + SF):
  over 4.2 Indispensable, 3.5 Everyday, 2.65 Situational, 1.35 Backup; under that, a league down after 20 games. A
  pitcher's (0x45FAD0), by each 20 team games: in the rotation, Ace if his starts keep up (1, 4, 8 ... 32,
  0x5AF174), else Starter; out of it, Starter, then Spot Starter by starts (0x5AF17D, 0x5AF186), Closer at 0.2 save
  chances (saves + blown saves) a game, then Relief by innings (more than 0x5AF18F: 16 by the 40th game), and below.
  Earned Indispensable/Everyday or Ace/Starter: 24 whatever he expects; else expected - earned: 2 or more 24, 1 18,
  0 13, -1 8, -2 or less 0. The batting order doesn't count.
- Individual (0x4741D0), graded by 0x1D29C0: x expected, h = f x; over x + h 24, over x + h/2 15, under x - 2h 0,
  at least x - h/2 12, else 9. A hitter against his ratings (contact and power the average of the two hands, 0-1):
  home runs against (0.4586 power - 0.1627) x hits, f 0.1, 25%; his average against 0.2858 contact + 0.0395 (f 0.04:
  over 4% more 24, 2% 15, 8% less 0, else 12), 65%; steals against (0.2548 speed^2 - 0.0555) x (H - (TB - H) / 4 +
  BB), f 0.1, 10%; RBI against last season's are graded too, weighted 0. A pitcher against last season's line
  (the season table's mode 0) as much of it as his club's games / 162 (10 wins, 10 saves or 100 strikeouts when
  it's 0; ERA 4.2): by the role his playing time earns, a Closer saves 60% (f 0.3), strikeouts 20% (f 0.1), ERA 40%;
  Relief strikeouts 40% (f 0.15), ERA 60%; anyone else wins 40% (f 0.2), strikeouts 20% (f 0.1), ERA 40%. ERA is
  all or nothing: under last season's by less than 15% (25% for Relief) 24, else 0 (the code negates the other marks
  wrongly, so the middle grades never happen).
- Team (0x45F910): before 15 games 13; else by the club's winning percentage (over .600, .550, .500, .475, .425,
  .375, else: 0x6360E8) in the row of its expectation (the team record's field 0x37: word 3 bits 29-31, team table at
  payload 0x1B3F, 0 expected to win ... 5 rebuilding; rows at 0x5AF10C), plus 0-10 from your own club's last game
  ([[db+4]+0x200], its grade 0-255 from 0x1BDD20, the HappyTrack log's "Grade"; +0x201, whether you won; set at
  0x1D078E each game day): grade under 4 lost 4 won 6, 4-6 lost 2 won 8, 7 or more lost 0 won 10 (0x5AF104); 8 for
  a minor leaguer. Kept in memory, not the save. So every big-leaguer's mood moves a little with your last game.
- Contract: f34 + f35 + f36, set when he signs (0x1B7F20, from the deal, what he asked and the least he'd take):
  f34 his pay (2 what he asked or more, 17 points; 1 between, 9; 0 at or under the least, 0), f35 the years (2 as
  many as he asked, 4; 0 fewer, 0), f36 the promised role against the one he'd take (2 the same; each step bigger
  +1, smaller -1, 0-4 points; 9-12 give 8-24 but aren't set there). Most players are 2, 2, 2 (23); the screens'
  "vastly underpaid" (Webb) is 0, 0, 2.
- The player record's fields by the game's names: the playerattrib_ strings (0x59DDAC on, last first) are
  fields 0x00-0x36 in order (0x05 primary_position, 0x16 starpower, 0x18 salary, 0x1B personality, 0x1E injurytype
  and 0x34-0x36 the contract adjustments, as already found). So 0x1C is playedtoday and 0x1D energylevel, 0-100,
  100 rested: everyday players 91-94 in a season, a starting catcher 70, bench players 100. Pitchers have it too,
  apart from their stamina left (the pitching record's bits 167-173). `Editor.energy`.
- A created player (`Editor.create_player`): the worst free agent's record of his kind (`worst_free_agent`: the lowest
  0-1 value; a pitcher's record has a pitching line, a hitter's none), every table line but the ratings' cleared, his history group gone,
  f07 2 (as every player outside the database has), f16/f17 (stars, prospect) 0, no contract, f1D energy 100,
  f34-f36 2, 2, 2; then named, placed and rated. Signed, and read back by the Save Editor and League News.
- In a contract talk (0x462C35) the role a player asks for is capped at his status while he's under contract.
- Team chemistry (0x474FB0): the club's players' happiness, each counted by (star level + 1)^2 (his field 0x16, f16:
  a 5-star counts 25 times a 1-star); 70 with no players. It's EA's "Team Chemistry". It matters in games (0x1B5940,
  0x1D159A): your club's (and only yours; CPU against CPU gets none) becomes (chemistry / 100 - 0.5) x 2, -1 to 1,
  and at the game's start (0x1D1180, 0x1B4870) ratings in the in-game copies are made x (1 + that x 0.07) for your
  club and x (1 - that x 0.07) for the other, up to 7% either way: a pitcher's (position 0 or 10, from the copy of
  his record at [team+0xC8C]) five pitch controls (fields 4, 9, 14, 19, 24 of the pitching copy at [team+0xC64]), a
  hitter's contact and power against both hands (fields 0 and 1 of the per-hand copy at [team+0xCB4]). Nothing else. EA's debug menu can fake it ("Fake Game Impact", 0x6572A4/0x6572A8). HappyTrack (0x49D4F0 starts it,
  0x49D640 records a day, called from 0x4A2280) keeps your MLB, AAA, AA and A clubs' chemistry and winning
  percentage and your last game's grade each day; the debug lines on the Current Contract screen are the byte at
  0x65829E. MVP05-Plus hooks 0x1B4870 (its argument is that -1 to 1) to scale it for the *Team chemistry's effect*
  setting; the game's Team Chemistry Effect option ([[db+4]+0x1F8], text 20414) still turns it off altogether.
- f1B is spread evenly over 0-3 (3,225 players in the 2007 save: 790/810/813/812) and kept from season to season:
  the game seems to deal it at random, and never shows or names it. MVP05-Plus calls the rows Contract first, Role
  first, Balanced and Team first.
- What a player asks for (0x462720, a contract talk): his age (capped 44; 18 with no salary), star level, value
  (0x1BFC20) and position; a price from his value (0x44BB80), and the asking price his pay now + (that - his pay) x
  0.55 for a pitcher, 0.27 for C/1B/2B/3B/SS, 0.41 for the rest. The least he'll take is the asking price less
  (0-3 at random + 0/2/4/7 by his f1B) percent: a contract-first player gives up the least, a team-first one up to 10%.
  Under contract and not a free agent, neither is under his pay now. Rounded to the salary steps, capped at step
  0x2143. The units: 100 + 33 x the salary step (f18), so 100 is $100K and 8515 (0x2143) step 255, $25.6M; his pay
  now is 33 x f18 + 100, and the ask and the least go back to steps by (units - 100) / 33, cut down. The price
  (0x44BB80) from his value v (0-1, 0x1BFC20): pitchers (position codes 0 and 10) e^(8.5 - 0.0000055 x d^2) with
  d = 1200 x (1.1 - v); C/1B/2B/3B/SS (1-5) e^(9.5 - 0.1837 x sqrt(d)) and the rest e^(9 - 0.1475 x sqrt(d)), both
  with d = 1200 x (0.95 - v); d kept to 0-1200, the price to 0-8515. An infielder's price drops faster than an
  outfielder's as his value falls; a pitcher's barely moves until his value is well down.
  The value (0x19B400, its inputs gathered by 0x1BFC20): each rating as a share of its top (the tables' own tops,
  0x19F790/0x1A1580/0x1A2C50: 100 for contact, power, speed, stamina and control, 101 for fastball velocity, 15
  for the 0-15 ones; bottoms all 0), plus 0.025 x (star level + 1), capped at 1. Contact and power count right-handed
  pitching twice: (2 x vs RHP + vs LHP) / 3. By position (case table 0x19B6E8):
    C: contact 0.25, power 0.3, arm + accuracy 0.15 each.
    1B, LF, DH: contact 0.4, power 0.45.
    2B, SS, CF, IF, OF, UTIL: contact 0.3, power 0.2, fielding + accuracy 0.1 each, speed 0.15.
    3B, RF: contact 0.3, power 0.3, fielding 0.1, arm 0.15.
    SP: fastball (control + velocity) / 2 x 0.25, stamina 0.3, other pitches 0.3.
    RP: fastball 0.3, other pitches 0.35, stamina 0.2.
  "Other pitches" is the average of (movement + control) / 2 over pitches 2-5, stopping at the first empty one.
  Velocity and the other pitches' speed don't count. `news05.contract_value`, `contract_price`, `contract_ask`.
  The years from contract.csv's table by age and star level (0x636294-0x63629C), and the role he asks for and
  the least he'll take from 0x462550 (by star, age and the club's field 0x36), capped at his status while he's
  signed (0x462C35).
- The org record's fields (the 84-byte records at payload 0x477), by the game's names (0x5A228C on, last first):
  0 team_mlb, 1 team_aaa, 2 team_aa, 3 team_a, 4 mlb_manager, 5 minors_manager, 6-13 its coaches, scouts and
  trainer, 14 is_franchise, 15 numyearsin, 16 tieratstart, 17 dailytrade, 18 cpu_accepted_trades (counted at
  0x495C00 when a CPU club takes a trade), 19 tradecount, 20 spring, 21 budget (s21), 22-25 penalty1-4, 26-33
  frangoal1-8, 34 completekeygoals.
- How a CPU club judges a trade offered to it (0x496710 -> 0x495350, which returns 9 to take it). Only with the
  dynasty's Fair Trades option on ([[db+4]+0x1E0]); with it off, any trade that leaves both organizations legal
  (0x45E090) goes through. The trade record: side 0 (the offer, the user) players at +4 (count byte +0x10, club
  +0x14), side 1 (the CPU) at +0x18 (count +0x24, club +0x28). In order, the first that fails gives the code:
  0 a side offers nobody; 1 a player in it is injured (his f1E); 2 0x1C0420 (not worked out); 3 with Budgets on
  ([[db+4]+0x1E4]) a club would go over its budget room (0x1C1090: budget s21 x 100000 + 100000, less its players'
  pay (0x1C0E10) and, in owner mode, its staff's (0x1C0C90)) with the pay coming in less the pay going out, so its
  payroll after over its budget (even when the trade cuts it); in owner mode the user's own club is skipped;
  4 not enough value; 5 its best player for less. The value: each player's worth (0x44E380, from his record in the
  club's list built by 0x4928C0, 52 bytes from +0x50: key, value 0x1BFC20, age (days since birth / 365), pay
  (0x1AC660 of f18), f19, star f16, ...), with the CPU club's payroll tier s (the team record's field 0x36, word 3
  bits 26-28, team_tier_payroll 0-5) and k = (5 - s) / 5:
    worth = w x (1 - pay / top pay) + w x (1 - 0.04 x (age - 19)) + value^2 x (0.7 + 0.1 k) + 0.0125 x star,
    w = 0.1 - 0.05 k.
  It sums what it gets and what it gives (less 0.05 for each of its own players on its trading block, the three
  keys at its team record +0x1D4). A side taking more players than it sends also gives up a roster spot: the first
  player on its own list x 0.8 (one for two), 1.35 (one for three) or 0.55 (two for three), added to what it gives
  (for the CPU) or to what it gets (for the other side). It takes the trade when what it gets less what it gives is
  over -0.03, but with more than one player on a side only if the best it gives (before the trading block's 0.05) is
  no more than 0.1 over the best it gets. `news05.trade_value`, `cpu_takes_trade`; the Save Editor's Trade tab.
  Trade Finder (`editor05.find_trades`) searches the trades that pass, three a side at most, the same number
  each way (the editor's trades swap roster spots, a farm player's too).
- A roster block's pitching staff (after its key list: o + 300 + 4n) is five role lists in the order SP, LR, MR,
  SU, CP, each (room bytes: 5, 3, 4, 2, 1; u32 count; u32 (the SP's next starter, else 0); count slot bytes): its
  length goes with the counts, and every pitcher on a roster has a role in the saves read (11 on a big-league
  club: 5, 2, 2, 1, 1). A trade of a hitter for a pitcher (MVP05-Plus `repair_block`) rebuilds them: roles keep
  only pitchers, the starters and the closer refilled first (from the club's other pitchers, then the bullpen), the
  rest in MR, LR, SU while there's room; each of the four lineups' gaps from the bench (the best fit for the
  position), its pitcher's slot (byte 0) to a starter. The bytes after a role list that changes length move, the
  stream's end marker (its u32 is its own offset + 4) moved with them and the 0x55/0xBB filler (0x55 at even
  offsets) keeping the length. In a trade between two clubs the moves cancel out by the end of the rosters.
  Checked on 882 roster blocks in 7 saves (dynasties and an owner mode): the counts vary as the game writes them
  (LR 0-3, MR 1-3, SU 1-2; big-league clubs 5,2,2,1,1, 5,3,2,1,1 and 5,2,3,1,1), 39 blocks have a pitcher with no
  role, the room bytes always repeat the list (zeros after), the u32 after the count is 0 but for the SP, and so the
  rosters' end, and everything after it, already sits at a different offset in each save: the game reads the rosters
  in order. A lineup's slot bytes (+0, 10: P, C ... RF, DH, 255 without the DH) point anywhere on the 25 (in 552 of
  2,016 lineups they aren't the 0-7 pattern), and its three ints at +36 are positions from its batting order, not
  slots. A trade that moves the save's end (a farm team's unassigned pitcher given a role) read back the same in the
  Save Editor, League News and every player's ratings, and went to a GameCube owner mode and back.
  Roster saves end the same way (one stream end marker, its u32 its own offset + 4, then about 1,100 bytes of
  the filler), so the same trades work there.
  The dynasty options by their storage at [db+4], u32 each, 1 on and 0 off: 0x1D8 Trade Deadline, 0x1DC CPU
  Initiated Trades, 0x1E0 Fair Trades, 0x1E4 Budgets (the one trades check, 0x495492), 0x1E8 Budgets again (owner
  mode's: owner saves have 0x1E4 0 and this 1), 0x1EC Financial Advisor, 0x1F0 Rained Out Games, 0x1F4 Energy
  Level Effect, 0x1F8 Team Chemistry Effect. From the settings menu (0x4F2F00): each item holds its setting number
  (+8) and its feeng.loc label (+0xC: 15502 Trade Deadline, 4080 CPU Initiated Trades, 4050 Fair Trades, 15503
  Budgets, ...), and 0x4C79E0 maps setting 21-26 to 0x1D8-0x1EC, 30-32 to 0x1F0-0x1F8. In the save: the object's
  serializer (0x19E990, vtable 0x5AE724) writes it at the payload's start, 13 ints in, so these are payload
  0xF8-0x118, then the two bytes 0x200/0x201 (your last game's grade and whether you won) at 0x120 and the mode's
  name ("Dynasty Mode", "Owner Mode") at 0x122. Every dynasty save checked has them all on. `Editor.options`.
- EA's debug menu (strings at 0x5BB2CC on) also fakes the owner mode's owner rating, payroll, fan happiness and the
  attendance of each part of the park (luxury boxes, outfield, field, upper and lower deck); those formulas aren't
  worked out yet.
- This season's big-league pitching (tagged table 21; table 18 last season's alike): 12 bytes a pitcher by his row in
  the 1800-entry key list: G bits 0-7, IP 8-16, thirds 17-18, W 19-24, L 25-31, R 32-39, ER 40-47, SV 48-54, blown
  saves 55-60, starts 64-69 (checked against the history of 324 big-league pitchers: news05._pitch_now). The
  history's word 3 past the saves is filler in this season's row.

## Fielding / Running ratings (the Edit Player screen)

Player record fields, each 0-15, shown as 0-50 by tens and then 55-95 by fives, 15 as 99 (6 is 55; 15 read 99 on the screen): fielding f10,
range f11, throwing strength f0E, throwing accuracy f0F, durability f12, stealing aggressiveness f14, baserunning f15
(speed is f0D, 0-100 as shown). Checked against the screens of 25 Royals in the 2009 Opening Day save: every value.
f0C is bunting and f13 plate discipline (the game's names, playerattrib 0x0C and 0x13), not on this page.

## Pitch types and movement

Each pitch's type nibble: 1 changeup, 2 curveball, 5 sinker, 6 slider, 7 splitter, 8 two-seam fastball, 10 circle
change, 12 knuckle curve (the Pitcher Ratings and Pitching Attributes screens of seven Royals, 2009 Opening Day save).
The same codes as database.big's pitcher.dat (the pitch kind every five columns from 8; 1,226 of 1,430 pitchers
alike in a 2008 spring save), whose pitchers name the rest: 3 knuckleball (Wakefield, Sparks, Niekro, Wilhelm), 4
screwball (Spahn, Marichal, Mecir), 9 cutter (Rivera, Maddux, Buehrle), 11 forkball (Nomo, Hasegawa, Trachsel), 13
palmball (Halladay, Palmer, Paige). 14 is the slurve, from the Trade Players cards of Matt Clement (sinker, slider,
slurve: 5, 6, 14), Chad Bradford (changeup, sinker, slurve) and Brian Fuentes (changeup, curveball, slurve) in the 2009
save; in the list order the save keeps. Movement is the low 4 bits at the pitch's own offset (64, 89, 114, 139), 0-15 on the
same scale as the fielding ratings (8 is 65). The card's overall for a pitch is about 36.8 + 0.311 movement + 0.274
control + 0.021 velocity (within 3 points for all 24 pitches).
The 3 bits over it (+4) are the way the pitch breaks (the database's pitch "description"; fields 5p + 3): 4 straight
down, and mirrored by hand for every type, d for a right-hander 8 - d for a left-hander. Most right-handers' (a roster
save's 3,790 pitches): changeup, curveball, splitter, sinker, knuckleball 4; slider, slurve, circle change 6; cutter 7;
two-seamer and screwball 3. Never 0 for a curveball, knuckleball, screwball, sinker, slider, splitter, two-seamer or
cutter; the game's made-up rookies have 0 for the rarer types. No screen shows it. The Save Editor wrote it 0 until Beta
4.2; it now keeps it, and puts back (`Editor.settle_breaks`) the pitchers it was wiped from.
- In the game (Xbox): 0x7BCB0 makes a pitcher's list of pitches for the game, reading each one's five fields by the
  table in 0x8FB50 (type, control, movement, velocity, way). The way becomes an angle: 0 stays 0, else 300 + (60 - 300)
  x (way - 1) / 6 degrees (floats at 0x62CFC4). 0x78280 then gives the break: (up x cos + side x sin) x (least + (most -
  least) x movement), least and most the pitch type's (0xA7C10's record, +0xC and +8), x 0.00056 (0x591A14); none for a
  knuckleball (type 3). So 0 is a full break straight up, not "none": it's right for the fastball alone.
- Rookies' ways are 0x449700 (type, hand): changeup, knuckleball, sinker, splitter 4; curveball 4-6 (left 2-4);
  screwball 2-4 (left 4-6); slider 6 (2); cutter 7 (1); two-seamer 5 (3); any other type 0. Two slips of EA's: a made-up
  pitcher's circle change, forkball, knuckle curve, palmball and slurve break straight up, and his two-seamer runs to
  his glove side (real right-handers' are 2-3, to the arm side). rookie_pitches (Dynasty Adjustments, off by default)
  puts both right for new ones (hooks.cpp: circle change and slurve 6 or 2, forkball, knuckle curve and palmball 4). On
  a console (consolepatch.py) all five are 4: GameCube 0x805495DC (also called for the fastball, type 0, which keeps its
  0), PS2 written out four times in the maker (0x6F2660, 0x6F2810, 0x6F29A4, 0x6F2B38).

## Retirement: player keys recycled (MVP05-Plus)
A retired player isn't flagged anywhere: over the winter the game gives his key, and his 60-byte record, to a player
of the new draft class (KCR: 367 keys between the 2007 World Series and the 2008 spring, 332 the next winter; Tim
Wakefield's key is Matt Wall's by 2009, his record's name bytes "Wall\0ield" over "Wakefield"). Undrafted players it
lets go go the same way. The new player keeps the key: the database's row for it is then someone else (970 of its
keys two seasons in, every one with a different birth date in the save; `news05.Database.bind`). 25 records are
blank ("Default Default", born day 11689) in every save. Free agents are simply the players on no roster block, with
no contract (f19 0).

## 5. Roster saves (the Dynasty/Roster/Owner Save Editor)
- An Xbox roster save's payload (936,960 B) is the same player tables as the first part of a dynasty's payload, 734
  bytes earlier: the tags, key list, 60-byte records, rating tables and pitching records all read the same
  (editor05 on the MVP-Roster-Toolkit-Native's Xbox and PC templates: Pujols 98/93 vs LHP, speed 59; Santana's
  four pitches). The record's ratings and contract part is zeroed in some PS2 roster saves (MVP05Rosters-20260905).
- Its 126 teams start at 0x35F8 (a u32 126 before), each a dynasty roster block's shape with a 44-byte tail (no
  trading block or injured list); the walk ends at 0x12E69 (the toolkit's FORMAT-REFERENCE). The first 30 are the
  big-league clubs in the franchises' order (each checked by its players' clubs). Signed as rosters05 signs.
- A name: record bytes 8-19 (first) and 20-35 (last), as the layout reads it, Latin-1 ending in a 0. The key
  isn't made from the name.
- Blocks 124 and 125 are EA's hidden bonus teams (Burnaby Argonauts, Chimaera). They borrow players: most are on a club
  too, and one on neither a club nor a contract is a free agent (Kalinowski, only on 125 in ST08, was signed by a
  CPU club by 2H08). Eleven of 125's are Legends, always the same keys (`news05.LEGENDS`), never free agents. A new
  dynasty's and a roster save's 38 others there (Delgado, Ordonez, Alomar ...) hold 1-year contracts: whether the
  game offers them before those run out isn't known.
- A free agent: a named player on no team and (in a dynasty) no injured list; nameless records are the game's
  spares. A signing in the game is one roster move in 3.5's log (player, the club's key, day); a release isn't.
- Lineups and the pitching staff (a block's start, dynasty and roster save alike): four 48-byte lineups (vs RHP with
  DH, vs RHP without, vs LHP with, vs LHP without): bytes 0-9 the roster slot at P C 1B 2B 3B SS LF CF RF DH (255
  none), 10-11 55 BB, 12-47 nine i32 positions in batting order; P is the day's starter. After the second key list
  the five roles SP LR MR SU CP: a fixed array of 5/3/4/2/1 slots (active first, then 0), u32 count, u32 (0 but
  the starters': the rotation's slot that starts the next game, one on a game: games played + 1, mod 5, for 29 of
  30 clubs in four saves of a season, and 1 in spring), count slots. A count is a length in the save: roles are refilled, never resized.
- The team directory (u32 126, u32 126, 126 x (key, index, index); at 0x154B in a dynasty) names each block's team
  by its index: Angels 0, Royals 7, AL/NL All-Stars 30-31, the River Cats (AAA) 60. A club's farm teams are the
  blocks from 30 on whose team the database puts in its organization. A call-up in the game is two roster moves.
- The rest of a player, as MVP-Roster-Toolkit-Native's database_layouts.json has it (record bits on the record as
  kept, not turned; the vs-LHP and vs-RHP rows are tables 9 and 10; the pitching record's bits are ours less 32):
  checked against 1,600 players' known fields, and by sense (Pierre's bunting 15, Pettitte's pickoff 15).
  Left + center + right is 100%, and fly balls + line drives + grounders + home runs is 100%.


## The game's league news: MVP Inbox and awards (Xbox default.xbe, MVP05-Plus, 2026-12-19)
Read off the code; nothing here is used by League News yet (news05.awards keeps its own formula).

**MVP Inbox.** One manager object, made at 0x492E70 and kept at the main database object (0x657288) + 0x30, holds
one generator per message kind (vtable, inbox text; slot 16 of each vtable writes the text): +4 MVP/Cy Young race
(0x5B2368, 7543-7544 / 7729-7731), +0xC unhappy player (0x5B2488), +0xD4 series scouting (0x5B24D0), +0x18C stat
races (0x5B2560, 7541-7542 / 7727-7728), +0x1A8 front office (0x5B23B0), +0x1B0 fans and spam (0x5B2518), +0x1B8
minor league pitcher/batter of the month (0x5B23F8), +0x1C0 trading block (0x5B2638), +0x1C8 big trades (0x5B2680),
+0x1D0 injury update (0x5B26C8), +0x1D8 injuries and suspensions (0x5B2710), +0x1E0 locker room mood (0x5B25A8),
+0x1E8 call up / send down (0x5B2440), +0x1F0 prospects (0x5B2758), +0x1F8 hot minor leaguers (0x5B27A0);
welcome 0x5B25F0. Inbox text 7500-7843 (subjects 7520-7582, fill-ins 7600-7662, bodies 7700-7802).
- The day's events go through 0x49C3E0(event, ...). The day code (0x1D1D30) sends event 2 every day, then one by
  weekday (table 0x5AEB4C, Sunday first: 6, 3, -, 4, -, 5, -), then 9 on a month's last day, 7 on the 15th, 8 on
  the 20th. Event 1 comes from 0x1D0649 (around the games).
  - 1: stat races for both clubs of the game, through September 14 (a player taking the league lead or reaching a
    round number first: HR, RBI, SB, AVG, two more batting counts, SO, W, SV); front office and fans checks.
  - 2: series scouting, the queued messages.
  - 3 Monday: unhappy players (not in April); prospects at the month's odds.
  - 4 Wednesday: unhappy players.
  - 5 Friday: hot minor leaguers at the month's odds; unhappy players (not in April).
  - 6 Sunday: from August, the MVP and Cy Young race update.
  - 7 the 15th: locker room, front office, fans (30% chance).
  - 8 the 20th: locker room, call up / send down.
  - 9 month's end: race update (through July), call up / send down, locker room, injury updates, minor league
    pitcher and batter of the month (April-August).
  - The month's odds (0x49C509): January-April 0, May 30%, June 40%, July 60%, August 80%, September 90%, later 0.
- The race update covers the user's league only (filter 0x70000007 AL / 0x70000038 NL): the Cy Young leader is the
  top of the Cy Young engine (below) over starters and relievers; the MVP leader the top of the MVP engine. A
  pitcher leading the MVP race gets the ERA/SO wording (7730).

**Award engine.** 0x4947E0(type, league filter, ...) ranks one award; 0x483600(category, ..., position group)
scores a position's players; 0x45D810 is the hitters' score. Types: 0 MVP (every position), 1 Cy Young (SP and RP),
2 Rolaids Relief (RP), 3 Rookie of the Year (every position), 4 Relief Pitcher of the Year (stored, not scored), 7
World Series MVP (from the last game's box), 8-14 Gold Glove P, C, 1B, 2B, 3B, SS, OF (three), 15-22 Silver Slugger
P, DH, C, 1B, 2B, 3B, SS, OF (three). Stats are this season's; W-L is his club's record; star is the record's field
0x16 (playerattrib_starpower, 0-4).
- Hitters (MVP, Rookie, Silver Slugger): R + RBI + SB + 100 x OBP + 100 x SLG + 10 x star + club wins. Qualify:
  PA (AB + BB + SF) at least 3.1 a club game (2 for the Rookie).
- Pitchers (MVP, Cy Young, Rookie): 50 x SO/IP + IP/3 + 100 x W% + 3 x SV + 10 x W - 50 x ERA + 10 x star + club
  wins. Qualify: IP at least the club's games (a reliever a third of them; a rookie half). The scale is the innings
  setting (0x1D5C00 +0x20, 9 normally).
- Rolaids: 3 x SV + 2 x W - 2 x L - 2 x pitching stat 8 (the season table's bits 7-12 of word 2: blown saves, it
  seems; the saves' history rows keep zeros there). No minimum.
- Rookie: under 30, and at most 30 big-league games before this season (a pitcher 15).
- Gold Glove: 1000 x fielding stat 1 (a rate: fielding percentage, it seems) + 5 x fielding rating (field 0x10) + 25;
  PA at least 2 a club game.
- Stat getters: batting 0x1C9A00 (0 HR, 1 RBI, 2 H - HR, 5 SO, 6 BB, 8 SF, 11 AB + BB + SF), 0x1C98E0 (0 G, 1 SB,
  2 CS, 3 R), 0x1C9BF0 (0 H, 1 AB, 2 AVG, 3 OBP, 5 SLG, 6 OPS); pitching 0x1CA0D0 (0 G, 1 IP, 2 thirds, 3 W, 4 L, 6 ER,
  7 SV, 8 and 9 the two fields after SV), 0x1CF1B0 (1 ERA, 2 W%), 0x1CA260 (2 SO). The season record is the
  history row's packing (3.6).

**What's kept.** The league's winners aren't saved: the Awards screen (0x498900) scores them when it opens. At the
season's end 0x498540 runs the engine and 0x45D600 keeps only the user's club's winners, in the manager's record
(0x6E0 bytes a manager, 0x481CE0: a count per award, Total Times Won / Last Winner, and team goal points).
- The award run itself: when the regular season ends (0x1CCD90, the dynasty's phase 2) 0x1C7430 picks every award
  (0x498900 by award and league) and adds one to each winner's count (0x1C3FB0, column 6 MVP ...), 0x498540 does
  the manager's record, the playoffs are set up (0x4970E0), and then this season's tables move to last season's
  (tagged tables 21-23 to 18-20, standings table 0 to the 4-byte halves table, the 64-game totals found at 0x1336D
  in a 2008 save) and this season's are emptied: they hold the playoffs from then on (0-0 for the clubs out of them).
- Every award call asks for table 1 (this season; ecx of 0x483600, the third argument of 0x48E590 and 0x4947E0;
  the club records 0x1ACF30 [db+0x60+4 x table]). So from the playoffs on, the Awards screen scores the playoffs:
  a club's games are its playoff games, a reliever with a few scoreless innings qualifies and wins (simulated on the
  2008 playoffs: Jerome Williams, 9 IP; Bobby Bath, 2.1 IP), and a club out of the playoffs has nothing. spy_jam's
  2006 Royals: Sheffield led every race update, then a pitcher nobody had listed won.
- MVP05-Plus (src/game/hooks.cpp, 0x48E590 and 0x483600 called from the award engine, the season's end or the Awards
  screen): once the majors' schedule in memory is the playoffs, spring training or a season with no game played,
  they're given table 0, the season just played and its final records.
- Short seasons (award_full_season, on by default): while the scoring runs, the counting numbers it reads (R, RBI,
  SB, plate appearances, IP, W, SV, SO, L, blown saves, the club's W and L) come back as if over 162 games, by
  return address in hooks.cpp; rates, the rookie test's games and every stored number unchanged. On the 64-game
  2008 save at the deadline the Cy Young leaders went from relievers (Durazo, Cordero; Gagne, Wagner) to starters
  (Silva, Zito; Perez), the MVP races barely moved.

**The League News screen (FLEAGUENEWS) and All-Star voting.** Its panels: Injury Report (0x4FC7A0, 0x4FD060),
CY Young Race and MVP Race (0x4FEB20: 0x494BB0 and 0x494BE0, the award engine's types 1 and 0, top five; "No
qualifiers" 13135), Votes (0x4FE040), League and Team Transactions (0x4D19A0), Farm Team Report and Rumor Mill.
- Votes: the All-Star standings by position (C, 1B, 2B, 3B, SS, OF, the 0xB group, SP, RP), five each, ranked by
  the All-Star score (category 0x17 of 0x483600, through 0x48E590); ties shown "T2". From the first Sunday on or
  after May 15 (13146 "Voting details will be available as of ..." before then). The VOTES column (element at
  0x5D8408) is written as an empty string (0x4FE635): the game never shows a vote count, only the order.
- Category 0x17: hitters by the hitters' score (R + RBI + SB + 100 OPS + 10 star + club wins) with 1.5 plate
  appearances a club game; starters by the pitchers' score with an inning a club game; relievers by the Rolaids
  score (3 SV + 2 W - 2 L - 2 blown saves) with a third of that. Injured players (days left, field 0x1F) are left out.
- The teams (0x494C10, league in ecx: 0 AL, 1 NL), picked on the All-Star Game's day (0x49C050 from the day code,
  0x1D1D31, when today is that game's date) into roster blocks 30 and 31 (0x1B9740): two each at C, 1B, 2B, 3B and SS
  (0x48E5F0: this season's leaders, the slots left filled from last season's tables, ecx 0), six outfielders (LF, CF,
  RF and the 0xB group, merged by 0x4712C0), five starters, and four relievers: the saves leaders, one a club
  (0x4833E0, this season then last), then the Rolaids score. 25 in all. Then their lineups (0x487A40) and the
  manager's field from the club with the best record (0x1ACF30 stat 5).
- MVP05-Plus: League News uses these (news05.game_scores, game_awards, all_star_votes; its own ranking beside them),
  and the in-game Votes column gets the score x 10,000 (hooks.cpp, 0x2DE8FD returning to 0x4FE640).
- Checked: the decoded rule picks 40 of the 42 position players and starters on the 2008 All-Star Game day save
  (ts/s/ASG08: AL 20 of 21, NL 20 of 21; the rule has Damon and Cintron where the game has others).

## Player progression (Xbox default.xbe, MVP05-Plus, 2026-12-21)

**When.** Once a year, when spring training ends, whatever the season's length: the dynasty's step 10 (0x49C990 -> 0x48F340). Ratings don't move
during the season or the offseason: in the test dynasty they change between ST08 and OD08 (2,145 players' contact vs
RHP) and between ST09 and OD09 (2,110), and not between any other pair of saves (2008 Opening Day to the 2009 spring).
Star power never changes (0 of 3,250 players over every pair).

**Who.** 0x48F340 builds the tables (0x44A350: progress.big's progbadj/progbinc/progbdec for hitters, progp* for
pitchers). Then only the user's organization (0x1ADF50(0), its MLB, AAA, AA and A clubs) goes through 0x486200 with
staff modifiers (0x449C00) and the playing-time penalty; every other player not hidden (playerattrib 0x0B), the 29
CPU organizations and the free agents alike, goes through with neither (0x48F6BB: no modifiers, penalty 0). A
pitcher uses the pitcher tables for all his ratings, hitting and fielding too.
- Seen in ST08 -> OD08 and ST09 -> OD09: the CPU clubs' hitters match the model with no modifiers; the Royals' don't
  (contact/power: big-leaguers 49% down against 36% modelled, farm 49% two or more up against 61%). Best fit for
  the Royals: modifier -10 to -20 and playing time -20 on every hitter. Their pitchers (stamina, fastball control)
  match no modifier, the same as the CPU's.

**One rating** (0x1D3800 / 0x1D3870 for the vs-L/R contact and power / 0x1D38E0 for the pitching ratings; the roll
is 0x460470, the size table 0x44A2D0):
- pct = 100 x (rating - min) / (max - min), the rating as a percent of its range (0-100 for contact, power and
  speed; 0-15 for the 4-bit ratings, so a 1-5 point change there is usually 0 steps).
- Age: this year less his birth year, 18-45 (older is read as 45). Star: playerattrib 0x16, 0-4 (the csv's 1-5).
- Direction: r = random + coach/100 (0 if below 0), then the age/star row's Down, Same and Up chances are added in
  that order, and the first sum over r wins. Nothing wins (r of 1 or more: only with a coaching bonus) counts as Same.
  So a bonus can't raise the Up chance: it turns Downs into Sames, and when Down + Same is under the bonus (an
  18-19-year-old's row is Up 1.0) it turns Ups into Sames too (a +20 coach leaves a teenager Up 80%, Same 20%).
  A penalty moves its size from Up to Down.
- Same: + trunc(random x 3 - 1), so +1 a third of the time, else 0.
- Up or Down: the size row by age and the rating's band (pct over 79, 59, 39, else the lowest), its three chances in
  order; r2 = random + playing-time/100 for Up, - playing-time/100 for Down (playing-time is 0 or less); nothing
  winning is the first group. Size = trunc(n x random) + n x group, n 5 for hitters (0-4, 5-9, 10-14: the csv's
  1-5/6-10/11-15 labels are one high) and 3 for pitchers (0-2, 3-5, 6-8). Up adds star / 2 (0-2).
- New rating = trunc(min + (min(max, 100) - min) x (pct + change) x 0.01), clamped to the range. In float32 the round
  trip loses a point for some values even with no change: of 0-100, 5, 10, 20, 23, 40, 43, 46, 49, 53, 59, 67, 73,
  80, 86, 92, 98, 99; of 0-15, 3, 6, 12 and 13. Seen in the saves: contact/power at those values ends a point down
  19% of the time against 8% for the rest; the 0-15 ratings at 3, 6, 12 and 13 drop 28-41% of the time against
  17-18% at every other value (so 85 and 90 fielding, range, arm ... slide to 80 on rolls meant to hold them).
- Checked: simulated with the stock tables, no modifiers and no penalty, the CPU clubs' hitters' contact/power
  changes match ST08 -> OD08 and ST09 -> OD09 (about half two or more up, a sixth down, sizes to +14, +16 with the
  star bonus).

**Playing time** (0x48F55E, the user's organization only): a hitter with under 30 plate appearances this season
(batting stat 11) gets -20 + 2/3 x PA; a pitcher with under 20 IP gets -IP. This season's tables are empty when it
runs (tagged tables 21-23 are empty in every spring and Opening Day save), so every one of the user's hitters gets
-20. The pitcher's lacks the hitter's -20 (0x48F5B7), so with no innings his is 0 (and one with 19 IP would get
-19). Speed and every pitch's velocity always get -100: the smallest group, up or down.

- Minor-league playing time exists, but not where the game looks: the season tables 18-23 are the majors' only, while
  the player history (FORMAT_NOTES 3.6) has every level's line (the 2008 season in the test dynasty: 872 big-league rows
  and 3,138 farm rows). A playing-time rule that should count the minors would have to read the history.

**Staff** (0x449C00, the user's MLB staff for his big-league club and his minors staff for the farm; org fields 4/5
manager, 6/7 hitting coach, 8/9 pitching coach, 13 trainer). Only owner mode has coaches and a trainer: a dynasty's
org records hold the same eight words there for every club, and its database.big has managers only; a key that isn't
found reads the table's default row (0x19AA20): each staff rating below 40 is -20, 40-60 -10, 61-70 0,
71-90 +10, over 90 +20. Which drives which rating:
- Hitting coach contact (field 14): contact and power vs both hands (its power, field 13, isn't used); bunting (15):
  bunting; discipline (16): plate discipline. A pitcher's contact and power always get -40.
- Pitching coach (its field names in the game are wrong past control): 13 control (every pitch's), 14 movement, 15
  velocity, 16 stamina, 17 pickoff.
- Trainer: durability (11) durability; arm strength (12) throwing strength; leg strength (13) speed and range.
- Manager: baserunning (19) stealing aggressiveness and baserunning; fielding (20) fielding and throwing accuracy.

**Pitchers after.** Stamina under 50 makes him a reliever (position 10, second 0), over 70 a starter (0, second 10).
Each pitch's velocity change is followed by 0x44A420: changeups, curveballs, knuckleballs, circle changes, knuckle
curves and palmballs move the other way (twice the change taken back), and every pitch is kept within its type's
speeds (0x6361AC: fastball 77-100, changeup 70-86, curve 68-84, knuckleball 58-73, screwball 75-82, sinker 80-95,
slider 79-93, splitter 78-91, two-seamer 86-97, cutter 81-96, circle change 69-85, forkball 75-88, knuckle curve
63-71, palmball 65-80, slurve 73-86) and 2 under the fastball. Then 0x460690 resets a hitter's take/chase/miss
tendencies from his plate discipline.

**MVP05-Plus.** The Dynasty Adjustments' development and aging settings scale progbadj/progpadj's Up and Down
(dynasty_data.cpp). Three more, off by default (hooks.cpp, 0x486200 and 0x1D2EF0/0x1D2FA0/0x1D3050):
- prog_fix_slips: a thousandth added to the new rating before it's truncated.
  **A fastball's velocity slips every time** (2026-12-29, seen by running ST09 through spring in the headless build):
  pitching field 5 goes to 101 where every other goes to 100. Its percent is of that range (95 is 94.06), but the new
  velocity is made with the most held to 100, so a roll meant to hold it loses 1 mph (with aging at 0, 36% of 1,463
  fastballs still lost exactly 1; about -0.6 mph a year with the game's settings). prog_fix_slips puts it back on its
  range: 0 lost with aging at 0. The change 0x1D38E0 answers with is then the rating's own: until 4.2 the added
  thousandth made a 1 mph drop read as none, and 0x44A420 didn't move the changeups and curveballs back up.
- prog_equal: in a dynasty (0x20DF10 says not owner mode), the user's players are given no staff modifiers and no
  penalty, as the CPU clubs' are.
- prog_playing_time: every player is given a penalty from last season's big-league numbers (table 0): -20 x (1 -
  used / needed), needed 200 plate appearances or 50 innings x season games / 162; none with no big-league numbers.
- dev_balance (70-130, 100 the game's; dynasty_data.cpp, and consolepatch.py on a console): t = (it - 100) / 100;
  progpadj's Up x (1 + t) and Down x (1 - t/2), progbadj's Up x (1 - t) and Down x (1 + t/2).
- top_ratings (10-100, 100 the game's; hooks.cpp, MVP05-Plus only): that percent of a gain above 85% of a rating's range
  counts, or above the rating he had when that's higher; a fastball's velocity (pitching field 5) above 95 mph. Losses
  and ratings already up there aren't touched.
- Why (simulated from a fresh 2005 dynasty with the stock tables, retire.csv and rookie.big; big-leaguers, 22 springs,
  2005 -> 2027): hitters with 85+ contact 20 -> 109, 85+ power 17 -> 83, 95+ power 0 -> 21; fastballs of 98+ 5 -> 289;
  pitchers' control and movement 67.8 -> 64.7. With dev_balance 120 and top_ratings 25: 37, 23, 0, 101 and 64.5. The
  test dynasty's real saves go the same way, the fastballs slower than simulated (98+: 30 in 2007, 51 in 2009, 84
  simulated).
- Its field ids: hitters' 0x14 0x15 (manager), 0x0F-0x13, 0x0C-0x0E; contact/power 0 and 1 by hand; pitchers' 0 stamina,
  1 pickoff, each pitch p's 5p + 2, 5p + 4 and 5p + 5, the last its velocity.
- The log shows the user's staff modifiers the first time (to see what a dynasty's missing coaches give).

## Star power, rookies, injuries, simulated games, CPU clubs (Xbox default.xbe, MVP05-Plus, 2026-12-21)

**Star power never changes.** Only two places write playerattrib 0x16: the rookie maker (0x472510, at 0x4728B1) and
the Edit Player screen (fe_sec 0x5290D8). Over every pair of the test dynasty's saves, 2007's World Series to the
2009 Opening Day, no player's star power changed.

**Rookies take the retired players' places, and their star levels.** Each winter 0x4840C0 gives every retired
player's key to a new player through 0x472510(key, mode). With a key and mode other than 1, the new player gets the
retired player's star power (0x472544) and position (0x4726BB); only with mode 1 is the star drawn from rookie.big's
star.csv (the five shares at +0x135FC), and only with no key the position from its distro column (14 at +0x1359C).
The second loop (0x484486: key 0, mode 1) makes new players only while the league has fewer than 3,250 (0xCB2), which
a running dynasty never does. Seen: the league's count of hitters and pitchers at each star level is exactly the same
in all four saves (1,724 hitters: 616, 435, 352, 211, 110 at 1-5 stars; 1,440 pitchers: 524, 380, 327, 148, 61), and
the 332 players new in the 2009 spring are 65% 1-stars, 26% 2-stars, 6%, 2%, 1% (the retired players' mix, not
star.csv's 52/24/12/8/4; 2008's 367: 56, 31, 10, 2, 1). So the league's star mix never changes, and star.csv alone has
next to no effect.
- The mode is 0x4842F0's second argument (the first 1: retired players' places only, no filling up to 3,250). Its three
  calls: the winter's (0x49CA06: 1, 0), a new dynasty's with its retirements (0x1B5876: 1, 1) and a new dynasty's always
  (0x1CCA3E: 0, 0). GameCube 0x80547610 (winter's bl 0x80553F54, the argument's li r5 at 0x80553F50), PS2 0x6EDC28
  (jal 0x6FA97C, the argument in its delay slot, 0x6FA980).
- rookie_quality (1 better, 2 much better, 3 weaker) makes the winter's second argument 1 (hooks.cpp; consolepatch.py
  the same instruction on a console) and star.csv 51/28.5/13/5/2.5, 44/30/15.5/7/3.5 or 66/24/7/2/1. Simulated over 22
  winters, 58/27/10/3.5/1.5 leaves the league as the game does; the file's own 52/24/12/8/4 nearly doubles the 4- and 5-stars.
- Their ratings: rookie.big's tables by star level and position (contact.csv, power.csv, fielding.csv, baserun.csv;
  stamina.csv, control.csv, movement.csv, 4sfbvel.csv for pitchers; discipli.csv, durable.csv, pickoff.csv, ...), in
  5-point bands. Ages 19-22 (2009: 87, 102, 107 and 36). retire.csv: the retirement chance by age and star level.

**Injuries** happen in the games themselves (played or simulated), by event (EA's playerinjuries.cpp, the categories
at 0x5832A4: hit by a pitch, a foul ball or a comebacker, wall and diving catches, plays at the plate, slides,
throws, a pitcher's stamina, ...). A dynasty only applies them afterwards (0x1BE8EA, 0x1CDC55). The roll, in
playerattributes.cpp (0x8E870-0x8F625, thirteen events): a random 0-100 against base x f(slider) x g(durability),
where f = 4 x slider^2 (slider 0-1, so 1.0 at 50, 4.0 at 100, 0 at 0) of the event's Injury Frequency slider (0x8E7C0:
41 runner, 42 pitcher, 43 batter, 44 fielder) and g = (2 - durability)^2 / 2 with the in-game durability (field 0x12
as 0-1, 0x87D10): 2.0 at 0, 1.125 at 0.5, 0.5 at 1. So durability does count, in the game: the least durable player is
hurt four times as often as the most. The bases (0x62D8D8 on, % each time the event happens): runner 0.25, 0.25, 0.25;
pitcher 2.0 or 0.01 (0x8EBB0/0x8EC80; a third, 0x8ED50, scaled from a value over 880 by throw kind, is never called); fielder 5.0, 1.0,
5.0, 1.0; batter 3.0, 10.0, 1.5. The pitcher's 2.0 is under 20% energy, 0.01 otherwise (below). The dynasty code
itself reads durability only for the player screens (0x531642).

**Which injury and how long** (0x866E0, after a roll above passes; tables in default.xbe, not in the data files):
- 30% of the time (0x62D478 = 30) the injury comes from the event's major list (0x62DD50, up to 10 kinds per event
  category), otherwise from its minor list (0x62D918). Every kind weighs the same (0x62D7A0, 1.0; 0 for none and
  suspension).
- Days: each kind has two ranges, the first 60% of the time, the second 40% (0x62D47C = 40). Kind k is text
  19699+k for 1-22, 23 is 23753, 19698+k for 24-48. Minor (kinds 1-22): a range, else its top (a pulled hamstring or
  groin 1-15, strained forearms 10-20, an inflamed shoulder 3-14, elbow 7-15, a blister or shin splints 1-3, knee
  sprains 7-15 or 3-15); a bruised ankle 1-4 or 2-5. Major: hip flexors 10-21 or 22-35, tendonitis 14-28 (achilles
  21-40), a fractured knee or toe 21-40, a fractured finger 14-28, a fractured ankle 30-60 or 61-120, a hernia 21-40
  or 60-365, a concussion 1-28 or 29-65, a fractured hand 15-60, a fractured leg or arm 30-70, a separated shoulder
  40-70, a torn rotator cuff 60-100 or 61-365, torn shoulder muscles 40-60 or a full 365, torn knee ligaments or
  meniscus 50-100 or 61-365.
- Days are calendar days, the same in a short season. In the 64-game test dynasty at the 2008 All-Star break 77
  players (all levels) were hurt, 15 for more than 100 days. Nobody is on the injured list in the next spring
  (ST09: 0): the winter clears every injury, so the 365s end the season and, in between, count toward the 50%
  retirement chance for players hurt more than 100 days (the retirement notes).
- The injured lists (0x44BAD0, from 0x4624A0 over an organization's four clubs, and 0x476700): a player out under
  15 days stays on his club's roster; 15-39 days goes on the 15-day list, 40 or more on the 60-day list (0x1B9980).
  Each club's lists have two places each (the team block's +0x1B4 and +0x1C4, two 8-byte entries: 0x4484F0 counts
  them), and with both taken the player isn't moved: he stays on the roster hurt. A club with three long injuries
  at once keeps one on its roster. In the test saves (H108, ASG08, 2H08) the CPU clubs' 25-man rosters held only
  players out under 15 days (1-3 a save); the one at 15-39 was on the user's club.
- Suspensions (kind 49; 0x1BEB60, from 0x1CDC3D for a player whose game state is 3, an ejection): a 16% chance;
  a starter in the five-man rotation gets 1-3 days half the time, 5-6 40%, 8-9 10%; anyone else 5-6 80%, 8-9 20%.
- A game's wear (0x1B67F0, after each game from 0x1CEC5C): each player's count at each position (P, C, 1B, 2B, 3B,
  SS, LF, CF, RF, DH; the bytes at his game entry +0x3E4, innings by the numbers below) adds 16/d to playerattrib 0x1C
  (playedtoday), d between a low and a high by his durability (0 up to 0.4 of its range, the high from 0.99): P 1.5-3,
  C 1.5-3.5, 1B 3.5-6, 2B 2.5-5, 3B 3-5.5, SS 2.5-5, LF/CF/RF 3.5-6, DH 6-9.
- Each day (0x460830, every player, from 0x49B04C): w = playedtoday / 16. Energy (field 0x1D) goes up by
  round(30 x (1 - w)) when w is under 1, down by round(2 x (w - 1)) otherwise; playedtoday back to 0. With innings,
  a nine-inning game is w = 9/d: a DH about 1-1.5 (no change), an outfielder or first baseman 1.5-2.6 (-1 to -3),
  a low-durability catcher 6 (-10); a day off +30. That fits the saves (everyday players 91-94, a starting catcher
  70, the bench 100), and nothing else in the dynasty code writes energy apart from the resets and the rookie maker.
  Checked over one game day (BTD08 -> ATD08, 22127 -> 22128): every player below 100 who sat gained exactly 30
  (42 of 42); of 1,009 position players who lost energy, 664 lost exactly round(2 x (9/d - 1)) by their primary
  position and durability (f12 / 15), the rest mostly 1-2 off (part games, other positions; pitchers don't fit a
  nine-inning count). Every injury there was a day shorter, suspensions a game shorter, and the new ones fit their
  ranges (a blister 1, a hip flexor 15, suspensions 3 and 9).
  The resets (0x1C1120): flag 1 every player's energy to 100 and playedtoday to 0, flag 2 every injury
  cleared. Flag 1 at a mid-season break of the calendar (0x49C990's step 10: the 2008 All-Star save has every
  big-leaguer at 100, H108 before it catchers down to 31 and middle infielders to 53); flags 1+2 before spring
  (0x485BF0, from 0x48F323), which is the winter's injury clear.
- **Resting (corrected 2026-12-22: an earlier note said nothing rests tired players).** Each dynasty game's set-up
  (0x1D1200 -> 0x1D1180 -> 0x1D0FE0 per club) runs 0x1D04A0 for a club whose mode is 1: every CPU club, except in
  spring training (the launcher's +0x6C phase 2) and never the user's (0x19AEF0). 0x1A72D0 gives each lineup position
  (the in-game team's +0x174 slots; the pitcher none) a chance from 0x635D00 by his energy's tens (energy in the
  in-game team's table, +0xC8C field 0x1D), and the highest is rolled (x100) until two have sat or none is left;
  0x1CC720 -> 0x1C5D30 puts in a bench player who can play the position (masks 0x5ABEFC). Chances, column 0:
  under 20 100%, 20s 80, 30s 60, 40s 50, 50s 40, 60s 20, 70s 10, 80s 5, 90s 0. Columns 1-4 rest less and less
  (column 3: 100 / 60 / 20 under 30, none above; column 4 never). The column was meant to come from 0x1BDC90: 0 for
  the first 60% of the season, 1 to 85%, 2 after it and in the playoffs (games played / the schedule's length), but
  0x1A72D0 works it out as (level - 1) / 2, which is 0 for all three: every game uses the early season's column, and
  columns 1-4 are never used. MVP05-Plus's cpu_rest (hooks.cpp) can use the level as the column, rest more, or
  A second resting rule, mode 2 (0x1CC840), sits players by durability, not energy: each lineup position's player
  (durability, in-game field 0x12, made 0-1 between the table's least and most) sits when a roll falls under
  1 - (70.69 + 91.31 x durability) / 162, kept between 1% and 70%, or when his entry's +0x13 flag is 1; no limit on how
  many. That's "a player plays 71 to 162 games of 162 by his durability": the big-leaguers who batted most in 2008
  (test dynasty) would play about 125 of 162. Only EA's soak test uses it. The game set-up 0x1D1200 gives both clubs
  mode 1, then 0 for the user's club, a club 0x19AEF0 marks, or when [game+0x6C] is 2 (spring training); the
  team-select, controller-select and calendar screens (0x4E59F0, 0x4E9F00, 0x4F0860) pass 0. Mode 2 comes only from
  0x228B70, "SOAKING REGULAR GAME - Soak #%d": a CPU-vs-CPU loop that plays game after game. Its type ([this+0xC],
  0x210FC0) is 0 = the attract demo's random teams (no resting), 1 = random from all 124 clubs, 2 = each club in turn;
  types 1 and 2 use mode 2, so each soak game had varied lineups. It's a tester's tool, never a mode players reach.

EA's debug menu (Plus: F10 > Extras) builds its front-end/dynasty page at 0x4F4C60 (object at 0x65A71C, 0x4694 bytes):
Stat Pumper, Sim Log Tuning, Owner Mode Sim Tool, Shortcut To Off-Season, Owner Mode Tuning (Budgets, Manager Rating,
Game Impact, Fair Trades, Cpu-Initiated Trades, Trade Deadline), Franchise Soak Test, Injure Players Frequently, Cpu
Budget Adjustment Percent (10, 1 to 100), Make All Players Free Agents, Run Player Progression and more. Buttons run
through function pointers (Add Points 0x4C9D80, Unlock All Unlockables 0x204600) and check boxes write globals (the
happiness lines 0x65829E), so a search for reads of the object finds almost nothing; that says nothing about whether an
option works.
Each check box or number has a pointer at item+0x48 and its value at +0x4C; the menu's screen code (0x4C9FD0 and
0x4CA720) copies them to and from the game's globals. The ones bound to globals:
| Option | Global | What reads it |
|---|---|---|
| Franchise Soak Test | 0x658268 | 9 places: pop-ups answer themselves (choice 1), the soak loop's timer (0x658258) |
| Force Momentum / Value | 0x6572A4 / 0x6572A8 | the Game Impact bonus (FORMAT_NOTES "Fake Game Impact") |
| ODM Stress Test (Main Menu Only) | 0x658278 | front end 0x4BA2A0-0x4BAAB0, 0x50BAD0, 0x51D530 |
| Enable Audio EVLOG | 0x65A70D | audio |
| Show Debug Player Happiness Info | 0x65829E | the Current Contract screen (0x23E7BF) |
| Injure Players Frequently | 0x658698 | two injury rolls (below): the roll is taken as 0, so every chance hits |
| Cpu Budget Adjustment Percent | 0x636004 | 0x49C0C0: added to each CPU club's budget each spring (60, in $100K steps, not a percent) |
| Show FPS, Show Debug Text, Show Xbox Safe Zone, Draw Frame Rate Graph | 0x63A5C0, 0x65A778, 0x660396, 0x6603D6 | |
| Override Field/Sky Variation and Index | 0x653F24-0x653F30 | stadium look |
| Enable Pad Recording | 0x658699 | |
Options without a global (Stat Pumper, Shortcut To Off-Season, Make All Players Free Agents, ...) are buttons whose
callbacks the item holds.

Simulated-game injury roll (0x479B80, thiscall: player slot, team side, kind; 16 callers in the sim engine
0x479D00-0x497B70 and the day's sims 0x49C160/0x49CCC0): chance = max(1 - durability, 0.01) x (kind 0: 0.001, 1: 0.0125,
2: 0.015), durability being field 0x12 made 0-1 (0x1ABD40); a hit then takes 30% (0x62D478) from the major list as
the in-game roll does. 0x47A860 (from the day pass 0x49BD93 / 0x49C301) is a second roll of the same form. Injure Players
Frequently makes both certain.
  never. Clubs still play tired players when the bench has nobody for the position or two have sat: below 60 they
  lose contact, power, speed and fielding (the energy notes below). Energy is only read with Energy Level Effect on (0x1ACA00).
- In a game only pitchers have an energy meter (the player's +0x400 block, 0x86E80; anyone else reads 0 there, so
  the CPU manager's energy biases and the low-energy injury are pitchers' alone). At-bats, running, dives and plays
  in the field cost nothing: a position player's tiredness is the dynasty's daily energy above (innings at a
  position x durability), applied at the game's start as the contact, power, speed and fielding drops below 60.
- A pitcher's meter (0x8F670 when he comes in): his stamina left (pitching field 0x1B in a dynasty, his stamina
  rating otherwise) as a pool of points, shown as left / stamina. Each pitch (0x789D0 -> 0x8F8D0) takes
  pitch kind x (0.72 - 0.053 x stamina rating 0-1) x (Pitcher Fatigue slider mapped 0.5-1.5, User 3 / CPU 4, + 0.1),
  x 1.1 in one state of the meter. The 0.72 and 0.667 are 36 / WorstPitches and 100 / BestPitches (datafile.txt's
  pitcher record, 50 and 150), so from full a stamina-36 pitcher has about 50 pitch units and a stamina-100 one 150,
  before the slider (x 1.1 at 50). Pitch kinds (datafile.txt's Fatigue in each pitch record): changeup, circle
  change, palmball, knuckleball 0.75; fastball, two-seam, slider 1.00; cutter, curve, forkball, sinker, slurve,
  knuckle curve, splitter 1.05; screwball 1.25. Bullpen warm-up throws cost too (0x8FA10, x Bullpen Fatigue Rate,
  slider 7, for a CPU side). A reliever who isn't warm shows up to 70% less (0x86E80: - 0.7 x (1 - warmth), warmth
  from 0x86DD0, warm-up throws against 7-20 by role); the bullpen's 0.6 readiness check reads that warmth.
- The day's starter (0x1C3280, at a game's set-up from 0x1D107C, for a club whose set-up's fourth argument is 0,
  most likely the CPU's): the scheduled starter's rotation slot (0x1B8D20) decides a chance of a swap. Slots 1-3:
  only when he has under 70% of his stamina left (then always); slot 4: 5%; slot 5: 15%. A swap (0x1BC960) draws
  one pitcher at random from the club's list at +0x18 (count +0x1C) and starts him (0x1BC320) only if he isn't hurt
  and is fully rested; otherwise the scheduled starter goes. So with slower rest (Pitchers' rest under 100%) a tired
  starter is often replaced by a rested arm, but on one random draw: a miss and he starts tired.
  The list at +0x18 is the long relievers. The in-game team's pitching lists (built at each game's set-up by
  0x1C2AF0) are +0x4 the rotation (5, from the team record through 0x45CB00), then +0x18 LR, +0x2C MR, +0x40 SU, +0x54
  CP, each a byte vector of roster slots (data, count, capacity), filled from the team record's role lists (+0x34/+0x38,
  +0x48/+0x4C, +0x5C/+0x60, +0x70/+0x74: the save's LR, MR, SU, CP). Then every other pitcher on the 25 who isn't in a
  role, isn't in the lineup (+0x174) and whose entry flag (+0x13 x 0x34) is 0 goes to the first list with room, LR
  first. So a spot start can only go to a long reliever, and a "sixth starter" left in MR or SU never starts. Per game
  the chance of one is about (0.05 + 0.15) / 5 = 4% from slots 4-5 (plus slots 1-3 when tired), times the chance that
  the one long reliever drawn has his full stamina back, which a long man who pitched in the last few days won't:
  roughly 2-3 spot starts a 162-game season at full rest.
- After the game his stamina left goes back to the dynasty (0x1CEC4B, pitching field 0x1B), and both energy
  resets (the mid-season one and spring's) fill every pitcher's stamina too (0x1C11E0).
- The same daily pass, for pitchers (0x460A13 on): stamina left (pitching field 0x1B) below his stamina (field 0)
  gets 10 + 15% of his stamina back each day (0x44A4E0), plus 0-4 at random with an organization trainer over 70
  (up to (rating - 70) / 30 x 5; with none found it counts as 70, no bonus), capped at his stamina. So a pitcher with stamina 80 gets 22 a
  day and is full again four days after being emptied. Not confirmed by the saves: over the same game day the
  saves' stamina-left bits (bits 167-173, Editor.pitches' "current") rose by about half that (the usual gain 8 at
  stamina 30-49, 9-10 at 50-69, 11 at 80s, 13 at 100: about (10 + 0.15 x stamina) / 2), and some stopped a few short
  of the rating. Most likely the test dynasty was played with MVP05-Plus's Pitchers' rest at 50% (pitcher_recovery,
  hooks.cpp's 0x19FB30 hook halves every rise: (10 + 0.15 x stamina) / 2 is just what the saves show).
- The same daily pass counts injuries down a day, except suspensions (counted per game, 0x1BE940) and injuries of
  365 days or more, which wait for the winter.
- Energy and injuries: only a pitcher's in-game energy counts, at each pitch (0x7C6F0 -> 0x7CB7A): under the pitcher
  record's LowEnergyInjury (0.20 in datafile.txt) the roll's base is 2.0% (0x8EBB0), otherwise 0.01% (0x8EC80), x the
  Pitcher Injury Frequency slider and durability as above: 200 times as likely. Hitters', runners' and fielders'
  rolls don't read energy at all.
- Injury days are rolled between the kind's range (0x1AA9F0: low + random(high - low)), then in a dynasty or owner
  mode (0x1C6C20, from 0x1D05CA) changed by a trainer's rating (staff rating 0x0A; 36 when none is found): at 70 or
  more cut by up to 40% x (rating - 70) / 30, under 70 lengthened by up to 40% x (70 - rating) / 34 (a random
  share of that), at least 1 day. The trainer is looked up through the staff list (0x1C51A0, [db+0x54]) only for
  big-league clubs (league "AL" or "NL": 0x635DC8/0x635DCC); for minor-league clubs the club's own key goes to the
  person lookup (0x1BF770 -> table +0x44 field 0x0D -> staff +0x158 field 0x0A). Not settled; in the test saves every
  365 cut below 365 was a minor leaguer (7 of 7), and lengths past the table's top came from both levels. The test
  dynasty shows both directions: 365s cut to 251 and lower, and lengths past the table's top (a fractured leg 71 days
  against 70, a fractured ankle 125 against 120, a sprained ankle 16 against 15). Org fields 5-13 (u32 each from
  byte 20) are the same for all 30 clubs there (field 13 0x08046627), so the difference isn't in those fields.
  More of 0x1C6C20: it runs only when 0x20DF50 says the game is a dynasty or owner mode (mode 12 or 13). The rating:
  for a club in the AL or NL the club is first found through the staff list (0x1C51A0, [db+0x54]); a club found by
  neither route counts as 36 (0x24) without a lookup; otherwise its organization's row (0x1BF770) gives field 0x0D, the
  trainer's key, and the staff table (+0x158) his field 0x0A. Then 70 or more: (rating - 70) / 30 (0.0333 a point),
  under 70: (rating - 70) / 34 (0.0294), times 40% and a random share, on the days. In a dynasty every organization
  holds the same trainer word (field 13), so the clubs are treated alike: a difference shows only between a club whose
  lookup finds that trainer and one that falls to 36 (longer, up to +40%).

**Simulated games** have no formula of their own: no quick-sim code or source file is in the game (its source paths
are the gameplay AI: batterai/batteraicpu, pitcherai/pitcheraicpu, fielderai and liveplay*, runnerai,
playerattributes, playerinjuries, interfaces/batterpitcher, script/simtoendofplay). A simmed game is played out by
the CPU AI with the gameplay engine, unwatched (the watch modes SIM_MODE_PER_AT_BAT / PER_HALF_INNING show the same
game). A finished game, played or simmed, comes back through 0x1D0592 -> 0x1CF660 -> 0x1CD710, which applies its
energies, stats and injuries (0x1BE830, 0x1BE940). Ratings reach the engine through playerattributes.cpp
(0x85C50 on, 0x8D500 on); EA's tunables (cBatterTunable, cPitcherTunables, cSkillTunables, cStealTunables, ...) are
set up as debug-menu entries (e.g. 0x75A30). What it makes (the test dynasty's 2005-2008 seasons, every club, 64
games): AVG .279-.289, OBP .346-.357, SLG .437-.459, HR 2.9-3.2% of plate appearances, K 17.6%, BB 9.5-10.1%,
BABIP .316-.327, SB 63-66%. MLB 2005: .264/.330/.419, HR 2.7%, K 16.4%, BB 8.2%, BABIP .295: about 20 points of
batting average high, nearly all on balls in play (the CPU's fielding), and more walks.

**CPU roster moves.** In OD08, 2H08 and OD09, 24-28 CPU minor leaguers in all were clearly better (5+ on the Save
Editor's skill) than the bottom quarter of their own big-league club at their side (hitters or pitchers): veterans
in AAA (Quinlan, Gload, Torrealba, Werth), not prospects. Free agency: of OD09's 309 unsigned free agents the best
are pitchers about as good as a big-league staff's bottom quarter (pitch score 74-77.5 against the majors' 76.1 at
the 25th percentile, 79.0 median), so the CPU leaves a few useful arms unsigned; no hitter close.

**Spring training mini-games** boost the user's own players (feeng.loc 23400-23450, a most per game per player). The
boosts won are kept in a list ([db+0x4C], 0x1ACDC0 count, 0x1ACDD0 player, 0x1ACDE0 kind, 0x1ACE00 amount, 0x1ACE10
hand) and applied at spring's end straight after progression (0x48F718): kind 8 adds the amount to all five pitch
controls (pitching fields 4, 9, 14, 19, 24: "Control (All Pitches)"), kinds 6 and 7 add it to a hitter's contact and
power against one hand (per-hand fields 0 and 1); a plain add, no clamp there.
- Recording one (0x1B7870, after a mini-game in spring training): the batting mini-game (game mode 4) gives kind 7
  for the hitter, the pitching one (mode 5) kind 8 for the pitcher; at most 25 a spring per organization (0x4445E0,
  the org record's +0x190 list, count in bits 1-5 of +0x384). The amount (0x449AF0) from the score s against a
  par P (pitching 15,000, batting 6,000): over par, (s - P) / P whole points (batting 18,000 is +2); from 3/4 of par
  to par, 0; from half par to 3/4, -2; half par or less, -4. Then held so the player's boosts of that kind this
  spring (0x1E01C0) come to no more than +5 and no less than -4. So a poor score lowers the ratings; not playing
  costs nothing.
- EA's own words (Operation Sports' interview with associate producer Ben Brinkman): the mini-games "supplement your
  normal player progression by reaching different point goals", and "we addressed some issues with player
  progression from MVP 2004. In MVP 2005 it functions as it's supposed to." Nintendo World Report's review recalls
  MVP 2004's "Dynasty Mode bug where CPU created rookies barely improved unless a player played the majority of the
  games in a season": a playing-time penalty on everyone. In 2005 the CPU clubs skip it (0x48F6BB) and the user's
  organization still gets it, from this season's empty tables (above).

**The CPU's free agency: the roster fill before spring training** (offseason step 6, 0x49CB20 -> 0x48F2C0). For each
of the 30 organizations in order (the user's only when its auto-finish is asked for), 0x487500(club):
- Builds each level from the club down (MLB, AAA, AA, A; 0x487300): its own players plus the free agents, sorted by
  value (0x45A7F0: 0x1BFC20, the value contracts and trades use), filled position by position to the roster minimums
  (0x461370, 0x461110, 0x4614A0), then lineups (0x4870B0, 0x44B930).
- Signs everyone on it with no contract (0x486F00): pay, years and role from the contract talks' ask (0x462720,
  FORMAT_NOTES' contract section), with its auto flag (its pay floor at the player's current pay skipped).
- Players left over get contract years 0 (released).
- With Budgets on and the organization over budget (0x1C1090 below 0), it cuts pay to the minimum (0x1AC680: $300,000
  in the majors, [db+0x1F4] in the farm) one player at a time, from the A club up to the majors and from the end of
  each roster (the newest signings first), until it's under.
- Seen over the 2008 winter (AWS08 -> ST09): 787 players whose deals ran out were signed in the spring, 552 by their
  own clubs (median pay $400,000 -> $600,000) and 235 by others (148 of them at exactly their old pay; 2 or 3 years
  whatever their age; 54% at the minimum). No sign that clubs earlier in the order get the better players.

**The CPU's rosters during the season**: the daily pass (0x49B020) runs 0x496CC0 for each organization; for one that
isn't the user's it runs 0x487C10 (the injured lists and roster fix, 0x476700 -> 0x44BAD0 above) and 0x48F840, which
builds the free-agent list (0x4827F0) and runs the same roster fill as the spring (0x487500, above), so CPU clubs sign
free agents to fill holes in season too. The user's clubs get none of it. The roster changes in the test saves come in
bursts (22 of 30 clubs changed 1-4 big-leaguers over the 2008 All-Star day, H108 -> ASG08; none over the deadline
day, BTD08 -> ATD08): the pass works through the clubs 0x45B140 lists (count at [ebp-0x250]) and their injured
lists (0x1B9A20 / 0x1B9A70), so it acts when injured lists change, not every day.

## Gameplay tuning (datafile.big's datafile.txt; MVP05-Plus, 2026-12-21)

Every game, played or simulated, is played by the engine, and the engine's numbers are in datafile.txt: 21,425
records, named. A field-names line ("0xID fields records;index name;...") gives the names for the records after it
("0xID fields<record>;index value;..."); `tools/saves/tuning05.py <game folder> [record ...]` prints them. Most are
animations (batting, f_catching, f_catch_net, fielding, pitching, running, throwing, catcher, umpire), cameras,
lights and effects. The ones that decide play (2005 Xbox values):
- **batterai** (what a swing that connects does): contact quality starts at 50 and is moved by the timing (50) and
  left/right intent (50) through curves (TimingInfluence, LRInfluence, ContQualInfluence), then multiplied by the
  hitter's contact for the pitch type (x0.85-1.15, ContQuality*Mod_ContactAttr4Pitch), his hot/cold zone (x0.90-1.10)
  and his up/down swing against the pitch's location and type (x0.95-1.05 each); weights PitchLoc 65, PitchType 35,
  PitchSpeed 10, AmountOfPull 10. Ball speed off the bat x0.85-1.15 by the hitter's power (BallSpeed*Mod_BatterPower);
  the pitch's speed, the pull and the contact quality add nothing (0.000).
- **batter**: Hit_Speed_MPH 140, BestHitPower 90 / WorstHitPower 66 (the range power maps to), launch angles (contact
  6, power 14, bunt -15), Grounder_Adjust -20, Longball_Adjust 20, hot/cold zone contact +0.15 / -0.15 and none -0.30,
  power -0.20 with none, Pull/SprayPowerMod 1.02 / 0.90, Inside/Outside power 0.10 / 0.60.
- **cpubatter** (when the CPU swings, % by the zone's heat and the count): hot zone 85-100%, warm 25-70%, cold 5-15%,
  a low strike 75-90%; 90/70 the "high"/"medium" contact, power and discipline marks; pitch-path errors 0.40 (0.10 on
  fastballs), at most 10 mph misread.
- **pitcher**: BestPitches 150 / WorstPitches 50, LowEnergyInjury 0.20 (a tired pitcher's injury chance), the seconds
  before a pitch by situation (CC/CU/UC/UU: CPU or user pitching and batting, same or new batter, runners or none:
  0.5-2.0; below), effectiveness and fatigue curves (Pitch_Effectiveness_Spline, Pitch_Fatigue_Spline).
- **runner**: a steal is safe 10/20/30% by the lead's steps when read (0/1/2), the lead safe on a pickoff 92% (1
  step), 73% (2 steps); CPUStealingRate 1 against the user's 25 (also on pickoffs); StealSpeedFactor 0.85.
- **stealtune** (whether the CPU runs: points added to a base chance): 2 strikes -10, two outs with a runner on first
  -30, a left-hander with a runner on first -20, a runner on second -20, a score gap of 5-9 -30 (10+ -50), a slow
  runner -100 (speed under 0.63), a fast one +10 (0.85+), the catcher's arm and accuracy and the pitcher's pickoff
  +5 / -5 to -15, the manager 17. **hitnrun** likewise for the hit-and-run.
- **skillbase**, **rookie**, **pro**, **allstar**, **mvp** (the difficulty levels): contact zones (horizontal 34,
  vertical 4), the bat's timing windows (0.03-0.08 s), pitch speed factors (0.60-0.75 between 70-110 mph on Rookie,
  80-100 Pro, 85-95 All-Star and MVP), power randomness 0.30, the CPU's catch and throw accuracy 1.0, close calls 0.60.
- **globals**: PlayerRatingSpline (stored at 0x65A7C4, read through 0x1DF160 by the player screens and a few dynasty
  places such as 0x48EDDB: an overall's curve, not the physics), the bat and pitch cursors.
- **MomentImpactVariables** (team momentum): a simulated win counts 0.8 and a loss 1.5 against a played game's 1.5
  and 1.0; the impact of the standings (games back), rivals, the division, the playoffs.
- **emotion** (the crowd and players' mood), **blowncall** (3% at each base), **arguments**, the pitch types
  (fatigue and spin: fastball 1.00 and 600-1000 rpm, changeup 0.75, knuckleball 0.75 and 20-120 rpm), **tier1-6**
  (the dynasty's team goals by club tier: tier 1 300 wins, .600, 690 home runs, a .280 average, a 3.50 ERA ...; tier 6
  220, .450, 460, .230, 4.50), **fintweak** (owner mode, above).
- The fielding: each kind of catch (f_catch_net ... .Fitness) has its animations and how far it may be sped up or
  slowed (FastestTimeWarp 70-80%, SlowestTimeWarp 100-160%); the infield and outfield alignments (if_*, of_*: feet
  and depths for standard, pull, slap, shifts, bunts, in).

**Followed to the code that uses them** (2026-12-22; the Gameplay Adjustments, src/common/gameplay_tuning.h). A record is
an object at a fixed place, found by its type's hash (0x2C7E50) and kept by its user:
- batterai (the batter's +0x10C): contact quality is multiplied, for each of its six parts, by min + (max - min) x the
  part, 0-1 (0x1BBC0; the pairs at +0xB8/+0xBC, 0x20 apart, left alone when either is 0); ball speed the same (0x1B99D).
- blowncall (the umpires' +0x5C): at a base, a roll under the base's probability (0xD1922, 0xAF870) gives the runner
  TimeWindowSecs (0.05 s) more, so only a play closer than that is missed; TagProbability at 0xD2C42. Skipped when the
  option at settings +0x150 is off (Base Umpire Blown Calls, text 23800).
- arguments (the game's +0x3F0, 0xB09B9): 1.00 after a blown call; ProbabilityOnCloseCalls when the play was closer
  than MinimumCloseCallTimeDelta.
- pitcher (+0x730): the CC/CU/UC/UU numbers are **seconds before the next pitch**, not throw-over rates (EA's groups
  "CPUCPU_Pitching_Batting" and so on; 0x78CB5, x 60 into the pitch timer). LowEnergyInjury: 0x7CB53.
- stealtune (0xD0540): the runner's points (speed, steal rating, the pickoff, the catcher's arm, the score) are the
  percent chance, x the CPU Steal Rate slider, against a roll of 100; there's no other base number.

**Which of these the game reads** (checked 2026-12-22): a datafile.txt field reaches the game only through a tunable
registered by its name (the registration calls name each field, sometimes built from parts: "ContQualityMinMod_%s",
"%s_Use"; Owner Mode's 0x1EC9F0 is one, "FanHappiness0t20" and so on). A field whose name, or any piece of it, is
nowhere in default.xbe isn't read. By that test these are dead on Xbox, whatever datafile.txt says:
- **cpubatter**, all 37 (no "PathErr", "MPH_MaxMiss", "HOT_"/"WARM_" names, "PredictedPath"...): editing the CPU's
  swing percents or pitch-path errors does nothing.
- **batter**, all 63 (the launch angles, Hit_Speed_MPH, Best/WorstHitPower, the hot/cold contact and power mods,
  spin, bat sizes; the "HitPower" and "BALL_RADIUS" in the xbe belong to other things).
- **runner**, all 89 (the lead and steal percents above), and **baseball** (the cursor sizes).
- In **pitcher**: MinAccuracyMiss, BallBreakingEff, BallFastballEff, Pitch_Fatigue_Spline, CPUPitch_MissExecuteBias,
  mMedRisk/mLowRisk/SaferHighRisk, the un-prefixed Delay group (SameBatter_NoRunners ...) and the Pitching group.
  Read: LowEnergyInjury, Best/WorstPitches, the CC/CU/UC/UU waits before a pitch, Pitch_Effectiveness_Spline,
  CPUPitch_PitchBias.
- In the difficulty levels (skillbase, rookie, pro, allstar, mvp): BatTimeWindow and the Min/MaxVertContactZone.
- Read in full or nearly: batterai (all but BallUDInfluence), stealtune (all but ManagerRating), hitnrun (all but
  its Low/Med/High/Max steps), the pitch kinds, MomentImpactVariables, emotion, blowncall, arguments, tier1-6, fintweak.
  So the notes on batter, cpubatter and runner above describe data the Xbox game never loads.

**The gameplay sliders** (Options, Gameplay Tuning, text 1399; saved in the settings header of a dynasty save, four
89-byte sets from 0x150, defaults 50): the menu rows (0x21BD60) in order: User Pitch Meter Difficulty, Pitch Speed, CPU
Pitcher Ball Rate, User/CPU Pitcher Fatigue, User/CPU Pitch Control, Bullpen Fatigue Rate and Grace, User/CPU Batting
Contact, User/CPU Batting Power, User/CPU Bunting, User/CPU Foul Ball Frequency, CPU Swing Frequency, User OF Speed
(Manual, MVP), CPU Outfielder Speed, User INF Speed (Manual, MVP), CPU Infielder Speed, User/CPU Throw Speed and
Accuracy, User/CPU Catch Errors, User Dive Difficulty, CPU Catch Effort, User/CPU Baserunning Speed, User/CPU Runner
Aggression, User/CPU Runner Steal Speed and Delay, CPU Steal Rate, Runner/Pitcher/Batter/Fielder Injury Frequency,
Pitching mini-game difficulty. A simulated game is CPU against CPU, so only the CPU sliders count there: CPU Batting
Contact and Power, CPU Infielder and Outfielder Speed, CPU Catch Effort and Errors, CPU Pitch Control and Ball Rate are
the ones that move the sim's batting line.
- Where they're kept: the gameplay settings object ([[[0x65A690]+8]+0x6F4]+0x10) holds four sets of 89 signed bytes
  at +0x234 (set n at +0x234 + 0x59n), the set a side uses at +0x18 + 4 x side (+0x230 for the user's). That side
  field is the side's difficulty (0x86F40 reads it for a user side), so the four sets are the sliders of Rookie, Pro,
  All-Star and MVP, and a game, simmed ones too, uses the set of each side's difficulty. A CPU side's difficulty bonus
  comes from the game's difficulty instead (0x86F40 -> 0xAC040). 0x19EE40 reads
  slider id i of a set, 0x19EE80 reads it as i x 0.01, 0x19EE10 writes it (the Gameplay Tuning screen, 0x21BC00, with
  its row's value + 50). The menu's ids (0x21BD60's pairs) are the byte indexes: 0 User Pitch Meter Difficulty, 1 Pitch
  Speed, 2 CPU Pitcher Ball Rate, 3 User Pitcher Fatigue, 4 CPU Pitcher Fatigue, 5 User Pitch Control, 6 CPU Pitch
  Control, 7 Bullpen Fatigue Rate, 8 Bullpen Fatigue Grace, 9 User Batting Contact, 10 CPU Batting Contact, 11 User
  Batting Power, 12 CPU Batting Power, 13 User Bunting, 14 CPU Bunting, 15 User Foul Balls, 16 CPU Foul Balls, 17 CPU
  Swing Frequency, 18 User OF Speed (Manual), 19 User OF Speed (MVP), 20 CPU OF Speed, 21 User INF Speed (Manual), 22
  User INF Speed (MVP), 23 CPU INF Speed, 24 User Throw Speed, 25 CPU Throw Speed, 26 User Throw Accuracy, 27 CPU Throw
  Accuracy, 28 User Catch Errors, 29 CPU Catch Errors, 30 User Dive Difficulty, 31 CPU Catch Effort, 32 User
  Baserunning Speed, 33 CPU Baserunning Speed, 34 User Runner Aggression, 35 CPU Runner Aggression, 36 User Steal Speed,
  37 CPU Steal Speed, 38 User Steal Delay, 39 CPU Steal Delay, 40 CPU Steal Rate, 41-44 Runner/Pitcher/Batter/Fielder
  Injury Frequency, 45 Pitching mini-game difficulty; 46-88 EA's hidden tuning rows (the other Gameplay Tuning texts,
  1376-1446: ground and wall dampening, running speed to first and after, tagging radii, throw-error sizes ...).
- In a dynasty save the four sets are the settings header's bytes 0x150-0x2B3. The test dynasty: every visible slider
  50 in every set but set 1's injury frequencies (70, 75, 70, 75); the hidden rows 46-88 the same in each set (0 30 0
  30 80 50 50 82 94 50 50 50 50 75 65 93 ... and thirteen 100s); set 0 is two bytes out of step with the others there.

**How ratings and sliders meet in play** (playerattributes.cpp, 0x85C50-0x8FB15; a side is the CPU's when 0x0B8F00
says -1; 0x0B8F50(id) reads a slider of the playing set as 0-1, 0.5 at 50):
- Contact (0x8DF70, per hand, the in-game copy of the rating as 0-1): x (0.8 + 0.4 x (slider + bonus)), 0-1, where
  the slider is CPU Batting Contact (10) for a CPU side and User Batting Contact (9) for yours, and the bonus, CPU
  sides only, is by the difficulty (0x86F40: the user's difficulty set, or the game's in a CPU-only game): Rookie 0,
  Pro 0, All-Star 0.05, MVP 0.10. Then x the side's streak factor (+0x194C, capped 1.25). Power (0x8DE00) the same with
  CPU/User Batting Power (12/11), bunting (0x85ED0) with CPU/User Bunting (14/13).
  So at 50, a CPU hitter's contact and power are x1.00 on Rookie and Pro, x1.02 on All-Star and x1.04 on MVP. Which
  difficulty a CPU-only game uses: 0x86F40 returns 1 (Pro, no bonus) when the game object's mode (+0x6F0, set by its
  constructor 0xDC230 from game.cpp's callers: 0, 2, 4, 5, 7-12, or 1 at 0x3D01FC) is 1; otherwise for a side no
  controller plays, the first value of the game's mode settings (0xAC040, a record per mode). The types
  are 0 any real game (a dynasty's too), 1 Create a Player, 2 Home Run Showdown, 3 Pitcher Showdown, 4 Batter/Pitcher
  Duel, 5 batting practice, 7-9 the batting, pitching and fielding mini games, 10 pitching practice, 11 scouting report,
  12 the stadium preview. So the exception is Create a Player's alone: the bonus applies in Exhibition and dynasty games.
  (Corrected 2026-12-29: 1 was taken for Exhibition and 12 for a dynasty.)
- The streak factor (0x1BB230): 1 + 0.01 x one count + 0.02 x another over the side's last ten (up to 1.2), and
  always 1.0 for a CPU side, so it's only ever the user's.
- Pitch speed (0x77E00): x (0.85 + 0.3 x Pitch Speed (1)), 0.85-1.15.
- Fielders' speed (0x88D70): CPU Outfielder Speed (20) or CPU Infielder Speed (23) for a CPU side, the user's
  Manual/MVP rows (18/19, 21/22) for yours, with difficulty constants of their own; the throw rows 24-27 and the
  others through the same reader.

**CPU-initiated trades.** A daily inbox step (0x49ABB0) runs only with the dynasty's CPU Initiated Trades option on
([db+4]+0x1DC), not past the deadline when Trade Deadline is on (+0x1D8, 0x1BDFE0), and not in the playoffs; it calls
0x4991F0, which gathers the user's organization (its four clubs) and every club's players by value (0x45A7F0), and
builds an offer (0x48E8E0, 0x44D1F0) with a weight from where the season is: (10 / players) x f^3 in the regular
season (5 / players in owner mode), f from the days played against the days left, x 15; out of season 1 / players x
15 (not worked through further). CPU clubs trade among themselves too: the save's trade log (30 kept, FORMAT_NOTES
3.5) in the test dynasty's BTD08 holds 30 CPU-to-CPU trades from July 15 to the 31st (six on the 31st), 21 of them
one player each way, 17 between big-league clubs, the rest between farm clubs; none with the user. Over the winter
(OD09) three, all farm clubs.
- The difficulty level's own record (rookie/pro/allstar/mvp, through 0xA60E0) is read by 0x86FF0 and 0x87030 (the
  contact zones, timing windows and pitch speed factors in the tuning list above).
- A fielder's effort roll (0x8D0C0, for CPU sides; 0x650420 forces it): his in-game rating at +0x4C0 (0-1, x100)
  in bands to 49 / 69 / 89 / 100 gives 30 / 45 / 60 / 75, x a difficulty factor (Rookie 2.0, Pro 2.4, All-Star 2.6,
  MVP 2.8), x CPU Catch Effort (31, through 0xC49F0), capped at 100, against a random 0-100: the play is made when
  the roll is no more. So on Pro and up only a fielder under 70 there ever fails it (72% at Pro, 84% at MVP).
- Another roll on the same rating (0x85D30 -> 0x85C50, from 0x33DAA): +bonuses for three flags of the play, bands
  to 59 / 79 / 89 / 100, each a chance of four outcomes (70/20/10/0, 20/60/20/0, 10/20/60/10, 0/20/50/30) worth
  0.20 / 0.15 / 0.10 / 0.05 (a delay or error size: lower is better). Which rating +0x4C0 is (the in-game player's
  copy) isn't pinned down. It's one of a hitter's ratings: a hitter's worth to the CPU manager (0xAD360) is the mean of
  (contact + power) / 2 and (+0x4C0 + +0x4B4) / 2, all 0-1. Nothing in the gameplay code stores to +0x4B4 or +0x4C0
  directly (no float writes there), so the block is filled in bulk; a runtime log would name it.

**The CPU manager in games.** Pitching changes are EA's bullpenai.cpp (debug lines from 0x58767F on): the current
pitcher is replaced for a reason, checked in turn by 0xDD300 (fatigue first: 0xC7770; then 0xD00F0, 0xD0300, the
strategic swap 0xD51E0), each logging RDR_PITCHER_FATIGUE / _STRATEGICSWAP / _SETUPMAN / _CLOSER; a reliever is
warmed (_ShouldWarmupPitcher, _GetBullPenWarm) and picked from the two bullpen slots by his energy and readiness, with
biases for the innings left, the outs, the runners and the lead (_FindPullRelieverLateBias), setup men and closers
kept for their spots ("Don't Replace Setup/Closers"), a strategic swap only with enough batters to face, and a
"panic substitution" when none fits. The hit-and-run (**hitnrun**) is points on a base chance by the double-play
situation (DP 2-100: +50), the inning (8+: -50), the runner's steal and speed ratings (low -30 / -80, high +5 / +10),
the hitter's contact (low -70, high +10), speed (low -70, high +10) and power (high -70); Low/Med/High 60/40/10.
- The closer (0xC7770): only in the last inning (0xC7650: the game's innings less the current one, less one more
  for the home side's half, no more than 0) and not if he's already been used; he comes in with a lead of 1-3
  ("Insert Closer: Lead %d"), in a tie at home ("Tie Situation"), or with a bigger lead when the lead less the runners
  on is 3 or less ("Lead %d Runners %d": the tying run at the plate or on deck). The setup man (0xD00F0): the same
  leads, from the eighth (0xC79B0 with 1 inning left allowed), unless the closer is the one to bring in. The bullpen's
  two warm slots count as ready above 0.6 readiness (0xC76E0).
- Pulling a tired pitcher (0xDD300 -> 0xD51E0): a "pitcher rating" built from biases, each logged by EA's debug
  lines; at 120 or more he's replaced (RDR_PITCHER_FATIGUE). With 3+ innings left 0xD0DF0 adds: Energy (0xAD700: his
  energy under 0.1 +120, so out at once; under 0.25 +75; under 0.4 +40; under 0.6 +15), TeamLead (0xBBCA0), RunsAllowed
  (0xC9320), RunsAllowed This Inning (0xC9410), StarLevel (0xBBD80, full, half or none), BasesAllowed (0xBBE60), Num
  Outs and Runners (0xD0D00), the coming Batter (0xC9520, from his contact and power, 0x8DF70/0x8DE00) and Innings
  Remaining (0xC9640); late in the game 0xD0E80 instead. Each bias has a weight by role (a starter, +0x448 bit 0,
  else the reliever role +0x44C 15-19): TeamLead 6 / 2 / 2 / 10 / 20, RunsAllowed 5 / 10 / 7 / 15 / 20 a run he's
  given up (0xC9320, his runs less those already in when he came in), RunsAllowed This Inning 12 / 10 / 7 / 15 / 20.
  So a starter giving up 4 runs adds 20, and energy alone only pulls him under 10%: between 10% and 25% (+75) he
  stays in unless 45 more comes from the rest. That's the band where his injury chance per pitch is 200 times as
  high (under LowEnergyInjury, 20%: "Energy and injuries" below), so tired CPU starters are hurt there. The
  StarLevel, BasesAllowed, outs/runners, batter and innings biases' sizes aren't worked through.

**Retirement** (the offseason's rookie/retirement object, built at 0x486730; retire.csv loaded by 0x44A920 at +8,
22 ages from 24 x 5 star levels, as fractions): each player is tried by 0x460E00(player, years ahead, flag):
- His age: days since his birth date / 365.25 (+ the years ahead). Under 24 he never retires; 45 or older always.
- If he's hurt (injury kind, field 0x1E) for more than 100 more days (field 0x1F), the chance is 0.5; otherwise
  retire.csv's for his age and star level (field 0x16).
- That chance x (1 - how good he is for his age and position): 0x44AA00 first works out every player's skill (+0xE74
  by player) and, for each age and each of 14 position groups, the best and worst (+0x413C, +0x460C); a player at
  the best of his age and position keeps none of the chance, one at the worst all of it.
- Then against a random 0-1 (0x44D1F0). With the flag (another call, from 0x4760DC), only players 40 or older are
  tried, at (age - 40) x 0.2: 20% at 41, all at 45.
So any player 24 or older with more than 100 days of injury left faces 0.5 x (1 - how good he is), whatever his
age and star level (a young star with a season-ending injury included), and the good ones for their age retire far
less often than the table says. The Dynasty Adjustments' Retirement setting scales retire.csv.
- Seen over the 2008 winter (AWS08 -> ST09, a player gone when his key's birth date changed, which also counts the
  unsigned players let go): under 33 with more than 100 days of injury left, 6 of 15 gone (40%); under 33 and healthy,
  9%; 33 and older and healthy, 16%.

**Re-signing** (resign.csv: chance by age 18-45 and star level, as fractions at +0xA40 of the object 0x475180 makes):
0x4751F0 tries each of a club's players whose contract is up, best stars first: over 0-1 at random, and with Budgets on
only when his ask (0x462720) fits, he signs; otherwise he's released (0x1C5730). 0x49A7B0 runs it for organizations:
called with 0 (offseason, 0x49CB0E) every one but the user's, with 1 (0x1C6795, leaving the re-signings to the game)
only the user's. A contract talk of your own doesn't read the table.

**The draft** (offseason step 3, 0x49CA3B): with a user-run rookie draft ([+0x107F4] 1) 0x4952F0, otherwise
0x4840C0 makes the class into the retired players' places (above); then 0x483F20 signs each pick at his ask
(0x462720) and places him by pick number (0x4721E0: under 25, under 50, under 75, the rest), the order from
0x45E430. Seen (the 2009 class, 332): 225 in A ball (179 of them 1-stars), 66 in AA, 20 in AAA (3- to 5-stars), 3 in the
majors (a 3-, a 4- and a 5-star), 18 unsigned; pay $100,000 for 248 of them (up to $500,000), 3 years for 286, 2 for 28.

**A draft class from MVP 06** (MVP05-Plus: src/common/draft_class.h, hooks.cpp's sub_004842F0, tools/saves/draft05.py).
The class is the list at +4 of 0x4842F0's object (keys at +8, count at +0xC), sorted by value at its end (0x45A7F0(1)).
The getters and setters are thiscalls on [0x657288]: a player's number 0x1AC890(field, key) / 0x1AC970(field, key, v),
his names 0x1AC8C0 / 0x1AC9A0 (0 first, 1 last, a buffer), hitting 0x1ACA50(field, key, hand) / 0x1ACA80(field, key,
hand, v) (hand 0 against left-handers), pitching 0x1ACAB0 / 0x1ACB10. The player fields go by the names in the program
(0 audioid, 1 birthday in days from 1948, 2 height, 3 weight, 4 number, 5 and 6 positions, 8 bats, 9 throws, 0x0C bunting,
0x0D speed ... 0x16 starpower, 0x21 stance, 0x23 hair, 0x24 skin, 0x25 hair colour, 0x28 facial hair, 0x2C face);
pitching 0 stamina, 1 pickoff, 4 control, 5 velocity, then type, movement, way, control, velocity from 6, 11, 16 and 21,
26 delivery, 27 stamina left. 0x1A9040 on [0x6572A0] gives a last name's announcer number, 0x1AE100(0, 0) today's day.
Rookies are 18-20 in the winter; the class is 21 and 22, so its ratings are the rookies' own grown by the development
tables' averages. Simulated to 23, 25, 27 and 30 with those tables, both groups come out within 2 points of each other.
The game opens a save's data.dat as U:\<folder>\data.dat, which tells whose class to use.

**Energy** (playerattrib 0x1D, 0-100). With the dynasty's Energy Level Effect option on ([db+4]+0x1F4), a player's
speed and fielding are lowered when his energy is under 60 (0x1B8320 -> 0x1AE370 for speed, 0x1AE3E0 for fielding,
when the in-game copies are made, 0x1DD720, and on the player screens, 0x243E9D): speed by 10/7/5/3/2/1 and fielding
(0-15 steps) by 3/2/2/1/1/0 for energy 0-9, 10-19, 20-29, 30-39, 40-49, 50-59 (tables 0x5AB418, 0x5AB430); never
below 0. Contact and power (fields 0 and 1 of both batting tables, db+0x18C, vs left and right) lose the speed
steps too: at the game's start (0x1CC4D0's first loop, into the in-game team's +0xCB4) and on the screens
(0x1B8390 -> 0x1AE370). The arm and the pitchers' ratings aren't touched. (Corrected 2026-12-22: contact and power
were missed before.) MVP05-Plus's energy_tired moves where this starts (hooks.cpp, 0x1A16A0).

**Team goals** (the manager's contract goals; org fields 15 numyearsin, 16 tieratstart, 26-33 frangoal1-8, 34
completekeygoals): 0x45F5D0 picks them, not at random but from a seed of the organization's key x 0xFEEDBEEF and its
years in, through one picker per goal slot (0x636070), from the goal list of the club's tier (datafile tier1-6: which
goals can come up and their X/Y, e.g. tier 1 300 wins over the contract, tier 6 220). So the same club in the same
year of a contract always gets the same goals. Progress is tracked by 0x499730 on (FORMAT_NOTES' short-season goal
notes).

**Front-office rating, firing and job offers** (0x49B870; "You have been fired!" is text 7051):
- A rating of 0-10. Fired at 0 (0x1DCD50). Owner Mode's debug override (+0x718/+0x714) replaces it.
- Win part: a blend of expected and actual win %, weighted toward this season as it goes (actual's share is
  1.7 x the season's progress, all of it from about 59% in). Expected is last season's win %, or with no past season
  a figure by tier (tier 1 .603, 2 .554, 3 .529, 4 .505, 5 .480, 6 .430). The blend falls into one of 15 bands of
  about .025 (.648 and up, .623, ... .327) and a table by tier gives points:
  tier 1 6-0 (0 at .500 or worse), tier 2 7-0 (0 under .450), 3 7-0, 4 8-0, 5 8-0 (0 under .376), 6 9-0 (0 under .327).
- Goal part: each met goal adds a weight (slot 1 1.0, slots 2, 3 and 6 0.5, the rest 0.4; at most 4 points). Once
  a third of the season is gone, slots 1-3 are judged by pace (0x49B1B0), otherwise by the goal itself.
- Total capped at 10. After the season, playoff wins lift it: 11+ (a title) to at least 8, 7+ to at least 6.
- When fired (0x1DCD60), clubs are ranked (0x47C180) in six groups and the offer is always the bottom club
  (0x467770(5)); if that's your club, no offer ("Your team is the worst team in the majors!"). When not fired, an
  offer from your own club comes at the end of every third season (seasons in % 3 == 2), i.e. a new contract.
- The rating is the front office's grade (0x49BC40, texts 7110-7120): 0 F, 1 D, 2 C-, 3 C, 4 C+, 5 B-, 6 B, 7 B+,
  8 A-, 9 A, 10 A+.
- The warning "The Front Office is really upset..." (text 7721; 0x49BFA0): in a dynasty (mode 12) when the grade is
  C- or lower, on the front office's news day (the 15th).
- The budget each spring (0x49C0C0, org field 21 in $100K steps): every CPU club gets +$6M (0x636004 = 60); yours
  moves by the grade, from a table by tier (0x5AEF40), F giving no change:
  tier 1 D -$15M, C- -12, C -9, C+ -3, B- 0, B +1.2, B+ +2.5, A- +3.5, A +5, A+ +6
  tier 2 -12 / -9 / -6 / -3 / 0 / +1.5 / +3 / +4.5 / +6 / +7.5
  tier 3 -9 / -7 / -4.5 / -2 / 0 / +1.8 / +3.5 / +5.5 / +7.5 / +9
  tier 4 -6 / -4.5 / -3 / -1.5 / 0 / +2 / +4.5 / +6.5 / +8.5 / +10
  tier 5 -4.5 / -3.5 / -2 / -1 / 0 / +2.5 / +5 / +7.5 / +10 / +12.5
  tier 6 -3 / -2 / -1.5 / -0.7 / 0 / +3 / +6 / +9 / +12 / +15
  The tiers here are the team record's team_tier_payroll (field 0x36, 0 = tier 1); the grade's win table uses
  team_tier_winpct (field 0x37, the expectation). Both are in the team table (payload 0x1B3F, 60 bytes a club, word 3
  bits 26-28 and 29-31) and both change over a dynasty.
  Checked on the test dynasty: all 29 CPU clubs +60 steps each spring. The Royals won the 2007 World Series (11-4)
  and got +100 in spring 2008 with payroll tier 4 (A+). They went 32-32 in 2008 with expectation tier 3 (.500 is 3
  points there, so C with no goals met) and got -60 in spring 2009 with payroll tier 2 (C).
- The contract-end screen (0x519FE0 -> 0x51A590; completekeygoals reset): with A- or better, an extension you may
  decline to pick any organization (text 20023); B+ or lower (not fired), the contract is just extended (6904);
  fired, the bottom club's offer, and declining it ends the career (6902/6903).

## Console Patcher (tools/installer/consolepatch.py, 2026-12-22)

Patches a console copy instead of hooking: each one checks the bytes it replaces. Xbox default.xbe: the season
length (0x19D1A3), the win-percentage goal's 486.0 (0x5B8C30), pitchers' rest (0x44A539 imm 10; 0x44A505 and 0x44A52A
repointed), the rest limit (0x1D050F), the CPU resting column (0x1A72D6 dec, 0x1A72DC sar taken out), trainers
(0x1C6E8F jl made jmp, 0x1C6EA2 push t-70 / pop eax, 0x5AEB34), CPU budgets (0x636004), energy recovery and use
(0x4609B8 and 0x4609D4 repointed), tired below (cmp r,0x3C at 0x1AE39B, 0x1CC513, 0x1CC5CD, 0x1AE40B, 0x1CC624; the
tables' operands at 0x1AE3B7, 0x1CC52C, 0x1CC5E6 and 0x1AE427, 0x1CC63D repointed to 9-entry tables), injury days
(0x62D480, 4 x 50; 0 kept, the rest scaled from at most 255 and capped there, as attrib.dat's byte keeps them), playing time (0x5AF164, 0x5AF174), team chemistry (0x1B48C7 repointed: its 0.1)
and closers (0x45FB52 repointed: the 0.2). Free room for new constants: int3 padding at 0x443464/0x443468/0x44346C and
the never-called 0x8ED50 (about 800 bytes: the tables at +0, chemistry +72, closers +76). Data files on every disc:
progress.big (progbadj/progpadj), rookie.big (retire.csv, star.csv), resign.csv, datafile.big (goals, tuning),
schedule.big. What was done is kept after the image's end (JSON, u32 length, "MVP05PLUS-PATCH1").

GameCube (Start.dol, build 2004-12-24_1; mvp.elf on the disc is the same program with section names) and PS2
(SLUS_211.35, one load segment at 0x100000, file offset +0x1000) equivalents, found by the Xbox game's data tables
(the same bytes in each console's byte order) and the code around them. No symbols on either.

| | Xbox | GameCube | PS2 |
|---|---|---|---|
| season length (majors) | 0x19D1A3 | 0x80084514 li r3,162 | 0x196A70 li v0,162 |
| win-% goal 486.0 | 0x5B8C30 | 0x805BD03C | 0x1EF378 lui at,0x43F3 |
| goal progress x162 | 0x49A085 | 0x8054DB74 mulli | 0x6F43D0 li t1,162 |
| 40/40 (40, 39) | 0x499999, 0x49999E | 0x8054D274, 0x8054D27C cmpwi 39 | 0x6F398C, 0x6F3998 slti 40 |
| pitchers' rest 10 / 0.15 / 5.0 | 0x44A539 / 0x44A52A / 0x44A505 | 0x8055A82C / 0x805FF6C4 / 0x805FF6C0 | 0x74E750 / 0x74E744 / 0x74E6E0 |
| CPU rest chances (0x1A72D0) | (level-1)/2 at 0x1A72D6, 0x1A72DC | 0x8009CCB0: 0x8009CCC0, 0x8009CCD4 | 0x1AF178: 0x1AF178, 0x1AF190 |
| rest limit 2 (0x1D04A0) | 0x1D050F | 0x8009CC94 cmplwi r0,1 | 0x1AF148 sltiu 2 |
| trainer (0x1C6C20) | 0x1C6E8F, 0x1C6EA2, 0x5AEB34 | 0x800A5384 cmpwi r3,69, 0x800A5388 | 0x1B7CCC slti 70, 0x1B7CD4 addiu -70 |
| CPU budget growth 60 | 0x636004 | 0x80622B80 | 0x7E0C00 |
| energy recovery 30.0 | 0x4609B8 (repointed) | 0x805FF6A0 (its own) | 0x700334 lui 0x41F0 |
| energy use x2 | 0x4609D4 (repointed) | 0x8055A5F4-A60C fadds f0,f0,f0 | 0x700360-74 add.s f1,f1,f1 |
| tired below 60 (energy / 10) | 5 compares, tables | 0x800803F0 / 0x80080464: cmpwi 59, x0x66666667 >>34 | 0x192690 / 0x192708: slti 60, div 10 |
| injury days (4 x 50) | 0x62D480 | 0x8061D820 | 0x7DB540 |
| playing time 4 floats / 36 bytes | 0x5AF164 / 0x5AF174 | 0x80602590 / 0x806025A0 | 0x8AA028 / 0x8AA038 |
| chemistry 0.1 | 0x1B48C7 (repointed) | 0x805B5950 (its own) | 0x1AE284 lui/ori |
| closer 0.2 | 0x45FB52 (repointed) | 0x805FF3C0 (its own) | 0x6F857C and 0x74D500 (two copies) |

On GameCube and PS2 the tiredness penalty is two small functions (batting: contact, power, speed; fielding) that
every reader calls; tired below t is made exact on GameCube (energy x 6 / t by a multiply-high) and in steps of
ceil(t / 6) on PS2. GameCube's energy-use constant goes in an SDK function nothing reaches (0x80415B30).

**Picture archives' markers (2026-12-29).** The first and last entries of the frontend's picture archives (portrait,
uniforms, bkgnds, stadiums ...) are one byte long and named "a" and the name of the archive's largest picture
(a2653.xsh for 2653.xsh). The game (0x1F21F0) reads that picture's unpacked size, plus 1,000, and gives every picture of
the archive a buffer of that size (0x1F1C00). A mod whose pictures are larger must rename both markers, or loading one writes
past the buffer and the game crashes some time after.
